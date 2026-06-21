# Remote Cache Base Conf Design

Date: 2026-05-26

## Goal

Use the real remote `dingo-cache.conf` from the cluster as the source of truth
for cache-node runs, matching the existing client behavior that starts from a
real remote `client.conf`.

For the 16 cluster, the remote cache base conf is:

```text
/mnt/disk7/jenkins/jenkins_workdir/dingofs-discache/script_cache_30020/dingo-cache.conf
```

## Current Behavior

The scenario runner already supports both local and remote base conf paths for
cache nodes.

If `cache_nodes[].cache_conf` points to a local file, the runner uses it
directly. If it is not a local file, the runner downloads it from the cache
node host into the run artifact directory, generates an effective conf, uploads
that generated conf to `/tmp/dingofs-it/<run_id>/<scenario>/`, and starts
`dingo-cache` with the uploaded effective conf.

This is the same high-level pattern used by clients:

```text
real base conf -> effective conf -> upload -> start/mount with --conf
```

## Design

The 16-cluster cache node should use the real remote base conf:

```yaml
cache_nodes:
  - id: cache-1
    host: 10.220.32.16
    cache_id: 11111111-1111-4111-8111-111111111111
    listen_ip: 10.220.32.16
    listen_port: 20010
    cache_conf: /mnt/disk7/jenkins/jenkins_workdir/dingofs-discache/script_cache_30020/dingo-cache.conf
```

The repo-local `config/templates/cache.conf.example` remains useful as a
development or fallback template, but it should not be the primary source for
this real cluster when the real remote base conf is available.

## Configuration Ownership

Responsibilities should stay separated:

- Remote `dingo-cache.conf`: stable daemon defaults and real environment
  compatibility settings.
- `config/clusters/*.yaml`: node identity and runtime topology, such as
  `cache_id`, `listen_ip`, `listen_port`, host, stop command, and cache/log
  cleanup directories.
- `config/scenarios.yaml`: test behavior toggles, such as `group_name` and
  `enable_cache`.
- `command_templates.cache.start_cmd`: runtime start arguments that are
  intentionally bound to the current test run, such as `--id`, `--listen_ip`,
  `--listen_port`, `--mds_addrs`, `--cache_dir`, and `--log_dir`.

Avoid maintaining the same setting in both the remote base conf and the start
command unless the command-line value is intentionally treated as the runtime
override.

## Overlay Priority

The effective cache conf is generated with this priority:

```text
remote dingo-cache.conf
  < scenario.profile.cache
```

The current implementation only overlays `scenario.profile.cache` into the
effective conf. Cluster-specific runtime values continue to be supplied through
the cache start command.

This keeps the initial change small and preserves the current validated
execution model.

## Artifact Requirements

Each real cache scenario should archive:

- Downloaded remote base conf:
  `output/runs/<run_id>/scenarios/<scenario>/configs/cache-1.cache.base.conf`
- Generated effective conf:
  `output/runs/<run_id>/scenarios/<scenario>/configs/cache-1.effective.conf`
- Uploaded remote effective conf path in `lifecycle.json`
- Cache start command and stdout/stderr in `lifecycle.json`

These artifacts make it possible to audit the exact real base config and the
effective config used by a run.

## Validation

After changing the 16-cluster config, validation should run in this order:

```bash
python3 tools/validate_config.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml
```

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenario remote-read-cache --case testcases/remote_cache/read_cache_hit.yaml --run-id real-remote-cache-base-conf-smoke-20260526
```

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --suite full --health-only --run-id real-health-only-after-remote-cache-base-conf-20260526
```

Success criteria:

- Config validation exits 0.
- The real smoke exits 0.
- `cache-1.cache.base.conf` exists and comes from the remote cache conf.
- `cache-1.effective.conf` exists.
- `lifecycle.json` shows `dingo cache start --conf` using the uploaded
  effective conf under `/tmp/dingofs-it/<run_id>/<scenario>/`.
- Health-only reports clean mountpoints, no running scoped `dingo-client` or
  `dingo-cache` processes, no cache members, and no issues.

## Residual Risk

Remote base conf changes can change test behavior without a repo change. This
is intentional for real-environment validation, but each run must archive the
downloaded base conf so differences can be audited.

If the remote base conf is missing or unreadable, the run should fail early
while downloading the base conf. The fallback template should not silently mask
that failure for the real 16-cluster validation path.
