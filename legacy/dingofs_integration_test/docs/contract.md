# DingoFS 自动化测试框架契约文档

> 生成日期：2026-05-29  
> 适用范围：当前仓库工作区现状，包括未提交的 executor、validator、mixin 和 YAML 用例变更。  
> 定位：本文是行为契约，不是实现说明。任何新增用例、修改步骤、重构执行器或调整清理逻辑，都应保持本文列出的外部行为不被破坏。

## 1. 契约来源与统计口径

本契约基于以下事实源整理：

- `CLAUDE.md` 中记录的项目、技术栈、约定和架构上下文。
- `docs/test_scenarios.md` 中截至 2026-05-14 的历史测试场景文档。
- 当前 `src/` 下 executor、validator、case discovery、env parser 和 mixin 实现。
- 当前 `tests/` 下单元测试固化的行为断言。
- 当前 `testcases/` 下已生成的独立 YAML 用例。`common/` 目录只作为 include 片段，不计入独立用例。

当前工作区独立 YAML 用例总数为 188：

| 模块 | 用例数 | run_level 分布 | 说明 |
| --- | ---: | --- | --- |
| `cache_node` | 22 | smoke 2 / regression 18 / nightly 2 | 缓存节点启动、失败、成员管理、进程异常、remote cache disk |
| `client` | 66 | smoke 8 / regression 39 / nightly 19 | 客户端缓存、缓存一致性、挂载、QoS、磁盘、IO、边界和进程异常 |
| `fault` | 6 | smoke 1 / regression 3 / nightly 2 | 框架原生缓存集群异常场景 |
| `quota` | 94 | 未使用 run_level | 历史 quota 配额用例 |

当前统计与 `docs/test_scenarios.md` 保持一致，按 `CaseDiscovery` 发现的独立 YAML 用例计数；`common/` 下 include 片段不计入。

## 2. 系统边界

本项目是 DingoFS 自动化测试框架，核心边界如下：

- 统一入口是 `run_tests.py`。
- 测试编排层是 `src/test_runner/`，负责用例发现、执行生命周期、结果聚合、命令模拟和清理策略。
- 配置层是 `src/config/`，负责环境解析、环境 setup/cleanup、SSH 和日志。
- 模块 executor 当前包括 `quota`、`client`、`cache_node`、`fault`。
- 测试数据由 `testcases/<module>_test_cases/**/*.yaml` 驱动。
- 命令模板集中在 `template/dingofs_command.py`，远程操作通过 SSH 或模块封装的 command executor 执行。

新增模块必须同时接入：

- `run_tests.py::MODULE_EXECUTORS`
- `CaseDiscovery.TEST_MODULES`
- 独立 executor 的 `get_testcase_dir()` 和 `get_step_handlers()`
- 必要时提供 `validate_cases()`，并补齐单元测试

## 3. CLI 契约

`run_tests.py` 必须保持以下行为：

- `module` 默认值是 `quota`。
- 已实现模块是 `quota`、`client`、`cache_node`、`fault`。
- `performance`、`stability` 可以作为命令行 choices 存在，但没有 executor 时必须报错退出。
- `--env` 默认是 `env_126_quota`。
- `--case` 支持目录或单个 `.yaml` 文件过滤。
- `--run-level` 只支持 `client`、`cache_node`、`fault`，取值为 `smoke`、`regression`、`nightly`；默认按 run_level 精确匹配。
- `--include-lower-level` 与 `--run-level` 组合时启用旧包含式规则，例如 regression 包含 smoke，nightly 包含 smoke + regression。
- `--check` 是面向用户的本地强校验入口，等价于 `--validate-only --strict-validate`。
- `--validate-only` 是普通本地校验入口，仅对实现了 `validate_cases()` 的模块有效；未知 verify key 可按模块策略保留为 warning。
- `--strict-validate` 可继续与 `--validate-only` 组合使用，兼容已有脚本；用户日常推荐直接使用 `--check`。
- `--simulate-commands` 使用内部 dry-run 机制模拟命令执行，不执行远端命令；主要用于 quota 或 executor 调试。
- `--dry-run` 是兼容旧脚本的废弃参数。`client --dry-run` 映射为 `--check`，其他模块 `--dry-run` 映射为 `--simulate-commands`。
- `--check/--validate-only` 与 `--simulate-commands` 互斥。
- `--cleanup-on-failure` 会设置 executor 的 `cleanup_on_failure`，允许失败后仍执行 suite cleanup。

`client`、`cache_node`、`fault` 模块在步骤内部管理挂载、缓存节点和资源清理，因此标准 `env_setup/env_cleanup` 默认被跳过；`quota` 保留标准环境 setup/cleanup 契约。`client` 和 `fault` 在非 `--skip-setup`、非命令模拟运行时，会先按 `clients[].fs_name` 确保固定文件系统存在，不追加时间戳，也不在 suite cleanup 删除该文件系统；`cache_node` 不执行文件系统创建。

## 4. 配置契约

环境解析由 `src/config/env_parser.py` 负责，必须保持以下规则：

- 环境配置加载优先级：
  1. `conf/env/*.yaml`
  2. `conf/env_*.yaml`
  3. `conf/env.yaml`
- 同一加载来源内环境名不能重复，重复必须抛出 `ValueError`。
- `base` 继承使用深度合并，override 覆盖 base。
- `clients` 和 `remote_caches` 在继承时按索引合并；当 override 显式提供数组时，长度必须与 base 一致，否则抛出 `ValueError`。未显式提供数组表示继承原值。
- `hosts` 多主机格式使用 `hosts[]` 作为实际 client/cache 清单；未显式提供 `clients` / `remote_caches` 时不得混入 base 中的同名数组。
- 根级 `client_count`、`remote_cache_count` 不从 base 继承，只使用当前环境显式值。
- `storage.storage_env` 指向 `conf/storage.yaml` 中的后端配置。
- `hosts` 多主机格式会同时展开为 `clients`，并按 `remote_cache_count > 0` 展开为 `remote_caches`。

数据模型字段契约：

- `EnvironmentConfig` 必须包含 `name`、`base`、`mds_addr`、`dingo_tool_path`、`smooth_upgrade_target_client_binary`、`ssh_user`、`storage`、`clients`、`remote_caches`。
- `ClientConfig` 必须支持 `host`、`fs_name`、`client_count`、`mount_path`、`client_conf`、`client_conf_path`、`client_cache_dirs`、`smooth_upgrade_target_client_binary`。
- `RemoteCacheConfig` 必须支持 `host`、`remote_cache_count`、`remote_cache_conf`、`remote_cache_conf_path`、`cache_log_path`、`remote_cache_dirs`、`member_id`。

## 5. 用例文件契约

所有独立 YAML 用例必须遵守基本结构：

```yaml
case_id: TC-...
case_name: 可读且唯一的用例名
run_level: smoke | regression | nightly
desc: 用例说明
steps:
  - step_name: registered_step
    desc: 步骤说明
    parameter: {}
    verify: {}
```

模块差异：

- `client`、`cache_node`、`fault` 必须具备 `case_id`、`case_name`、`run_level`，且 `case_id` 和 `case_name` 在本次验证集合内唯一。
- `quota` 是历史模块，当前 94 个用例没有 `case_id/run_level`，也没有独立 validator；修改 quota 用例时应尽量保持现有格式兼容。
- `steps` 不能为空。
- 每个 step 必须是 mapping。
- `step_name` 必须在当前模块 executor 注册。
- `parameter` 缺省视为 `{}`，但出现时必须是 mapping。
- `verify` 缺省视为 `{}`，但出现时必须是 mapping。
- 未注册 `step_name` 在执行时必须失败，在 validator 中必须报错。

include 契约：

- include 写法为 `- include: common/xxx.yaml`。
- include 路径相对当前模块 testcase 根目录。
- include 文件可以是纯 list，也可以是含 `steps` 的 mapping。
- `common/` 下文件只作为片段，不由 `CaseDiscovery` 作为独立用例发现。

## 6. run_level 契约

`CaseDiscovery` 的 `run_level` 默认是精确过滤：

- `smoke` 只运行 smoke。
- `regression` 只运行 regression。
- `nightly` 只运行 nightly。

启用 `include_lower_level=True` 时使用旧包含式过滤：

- `smoke` 只运行 smoke。
- `regression` 运行 smoke + regression。
- `nightly` 运行 smoke + regression + nightly。

当启用 `run_level` 过滤时：

- 缺失 `run_level` 的用例必须被跳过并记录 warning。
- 非法 `run_level` 的用例必须被跳过并记录 warning。
- 未知过滤值必须返回空集合。
- 注释型或空 YAML 不是独立用例，`CaseDiscovery` 必须跳过。

当前默认精确过滤数量：

- `cache_node`: smoke 2，regression 18，nightly 2。
- `client`: smoke 8，regression 39，nightly 19。
- `fault/cache_cluster`: smoke 1，regression 3，nightly 2。

当前启用 `include_lower_level=True` 后的包含式过滤数量：

- `cache_node`: smoke 2，regression 20，nightly 22。
- `client`: smoke 8，regression 47，nightly 66。
- `fault/cache_cluster`: smoke 1，regression 4，nightly 6。

## 7. 执行生命周期契约

`TestSuite.run_all()` 必须保持以下生命周期：

1. 根据 `--simulate-commands` 设置内部 dry-run 状态。
2. 非命令模拟时执行 `setup()`；命令模拟时只解析环境。
3. 通过 `CaseDiscovery.discover_cases()` 发现用例。
4. 非命令模拟且 executor 提供 `before_suite(case_paths)` 时，先执行该 hook。
5. `before_suite` 返回 `success=false` 时，不执行任何用例，并追加一个失败的 `TestResult(case_name='before_suite')`。
6. 逐个调用 `run_single()`，每个用例对应 `executor.run_test_case(case_path)`。
7. finally 中执行 executor 的 `after_suite(suite_result)`。
8. `after_suite` 返回失败时，追加 `TestResult(case_name='after_suite')`，并把 command/output 写入 step result。
9. 默认只有全部成功才调用 suite cleanup；失败时保留现场。
10. 当 executor 设置 `cleanup_on_failure=True` 时，失败后仍调用 suite cleanup。

单个用例由 `BaseExecutor.run_test_case()` 顺序执行步骤：

- 每个 step 执行前读取 `step_name`、`desc`、`parameter`、`verify`。
- 每步调用 `execute_step(step_name, params, verify)`。
- step handler 必须返回包含 `success` 的 dict。
- 任一步骤 `success=false` 时，用例立即停止，后续业务步骤不再执行。
- step 抛异常时转换为失败结果。
- `StepResult` 必须记录 `step_index`、`step_name`、`desc`、`success`、`message`、`output`、`command`、`duration`。
- executor 的 `last_command` 和 `command_history` 必须尽量附加到结果，方便失败诊断。

## 8. Client 模块契约

### 8.1 用例元数据和验证

`ClientCaseValidator` 必须保持以下校验：

- `case_id` 必填且唯一。
- `case_name` 必填且唯一。
- `run_level` 必填，且只能是 `smoke/regression/nightly`。
- 未知 `verify` key 在默认验证中是 warning，在 `strict_verify=True` 时是 error。
- 普通非 `client_io` 用例中，IO、清理、缓存 API、进程操作等步骤必须先有对应 client 的 `mount_client` 或 `mount_clients`。
- `kill_client` 后必须出现相同 client 的 `verify_client_exited`。
- cache-mutating step 必须声明 `shared_cache_group: false`、`cache_mutating: true` 或 `cache_lifecycle`。
- `dd_write_with_verify` / `dd_read_with_verify` 必须提供 verify 规则或 `checksum: true`。

cache-mutating step 当前包括：

- `start_cache`
- `stop_cache`
- `cleanup_cache_members`
- `start_isolated_cache`
- `stop_isolated_cache`
- `cleanup_isolated_cache_members`
- `set_cache_weight`
- `restore_cache_cluster`
- `clear_remote_cache_via_api`

### 8.2 Client step 注册契约

`src/client_test/steps.py` 是 client YAML step 的唯一注册入口。当前支持：

- 挂载与基础 IO：`mount_client`、`mount_client_with_conf`、`mount_client_with_args`、`mount_client_basic`、`verify_mount`、`dd_write`、`dd_read`、`dd_write_with_verify`、`dd_read_with_verify`、`mutate_file`、`verify_file_absent`、`cleanup_client_data`、`stop_and_umount`、`set_client_dingo_tool_path`、`restore_client_dingo_tool_path`
- 磁盘容量：`setup_test_disk`、`setup_local_disk_resource`、`fill_test_disk`、`fill_local_disk_resource`、`check_test_disk_usage`、`check_local_disk_usage`、`check_client_var`、`check_client_log`、`prepare_client_path`、`cleanup_client_path`、`cleanup_test_disk`、`cleanup_local_disk_resource`
- 缓存管理：`clear_local_cache`、`cleanup_client_cache_dirs`、`clear_remote_cache`、`drop_page_cache`、`clear_local_cache_via_api`、`clear_remote_cache_via_api`、`capture_cache_usage`、`verify_cache_usage_delta`、`verify_cache_disk_dir_size_ratio`
- 远程缓存生命周期：`start_cache`、`stop_cache`、`cleanup_cache_members`、`verify_cache_member`、`start_isolated_cache`、`stop_isolated_cache`、`cleanup_isolated_cache_members`
- fio 与多客户端：`fio_write`、`fio_read`、`mount_clients`、`verify_clients`、`fio_write_clients`、`fio_read_clients`、`fio_mixed_clients`、`cleanup_clients_data`、`stop_and_umount_clients`
- 进程与升级：`kill_client`、`verify_client_exited`、`smooth_upgrade_client`、`verify_client_process_exe`、`mount_client_expect_fail`

新增 client step 必须同步更新：

- `STEP_METHODS`
- 对应 mixin 或 executor 方法
- `ClientCaseValidator` 的流程规则
- `VerifySchemaRegistry` 的 verify key
- 单元测试

### 8.3 verify key 契约

client 模块 verify key 必须由 `VerifySchemaRegistry` 控制：

| step | 允许 verify key |
| --- | --- |
| `dd_write_with_verify` / `dd_read_with_verify` | `usage_cpu`、`usage_mem`、`usage_rbuf`、`usage_wbuf`、`fuse_ops`、`fuse_lat`、`fuse_read`、`fuse_write`、`blockcache_load`、`blockcache_stage`、`blockcache_cache`、`object_get`、`object_get_ops`、`object_get_lat`、`object_put`、`object_put_ops`、`object_put_lat`、`remotecache_load`、`remotecache_stage`、`remotecache_cache`、`remotecache_hit` |
| `fio_write` / `fio_read` / `fio_write_clients` / `fio_read_clients` / `fio_mixed_clients` | `bw_mb_min`、`bw_mb_max`、`iops_min`、`iops_max`、`lat_us_max` |
| `verify_cache_member` | `total_count`、`online_count` |
| `check_test_disk_usage` / `check_local_disk_usage` | `free_ratio_max`、`available_ratio_max`、`used_ratio_min` |
| `mount_client_expect_fail` | `stderr_contains`、`stdout_contains` |
| `check_client_var` | `expected_value` |
| `check_client_log` | `pattern` |
| `capture_cache_usage` | 不允许 verify key |
| `verify_cache_usage_delta` | 固定 key：`total_delta_gt/ge/lt/le/eq`、`total_current_gt/ge/lt/le/eq`；动态 key：`cacheN[_cacheM]_(delta/current)_(gt/ge/lt/le/eq)` |
| `mutate_file` / `verify_file_absent` | 不允许 verify key |

### 8.4 挂载契约

`mount_client` 是推荐统一入口：

- `mode=conf` 默认使用 `client.client_conf_path`，可通过 `override_args` 追加覆盖参数。
- `mode=args` 默认使用 `client.client_conf`，并与 `override_args` 合并，`override_args` 优先。
- `mode=basic` 不追加额外参数。
- `mode` 只能是 `conf`、`args`、`basic`。
- 挂载命令必须创建挂载目录、执行 `dingo fs mount`、追加 `--daemonize=<bool>`，并通过 mount table 或 `df -h` 验证。
- 首次挂载失败时允许清理残留并重试一次。
- 成功挂载后必须注册 case finalizer，除非用例显式执行 `stop_and_umount` 并标记 finalizer 完成。

共享远程缓存组规则：

- `shared_cache_group` 默认是 true。
- suite 级 `before_suite` 会为共享用例准备一次远程缓存组。
- 用例显式引用的 `--cache_group` 必须与环境中的共享缓存组一致。
- `override_args` 中显式传入 `--cache_group: ""` 时，必须保留空值，不自动注入共享缓存组。
- `shared_cache_group: false` 用于自管理缓存生命周期或明确不使用共享远程缓存的用例。

### 8.5 数据目录和清理契约

client 文件路径必须落在挂载点下的专属子目录：

- `fs1` 映射到 `<mount>/client1/`
- `fs2` 映射到 `<mount>/client2/`
- 非 `fsN` 名称使用 `<mount>/<client_name>/`
- 前导 `/` 的 filename 仍必须被约束在 client 子目录内。

`cleanup_client_data` 只允许清理 `<mount>/clientN/` 下的一层内容，不能清理挂载根目录；普通清理失败时允许 `sudo -n` fallback，并再次验证目录为空。

### 8.6 dd 与 stats 契约

`dd_write_with_verify` / `dd_read_with_verify` 必须：

- 使用 `dingo fs stats --schema ufbor -v` 采集数据路径。
- 读操作支持 `direct: true`，用于绕过内核页缓存。
- verify 规则支持 `>0`、`=0` 和精确匹配。
- `checksum: true` 写入时必须先在远端临时文件生成数据并计算 SHA256，不能通过读取挂载文件计算写入 checksum。
- 读取时必须按记录的 SHA256 校验数据一致性。
- cache mode 类用例中，`dd_*_with_verify` 必须启用 `checksum: true`；读步骤必须启用 `direct: true`。该行为由单元测试固化。

数据校验选择约定：

- 小数据、缓存路径、重挂载持久化验证使用 `dd + sha256`。
- 多客户端、异常恢复和较大数据一致性使用 fio 原生 `verify_data: md5`。
- `client_io` 功能用例中的 fio 写读步骤必须显式开启 `verify_data`，避免只验证命令成功而不验证数据正确性。
- QoS 和性能敏感用例默认不启用数据校验，避免校验开销污染指标。

### 8.7 fio 契约

fio 步骤必须：

- 默认使用 `ioengine=psync`、`direct=1`、`--output-format=json`。
- 写入追加 `--end_fsync=1`。
- `runtime > 0` 时追加 `--runtime=<seconds> --time_based`。
- `verify_data` 存在时转换为 fio `--verify=<value>`；写入用 `--do_verify=0`，读取用 `--do_verify=1`。
- 从 JSON 中解析 `bw_bytes`、`iops`、`lat_ns.mean`。
- 按 `bw_mb_min/max`、`iops_min/max`、`lat_us_max` 判断成功失败。
- `fio_timeout` 是单个 fio 命令的 SSH 等待超时，不是整个测试用例的执行时长上限；必须作为 `execute_command(..., timeout=...)` 生效。
- `runtime > 0` 的 fio 步骤必须保证 `fio_timeout >= runtime + 60s`，给命令启动、JSON 输出和远端收尾留出缓冲。
- 大 IO fio 步骤必须显式声明 `fio_timeout`：`size >= 20G` 时必须配置；`size >= 100G` 时 `fio_timeout` 不得低于 `1200` 秒。当前 100G 用例推荐使用 `1800` 秒。

### 8.8 客户端平滑升级契约

平滑升级步骤必须：

- 在客户端已挂载后执行 `smooth_upgrade_client`；该步骤不得卸载、kill 或清理现有挂载。
- 目标 `dingo-client` 可执行文件必须维护在环境配置 `smooth_upgrade_target_client_binary` 中；client 级配置可覆盖 env 级配置。
- `smooth_upgrade_client` 可显式传入 `target_client_binary` 做临时覆盖，但正式用例不应把目标路径硬编码在 testcase YAML 中。
- 默认先用 `test -x` 校验目标二进制可执行。
- 平滑升级通过直接启动目标 `dingo-client <meta-url> <mountpoint> ... --daemonize=true` 触发，同一挂载点由 DingoFS 客户端接管。
- 升级后必须用 `verify_client_process_exe` 校验运行中 `dingo-client` 的 `/proc/<pid>/exe` 已切到环境配置目标二进制，并继续验证挂载点存在。
- 用例结束时仍必须通过 `stop_and_umount` 清理挂载。

### 8.9 client_io 复用挂载契约

`client_io` 用例可以复用 mount group：

- 同一 group 内多个用例应复用挂载，只在 suite 末尾卸载。
- 切换 group 前必须卸载前一个 active group。
- dirty 失败必须采集诊断、清理数据，并按配置决定是否卸载。
- dirty cleanup 失败时，下一次重新挂载后必须先执行 pending cleanup。
- `after_suite` 必须卸载仍然 active 的 client_io mount group。

### 8.10 磁盘资源契约

client 本地磁盘资源必须：

- 使用运行期唯一目录，根为 `/tmp/dingo-client-disk-test-run`。
- `disk_resource: true` 挂载时自动注入本用例 runtime cache dir。
- loop、img、mount、cache_data 路径必须限定在本用例目录。
- cleanup 只能释放当前用例记录的 loop 或绑定到当前 img 的 loop。
- 禁止使用全局 `losetup -D`。
- 失败用例也必须通过 finalizer 和 disk cleanup 尽力释放资源。

## 9. Cache Node 模块契约

### 9.1 用例元数据和验证

cache-node 用例必须有唯一 `case_id`、唯一 `case_name` 和合法 `run_level`。validator 必须检查：

- step 必须是 mapping。
- `step_name` 必须注册。
- `parameter` 必须是 mapping。
- `start_cache` 的 `mode` 只能是 `conf` 或 `args`。
- `start_cache_expect_fail` 的 `mode` 只能是 `args`。
- `check_cache_var` 必须提供 `var_name`。
- `check_cache_log` 必须提供 `verify.pattern`。
- 未知 verify key 默认 warning，strict 模式为 error。

### 9.2 运行期隔离契约

cache-node 模块必须为每个用例生成隔离 namespace：

- runtime cache group 前缀必须从 `cache-node-gn-auto` 派生，并按环境名/MDS 地址隔离，避免同一物理集群上不同环境的 cache-node suite 互相清理。
- 运行期 member id 必须替换原始 YAML 中的 id。
- 运行期 conf path 必须带 runtime group，并以 `cacheN.conf` 结尾。
- 运行期端口必须在 `30000..32767` 内，且低于 Linux 默认 ephemeral start 32768。
- 端口分配必须基于 runtime id，并跳过当前 suite 已使用 bucket 和远端 `ss -Htan` 检测到的占用端口。
- `${cache_group}`、`${runtime_tmp_dir}`、`${cache1_member_id}`、`${cache1_listen_ip}`、`${cache1_listen_port}`、`${cache1_cache_dir}`、`${cache1_log_dir}` 等占位符必须在加载用例时替换。

保护规则：

- `client-gn-auto` 及其派生前缀是受保护 cache group。
- cache-node 清理逻辑不得删除受保护的 client cache group 成员。

### 9.3 启动与失败契约

`start_cache` 必须支持：

- `conf` 模式读取远端 `remote_cache_conf_path`，并生成运行期 conf。
- `args` 模式使用运行期参数；当只有 conf_path 时，也必须能从 conf 派生运行期参数。
- `override_args` 必须覆盖运行期默认值。
- 启动前必须等待目标 listen port 可用。
- 成功后必须记录启动模式、conf path 和 args，供后续成员状态验证使用。

`start_cache_expect_fail` 必须支持：

- 在运行期默认参数生成后删除 `remove_args`。
- 保留 `override_args` 中显式空字符串，例如 `--group_name=`。
- 支持 `prepare_cache_dir` 创建目录或文件并设置权限。
- 支持校验进程是否不运行、候选 member 是否不存在、member id 数量、输出关键字和最近日志失败原因。
- 当失败原因已匹配但进程仍在运行且用例允许时，框架必须清理候选进程。

### 9.4 verify key 契约

cache-node verify key：

| step | 允许 verify key |
| --- | --- |
| `start_cache_expect_fail` | `process_not_running`、`candidate_member_absent`、`member_id`、`member_id_count`、`output_contains`、`output_contains_any`、`failure_reason_contains_any`、`failure_reason_window_s` |
| `check_cache_var` | `expected_value` |
| `check_cache_log` | `pattern`、`regex` |

### 9.5 清理和磁盘契约

cache-node 清理必须：

- `before_suite` 清理历史 `cache-node-gn-auto` 前缀残留，并启用 case 后延迟 MDS 清理策略。
- case 级 cleanup 只处理当前 runtime 资源。
- 成功和失败用例都必须尝试清理 runtime member、进程、conf、disk resource。
- `after_suite` 必须遍历本进程记录过的 runtime group，按 member id 和 endpoint 清理 runtime MDS member。
- `after_suite` 必须恢复原始 remote cache 配置，并对原始 cache group 做健康检查。
- 原始 cache group 健康检查必须验证成员数、成员在线状态，并在权重字段存在时要求权重大于 0。
- 对 group name 消失的 orphan member，必须能通过记录的 member id 或 endpoint 继续追踪并删除。
- 非阻塞清理时，active member 可以延迟到 `after_suite` 清理。

remote cache disk 资源必须：

- 使用 runtime 唯一路径。
- img 路径必须包含 runtime group，并以 `cacheN/disk/disk.img` 结尾。
- mount dir 必须限定在本用例 runtime 目录。
- cleanup 只能 detach 记录的 loop 或绑定当前 img 的 loop。
- 禁止 `losetup -D` 和固定 `/tmp/cache_disk_test*` 路径。

## 10. Fault 模块契约

fault 模块是框架原生异常测试，不依赖外部故障注入工具。它继承 client executor，并扩展 cache-cluster 验证能力。

必须保持以下行为：

- testcase 目录是 `testcases/fault_test_cases`。
- fault 用例和 client 一样要求 `case_id/run_level`。
- `before_suite` 不管理共享远程缓存，因为 fault 用例在步骤中显式管理 cache 生命周期。
- `${cache_group}` 必须从当前 env 的 remote cache group 自动替换。
- `after_suite` 必须执行 `restore_cache_cluster`，并检查共享 cache group 健康。
- suite 结束时要求 cache members 恢复在线，并且权重大于 0。
- 失败的 `after_suite` 必须把恢复/健康检查命令和输出写入 suite 结果。

fault 额外 step：

- `set_cache_weight`
- `verify_cache_node_usage`
- `verify_cache_weight_ratio`
- `wait_cache_members_online`
- `restore_cache_cluster`

fault 扩展 verify：

- `verify_cache_member` 支持 `member_weight`。
- `verify_cache_node_usage` 支持 `used_bytes_eq_0`。
- `wait_cache_members_online` 支持 `total_count`、`online_count`。
- null weight 必须按 0 处理。

## 11. Quota 模块契约

quota 是历史模块，当前不具备本地校验能力。必须保持以下兼容行为：

- testcase 目录是 `testcases/quota_test_cases`。
- 用例可以只包含 `case_name`、`desc`、`steps`，不要求 `case_id/run_level`。
- `quota` 依赖标准 `env_setup/env_cleanup`。
- `clear_fs` 必须清理所有 client mount path 下文件、清除 fs quota，并尝试删除 root folder quota。
- 文件系统名称包含 `DELETED` 时必须跳过 quota cleanup。
- `set_fs_quota` 使用 `dingo fs config set`。
- `set_folder_quota` 使用 `dingo fs quota set`。
- `get_folder_quota` 必须支持最多 3 次重试，并能验证 `USED`、`IUSED` 或 `result` 文本。
- 创建/移动/复制/链接类步骤按名称中的 `success/fail` 表达预期；fail 步骤中操作成功且对象存在时必须视为失败。
- 文件大小字符串必须支持 `K/KB/M/MB/G/GB/T/TB/P/PB`。

quota 当前场景覆盖：

- `verify_fs_quota`: 13
- `verify_root_folder_quota`: 13
- `verify_sub_folder_quota`: 17
- `verify_both_root_sub_folder_quota`: 4
- `verify_fs_quota_with_folder_quota`: 4
- `verify_multi_fs_quota`: 12
- `verify_multi_sub_folder`: 31

## 12. 已生成测试用例的验收契约

### 12.1 cache_node 用例

cache-node 22 个用例必须覆盖：

- 单节点 smoke：启动、进程检查、group/member 查询、优雅停止。
- 启动方式：conf 启动、args 启动。
- 启动失败：缺必填参数、member id 冲突、端口冲突、group_name 为空、cache_dir 权限拒绝。
- group 管理：3 节点 group 存在和成员数量。
- member 管理：list、set weight、unlock、leave、delete、graceful stop。
- 进程异常：`kill -9` 和 `kill -15` 后 locked/offline、unlock、重启恢复。
- remote cache disk：10% 阈值、5% 阈值、多 cache_dir。

### 12.2 client 用例

client 66 个用例必须覆盖：

- 挂载方式：conf、args、basic。
- 缓存策略：本地磁盘缓存、本地 stage + remote、remote only、no cache。
- 缓存过期：本地磁盘缓存过期 fallback，远程缓存过期 fallback。
- 本地缓存一致性：overwrite、append、truncate、unlink 后同名重建、rename 后旧路径重建。
- 本地磁盘容量：10% cache 阈值、5% stage 阈值、cache disk full read fallback、stage disk full writeback。`local_cache_dir_permission_denied.yaml.disabled` 当前只保留排障上下文，不计入执行集合。
- 写入模式：write-through、write-back all、write-back suffix。
- 平滑升级：同挂载点启动目标 `dingo-client`，验证进程 exe 切换且挂载不中断。
- QoS：read/write bandwidth，fio JSON 解析，20% 容差。
- 单客户端 IO：块大小、顺序/随机、数据量。
- 多客户端 IO：块大小、顺序/随机/混合/跨客户端可见性、数据量。
- 挂载边界：不存在 cache group、无 online member cache group。
- 进程异常：SIGTERM 后进程和挂载点消失，重挂载后数据一致。

### 12.3 fault 用例

fault 6 个用例必须覆盖：

- 缓存集群 smoke：3 节点远程缓存写入，停止 1 节点后读取仍正确，恢复后 online=3。
- 缩容 1 个缓存节点后，剩余节点可读写，恢复后 online=3。
- 权重归零后，该节点 used_bytes=0，其他节点承担数据。
- 缩容 2 个节点后，单节点仍可读写，恢复后 online=3。
- 缩容为 0 后读取回源 S3，恢复后 remote cache 路径恢复。
- 权重比例 600:300:300 时，数据分布按 2:1:1，容差 10%。

### 12.4 quota 用例

quota 94 个用例必须覆盖：

- fs/root/sub folder quota 的 capacity 和 inodes。
- 删除、编辑、重命名、删除重建。
- hard link、symbolic link。
- root 与 sub folder quota 同时存在时的优先级。
- fs quota 与 folder quota 叠加时的限制范围。
- 多文件系统之间复制/移动文件和目录。
- 多层子目录之间复制/移动、root/leaf/each folder 配额组合。

## 13. 资源安全契约

以下行为属于硬性约束：

- 不得默认删除或清理受保护的 `client-gn-auto` cache group。
- 不得使用全局 `losetup -D`。
- 不得使用固定共享 `/tmp/cache_disk_test*` 路径作为 disk 测试资源。
- 清理逻辑只能释放本用例创建或记录的资源。
- 失败时默认保留 suite 现场；只有显式 `cleanup_on_failure` 才执行 suite cleanup。
- case 级 finalizer 应尽力执行，但不能掩盖原始失败；若 finalizer 失败，必须追加到 `error_message`。
- API 调整缓存过期参数后必须恢复原值；读取原值失败时使用明确默认值。
- 任何用例中引入 cache 生命周期变更，必须在 metadata 中显式声明。

## 14. 扩展契约

新增 YAML 用例时：

- `client/cache_node/fault` 必须添加 `case_id` 和 `run_level`。
- 用例名称和 case id 必须唯一。
- 普通 client 用例必须先挂载再 IO。
- 缓存路径统计用例使用 `dd_*_with_verify` 时，应明确 verify 规则，并谨慎开启 checksum，避免额外读取污染缓存状态。
- 需要数据一致性时优先使用 `checksum: true` 或 fio `verify_data: md5`。
- 变更远程缓存、清理远程缓存或启动/停止 cache 节点时，必须声明 cache mutation 元数据。

新增 step 时：

- step handler 必须返回标准 dict：`success`、`message`、`output`、`command`。
- 必须更新 step registry。
- 必须更新 validator 和 verify schema。
- 必须添加单元测试覆盖参数校验、失败路径和资源清理。
- 如果 step 创建资源，必须注册 finalizer 或接入 runtime cleanup。

修改 executor 时：

- 不得改变 YAML 外部契约，除非同步迁移全部用例、validator、测试和本文档。
- 不得让失败用例跳过必要的 case 级资源清理。
- 不得让 suite 级 cleanup 在默认失败场景下破坏失败现场。
- 命令执行结果必须保留足够的 command/output，便于 Allure 或日志诊断。

## 15. 本地校验命令

推荐在修改后执行：

```bash
python3 run_tests.py client --env env_40_dingofs --check
python3 run_tests.py cache_node --env env_40_dingofs --check
python3 run_tests.py fault --env env_40_dingofs --check
pytest tests/test_client_executor_paths.py tests/test_cache_node_validation.py tests/test_cache_node_executor_conf_resolution.py tests/test_fault_executor.py tests/test_suite_hooks.py
```

当只验证 run-level 行为时：

```bash
python3 run_tests.py client --env env_40_dingofs --check --run-level regression
python3 run_tests.py cache_node --env env_40_dingofs --check --run-level nightly
python3 run_tests.py fault --env env_40_dingofs --check --run-level smoke
```

quota 当前没有本地校验契约；修改 quota executor 或历史用例时，应补充针对 `QuotaTestExecutor` 的本地单元测试。需要模拟命令执行时使用 `--simulate-commands`，不要再使用废弃的 `--dry-run`。
