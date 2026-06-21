# DingoFS Distributed Cache Integration Test Framework Design

Date: 2026-05-22

## 1. Goal

Build an independent integration test automation framework for DingoFS
distributed filesystem cache scenarios under `/mnt/disk1/sunx-ai/superpowers-auto`.

The framework covers:

- Remote distributed cache and local disk cache integration tests.
- Mount, read/write, consistency, regression, and lightweight cache fault
  scenarios under different cache configurations.
- Default environment scale of 3 clients and 3 dingo-cache nodes, with support
  for other cluster layouts through configuration.
- Stable framework-owned YAML test cases instead of directly running
  `/mnt/disk1/sunx-ai/dingofs/test/e2e`.
- Evidence collection from `dingo fs stats`, bvar, logs, cache directories,
  mount state, process state, and cache member state.

## 2. Non-Goals

The first version does not:

- Build DingoFS from source.
- Deploy a full DingoFS cluster from scratch.
- Use deprecated `dingoadm` commands.
- Directly run DingoFS upstream `test/e2e`.
- Maintain a full POSIX compliance suite.
- Provide arbitrary shell execution in YAML test cases.
- Retry failed test assertions such as md5 mismatch or cache hit assertions.

## 3. High-Level Architecture

```text
superpowers-auto/
  config/
    controller.yaml
    scenarios.yaml
    clusters/
      default_3c3cache.yaml

  testcases/
    no_cache/
    local_cache/
    remote_cache/
    two_tier_cache/
    fault/
    shared_fs_semantics/

  framework/
    config/
    cli/
    remote/
    orchestrator/
    case/
    actions/
    verifiers/
    observability/
    report/

  tests/
    test_yaml_cases.py

  tools/
    run_matrix.py
    list_scenarios.py
    validate_config.py
    collect_artifacts.py

  output/
```

Main responsibilities:

- `config/`: controller, cluster, and scenario configuration.
- `testcases/`: framework-owned YAML cases.
- `framework/`: execution engine, action library, verifier library, remote
  operations, observability, and reporting.
- `tests/`: pytest entry point.
- `tools/`: user-facing helper commands.
- `output/`: runtime artifacts.

## 4. Configuration Model

The configuration is split by ownership:

- `config/controller.yaml`: optional controller-side local configuration.
- `config/clusters/*.yaml`: tested cluster topology and command templates.
- `config/scenarios.yaml`: cache scenarios, profile overrides, and testcase
  selection.
- `testcases/**/*.yaml`: testcase steps, parameters, and verification points.

### 4.1 Controller Configuration

`controller.yaml` is optional. Missing fields use defaults.

```yaml
tools:
  dingo_bin: dingo

paths:
  output_dir: output
  temp_dir: .tmp

logging:
  level: INFO
```

Defaults:

- `tools.dingo_bin`: `dingo`, resolved through `PATH`.
- `paths.output_dir`: `output`, relative to the project root.
- `paths.temp_dir`: `.tmp`, relative to the project root.
- Project root is detected from the launch directory or the directory that
  contains `config/`, `framework/`, and `testcases/`.

### 4.2 Cluster Configuration

The cluster file describes the tested remote environment. It must not include
controller-local project paths.

Example `config/clusters/default_3c3cache.yaml`:

```yaml
cluster:
  name: default-3c3cache
  description: Default 3 client + 3 dingo-cache integration test environment

ssh:
  user: dingofs
  port: 22
  key_file: ~/.ssh/id_rsa
  connect_timeout_seconds: 10
  command_timeout_seconds: 120

filesystem:
  fs_name: it-fs
  meta_url: mds://10.220.32.11:7400,10.220.32.12:7400,10.220.32.13:7400/it-fs
  mds_addr: 10.220.32.11:7400,10.220.32.12:7400,10.220.32.13:7400

command_templates:
  client:
    mount_cmd: >
      {dingo_bin} fs mount
      {meta_url}
      {mount_point}
      --conf {client_conf}
      --daemonize=true

    umount_cmd: >
      {dingo_bin} fs umount
      {mount_point}

    stats_cmd: >
      {dingo_bin} fs stats
      {mount_point}
      --schema ufbor
      --count 1

  cache:
    start_cmd: >
      {dingo_bin} cache start
      --conf {cache_conf}
      --id {cache_id}
      --listen_ip {listen_ip}
      --listen_port {listen_port}
      --daemonize=true

    list_groups_cmd: >
      {dingo_bin} cache group list
      --mdsaddr {mds_addr}
      --format json

    list_members_cmd: >
      {dingo_bin} cache member list
      --mdsaddr {mds_addr}
      --group {group_name}
      --format json

clients:
  - id: client-1
    host: 10.220.32.16
    mount_point: /mnt/dingofs-it/client-1
    client_conf: /opt/dingofs/conf/client.conf
    log_dirs:
      - /opt/dingofs/logs/client
    cache_dirs:
      - /data/dingofs/client-cache

  - id: client-2
    host: 10.220.32.17
    mount_point: /mnt/dingofs-it/client-2
    client_conf: /opt/dingofs/conf/client.conf
    log_dirs:
      - /opt/dingofs/logs/client
    cache_dirs:
      - /data/dingofs/client-cache

  - id: client-3
    host: 10.220.32.18
    mount_point: /mnt/dingofs-it/client-3
    client_conf: /opt/dingofs/conf/client.conf
    log_dirs:
      - /opt/dingofs/logs/client
    cache_dirs:
      - /data/dingofs/client-cache

cache_nodes:
  - id: cache-1
    host: 10.220.32.41
    cache_id: cache-1-uuid
    listen_ip: 10.220.32.41
    listen_port: 9300
    cache_conf: /opt/dingofs/conf/cache.conf
    stop_cmd: "pkill -f 'dingo-cache.*cache-1-uuid'"
    log_dirs:
      - /opt/dingofs/logs/cache
    cache_dirs:
      - /data/dingofs/cache

  - id: cache-2
    host: 10.220.32.42
    cache_id: cache-2-uuid
    listen_ip: 10.220.32.42
    listen_port: 9300
    cache_conf: /opt/dingofs/conf/cache.conf
    stop_cmd: "pkill -f 'dingo-cache.*cache-2-uuid'"
    log_dirs:
      - /opt/dingofs/logs/cache
    cache_dirs:
      - /data/dingofs/cache

  - id: cache-3
    host: 10.220.32.43
    cache_id: cache-3-uuid
    listen_ip: 10.220.32.43
    listen_port: 9300
    cache_conf: /opt/dingofs/conf/cache.conf
    stop_cmd: "pkill -f 'dingo-cache.*cache-3-uuid'"
    log_dirs:
      - /opt/dingofs/logs/cache
    cache_dirs:
      - /data/dingofs/cache

metrics:
  bvar:
    enabled: true
    path: /vars
```

Important command assumptions:

- Client mount uses `dingo fs mount METAURL MOUNTPOINT --conf <client.conf>`.
- Client unmount uses `dingo fs umount MOUNTPOINT`.
- Client stats uses `dingo fs stats MOUNTPOINT --schema ufbor --count 1`.
- Cache start uses `dingo cache start`.
- Cache stop has no `dingo` command and must use node-level `stop_cmd`.
- Cache status uses `dingo cache member list` and optional SSH process/port
  checks.

### 4.3 Scenario Configuration

`config/scenarios.yaml` defines default execution policy and concrete cache
scenarios.

```yaml
defaults:
  config_mode: conf
  cache_cleanup: true
  fail_fast: false
  parallel: false
  operation_retry:
    attempts: 3
    interval_seconds: 5
    timeout_seconds: 60

scenarios:
  - name: no-cache
    description: Baseline without local disk cache or remote cache group
    profile:
      client:
        cache_store: none
        enable_cache: false
        enable_stage: false
        cache_group: ""
    testcases:
      - testcases/no_cache/baseline_io.yaml
      - testcases/no_cache/cross_client_consistency.yaml
      - testcases/shared_fs_semantics/multi_fd_consistency.yaml
      - testcases/shared_fs_semantics/read_correctness.yaml

  - name: local-read-cache
    description: Local client disk read cache only
    profile:
      client:
        cache_store: disk
        enable_cache: true
        enable_stage: false
        cache_group: ""
    testcases:
      - testcases/local_cache/read_cache_hit.yaml
      - testcases/local_cache/cache_dir_created.yaml
      - testcases/shared_fs_semantics/readahead_invalidate.yaml
      - testcases/shared_fs_semantics/read_correctness.yaml

  - name: local-stage
    description: Local write stage only, without local read cache
    profile:
      client:
        cache_store: disk
        enable_cache: false
        enable_stage: true
        cache_group: ""
    testcases:
      - testcases/local_cache/stage_writeback.yaml
      - testcases/local_cache/stage_recover_read.yaml
      - testcases/shared_fs_semantics/concurrent_flush.yaml

  - name: local-read-stage
    description: Local read cache and local write stage
    profile:
      client:
        cache_store: disk
        enable_cache: true
        enable_stage: true
        cache_group: ""
    testcases:
      - testcases/local_cache/read_stage.yaml
      - testcases/local_cache/read_cache_hit.yaml
      - testcases/shared_fs_semantics/truncate_shrink_grow.yaml
      - testcases/shared_fs_semantics/overwrite_otrunc.yaml

  - name: remote-read-cache
    description: Remote cache group read cache without local disk cache
    profile:
      client:
        cache_store: none
        enable_cache: true
        enable_stage: false
        cache_group: default
        fill_group_cache: false
        block_prefetch: false
      cache:
        group_name: default
        enable_cache: true
    testcases:
      - testcases/remote_cache/read_cache_hit.yaml
      - testcases/remote_cache/cross_client_remote_read.yaml
      - testcases/shared_fs_semantics/read_correctness.yaml

  - name: remote-write-fill
    description: Write path fills remote cache group
    profile:
      client:
        cache_store: none
        enable_cache: true
        enable_stage: false
        cache_group: default
        fill_group_cache: true
        block_prefetch: false
      cache:
        group_name: default
        enable_cache: true
    testcases:
      - testcases/remote_cache/write_fill_cross_client.yaml
      - testcases/remote_cache/read_cache_hit.yaml
      - testcases/shared_fs_semantics/multi_fd_consistency.yaml

  - name: remote-prefetch
    description: Remote cache group prefetch
    profile:
      client:
        cache_store: none
        enable_cache: true
        enable_stage: false
        cache_group: default
        fill_group_cache: true
        block_prefetch: true
      cache:
        group_name: default
        enable_cache: true
    testcases:
      - testcases/remote_cache/prefetch.yaml
      - testcases/remote_cache/write_fill_cross_client.yaml
      - testcases/shared_fs_semantics/readahead_invalidate.yaml

  - name: two-tier-cache
    description: Local read cache and remote cache group
    profile:
      client:
        cache_store: disk
        enable_cache: true
        enable_stage: false
        cache_group: default
        fill_group_cache: true
        block_prefetch: false
      cache:
        group_name: default
        enable_cache: true
    testcases:
      - testcases/two_tier_cache/local_then_remote.yaml
      - testcases/two_tier_cache/clear_local_then_remote_hit.yaml
      - testcases/shared_fs_semantics/read_correctness.yaml

  - name: two-tier-stage-fill
    description: Local stage, local read cache, and remote write-fill
    profile:
      client:
        cache_store: disk
        enable_cache: true
        enable_stage: true
        cache_group: default
        fill_group_cache: true
        block_prefetch: false
      cache:
        group_name: default
        enable_cache: true
    testcases:
      - testcases/two_tier_cache/stage_fill_consistency.yaml
      - testcases/two_tier_cache/local_then_remote.yaml
      - testcases/shared_fs_semantics/concurrent_flush.yaml
      - testcases/shared_fs_semantics/overwrite_otrunc.yaml

  - name: remote-cache-node-recover
    description: Stop and recover one dingo-cache node, then verify IO and cache recovery
    fail_fast: true
    profile:
      client:
        cache_store: none
        enable_cache: true
        enable_stage: false
        cache_group: default
        fill_group_cache: true
        block_prefetch: false
      cache:
        group_name: default
        enable_cache: true
    testcases:
      - testcases/fault/remote_cache_node_recover.yaml
```

Scenario defaults are inherited. A scenario only needs to declare fields that
differ from the defaults.

### 4.4 Configuration Modes

Each scenario supports three configuration modes:

- `conf`: default. Read the environment-provided conf, generate temporary
  effective conf, overlay scenario profile parameters, and use the generated
  conf for this run.
- `cli_args`: do not use conf; translate scenario parameters into CLI flags.
- `none`: do not inject parameters; use the environment default launch mode.

The framework must never modify the original `client_conf` or `cache_conf`
paths declared in the cluster file.

For `conf` mode, generated files are stored under:

```text
output/runs/<run_id>/scenarios/<scenario>/configs/
  clients/<client-id>/client.conf
  cache_nodes/<cache-id>/cache.conf
```

The framework also writes:

```text
output/runs/<run_id>/scenarios/<scenario>/effective_config.yaml
```

This records:

- Scenario name.
- Config mode.
- Original conf paths.
- Generated conf paths.
- Overlay parameters.
- Final bvar endpoints inferred from generated conf.

### 4.5 Bvar Endpoint Derivation

Bvar endpoints are not fixed in cluster configuration. They are derived from
the effective configuration used by the current scenario.

Rules:

- Client bvar port: `vfs_dummy_server_port` from effective `client.conf`.
- Cache bvar port: `listen_port` from effective `cache.conf`.
- Client endpoint: `http://{client.host}:{vfs_dummy_server_port}/vars`.
- Cache endpoint: `http://{cache.host}:{listen_port}/vars`.

For `cli_args` mode, read these values from CLI arguments.

For `none` mode, read these values from original conf paths.

If bvar endpoint derivation fails, bvar is marked unavailable. It does not
automatically fail the case, unless the case explicitly requires primary
evidence.

## 5. YAML Test Case Format

Test cases are YAML files owned by this framework. DingoFS upstream e2e tests
are only used as manual reference material; selected cases are migrated and
rewritten as framework YAML cases.

Example:

```yaml
id: remote_write_fill_cross_client
title: Remote write-fill cross-client read
description: client-1 writes, client-2 reads, then verify data consistency and remote cache hit growth.

tags:
  - remote_cache
  - write_fill
  - consistency

parallel_safe: false

variables:
  file_path: "{run_dir}/remote_fill.bin"
  file_size: 64MiB
  writer: client-1
  reader: client-2

steps:
  - name: write_file
    title: client-1 writes the test file
    action: file.write
    params:
      client: "{variables.writer}"
      path: "{variables.file_path}"
      size: "{variables.file_size}"
      pattern: random
    output: written_file
    verify:
      - type: success

  - name: first_read
    title: client-2 reads and verifies content
    action: file.read
    params:
      client: "{variables.reader}"
      path: "{written_file.path}"
    output: first_read
    verify:
      - type: md5_equal
        actual: "{first_read.md5}"
        expected: "{written_file.md5}"

  - name: second_read_with_metrics
    title: client-2 reads again and verifies remote cache hit growth
    action: cache.warm_read
    params:
      client: "{variables.reader}"
      path: "{written_file.path}"
      scope: remote_cache
    output: warm_read
    verify:
      - type: md5_equal
        actual: "{warm_read.md5}"
        expected: "{written_file.md5}"
      - type: remote_cache_hit_increased
        before: "{warm_read.metrics_before}"
        after: "{warm_read.metrics_after}"
```

Field rules:

| Field | Required | Meaning |
|---|---:|---|
| `id` | yes | Globally unique case id |
| `title` | yes | Human-readable report title |
| `description` | no | Case description |
| `tags` | no | Case classification tags |
| `parallel_safe` | no | Defaults to `false` |
| `variables` | no | Case-level variables |
| `steps` | yes | Ordered step list |
| `steps[].name` | yes | Step id |
| `steps[].title` | no | Step title |
| `steps[].action` | yes | Action name from whitelist |
| `steps[].params` | no | Action parameters |
| `steps[].output` | no | Variable name for action result |
| `steps[].verify` | no | Step-local verification list |
| `verify[].type` | yes | Verifier name from whitelist |

Variable references:

- `{variables.file_path}`
- `{run_dir}`
- `{written_file.md5}`
- `{warm_read.metrics_before}`

Unsupported YAML features:

- Arbitrary shell commands.
- Python expressions.
- `if` / `else`.
- Loops.
- Unregistered actions or verifiers.

## 6. Action and Verifier Whitelist

### 6.1 Action Whitelist v1

File operations:

- `file.write`
- `file.read`
- `file.overwrite`
- `file.truncate`
- `file.rename`
- `file.delete`
- `file.stat`
- `file.fsync`
- `file.open_fd`
- `file.close_fd`
- `file.read_fd`
- `file.write_fd`

Client lifecycle:

- `client.stop`
- `client.start`
- `client.restart`
- `client.wait_mounted`

Consistency and concurrency:

- `consistency.cross_client_read`
- `consistency.multi_reader`
- `concurrency.parallel_write_read`

Cache operations:

- `cache.clear_local`
- `cache.clear_remote`
- `cache.warm_read`
- `cache.snapshot_dir`

Cache lifecycle:

- `cache.stop_node`
- `cache.start_node`
- `cache.restart_node`
- `cache.wait_member_ready`
- `cache.wait_member_down`

Metrics:

- `metrics.snapshot`
- `metrics.diff`

Environment:

- `env.check_mount`
- `env.check_process`
- `env.collect_logs`

### 6.2 Verifier Whitelist v1

Basic correctness:

- `success`
- `md5_equal`
- `size_equal`
- `content_equal`
- `stat_equal`
- `path_exists`
- `path_not_exists`

Client and cache lifecycle:

- `client_stopped`
- `client_mounted`
- `cache_node_down`
- `cache_node_ready`

Consistency:

- `cross_client_visible`
- `multi_fd_consistent`
- `concurrent_io_consistent`

Cache path:

- `local_cache_hit_increased`
- `remote_cache_hit_increased`
- `cache_bytes_increased`
- `cache_files_created`
- `object_get_not_increased_significantly`

Fault recovery:

- `io_success_during_client_restart`
- `io_success_during_cache_node_failure`
- `io_success_after_cache_node_recover`

Metrics and logs:

- `metric_increased`
- `metric_decreased`
- `metric_nonzero`
- `log_contains`

## 7. Disruptive Actions and Resource Recovery

The first version uses fixed lifecycle behavior instead of many user-facing
cleanup options.

Default rules:

- `parallel_safe` defaults to `false`.
- Only explicitly marked `parallel_safe: true` cases may run concurrently.
- Any disruptive action forces exclusive serial execution.
- Resource cleanup defaults to `restore_changed`.
- Restore is state-diff based, not unconditional restart.
- Scenario cleanup performs final recovery as a safety net.

Disruptive actions:

- `client.stop`
- `client.start`
- `client.restart`
- `cache.stop_node`
- `cache.start_node`
- `cache.restart_node`
- `cache.clear_local`
- `cache.clear_remote`

When a disruptive action appears:

1. The case runs exclusively.
2. The executor records pre-case resource state.
3. The executor tracks changed clients and cache nodes through action metadata.
4. After the case, the executor compares current state with expected scenario
   state.
5. Only resources still deviating are restored.
6. Scenario cleanup performs a final environment recovery pass.

Example disruptive case:

```yaml
id: remote_cache_node_recover
title: Stop and recover one dingo-cache node, then verify IO
tags:
  - remote_cache
  - fault

resource_policy:
  isolation: exclusive

variables:
  cache_node: cache-1
  client: client-2
  file_path: "{run_dir}/cache_recover.bin"
  file_size: 64MiB

steps:
  - name: write_file
    action: file.write
    params:
      client: "{variables.client}"
      path: "{variables.file_path}"
      size: "{variables.file_size}"
      pattern: random
    output: written_file
    verify:
      - type: success

  - name: stop_cache_node
    action: cache.stop_node
    params:
      cache_node: "{variables.cache_node}"
    verify:
      - type: cache_node_down

  - name: read_during_failure
    action: file.read
    params:
      client: "{variables.client}"
      path: "{written_file.path}"
    output: read_result
    verify:
      - type: md5_equal
        actual: "{read_result.md5}"
        expected: "{written_file.md5}"

  - name: start_cache_node
    action: cache.start_node
    params:
      cache_node: "{variables.cache_node}"
    verify:
      - type: cache_node_ready
```

## 8. Execution Lifecycle

### 8.1 Run Lifecycle

1. Load controller, cluster, and scenario configuration.
2. Validate schemas.
3. Create `run_id` and `output/runs/<run_id>`.
4. Precheck controller tools: `dingo`, pytest, and SSH key.
5. Precheck remote nodes: SSH, conf readability, directory permissions, and
   disk space.
6. Execute scenarios in configured order.
7. Write JUnit, Allure, logs, effective configs, and summary reports.

### 8.2 Scenario Lifecycle

For each scenario:

1. Create `output/runs/<run_id>/scenarios/<scenario>`.
2. Prepare configuration based on `config_mode`.
   - `conf`: generate temporary effective conf.
   - `cli_args`: generate command-line argument maps.
   - `none`: use existing environment configuration.
3. If `cache_cleanup=true`, clear client and cache `cache_dirs`.
4. Start or confirm required cache nodes.
5. Mount all clients.
6. Run health checks:
   - Mountpoint usable.
   - `dingo fs stats` collectible.
   - `dingo cache member list` works.
   - Bvar endpoint is reachable when derivable.
7. Execute YAML cases.
8. Collect scenario-level evidence.
9. Unmount clients.
10. Restore cache nodes as needed.
11. Archive logs, stats, bvar, and effective configs.

### 8.3 Case Lifecycle

For each YAML case:

1. Load and validate YAML schema.
2. Detect disruptive actions.
3. Decide execution mode:
   - Default serial.
   - Parallel only if `parallel_safe=true` and no disruptive action exists.
   - Exclusive serial if disruptive action exists.
4. Record relevant pre-case resource state.
5. Execute steps in order.
6. Run each step's `verify` block immediately after the step.
7. On failure, collect case-level evidence.
8. After case completion, perform state-diff recovery.
9. Write case result and evidence.

### 8.4 Failure Policy

Scenario default:

```yaml
fail_fast: false
```

Behavior:

- `fail_fast=false`: continue remaining cases in the same scenario and report
  all failures.
- `fail_fast=true`: stop the current scenario on first case failure, collect
  evidence, and run scenario cleanup.

Fault scenarios should normally set `fail_fast: true`.

### 8.5 Retry Policy

Retry only environment operations:

- SSH connection.
- Transient remote command execution.
- Mount/umount waits.
- `dingo fs stats` collection.
- Bvar collection.
- Cache member ready/down waits.

Never retry test assertions:

- md5 mismatch.
- Cross-client visibility failure.
- Cache hit did not increase.
- Object get did not behave as expected.
- Regression assertion failure.

## 9. Evidence and Reporting

### 9.1 Evidence Priority

Primary evidence:

- `dingo fs stats`.
- Bvar metrics.

Auxiliary evidence:

- Client/cache logs.
- Client local cache directory summary.
- Dingo-cache cache directory summary.
- Process and port checks.

Correctness assertions such as md5, size, and cross-client visibility remain
mandatory. Cache path assertions use stats and bvar first. Logs and cache
directory state are mainly for fallback and debugging.

If a case requires primary evidence, it can declare:

```yaml
evidence:
  require_primary: true
```

Default:

```yaml
evidence:
  require_primary: false
```

### 9.2 Output Layout

```text
output/runs/<run_id>/
  run.yaml
  summary.yaml
  scenarios/
    <scenario>/
      effective_config.yaml
      configs/
        clients/<client-id>/client.conf
        cache_nodes/<cache-id>/cache.conf
      cases/
        <case-id>/
          result.yaml
          evidence/
            step_outputs.yaml
            metrics_before_after.yaml
            dingo_stats.txt
            bvar_snapshot_before.json
            bvar_snapshot_after.json
            cache_dir_summary.yaml
            mount_status.txt
          logs/
          debug/
            processes.txt
            ports.txt
            cache_member_list.json
            mountpoints.txt
      scenario_result.yaml
  junit/
  allure-results/
  logs/
```

## 10. Test Case Migration Scope

The framework does not run DingoFS upstream e2e directly. Selected upstream
cases are migrated and rewritten as YAML cases.

Migrate:

- Basic IO.
- Large and small file read/write.
- 4 MiB block boundary.
- 64 MiB chunk boundary.
- Overwrite.
- Truncate shrink/grow.
- Rename overwrite.
- Multi-fd and multi-reader consistency.
- Cross-client consistency.
- Cache-related regressions:
  - Readahead invalidation.
  - Read correctness.
  - Truncate shrink/grow.
  - Overwrite `O_TRUNC`.
  - Concurrent flush.
  - Multi-fd consistency.

Do not migrate:

- Full POSIX compliance cases.
- Low-value regressions unrelated to cache paths.
- Temporary tests tied to DingoFS development context.

## 11. Framework Directory Structure

```text
superpowers-auto/
  config/
    controller.yaml
    scenarios.yaml
    clusters/
      default_3c3cache.yaml

  testcases/
    no_cache/
      baseline_io.yaml
      cross_client_consistency.yaml
    local_cache/
      read_cache_hit.yaml
      cache_dir_created.yaml
      stage_writeback.yaml
      stage_recover_read.yaml
      read_stage.yaml
    remote_cache/
      read_cache_hit.yaml
      cross_client_remote_read.yaml
      write_fill_cross_client.yaml
      prefetch.yaml
    two_tier_cache/
      local_then_remote.yaml
      clear_local_then_remote_hit.yaml
      stage_fill_consistency.yaml
    fault/
      remote_cache_node_recover.yaml
    shared_fs_semantics/
      multi_fd_consistency.yaml
      read_correctness.yaml
      readahead_invalidate.yaml
      concurrent_flush.yaml
      truncate_shrink_grow.yaml
      overwrite_otrunc.yaml

  framework/
    config/
      loader.py
      schema.py
      conf_overlay.py
    cli/
      dingo.py
    remote/
      ssh.py
      command.py
      cleanup.py
      log_collector.py
      fault.py
    orchestrator/
      scenario_runner.py
      environment.py
      mount.py
      cache_node.py
      lifecycle.py
    case/
      loader.py
      executor.py
      context.py
      variables.py
    actions/
      file_ops.py
      consistency_ops.py
      concurrency_ops.py
      cache_ops.py
      metrics_ops.py
      fault_ops.py
      env_ops.py
    verifiers/
      file_verifiers.py
      consistency_verifiers.py
      cache_verifiers.py
      metrics_verifiers.py
      fault_verifiers.py
    observability/
      stats.py
      bvar.py
      evidence.py
    report/
      junit.py
      allure.py
      archive.py

  tests/
    test_yaml_cases.py

  tools/
    run_matrix.py
    list_scenarios.py
    validate_config.py
    collect_artifacts.py

  output/
    runs/
    allure-results/
    junit/
    logs/
```

## 12. Validation Requirements

Before implementation starts, validate:

- YAML schemas for controller, cluster, scenario, and testcase files.
- All action names exist in the action registry.
- All verifier names exist in the verifier registry.
- Scenario testcase paths exist.
- Scenario profile fields are in the cache-configuration whitelist.
- `dingo` exists and supports required commands:
  - `dingo fs mount`
  - `dingo fs umount`
  - `dingo fs stats`
  - `dingo cache start`
  - `dingo cache group list`
  - `dingo cache member list`
- Cache node `stop_cmd` is configured.
- Original conf files are readable.
- Generated conf files can be parsed and contain required bvar fields:
  - Client: `vfs_dummy_server_port`.
  - Cache: `listen_port`.

## 13. Open Follow-Up For Implementation Planning

The design is ready for implementation planning. The next phase should create
an implementation plan that splits work into:

- Configuration schema and loader.
- Conf overlay generation.
- Dingo command wrapper.
- SSH remote executor.
- Scenario lifecycle runner.
- YAML case loader and executor.
- Action and verifier registries.
- Observability collectors.
- Report and artifact archiver.
- Initial migrated YAML cases.
