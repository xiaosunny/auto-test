# Jenkins Pipeline Example

Chinese version: [jenkins-pipeline.md](jenkins-pipeline.md).

This document shows a copyable Jenkins Pipeline fragment for running the DingoFS cache integration suite through the standard CI wrapper.

The repository also includes a root-level `Jenkinsfile`. Prefer configuring Jenkins with **Pipeline script from SCM** so the job uses the versioned pipeline definition directly. The fragment below is kept as a fallback for jobs that cannot load a Jenkinsfile from SCM.

The wrapper command is:

```bash
python3 tools/run_ci_suite.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml \
  --suite smoke \
  --run-id "$BUILD_TAG"
```

The wrapper delegates to `tools/run_suite_with_report.py`, so the execution order remains:

```text
validate-config -> precheck -> suite -> health-only -> allure-report
```

After the standard pipeline finishes, the wrapper runs `tools/summarize_run.py --run-dir <run_dir>` automatically so the Jenkins log includes phase, case, failure, and artifact summary output. Use `--skip-summary` only when another job step already handles summary rendering.

## SCM Pipeline Job Setup

Recommended Jenkins job configuration:

1. Create or edit a Pipeline job.
2. In **Definition**, choose **Pipeline script from SCM**.
3. In **SCM**, select the Git repository for this project.
4. Set **Script Path** to `Jenkinsfile`.
5. Make sure the Jenkins agent can run `python3`, access the configured SSH key for the 16 cluster, and reach the hosts in `config/clusters/sunjj_32_16_single_client.yaml`.
6. Build with parameter `SUITE=smoke` for the first validation run.

Expected first-run checks:

```text
validate-config -> precheck -> suite -> health-only -> allure-report
```

The console log should end with `status: passed` for a healthy smoke run. Archived artifacts should include `phases.json`, `run_summary.json`, `precheck.json`, scenario JSON, `allure-results`, and `allure-report`.

## Declarative Pipeline Stage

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

## Allure Publishing

If the Jenkins Allure plugin is installed, publish raw Allure results instead of only archiving the generated HTML:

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

If the Allure plugin is not installed, archive `output/runs/**/allure-report/**` and open `index.html` from the archived artifacts.

## Parameters

A minimal parameter block:

```groovy
parameters {
  choice(
    name: 'SUITE',
    choices: ['smoke', 'ci-gate', 'remote', 'local', 'two-tier', 'fault', 'full', 'core'],
    description: 'Configured suite from config/scenarios.yaml'
  )
}
```

`ci-gate` is the recommended daily CI gate suite; `core` is only a deprecated alias kept for old commands. Existing Jenkins jobs using `--suite core` can keep running, but new or updated Jenkins jobs should use `--suite ci-gate`.

## Artifacts To Keep

Archive these paths on every run, including failed runs:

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

`phases.json` is the first file to inspect when a CI run fails. It records the command, return code, status, and artifact path for each phase.

## Notes

- Use `tools/run_ci_suite.py` as the Jenkins entry point rather than calling `tools/run_matrix.py` directly.
- Keep `--run-id "$BUILD_TAG"` when possible so artifact paths map directly to Jenkins builds.
- `validate-config` failures do not access remote hosts.
- `precheck` failures access remote hosts but do not run the real suite.
- `suite` failures still run `health-only` and report generation through the standard pipeline.
