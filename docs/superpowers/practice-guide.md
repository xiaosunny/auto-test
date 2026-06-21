# Superpowers 落地实践指南

日期：2026-05-27

本文总结在本项目中使用 Superpowers 落地 DingoFS 分布式文件系统集成测试自动化框架的实践方式，并给出安装、会话启动、需求澄清、设计、实现、验证和交付流程。

## 1. 适用场景

Superpowers 适合用于不是“一行改动”的工程任务，尤其是这些场景：

- 从零搭建测试框架、CLI、CI 流水线和报告体系。
- 需要先讨论设计边界，再分批实现。
- 需要长期保留设计、计划和验证记录。
- 需要强约束测试先行、配置可验证、真实环境可复现。

本项目的目标是建设一套独立的 DingoFS 缓存集成测试自动化框架，覆盖无缓存、本地缓存、远程 cache group、两级缓存、故障恢复、CI 门禁和 Allure 报告。Superpowers 在这里主要承担“工程过程约束”的角色：先设计、再计划、测试先行、分步验证、留下文档。

## 2. 安装流程

### 2.1 Codex CLI

当前会话使用的是 Codex 环境，推荐通过 Codex 插件市场安装：

```text
/plugins
```

在插件搜索界面搜索：

```text
superpowers
```

选择 `Install Plugin`。安装后重新打开会话，确认可用方式之一是直接发起一次带 Superpowers 的请求，例如：

```text
使用superpowers的头脑风暴，分析这个项目应该如何设计测试场景
```

如果插件生效，Agent 会先读取对应 skill，并说明正在使用 Superpowers 的哪类流程。

### 2.2 Codex App

在 Codex App 中打开侧边栏 `Plugins`，在 Coding 分类中找到 `Superpowers`，点击 `+` 安装。

### 2.3 Claude Code

Claude Code 可通过官方插件市场安装：

```bash
/plugin install superpowers@claude-plugins-official
```

也可以先添加 Superpowers marketplace：

```bash
/plugin marketplace add obra/superpowers-marketplace
/plugin install superpowers@superpowers-marketplace
```

### 2.4 Gemini CLI

Gemini CLI 可通过 extension 安装：

```bash
gemini extensions install https://github.com/obra/superpowers
```

后续更新：

```bash
gemini extensions update superpowers
```

## 3. 基本工作流

Superpowers 的核心流程可以固定为：

```text
brainstorming
  -> design spec
  -> writing-plans
  -> test-driven-development
  -> implementation
  -> verification-before-completion
  -> delivery report
```

在本项目中，对应产物是：

```text
docs/superpowers/specs/     设计文档
docs/superpowers/plans/     实施计划
docs/superpowers/reports/   真实环境验证报告
tests/unit/                 单元测试和契约测试
testcases/                  YAML 集成测试用例
config/                     controller、cluster、scenario 配置
tools/                      CLI、CI、报告和校验入口
```

## 4. 推荐会话方式

### 4.1 头脑风暴

当需求还不确定时，用头脑风暴入口：

```text
使用superpowers的头脑风暴，分析分布式文件系统缓存集成测试框架如何设计
```

目标是先得到设计结论，而不是马上改代码。好的头脑风暴应该明确：

- 目标和非目标。
- 配置边界：controller、cluster、scenario、testcase 各自负责什么。
- 测试维度：no-cache、local-cache、remote-cache、two-tier-cache、fault。
- CI 边界：本地静态校验、远端 precheck、真实 suite、报告生成。
- 风险点：真实环境变动、远端 base conf、cache 节点生命周期、清理策略。

### 4.2 确认设计

当设计方向可以接受时，直接确认：

```text
确认实现
```

确认后再进入计划或实现。这个确认点很重要：它避免在需求还摇摆时写代码。

### 4.3 小步重构

当设计没有大变，只是命名、目录、配置拆分一类调整时，可以明确要求小重构：

```text
按照小重构的建议实现
```

本项目里这样的例子包括：

- `testcases/regression/` 改名为 `testcases/shared_fs_semantics/`。
- `core` suite 改为推荐使用 `ci-gate`，保留 `core` 作为 deprecated alias。
- 把 Jenkins 入口收敛到 `tools/run_ci_suite.py`。

### 4.4 跳过低价值环节

如果某一步暂时不做，可以明确说：

```text
跳过这个环节，下一步
```

本项目中经常跳过的是 git 检查或真实集群长耗时验证。跳过时应保留一个清晰结论：跳过的是哪类验证，剩余风险是什么。

## 5. 本项目落地路径

### 5.1 第一阶段：框架边界

先确定项目不是直接执行 DingoFS 原始 e2e，而是建设自有 YAML 测试框架：

- `framework/case/` 负责加载和执行 YAML case。
- `framework/actions/` 负责文件、cache、metrics、生命周期动作。
- `framework/verifiers/` 负责断言。
- `framework/orchestrator/` 负责编排真实场景。
- `tools/run_matrix.py` 作为底层执行入口。

这个阶段最关键的 Superpowers 实践是先写设计文档，再写代码。对应文档：

```text
docs/superpowers/specs/2026-05-22-dingofs-cache-integration-framework-design.zh.md
docs/superpowers/plans/2026-05-22-dingofs-cache-integration-framework.md
```

### 5.2 第二阶段：真实环境配置

真实环境配置按所有权拆开：

- `config/controller*.yaml`：本地执行器、输出目录、工具路径。
- `config/clusters/*.yaml`：SSH、文件系统、client 节点、cache 节点、命令模板。
- `config/scenarios.yaml`：suite、scenario、profile、testcase 列表。
- `testcases/**/*.yaml`：具体测试步骤。

这里的关键设计是不要用仓库模板假装真实配置。真实 16 集群的 cache conf 来自远端 base conf：

```text
/mnt/disk7/jenkins/jenkins_workdir/dingofs-discache/script_cache_30020/dingo-cache.conf
```

框架执行时下载远端 base conf，按 scenario 生成 effective conf，再上传到本次 run 的远端临时目录。`config/templates/cache.conf.example` 只保留为示例模板。

### 5.3 第三阶段：suite 和 testcase 分类

当前 suite 设计：

| suite | 定位 |
| --- | --- |
| `smoke` | 最小冒烟，覆盖无缓存基线和远程读缓存主路径 |
| `ci-gate` | CI 日常门禁，覆盖无缓存、远程读写和缓存节点恢复 |
| `remote` | 远程 cache group 相关场景 |
| `local` | client 本地缓存和 stage 场景 |
| `two-tier` | 本地缓存叠加远程 cache group |
| `fault` | 故障恢复 |
| `full` | 全量场景 |
| `core` | Deprecated alias for `ci-gate` |

当前 testcase 分类：

| 目录 | 定位 |
| --- | --- |
| `testcases/no_cache/` | 无缓存基线 |
| `testcases/local_cache/` | 本地读缓存和本地 stage |
| `testcases/remote_cache/` | 远程 cache group 读写、预取、写入填充 |
| `testcases/two_tier_cache/` | 本地缓存叠加远程 cache group |
| `testcases/shared_fs_semantics/` | 跨 cache 模式复用的文件系统语义 |
| `testcases/fault/` | 故障恢复 |

这里的 Superpowers 实践是对命名反复做头脑风暴，直到命名能准确表达边界。例如 `regression` 容易误导成回归 suite，最终改为 `shared_fs_semantics`，表达“共享文件系统语义用例集合”。

### 5.4 第四阶段：CI 和报告

CI 入口收敛为：

```bash
python3 tools/run_ci_suite.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml \
  --suite ci-gate \
  --run-id "${BUILD_TAG:-ci-gate-manual}"
```

标准流水线是：

```text
validate-config
  -> precheck
  -> suite
  -> health-only
  -> allure-report
  -> summarize-run
```

Jenkins 只负责选择 suite、传入 run id、归档产物；具体行为由仓库内工具控制。这样本地和 CI 使用同一套入口，减少 Jenkinsfile 中的逻辑分叉。

## 6. 新功能落地模板

新增一个能力时，建议按下面方式和 Agent 对话。

第一步，头脑风暴：

```text
使用superpowers的头脑风暴，分析是否需要新增 two-tier cache invalidation 场景
```

第二步，确认设计：

```text
确认，按推荐方案实现
```

第三步，要求测试先行：

```text
实现时先补单元测试或 YAML 契约测试，再改配置和实现
```

第四步，验证：

```text
验证
```

期望验证至少包含：

```bash
pytest -q
python3 tools/validate_config.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml
python3 tools/list_scenarios.py --suite ci-gate
```

如果改动影响真实远端生命周期，再补真实 smoke：

```bash
python3 tools/run_suite_with_report.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml \
  --suite smoke \
  --run-id manual-smoke-$(date +%Y%m%d-%H%M%S)
```

## 7. 测试优先级

本项目适合分三层测试。

第一层是快速本地测试：

- YAML 加载。
- 配置静态校验。
- scenario/suite 解析。
- Jenkinsfile 契约。
- 报告生成和摘要。

第二层是真实环境轻量测试：

- `smoke`。
- 单个 scenario + 单个 testcase。
- `health-only`。

第三层是真实环境完整测试：

- `ci-gate`。
- `remote`、`two-tier`、`fault` 专项 suite。
- `full`。

原则是：代码和配置改动必须先过第一层；真实环境相关改动至少过第二层；进入 CI 默认使用 `ci-gate`。

## 8. 交付检查清单

每轮修改收敛前，至少检查：

- `pytest -q` 通过。
- `tools/validate_config.py` 通过。
- 相关 suite 的 `tools/list_scenarios.py --suite <name>` 输出符合预期。
- README、CI 文档、Jenkinsfile 和测试命名一致。
- 如果改了真实生命周期，确认 `health-only` 清理状态干净。
- 如果跳过真实环境验证，在交付说明中明确剩余风险。

本项目最近一次本地收敛验证结果：

```text
134 passed in 2.41s
config validation: passed
ci-gate/core suite 解析正常
```

## 9. 实践经验

### 9.1 让配置表达环境，让代码生成运行时细节

`command_templates` 应该描述环境命令形态，Python 代码负责根据 scenario 生成 flags。这样不会把每个缓存组合都写成一份环境 YAML。

### 9.2 真实 base conf 优先于模板

分布式缓存的 `cache.conf` 如果在真实环境已有，应优先下载远端 base conf 后生成 effective conf。模板适合示例和本地开发，不适合作为真实环境来源。

### 9.3 suite 名称要表达用途，不要表达重要性

`core` 容易产生歧义，不如 `ci-gate` 明确。`ci-gate` 表示 CI 门禁集合，而不是“最核心的一切”。

### 9.4 testcase 目录不是 suite

`testcases/shared_fs_semantics/` 是公共 testcase 分类，不是独立 suite。suite 是执行集合，testcase 目录是用例归档方式，两者不要混用。

### 9.5 文档跟实现一起演进

Superpowers 的价值不只是让 Agent 写代码，而是把每次设计决策沉淀下来。本项目保留了 specs、plans、reports，后续排查时可以回到当时的设计上下文。

## 10. 常用命令速查

查看 suite：

```bash
python3 tools/list_scenarios.py --scenarios config/scenarios.yaml --suites
```

查看 `ci-gate` 内容：

```bash
python3 tools/list_scenarios.py --scenarios config/scenarios.yaml --suite ci-gate
```

静态校验：

```bash
python3 tools/validate_config.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml
```

本地单元测试：

```bash
pytest -q
```

标准 suite + Allure：

```bash
python3 tools/run_suite_with_report.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml \
  --suite ci-gate \
  --run-id real-ci-gate-manual
```

CI 入口：

```bash
python3 tools/run_ci_suite.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml \
  --suite ci-gate \
  --run-id "${BUILD_TAG:-ci-gate-manual}"
```

重新生成 Allure：

```bash
python3 tools/generate_allure_report.py --run-id real-ci-gate-manual
```

汇总 run：

```bash
python3 tools/summarize_run.py --run-id real-ci-gate-manual
```

## 11. 推荐团队约定

- 新需求先说“使用 Superpowers 头脑风暴”，不要直接进入实现。
- 设计确认后再说“确认实现”。
- 改行为先补测试；配置和文档改动至少补契约测试或静态校验。
- CI 推荐 suite 使用 `ci-gate`，不要再新增依赖 `core` 的入口。
- 真实环境路径、远端 base conf、命令模板放在 cluster YAML，不写死在代码里。
- 每次影响真实环境生命周期的改动，都要保留 run id 和验证结果。
