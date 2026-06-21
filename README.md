# DingoFS Cache Integration Test Framework

这个项目用于在真实 DingoFS 环境上验证本地缓存、远程 cache group、两级缓存和故障恢复场景。当前推荐入口是一条命令完成静态配置校验、precheck、suite 执行、health-only 检查和 Allure 报告生成。

Superpowers 落地方法、安装和协作流程见 [docs/superpowers/practice-guide.md](docs/superpowers/practice-guide.md)。

## 快速开始

当前 16 集群单客户端环境示例：

```bash
python3 tools/validate_config.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml
```

期望输出：

```text
config validation: passed
```

然后执行标准流水线：

```bash
python3 tools/run_suite_with_report.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml \
  --suite smoke \
  --run-id real-smoke-manual
```

流水线阶段：

1. `validate-config`: 本地静态检查 YAML、命令模板、testcase 引用和 cache profile 一致性。
2. `precheck`: 只读检查本地工具、SSH、远端 base conf、挂载父目录和集群健康状态。
3. `suite`: 执行配置的真实测试 suite。
4. `health-only`: suite 后再次检查挂载、进程和 cache member 状态。
5. `allure-report`: 从 run summary 导出 Allure results 并生成 HTML 报告。

## 输出产物

一次标准执行会生成：

```text
output/runs/<run_id>/
  precheck.json
  phases.json
  run_summary.json
  allure-results/
  allure-report/index.html
  scenarios/

output/runs/<run_id>-health-only/
  run_summary.json
  scenarios/
```

重点看这些文件：

- `precheck.json`: 环境预检结果。
- `phases.json`: 每个流水线阶段的命令、返回码、状态和产物路径。
- `run_summary.json`: suite 级别结果、case 数量和失败列表。
- `allure-report/index.html`: 可浏览的 HTML 报告。

## 常用 Suite

Suite 在 `config/scenarios.yaml` 中配置：

| suite | 用途 |
| --- | --- |
| `smoke` | 最小冒烟，覆盖无缓存基线和远程读缓存主路径 |
| `ci-gate` | CI 日常门禁，覆盖无缓存基线、远程缓存读写和缓存节点恢复 |
| `remote` | 远程 cache group 相关场景 |
| `local` | 客户端本地缓存和 stage 场景 |
| `two-tier` | 本地缓存叠加远程 cache group 的两级缓存场景 |
| `fault` | 故障恢复场景 |
| `full` | 全量场景，包含当前文件中的所有 scenarios |
| `core` | Deprecated alias for `ci-gate`，仅保留给旧命令兼容 |

迁移说明：已有 `--suite core` 命令可以继续运行，但新命令、新 Jenkins job 和新文档应使用 `--suite ci-gate`。`core` 只作为兼容别名保留，不再作为推荐 suite 名称。

查看 suite 和 scenario：

```bash
python3 tools/list_scenarios.py --scenarios config/scenarios.yaml --suites
python3 tools/list_scenarios.py --scenarios config/scenarios.yaml --suite smoke
python3 tools/list_scenarios.py --scenarios config/scenarios.yaml --scenarios-only
```

## 常用命令

只做本地静态配置校验：

```bash
python3 tools/validate_config.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml
```

只做环境预检：

```bash
python3 tools/precheck_env.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --json-output output/runs/precheck-manual.json
```

执行标准 suite 并生成报告：

```bash
python3 tools/run_suite_with_report.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml \
  --suite ci-gate \
  --run-id real-ci-gate-manual
```

只执行底层矩阵，不生成 Allure HTML：

```bash
python3 tools/run_matrix.py \
  --real \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml \
  --suite smoke \
  --run-id real-smoke-matrix-only
```

对已有 run 重新生成 Allure 报告：

```bash
python3 tools/generate_allure_report.py --run-id real-smoke-manual
```

汇总已有 run 的阶段、case 和失败信息：

```bash
python3 tools/summarize_run.py --run-id real-smoke-manual
```

## CI/Jenkins 入口

CI 推荐调用 `tools/run_ci_suite.py`，它会复用标准流水线，在执行前打印固定产物路径，并在流水线结束后自动输出 run 摘要：

仓库根目录提供了 `Jenkinsfile`。Jenkins job 推荐使用 “Pipeline script from SCM” 直接加载它；下面的命令适合本地手动验证或无法使用 SCM Pipeline 的 Jenkins job。

```bash
python3 tools/run_ci_suite.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml \
  --suite smoke \
  --run-id "${BUILD_TAG:-ci-smoke-manual}"
```

如果不传 `--run-id`，工具会优先使用 `BUILD_TAG`，其次使用 `BUILD_NUMBER`，最后按当前时间生成 `ci-<suite>-<timestamp>`。如果 Jenkins 日志不需要自动摘要，可以追加 `--skip-summary`。

CI 侧需要归档的路径：

```text
output/runs/<run_id>/phases.json
output/runs/<run_id>/run_summary.json
output/runs/<run_id>/precheck.json
output/runs/<run_id>/allure-results/
output/runs/<run_id>/allure-report/
output/runs/<run_id>-health-only/run_summary.json
```

Jenkins Pipeline 片段见 [docs/ci/jenkins-pipeline.md](docs/ci/jenkins-pipeline.md)。

## 配置边界

`controller*.yaml` 描述本地执行器配置，例如 `dingo_bin` 和输出目录。

`clusters/*.yaml` 描述真实环境：

- SSH 用户、端口、密钥。
- 文件系统 `meta_url` 和 `mds_addr`。
- `command_templates` 中的 mount、umount、stats、cache start、cache list 命令模板。
- 客户端节点、挂载点、远端 `client_conf`。
- cache 节点、远端 `cache_conf`、cache id、监听地址和停止命令。

`config/scenarios.yaml` 描述测试矩阵：

- `suites`: suite 到 scenario 的分组。
- `scenarios`: 每个 scenario 的 client/cache profile 和 testcase 列表。

`testcases/**/*.yaml` 描述具体测试步骤和校验逻辑：

- `testcases/no_cache/`: 无缓存基线用例。
- `testcases/local_cache/`: client 本地缓存和本地 stage 用例。
- `testcases/remote_cache/`: 远程 cache group 读写、预取、写入填充用例。
- `testcases/two_tier_cache/`: 本地缓存叠加远程 cache group 的两级缓存用例。
- `testcases/shared_fs_semantics/`: 跨 cache 模式复用的共享文件系统语义用例，例如读正确性、多 FD 一致性、truncate/overwrite 和并发 flush 校验。它不是独立 suite，而是供 `no-cache`、`local`、`remote`、`two-tier` 等 scenario 复用的 testcase 分组。
- `testcases/fault/`: 故障恢复用例。

## Cache Conf 设计

真实环境使用集群 YAML 中的远端 base conf：

```yaml
cache_nodes:
  - id: cache-1
    cache_conf: /mnt/disk7/jenkins/jenkins_workdir/dingofs-discache/script_cache_30020/dingo-cache.conf
```

执行时框架会下载远端 base conf，按 scenario profile 生成本次运行的 effective cache conf，再上传到本次 run 的临时远端目录。`config/templates/cache.conf.example` 只作为示例模板参考，不作为当前真实远端 cache 流水线的来源。

## 校验层次

`tools/validate_config.py` 是本地静态校验，不访问远端。它检查 YAML 结构、命令模板、testcase 引用和 cache profile 一致性。

`tools/precheck_env.py` 是真实环境预检，会访问远端。它检查 SSH、远端 conf 可读性、挂载父目录、本地 Allure 命令和集群健康状态。

标准执行入口 `tools/run_suite_with_report.py` 默认先执行静态配置校验，再执行 precheck。静态校验失败时不会访问远端；precheck 失败时不会执行真实 suite。

## 开发验证

运行单元测试：

```bash
pytest -q
```

最近一次完整验证结果：

```text
122 passed
```

## Legacy Runner

历史迁移资产保存在 `legacy/dingofs_integration_test/` 下，用于承接旧版集成测试脚本和配置。当前项目仍然是主框架；新用例、标准流水线、配置校验和报告生成继续以当前项目的 `tools/`、`config/`、`testcases/` 和 `output/` 结构为准。

本地检查示例：

```bash
python3 tools/run_legacy_suite.py client --env env_40_dingofs --run-level smoke --check --run-id legacy-check-client-smoke
```

真实执行示例：

```bash
python3 tools/run_legacy_suite.py client --env env_40_dingofs --run-level smoke --run-id legacy-real-client-smoke
```

每次执行的 legacy 诊断产物会生成到：

```text
output/runs/<run_id>/legacy/<module>/
  legacy_args.json
  legacy_summary.json
  failures.json
  command_history.json
  allure-results/
```

旧项目历史运行产生的 `log/` 和 `allure-results/` 目录不纳入当前仓库；每次运行需要的诊断信息会在当前项目的 `output/runs/<run_id>/legacy/<module>/` 下重新生成。
