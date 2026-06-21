# DingoFS Legacy Integration Test Migration Design

Date: 2026-05-28

## 1. Goal

将 `/mnt/disk1/sunx-ai/auto/dingofs-integration-test` 中已经沉淀的测试资产迁入当前项目 `/mnt/disk1/sunx-ai/superpowers-auto`，同时保留当前项目作为长期主框架。

迁移采用混合方案：

- 当前项目继续作为主框架，承载 CI、precheck、health-only、Allure/report 和 `output/runs/<run_id>` 产物结构。
- 源项目作为 legacy 兼容能力包迁入，第一阶段保留原 YAML schema、executor、环境解析和测试入口语义。
- 后续把高价值、稳定的 legacy 用例分批转换为当前项目原生 `scenario + action/verifier` schema。

## 2. Non-Goals

本设计不做以下事情：

- 不在源项目目录上原地重构。
- 不把源项目 `src/` 直接摊到当前项目根目录，避免和当前 `framework/`、`tests/`、`config/` 边界混乱。
- 不迁移 `.git/`、`log/`、`allure-results/`、`.pytest_cache/`、`__pycache__/` 等运行产物。
- 第一阶段不强行把所有 legacy YAML 转换成当前项目原生 case schema。
- 第一阶段不强行统一 `conf/env/*.yaml` 与 `config/clusters/*.yaml` 两套环境模型。

## 3. Current Context

当前项目的主要设计是：

```text
tools/run_suite_with_report.py
config/scenarios.yaml
config/clusters/*.yaml
framework/case/
framework/actions/
framework/verifiers/
framework/orchestrator/
framework/report/
output/runs/<run_id>/
```

它适合作为长期主线，因为场景、环境、动作、校验、报告和健康检查边界清楚。

源项目的主要设计是：

```text
run_tests.py
src/test_runner/
src/config/
src/quota_test/
src/client_test/
src/cache_node_test/
src/fault_test/
template/dingofs_command.py
conf/env/*.yaml
testcases/*_test_cases/
```

它的价值主要是已经可运行的业务资产：quota、client、cache_node、fault 模块，大量 YAML 用例，成熟 step handler，以及命令、日志和失败诊断信息。

## 4. Target Architecture

迁移后的目录结构：

```text
superpowers-auto/
  framework/
  config/
  testcases/
  tools/
  tests/
  output/

  legacy/
    dingofs_integration_test/
      run_tests.py
      src/
        config/
        test_runner/
        quota_test/
        client_test/
        cache_node_test/
        fault_test/
        pjdtest/
      template/
        dingofs_command.py
      conf/
        env/
        storage.yaml
      testcases/
        quota_test_cases/
        client_test_cases/
        cache_node_test_cases/
        fault_test_cases/
      tests/
      docs/
```

当前项目原生框架和 legacy 子项目保持物理隔离。legacy 目录内部尽量保持源项目相对路径，降低 import、include 和配置路径迁移风险。

## 5. Assets To Migrate

第一阶段必须迁移：

```text
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/run_tests.py
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/src/config/
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/src/test_runner/
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/src/quota_test/
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/src/client_test/
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/src/cache_node_test/
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/src/fault_test/
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/template/dingofs_command.py
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/conf/env/*.yaml
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/conf/storage.yaml
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/testcases/*_test_cases/
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/tests/test_*.py
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/docs/contract.md
/mnt/disk1/sunx-ai/auto/dingofs-integration-test/docs/test_scenarios.md
```

按需迁移：

- `src/pjdtest/`: 如果当前 CI 仍需要 webhook 或通知能力，就迁入 legacy 子项目；否则第一阶段可以保留但不接入主入口。
- `docs/client_full_run_40_results.md`: 作为历史执行参考迁移到 legacy docs，不作为运行逻辑依赖。
- `.planning/` 中有价值的设计信息可以摘录进当前项目 docs，但不整体迁移。
- `CLAUDE.md` 中的架构和约定信息可以作为参考吸收到迁移说明，不直接作为当前项目行为约束。

不迁移：

```text
.git/
.pytest_cache/
__pycache__/
template/__pycache__/
tests/__pycache__/
allure-results/
log/
```

日志历史文件不迁移，迁移的是日志收集和排查能力。

## 6. Legacy Entry Point

新增当前项目 wrapper：

```text
tools/run_legacy_suite.py
```

目标命令：

```bash
python3 tools/run_legacy_suite.py client --env env_40_dingofs --run-level smoke --run-id legacy-client-smoke
python3 tools/run_legacy_suite.py cache_node --env env_40_dingofs --run-level smoke --run-id legacy-cache-smoke
python3 tools/run_legacy_suite.py fault --env env_40_dingofs --run-level smoke --run-id legacy-fault-smoke
python3 tools/run_legacy_suite.py quota --env env_126_quota --run-id legacy-quota
```

Wrapper 职责：

1. 解析当前项目侧参数，包括 `module`、`--env`、`--case`、`--run-level`、`--check`、`--simulate-commands`、`--run-id`。
2. 将 `legacy/dingofs_integration_test` 临时加入 Python import path。
3. 将工作目录切换或绑定到 legacy project root，使 legacy 的 `src.*` import、`conf/`、`testcases/` 相对路径保持可用。
4. 调用 legacy `run_tests.py` 对应语义，而不是重新实现所有 executor 细节。
5. 将 legacy 输出归档到当前项目 `output/runs/<run_id>/legacy/<module>/`。
6. 生成当前项目可读的 `legacy_summary.json` 和失败诊断文件。

## 7. Output And Diagnostics

Legacy run 的输出结构：

```text
output/runs/<run_id>/legacy/<module>/
  legacy_args.json
  legacy_summary.json
  failures.json
  command_history.json
  env_snapshot.yaml
  testcase_manifest.json
  logs/
  allure-results/
```

每次执行至少记录：

- module、env、case filter、run_level、run_id。
- 被发现和执行的 testcase 列表。
- 每个失败 case 的 case name、case path、step index、step name、message。
- 失败步骤对应 command、stdout、stderr、returncode。
- executor `last_command` 和 `command_history`。
- suite lifecycle hook 的 before/after 结果。
- 远端 client/cache 日志目录清单。
- legacy 环境配置快照。

`log/` 目录中的历史日志文件不迁移。迁移后的日志策略是将每次运行的排查证据结构化写入 `output/runs/<run_id>`，便于 CI 归档和 Allure 附件导出。

## 8. Configuration Strategy

第一阶段保留两套环境模型：

```text
当前项目:
  config/clusters/*.yaml
  config/scenarios.yaml

legacy:
  legacy/dingofs_integration_test/conf/env/*.yaml
  legacy/dingofs_integration_test/conf/storage.yaml
```

不在第一阶段强行把 legacy `EnvironmentConfig` 转成当前 `ClusterConfig`。原因是源 executor 大量依赖以下字段：

- `mds_addr`
- `dingo_tool_path`
- `ssh_user`
- `run_as_user`
- `clients[].fs_name`
- `clients[].mount_path`
- `clients[].client_conf_path`
- `clients[].client_conf`
- `remote_caches[].remote_cache_conf_path`
- `remote_caches[].remote_cache_conf`
- `remote_caches[].member_id`

后续可以增加映射文件：

```yaml
legacy_envs:
  env_40_dingofs:
    legacy_env: env_40_dingofs
    current_cluster: config/clusters/cluster_40_dingofs.yaml
```

映射只用于统一文档和 CI 参数，不作为第一阶段运行依赖。

## 9. Reporting Strategy

第一阶段报告目标是统一归档，不追求完全统一内部格式。

Legacy wrapper 需要输出：

- `legacy_summary.json`: 当前项目可读取的 module/case/step 结果摘要。
- `failures.json`: 面向排查的失败明细。
- `command_history.json`: 命令级诊断信息。
- `allure-results/`: 保留 legacy allure reporter 已有能力。

当前项目后续可以增加转换器，将 legacy summary 接入现有 `framework/report` 或 `tools/summarize_run.py`。

## 10. Native Migration Plan

兼容层跑通后，再分批转换 legacy 用例为当前项目原生 schema。

优先级：

1. `client` smoke 用例。
2. `cache_node` smoke 用例。
3. `fault` smoke 用例。
4. client/cache_node/fault 中稳定且 CI 价值高的 regression 用例。
5. quota 用例最后处理；如果转换收益不足，可以长期保留 legacy 执行。

转换原则：

- 一个 legacy step handler 如果在多个模块中复用，应优先沉淀为当前项目 `framework/actions/` 或 `framework/verifiers/` 能力。
- 一次只转换一小组用例，转换后保留 legacy 原用例作为行为对照，直到当前原生版本稳定。
- 不为单个特殊用例引入过宽的 action API。

Legacy YAML 示例：

```yaml
steps:
  - step_name: dd_write_with_verify
    parameter:
      client: fs1
    verify:
      object_put: 1
```

当前项目原生目标示例：

```yaml
steps:
  - name: write_file
    action: file.write
    params:
      client: client-1
      path: "{variables.file_path}"
      size: 1MiB
    output: written_file
    verify:
      - type: success
```

## 11. Validation

第一阶段本地验证：

```bash
pytest legacy/dingofs_integration_test/tests
pytest tests/unit
python3 tools/run_legacy_suite.py client --env env_40_dingofs --run-level smoke --check --run-id legacy-check-client-smoke
```

真实环境验证：

```bash
python3 tools/run_legacy_suite.py client --env env_40_dingofs --run-level smoke --run-id legacy-real-client-smoke
python3 tools/run_legacy_suite.py cache_node --env env_40_dingofs --run-level smoke --run-id legacy-real-cache-smoke
python3 tools/run_legacy_suite.py fault --env env_40_dingofs --run-level smoke --run-id legacy-real-fault-smoke
```

验收标准：

- legacy 用例发现数量与源项目一致，common include 片段不计入独立用例。
- `--check` 能在不访问远端的情况下校验 YAML 和 step 注册。
- 真实环境失败时，`output/runs/<run_id>/legacy/<module>/failures.json` 能定位到失败 case、step 和 command。
- 当前项目原有 `tools/run_suite_with_report.py`、`tools/validate_config.py`、`tools/precheck_env.py` 不受影响。
- 当前项目已有单元测试通过。

## 12. Risks And Mitigations

### Import path 冲突

风险：legacy `src.*` import 与当前项目模块发生冲突。

缓解：legacy 作为完整子项目放在 `legacy/dingofs_integration_test/`，wrapper 在调用期间临时插入 legacy root，并避免将 legacy `src/` 拷贝到当前项目根目录。

### 配置模型割裂

风险：`conf/env/*.yaml` 和 `config/clusters/*.yaml` 长期并存，用户不清楚该用哪个。

缓解：第一阶段文档明确 legacy 命令使用 legacy env，当前原生命令使用 current cluster。第二阶段再增加映射文件和统一 CI 参数。

### 报告体系不统一

风险：legacy 结果无法被当前汇总工具读取。

缓解：第一阶段必须输出 `legacy_summary.json`、`failures.json`、`command_history.json`。Allure 统一可以放到第二阶段，但结构化 JSON 不能延后。

### 一次性转换过大

风险：全量转换约 200 个 YAML 会造成长周期不可用。

缓解：先兼容运行，后按 smoke 到 regression 的顺序小批量原生化。quota 不作为第一批原生化目标。

### 历史运行产物污染当前项目

风险：迁移 `log/`、`allure-results/`、cache 文件导致仓库膨胀。

缓解：只迁移源码、配置、用例和文档。运行产物全部重新生成到 `output/runs/<run_id>`。

## 13. Implementation Phases

### Phase 1: Legacy 子项目迁入

- 创建 `legacy/dingofs_integration_test/`。
- 迁入源项目必须资产。
- 调整 `.gitignore`，排除 legacy 运行产物。
- 合并当前项目缺失依赖。
- 跑 legacy 单元测试。

### Phase 2: Wrapper 和统一产物

- 新增 `tools/run_legacy_suite.py`。
- 支持 module/env/case/run-level/check/simulate/run-id 参数。
- 输出 `legacy_args.json`、`legacy_summary.json`、`failures.json`、`command_history.json`。
- 将 legacy Allure results 放入当前 `output/runs/<run_id>`。

### Phase 3: CI 接入

- 增加 legacy smoke 命令示例。
- 在 Jenkins 或 CI wrapper 中允许选择 current suite 或 legacy module。
- 归档 legacy 输出目录。

### Phase 4: 分批原生化

- 先转换 client smoke。
- 再转换 cache_node smoke 和 fault smoke。
- 为复用 step 建立当前项目 action/verifier。
- 每批转换后保留 legacy 对照运行结果。

## 14. Fixed Implementation Decisions

以下决策已在本设计中固定：

- 当前项目是长期主框架。
- 源项目不做原地重构。
- legacy 使用子项目隔离。
- 第一阶段保留 legacy env 和 YAML schema。
- 日志历史文件不迁移，只迁诊断机制。
- `tools/run_legacy_suite.py` 通过 subprocess 调用 `legacy/dingofs_integration_test/run_tests.py`，并将 subprocess cwd 设置为 legacy project root。这比 in-process 调用更隔离，能避免 legacy 全局状态、`sys.path` 和当前项目模块互相污染。
- 为了生成结构化结果，legacy 子项目增加一个轻量 JSON reporter，而不是由 wrapper 解析控制台日志。
- 第一批 CI legacy smoke module 为 `client`、`cache_node`、`fault`。`quota` 第一阶段只接入手动执行和本地校验，等环境资源成本确认后再纳入 CI。
- `legacy_summary.json` 采用固定 schema：

```json
{
  "run_id": "legacy-client-smoke",
  "module": "client",
  "env": "env_40_dingofs",
  "case_filter": null,
  "run_level": "smoke",
  "status": "passed",
  "total": 8,
  "passed": 8,
  "failed": 0,
  "skipped": 0,
  "duration_seconds": 0.0,
  "cases": [
    {
      "case_name": "smoke_cache_mount_basic",
      "case_path": "testcases/client_test_cases/smoke/cache_mount_basic.yaml",
      "status": "passed",
      "duration_seconds": 0.0,
      "failed_step": null
    }
  ],
  "artifacts": {
    "failures": "failures.json",
    "command_history": "command_history.json",
    "allure_results": "allure-results"
  }
}
```
