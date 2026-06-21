# Real Cache Validation Report

Date: 2026-05-26

## Scope

This report summarizes the verified state of the DingoFS real cache lifecycle
matrix in `/mnt/disk1/sunx-ai/superpowers-auto`.

Environment under validation:

- Controller: `config/controller_sunjj_32_16.yaml`
- Cluster: `config/clusters/sunjj_32_16_single_client.yaml`
- Scenarios: `config/scenarios.yaml`
- Physical host in current config: `10.220.32.16`

## Fresh Local Verification

Commands run on 2026-05-26:

```bash
pytest -q
```

Result:

```text
85 passed in 1.24s
```

```bash
python3 tools/validate_config.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml
```

Result:

```text
controller.dingo_bin=/home/sunjj/pkg/dingofs/tools-v2/sbin/dingo
cluster=sunjj-32-16-single-client
scenarios=10
```

No local `run_matrix.py` or `pytest` process was left running after the checks.

## Fresh Real Verification

Commands run on 2026-05-26:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --suite full --run-id real-full-final-20260526-sunjj
```

Result:

```text
real-full-final-20260526-sunjj: status=passed suite=full scenarios=7 cases=21 passed=21 failed=0 duration=218.912 failures=0
```

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --suite full --health-only --run-id real-health-only-full-final-20260526-sunjj
```

Result:

```text
real-health-only-full-final-20260526-sunjj: status=passed suite=full scenarios=7 cases=0 passed=0 failed=0 duration=10.747 failures=0
```

Health-only scenario details:

| Scenario | Health | Mounted paths | Running process groups | Cache members | Issues |
| --- | --- | ---: | ---: | ---: | ---: |
| `no-cache` | clean | 0 | 0 | 0 | 0 |
| `remote-cache-node-recover` | clean | 0 | 0 | 0 | 0 |
| `remote-prefetch` | clean | 0 | 0 | 0 | 0 |
| `remote-read-cache` | clean | 0 | 0 | 0 | 0 |
| `remote-write-fill` | clean | 0 | 0 | 0 | 0 |
| `two-tier-cache` | clean | 0 | 0 | 0 | 0 |
| `two-tier-stage-fill` | clean | 0 | 0 | 0 | 0 |

## Remote Cache Base Conf Switch

The 16-cluster cache node was switched from the repo-local
`config/templates/cache.conf.example` template to the real remote cache base
conf:

```text
/mnt/disk7/jenkins/jenkins_workdir/dingofs-discache/script_cache_30020/dingo-cache.conf
```

Validation commands run on 2026-05-26:

```bash
python3 tools/validate_config.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml
```

Result:

```text
controller.dingo_bin=/home/sunjj/pkg/dingofs/tools-v2/sbin/dingo
cluster=sunjj-32-16-single-client
scenarios=10
```

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenario remote-read-cache --case testcases/remote_cache/read_cache_hit.yaml --run-id real-remote-cache-base-conf-smoke-20260526
```

Result:

```text
remote-read-cache: passed testcases/remote_cache/read_cache_hit.yaml
```

The focused smoke scenario summary records:

- 1 case
- 1 passed
- 0 failed
- preflight health clean
- postflight health clean

The downloaded remote base conf artifact exists at:

```text
output/runs/real-remote-cache-base-conf-smoke-20260526/scenarios/remote-read-cache/configs/cache-1.cache.base.conf
```

The lifecycle artifact shows `dingo cache start --conf` using the uploaded
effective conf:

```text
/tmp/dingofs-it/real-remote-cache-base-conf-smoke-20260526/remote-read-cache/cache-1.cache.conf
```

Post-smoke health-only validation:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --suite full --health-only --run-id real-health-only-after-remote-cache-base-conf-20260526
```

Result:

```text
real-health-only-after-remote-cache-base-conf-20260526: status=passed suite=full scenarios=7 cases=0 failed=0
```

All seven health-only scenarios were clean: mounted paths `0`, running process
groups `0`, cache members `0`, and issues `0`.

## Command Template Flags Refactor

The cluster `command_templates` were refactored so environment YAML keeps the
command structure while Python generates scenario and runtime flags:

- Client mount templates now use `{mount_flags}`.
- Cache start templates now use `{cache_flags}`.
- Existing individual template variables remain available for compatibility.

Validation commands run on 2026-05-26:

```bash
pytest -q
```

Result:

```text
87 passed in 2.24s
```

```bash
python3 tools/validate_config.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml
```

Result:

```text
controller.dingo_bin=/home/sunjj/pkg/dingofs/tools-v2/sbin/dingo
cluster=sunjj-32-16-single-client
scenarios=10
```

```bash
python3 tools/validate_config.py --controller config/controller.yaml --cluster config/clusters/default_3c3cache.yaml --scenarios config/scenarios.yaml
```

Result:

```text
controller.dingo_bin=dingo
cluster=default-3c3cache
scenarios=10
```

Focused real smoke:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenario remote-read-cache --case testcases/remote_cache/read_cache_hit.yaml --run-id real-command-template-flags-smoke-20260526
```

Result:

```text
remote-read-cache: passed testcases/remote_cache/read_cache_hit.yaml
```

The smoke lifecycle confirms generated mount flags:

```text
--cache_store none --enable_cache=true --enable_stage=false --cache_group default --fill_group_cache=false --block_prefetch=false
```

It also confirms generated cache start flags:

```text
--id 11111111-1111-4111-8111-111111111111 --listen_ip 10.220.32.16 --listen_port 20010 --mds_addrs 10.220.32.16:6900 --group_name default --cache_dir /home/sunjj/dingofs-auto-it/cache/11111111-1111-4111-8111-111111111111/data --log_dir /home/sunjj/.dingofs/log
```

Post-smoke health-only validation:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --suite full --health-only --run-id real-health-only-after-command-template-flags-20260526
```

Result:

```text
real-health-only-after-command-template-flags-20260526: status=passed suite=full scenarios=7 cases=0 failed=0
```

All seven health-only scenarios were clean: mounted paths `0`, running process
groups `0`, cache members `0`, and issues `0`.

## Configurable Test Suites

Suite definitions were moved into `config/scenarios.yaml` so `--suite` can use
environment-owned scenario groups instead of hardcoded Python lists.

Configured suites:

- `smoke`: `no-cache`, `remote-read-cache`
- `core`: `no-cache`, `remote-read-cache`, `remote-write-fill`,
  `remote-cache-node-recover`
- `remote`: `remote-read-cache`, `remote-write-fill`, `remote-prefetch`,
  `remote-cache-node-recover`
- `local`: `local-read-cache`, `local-stage`, `local-read-stage`
- `two-tier`: `two-tier-cache`, `two-tier-stage-fill`
- `fault`: `remote-cache-node-recover`
- `full`: `scenarios: "*"`

Validation commands run on 2026-05-26:

```bash
pytest -q
```

Result:

```text
91 passed in 2.26s
```

```bash
python3 tools/validate_config.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml
python3 tools/validate_config.py --controller config/controller.yaml --cluster config/clusters/default_3c3cache.yaml --scenarios config/scenarios.yaml
```

Result:

```text
controller.dingo_bin=/home/sunjj/pkg/dingofs/tools-v2/sbin/dingo
cluster=sunjj-32-16-single-client
scenarios=10

controller.dingo_bin=dingo
cluster=default-3c3cache
scenarios=10
```

Focused real smoke:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --suite smoke --run-id real-suite-smoke-config-20260526
```

Result:

```text
real-suite-smoke-config-20260526: status=passed suite=smoke scenarios=2 cases=7 passed=7 failed=0
```

Post-smoke health-only validation:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --suite smoke --health-only --run-id real-health-only-after-suite-config-20260526
```

Result:

```text
real-health-only-after-suite-config-20260526: status=passed suite=smoke scenarios=2 cases=0 failed=0
```

No local `tools/run_matrix.py --real` process was left running after the checks.

## Allure Exporter

Allure raw result export was added as a report adapter over existing
`output/runs/<run_id>` summaries. It does not change the real test execution
path.

Supported entry points:

```bash
python3 tools/generate_allure_report.py --run-id <run_id>
python3 tools/export_allure.py --run-id <run_id>
python3 tools/run_matrix.py --real ... --export-allure
python3 tools/run_matrix.py --real ... --allure-results <path>
```

Validation commands run on 2026-05-26:

```bash
pytest -q tests/unit/test_allure_exporter.py tests/unit/test_run_matrix_cli.py::test_run_matrix_real_mode_exports_allure_results_when_requested
```

Result:

```text
6 passed in 0.06s
```

```bash
pytest -q
```

Result:

```text
99 passed in 2.28s
```

Existing real smoke run exported and rendered:

```bash
python3 tools/generate_allure_report.py --run-id real-suite-smoke-config-20260526
```

Result:

```text
Report successfully generated to /mnt/disk1/sunx-ai/superpowers-auto/output/runs/real-suite-smoke-config-20260526/allure-report
/mnt/disk1/sunx-ai/superpowers-auto/output/runs/real-suite-smoke-config-20260526/allure-report
```

The exported raw results contain 9 Allure result files: 7 YAML case results and
2 scenario health-check results. The generated HTML report exists at
`output/runs/real-suite-smoke-config-20260526/allure-report/index.html` and
contains 33 files. The current controller environment does not have the
`allure` CLI on `PATH`, so the one-click tool falls back to
`npx --yes allure-commandline`.

## One-Command Suite With Report

A one-command suite runner was added to run a real suite, always run a
post-suite health-only check unless skipped, then generate the Allure HTML
report for the main run.

Entry point:

```bash
python3 tools/run_suite_with_report.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml --suite smoke --run-id real-suite-with-report-smoke-20260526
```

Result:

```text
suite status: passed
health-only status: passed
allure report: /mnt/disk1/sunx-ai/superpowers-auto/output/runs/real-suite-with-report-smoke-20260526/allure-report
```

Summary evidence:

```text
real-suite-with-report-smoke-20260526: status=passed suite=smoke scenarios=2 cases=7 passed=7 failed=0
real-suite-with-report-smoke-20260526-health-only: status=passed suite=smoke scenarios=2 cases=0 failed=0
```

The generated HTML report exists at
`output/runs/real-suite-with-report-smoke-20260526/allure-report/index.html` and
contains 33 files.

Latest unit verification after adding the one-command runner:

```bash
pytest -q
```

Result:

```text
102 passed in 2.29s
```

## Environment Precheck

A read-only precheck command was added to catch environment problems before
running a real suite:

```bash
python3 tools/precheck_env.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --json-output output/runs/precheck-sunjj-32-16-20260526.json
```

Result:

```text
precheck status: passed
passed: dingo binary - 1 host(s)
passed: allure command - npx --yes allure-commandline
passed: ssh connectivity - 1 host(s)
passed: remote client conf - 2 file(s)
passed: remote cache conf - 1 file(s)
passed: remote mount parent - 2 parent dir(s)
passed: cluster health - clean
```

The JSON evidence was written to:

```text
output/runs/precheck-sunjj-32-16-20260526.json
```

Latest unit verification after adding precheck:

```bash
pytest -q
```

Result:

```text
105 passed in 2.30s
```

## Real Run Evidence

The following existing real-run summaries were parsed from
`output/runs/*/run_summary.json` on 2026-05-26. These real runs were produced on
2026-05-25.

| Run ID | Suite | Scenarios | Cases | Result | Duration |
| --- | --- | ---: | ---: | --- | ---: |
| `real-core-suite-current-sunjj` | core | 4 | 11 | passed, 0 failed | 100.006s |
| `real-full-suite-current-sunjj` | full | 7 | 21 | passed, 0 failed | 189.018s |
| `real-core-health-retry-current-sunjj` | core | 4 | 11 | passed, 0 failed | 118.784s |
| `real-full-health-retry-current-sunjj` | full | 7 | 21 | passed, 0 failed | 219.506s |
| `real-health-only-core-current-sunjj` | core health-only | 4 | 0 | passed, 0 failed | 6.427s |

Covered full-suite scenarios:

- `no-cache`
- `remote-read-cache`
- `remote-write-fill`
- `remote-cache-node-recover`
- `remote-prefetch`
- `two-tier-cache`
- `two-tier-stage-fill`

Health-only evidence from `real-health-only-core-current-sunjj` confirms clean
state for the core scenarios:

- `client-1` and `client-2` mount points were not mounted.
- No scoped `dingo-client` process was running.
- No scoped `dingo-cache` process was running.
- `cache member list --group default` returned no cache members.
- Health issues list was empty for all four core scenarios.

## Acceptance Status

The fresh 2026-05-26 artifacts support accepting the real cache lifecycle and
full real matrix validation for the configured single-host `sunjj_32_16`
environment.

The strongest acceptance artifact is:

- `output/runs/real-full-final-20260526-sunjj/run_summary.json`

It records:

- 7 scenarios
- 21 cases
- 21 passed
- 0 failed

The final environment cleanliness artifact is:

- `output/runs/real-health-only-full-final-20260526-sunjj/run_summary.json`

It records clean health-only checks across all 7 full-suite scenarios after the
case runs.

## Residual Risk

- The current validation is scoped to the `sunjj_32_16_single_client` real
  environment and its configured host topology.
- The report does not prove long-duration stability, high-concurrency pressure,
  or multi-host cache behavior beyond the scenarios already listed.
- The workspace directory is not a git repository, so no commit or git diff was
  available from this location.

## Recommended Next Step

If this is the intended release gate, treat `real-full-final-20260526-sunjj`
plus `real-health-only-full-final-20260526-sunjj` as the acceptance evidence.
For additional confidence, the next test layer should be a repeated full-suite
soak run or a focused multi-host cache stress run.
