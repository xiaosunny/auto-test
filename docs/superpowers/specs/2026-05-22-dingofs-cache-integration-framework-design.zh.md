# DingoFS 分布式缓存集成测试自动化框架设计

日期：2026-05-22

## 1. 目标

在 `/mnt/disk1/sunx-ai/superpowers-auto` 下建设一套独立的 DingoFS 分布式文件系统缓存集成测试自动化框架。

框架覆盖：

- 远程分布式缓存和本地磁盘缓存集成测试。
- 不同缓存配置下的挂载、读写、一致性、回归测试和轻量缓存故障场景。
- 默认 3 个 client + 3 个 dingo-cache 节点的测试环境，并支持通过配置扩展到其他环境规模。
- 框架自有 YAML 测试用例，不直接运行 `/mnt/disk1/sunx-ai/dingofs/test/e2e`。
- 从 `dingo fs stats`、bvar、日志、cache 目录、挂载状态、进程状态、cache member 状态中采集证据。

## 2. 非目标

第一版不负责：

- 从源码构建 DingoFS。
- 从零部署完整 DingoFS 集群。
- 使用已废弃的 `dingoadm` 命令。
- 直接运行 DingoFS 原始 `test/e2e`。
- 维护全量 POSIX 合规测试。
- 在 YAML 用例中支持任意 shell。
- 对测试断言失败做自动重试，例如 md5 不一致、cache hit 未增长等。

## 3. 总体架构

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

主要职责：

- `config/`：控制端、集群、场景配置。
- `testcases/`：框架自有 YAML 用例。
- `framework/`：执行引擎、action 库、verifier 库、远程操作、观测和报告。
- `tests/`：pytest 入口。
- `tools/`：面向使用者的辅助命令。
- `output/`：运行产物。

## 4. 配置模型

配置按所有权拆分：

- `config/controller.yaml`：可选，控制端本机配置。
- `config/clusters/*.yaml`：被测集群拓扑和命令模板。
- `config/scenarios.yaml`：缓存场景、profile 覆盖参数和用例选择。
- `testcases/**/*.yaml`：测试步骤、参数和验证点。

### 4.1 控制端配置

`controller.yaml` 是可选文件。缺省字段使用默认值。

```yaml
tools:
  dingo_bin: dingo

paths:
  output_dir: output
  temp_dir: .tmp

logging:
  level: INFO
```

默认规则：

- `tools.dingo_bin` 默认是 `dingo`，从 `PATH` 查找。
- `paths.output_dir` 默认是 `output`，相对项目根目录。
- `paths.temp_dir` 默认是 `.tmp`，相对项目根目录。
- 项目根目录由启动目录，或包含 `config/`、`framework/`、`testcases/` 的目录自动识别。

### 4.2 集群配置

集群配置只描述被测远端环境，不包含控制端本地项目路径。

示例：`config/clusters/default_3c3cache.yaml`

```yaml
cluster:
  name: default-3c3cache
  description: 默认 3 client + 3 dingo-cache 集成测试环境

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

命令假设：

- client 挂载使用 `dingo fs mount METAURL MOUNTPOINT --conf <client.conf>`。
- client 卸载使用 `dingo fs umount MOUNTPOINT`。
- client 指标使用 `dingo fs stats MOUNTPOINT --schema ufbor --count 1`。
- cache 启动使用 `dingo cache start`。
- cache 停止没有 `dingo` 命令，必须使用节点级 `stop_cmd`。
- cache 状态通过 `dingo cache member list` 判断，必要时用 SSH 进程和端口检查辅助判断。

### 4.3 场景配置

`config/scenarios.yaml` 定义默认执行策略和具体缓存场景。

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
    description: 不启用本地磁盘缓存和远程 cache group 的基线场景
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
    description: 只启用 client 本地磁盘读缓存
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
    description: 只启用 client 本地写 stage，不启用本地读缓存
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
    description: 同时启用 client 本地读缓存和本地写 stage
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
    description: 启用远程 cache group 读缓存，不启用本地磁盘缓存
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
    description: 写入对象存储时同步填充远程 cache group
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
    description: 启用远程 cache group 预取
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
    description: 同时启用 client 本地读缓存和远程 cache group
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
    description: 同时启用本地写 stage、本地读缓存、远程 cache group 写入填充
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
    description: 停止并恢复一个 dingo-cache 节点后，验证 IO 和远程缓存恢复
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

场景继承默认值，只需要声明和默认值不同的字段。

### 4.4 配置模式

每个场景支持三种配置模式：

- `conf`：默认模式。读取环境已有 conf，生成临时有效 conf，叠加当前场景的 profile 参数，并使用临时 conf 运行本场景。
- `cli_args`：不使用 conf，把场景参数转换成命令行参数。
- `none`：不注入任何参数，直接使用环境默认启动方式。

框架绝不能原地修改集群配置中声明的 `client_conf` 或 `cache_conf`。

`conf` 模式下生成的配置文件放在：

```text
output/runs/<run_id>/scenarios/<scenario>/configs/
  clients/<client-id>/client.conf
  cache_nodes/<cache-id>/cache.conf
```

同时生成：

```text
output/runs/<run_id>/scenarios/<scenario>/effective_config.yaml
```

记录内容：

- 场景名称。
- 配置模式。
- 原始 conf 路径。
- 生成后的 conf 路径。
- 覆盖参数。
- 从有效配置推导出的 bvar endpoint。

### 4.5 bvar endpoint 推导

bvar endpoint 不在集群配置中固定写死，而是从当前场景实际使用的有效配置中推导。

规则：

- client bvar 端口：有效 `client.conf` 中的 `vfs_dummy_server_port`。
- cache bvar 端口：有效 `cache.conf` 中的 `listen_port`。
- client endpoint：`http://{client.host}:{vfs_dummy_server_port}/vars`。
- cache endpoint：`http://{cache.host}:{listen_port}/vars`。

`cli_args` 模式下，从命令行参数中读取对应值。

`none` 模式下，从原始 conf 文件读取对应值。

如果 bvar endpoint 无法推导，则标记为 unavailable。除非用例明确要求 primary evidence，否则不会因为 bvar 不可用直接失败。

## 5. YAML 测试用例格式

测试用例由本框架维护。DingoFS 原始 e2e 只作为人工参考来源，选中的用例需要迁移并改写成框架 YAML 用例。

示例：

```yaml
id: remote_write_fill_cross_client
title: 远程缓存写入填充后跨 client 读取
description: client-1 写入，client-2 读取，验证数据一致且 remote cache 命中增加。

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
    title: client-1 写入测试文件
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
    title: client-2 首次读取并验证内容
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
    title: client-2 二次读取并验证远程缓存命中增加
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

字段规则：

| 字段 | 必填 | 含义 |
|---|---:|---|
| `id` | 是 | 全局唯一用例 ID |
| `title` | 是 | 报告展示名 |
| `description` | 否 | 用例说明 |
| `tags` | 否 | 用例分类标签 |
| `parallel_safe` | 否 | 默认 `false` |
| `variables` | 否 | 用例级变量 |
| `steps` | 是 | 顺序执行的步骤列表 |
| `steps[].name` | 是 | 步骤 ID |
| `steps[].title` | 否 | 步骤说明 |
| `steps[].action` | 是 | 白名单 action 名称 |
| `steps[].params` | 否 | action 参数 |
| `steps[].output` | 否 | action 返回值变量名 |
| `steps[].verify` | 否 | 当前步骤后的验证列表 |
| `verify[].type` | 是 | 白名单 verifier 名称 |

变量引用：

- `{variables.file_path}`
- `{run_dir}`
- `{written_file.md5}`
- `{warm_read.metrics_before}`

YAML 不支持：

- 任意 shell 命令。
- Python 表达式。
- `if` / `else`。
- 循环。
- 未注册的 action 或 verifier。

## 6. Action 和 Verifier 白名单

### 6.1 Action 白名单 v1

文件操作：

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

client 生命周期：

- `client.stop`
- `client.start`
- `client.restart`
- `client.wait_mounted`

一致性和并发：

- `consistency.cross_client_read`
- `consistency.multi_reader`
- `concurrency.parallel_write_read`

缓存操作：

- `cache.clear_local`
- `cache.clear_remote`
- `cache.warm_read`
- `cache.snapshot_dir`

cache 生命周期：

- `cache.stop_node`
- `cache.start_node`
- `cache.restart_node`
- `cache.wait_member_ready`
- `cache.wait_member_down`

指标：

- `metrics.snapshot`
- `metrics.diff`

环境：

- `env.check_mount`
- `env.check_process`
- `env.collect_logs`

### 6.2 Verifier 白名单 v1

基础正确性：

- `success`
- `md5_equal`
- `size_equal`
- `content_equal`
- `stat_equal`
- `path_exists`
- `path_not_exists`

client 和 cache 生命周期：

- `client_stopped`
- `client_mounted`
- `cache_node_down`
- `cache_node_ready`

一致性：

- `cross_client_visible`
- `multi_fd_consistent`
- `concurrent_io_consistent`

缓存路径：

- `local_cache_hit_increased`
- `remote_cache_hit_increased`
- `cache_bytes_increased`
- `cache_files_created`
- `object_get_not_increased_significantly`

故障恢复：

- `io_success_during_client_restart`
- `io_success_during_cache_node_failure`
- `io_success_after_cache_node_recover`

指标和日志：

- `metric_increased`
- `metric_decreased`
- `metric_nonzero`
- `log_contains`

## 7. 破坏性 Action 和资源恢复

第一版采用固定生命周期规则，不暴露过多清理策略参数。

默认规则：

- `parallel_safe` 默认是 `false`。
- 只有显式声明 `parallel_safe: true` 的用例才允许并发。
- 任意破坏性 action 都会强制独占串行执行。
- 资源清理默认是 `restore_changed`。
- 恢复基于状态差异，不做无条件重启。
- scenario 结束时做兜底恢复。

破坏性 action：

- `client.stop`
- `client.start`
- `client.restart`
- `cache.stop_node`
- `cache.start_node`
- `cache.restart_node`
- `cache.clear_local`
- `cache.clear_remote`

出现破坏性 action 时：

1. 用例独占执行。
2. 执行器记录用例前资源状态。
3. 执行器通过 action 元数据跟踪发生变化的 client 和 cache node。
4. 用例结束后，执行器比较当前状态和场景预期状态。
5. 只有仍然偏离预期状态的资源才会被恢复。
6. scenario cleanup 再做一轮最终环境恢复。

破坏性用例示例：

```yaml
id: remote_cache_node_recover
title: 停止并恢复一个 dingo-cache 节点后验证 IO 正常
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

## 8. 执行生命周期

### 8.1 Run 生命周期

1. 加载 controller、cluster、scenario 配置。
2. 校验配置 schema。
3. 创建 `run_id` 和 `output/runs/<run_id>`。
4. 预检查控制端工具：`dingo`、pytest、SSH key。
5. 预检查远端节点：SSH、conf 可读、目录权限、磁盘空间。
6. 按配置顺序执行 scenarios。
7. 输出 JUnit、Allure、日志、effective config 和 summary。

### 8.2 Scenario 生命周期

每个 scenario：

1. 创建 `output/runs/<run_id>/scenarios/<scenario>`。
2. 根据 `config_mode` 准备配置。
   - `conf`：生成临时有效 conf。
   - `cli_args`：生成命令行参数映射。
   - `none`：使用已有环境配置。
3. 如果 `cache_cleanup=true`，清理 client 和 cache 的 `cache_dirs`。
4. 启动或确认所需 cache nodes。
5. 挂载所有 clients。
6. 执行健康检查：
   - mountpoint 可用。
   - `dingo fs stats` 可采集。
   - `dingo cache member list` 可执行。
   - bvar endpoint 可推导时可访问。
7. 执行 YAML 用例。
8. 采集 scenario 级证据。
9. 卸载 clients。
10. 按需恢复 cache nodes。
11. 归档日志、stats、bvar 和 effective config。

### 8.3 Case 生命周期

每个 YAML case：

1. 加载并校验 YAML schema。
2. 检测破坏性 action。
3. 决定执行模式：
   - 默认串行。
   - 只有 `parallel_safe=true` 且无破坏性 action 时才允许并发。
   - 有破坏性 action 时独占串行。
4. 记录相关资源的用例前状态。
5. 按顺序执行 steps。
6. 每个 step 后立即执行对应 `verify`。
7. 失败时采集 case 级证据。
8. 用例结束后执行状态差异恢复。
9. 写入 case result 和 evidence。

### 8.4 失败策略

scenario 默认：

```yaml
fail_fast: false
```

行为：

- `fail_fast=false`：当前 scenario 内某个 case 失败后，继续执行剩余 case，最后汇总所有失败。
- `fail_fast=true`：第一个 case 失败后停止当前 scenario，采集证据并执行 cleanup。

fault 场景通常应设置 `fail_fast: true`。

### 8.5 重试策略

只重试环境操作：

- SSH 连接。
- 瞬时远程命令失败。
- mount / umount 等待。
- `dingo fs stats` 采集。
- bvar 采集。
- cache member ready / down 等待。

不重试测试断言：

- md5 不一致。
- 跨 client 可见性失败。
- cache hit 未增长。
- object get 未符合预期。
- regression 断言失败。

## 9. 证据和报告

### 9.1 证据优先级

一级证据：

- `dingo fs stats`。
- bvar 指标。

二级证据：

- client/cache 日志。
- client 本地 cache 目录摘要。
- dingo-cache cache 目录摘要。
- 进程和端口检查。

md5、size、跨 client 可见性等正确性断言是强制要求。缓存路径验证优先使用 stats 和 bvar。日志和 cache 目录主要用于辅助判断和失败排查。

如果用例要求一级证据，可以声明：

```yaml
evidence:
  require_primary: true
```

默认：

```yaml
evidence:
  require_primary: false
```

### 9.2 输出目录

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

## 10. 测试用例迁移范围

框架不直接运行 DingoFS 原始 e2e。选中的用例需要迁移并改写成 YAML。

迁移：

- 基础 IO。
- 大小文件读写。
- 4 MiB block 边界。
- 64 MiB chunk 边界。
- overwrite。
- truncate shrink/grow。
- rename overwrite。
- multi-fd 和 multi-reader 一致性。
- 跨 client 一致性。
- 缓存相关 regression：
  - readahead invalidation。
  - read correctness。
  - truncate shrink/grow。
  - overwrite `O_TRUNC`。
  - concurrent flush。
  - multi-fd consistency。

不迁移：

- 全量 POSIX 合规用例。
- 与缓存路径无关的低价值 regression。
- 和 DingoFS 开发上下文强绑定的临时测试。

## 11. 框架目录结构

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

## 12. 校验要求

实现前需要校验：

- controller、cluster、scenario、testcase YAML schema。
- 所有 action 名称都存在于 action registry。
- 所有 verifier 名称都存在于 verifier registry。
- scenario 中的 testcase 路径存在。
- scenario profile 字段在缓存配置白名单中。
- `dingo` 存在并支持必要命令：
  - `dingo fs mount`
  - `dingo fs umount`
  - `dingo fs stats`
  - `dingo cache start`
  - `dingo cache group list`
  - `dingo cache member list`
- cache node 配置了 `stop_cmd`。
- 原始 conf 文件可读。
- 生成后的 conf 可解析，且包含 bvar 推导所需字段：
  - client：`vfs_dummy_server_port`。
  - cache：`listen_port`。

## 13. 后续实现计划入口

该设计已经可以进入实现计划阶段。实现计划应拆分为：

- 配置 schema 和 loader。
- conf overlay 生成。
- dingo 命令封装。
- SSH remote executor。
- scenario lifecycle runner。
- YAML case loader 和 executor。
- action 和 verifier registry。
- observability collectors。
- report 和 artifact archiver。
- 第一批迁移后的 YAML 用例。
