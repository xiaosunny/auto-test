# Jenkins Pipeline 示例

英文版见 [jenkins-pipeline.en.md](jenkins-pipeline.en.md)。

本文档提供一份可直接复制的 Jenkins Pipeline 片段，用于通过标准 CI 包装器运行 DingoFS cache 集成测试套件。

仓库根目录已经提供 `Jenkinsfile`。推荐在 Jenkins 中使用 **Pipeline script from SCM**，让 Jenkins job 直接加载仓库内版本化的 Pipeline 定义。下面的片段保留为兜底方案，适用于无法从 SCM 加载 `Jenkinsfile` 的 Jenkins job。

包装器命令如下：

```bash
python3 tools/run_ci_suite.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml \
  --suite smoke \
  --run-id "$BUILD_TAG"
```

包装器会委托给 `tools/run_suite_with_report.py`，因此执行顺序保持为：

```text
validate-config -> precheck -> suite -> health-only -> allure-report
```

标准流水线结束后，包装器会自动运行 `tools/summarize_run.py --run-dir <run_dir>`，因此 Jenkins 日志会包含阶段、case、失败信息和产物路径摘要。只有在其它 job step 已经负责渲染摘要时，才需要使用 `--skip-summary`。

## SCM Pipeline Job 配置

推荐的 Jenkins job 配置：

1. 创建或编辑一个 Pipeline job。
2. 在 **Definition** 中选择 **Pipeline script from SCM**。
3. 在 **SCM** 中选择本项目的 Git 仓库。
4. 将 **Script Path** 设置为 `Jenkinsfile`。
5. 确认 Jenkins agent 可以运行 `python3`，可以访问 16 集群使用的 SSH key，并且可以连通 `config/clusters/sunjj_32_16_single_client.yaml` 中配置的远端主机。
6. 首次验证时使用参数 `SUITE=smoke` 触发构建。

首次运行期望看到的阶段：

```text
validate-config -> precheck -> suite -> health-only -> allure-report
```

如果 smoke 环境健康，控制台日志末尾应该出现 `status: passed`。归档产物应该包含 `phases.json`、`run_summary.json`、`precheck.json`、scenario JSON、`allure-results` 和 `allure-report`。

## 声明式 Pipeline Stage

```groovy
stage('Run DingoFS Cache IT') {
  steps {
    sh '''
      set -euo pipefail
      python3 tools/run_ci_suite.py \
        --controller config/controller_sunjj_32_16.yaml \
        --cluster config/clusters/sunjj_32_16_single_client.yaml \
        --scenarios config/scenarios.yaml \
        --suite "${SUITE:-smoke}" \
        --run-id "${BUILD_TAG}"
    '''
  }
  post {
    always {
      archiveArtifacts(
        artifacts: [
          'output/runs/**/phases.json',
          'output/runs/**/run_summary.json',
          'output/runs/**/precheck.json',
          'output/runs/**/scenarios/**/*.json'
        ].join(','),
        allowEmptyArchive: true,
        fingerprint: true
      )
      archiveArtifacts(
        artifacts: 'output/runs/**/allure-report/**',
        allowEmptyArchive: true,
        fingerprint: false
      )
    }
  }
}
```

## Allure 发布

如果 Jenkins 已安装 Allure 插件，可以发布原始 Allure results，而不仅仅归档生成后的 HTML：

```groovy
post {
  always {
    allure([
      includeProperties: false,
      jdk: '',
      results: [[path: 'output/runs/**/allure-results']]
    ])
  }
}
```

如果没有安装 Allure 插件，则归档 `output/runs/**/allure-report/**`，并从归档产物中打开 `index.html`。

## 参数

最小参数块如下：

```groovy
parameters {
  choice(
    name: 'SUITE',
    choices: ['smoke', 'ci-gate', 'remote', 'local', 'two-tier', 'fault', 'full', 'core'],
    description: 'Configured suite from config/scenarios.yaml'
  )
}
```

`ci-gate` 是推荐的日常 CI 门禁 suite；`core` 只是兼容旧命令的 deprecated alias。已有 `--suite core` Jenkins job 可以继续运行，但新建或更新 Jenkins job 时应改用 `--suite ci-gate`。

## 需要保留的产物

每次运行都应该归档以下路径，包括失败的运行：

```text
output/runs/<run_id>/phases.json
output/runs/<run_id>/precheck.json
output/runs/<run_id>/run_summary.json
output/runs/<run_id>/allure-results/
output/runs/<run_id>/allure-report/
output/runs/<run_id>/scenarios/
output/runs/<run_id>-health-only/run_summary.json
output/runs/<run_id>-health-only/scenarios/
```

CI 运行失败时，`phases.json` 是第一个应该检查的文件。它记录每个阶段的命令、返回码、状态和产物路径。

## 说明

- Jenkins 入口应使用 `tools/run_ci_suite.py`，不要直接调用 `tools/run_matrix.py`。
- 尽量保留 `--run-id "$BUILD_TAG"`，这样产物路径可以直接对应 Jenkins 构建。
- `validate-config` 失败不会访问远端主机。
- `precheck` 失败会访问远端主机，但不会运行真实测试套件。
- 即使 `suite` 失败，标准流水线仍会继续运行 `health-only` 和报告生成。
