# Jenkinsfile CI Entrypoint Design

## Context

The project already has a CI-oriented suite wrapper, `tools/run_ci_suite.py`, and it has been verified against the 16 cluster with the `smoke` suite. The repository has only a Jenkins documentation fragment in `docs/ci/jenkins-pipeline.md`; it does not have a versioned Jenkins Pipeline file.

## Goal

Add a root-level `Jenkinsfile` that a Jenkins Pipeline job can load from SCM. The Jenkinsfile should make the repository itself the source of truth for how to run the DingoFS cache integration smoke, ci-gate, and full suites in CI.

## Design

The Jenkinsfile will be a declarative pipeline with one configurable parameter:

- `SUITE`: choice of configured suite names, defaulting to `smoke`.

The execution stage will call only:

```bash
python3 tools/run_ci_suite.py \
  --controller config/controller_sunjj_32_16.yaml \
  --cluster config/clusters/sunjj_32_16_single_client.yaml \
  --scenarios config/scenarios.yaml \
  --suite "${SUITE}" \
  --run-id "${BUILD_TAG}"
```

It will not call `tools/summarize_run.py` directly because `tools/run_ci_suite.py` now prints the summary automatically after the standard pipeline finishes.

The `post { always { ... } }` block will archive the same artifacts documented in `docs/ci/jenkins-pipeline.md`:

- `output/runs/**/phases.json`
- `output/runs/**/run_summary.json`
- `output/runs/**/precheck.json`
- `output/runs/**/scenarios/**/*.json`
- `output/runs/**/allure-results/**`
- `output/runs/**/allure-report/**`

If the Jenkins Allure plugin is installed, the existing documentation still explains how to add a plugin-specific `allure(...)` publishing block. The default Jenkinsfile remains plugin-light and works with artifact archiving alone.

## Testing

Add a static pytest contract test for the Jenkinsfile. The test will verify:

- `Jenkinsfile` exists.
- It calls `tools/run_ci_suite.py`.
- It does not call `tools/summarize_run.py`.
- It defines the expected `SUITE` choices.
- It passes `--run-id "${BUILD_TAG}"`.
- It archives phases, summaries, precheck output, scenario JSON, Allure results, and generated Allure HTML.

## Scope

This change does not configure a live Jenkins server. It only adds a versioned Pipeline definition that a Jenkins job can point to through “Pipeline script from SCM”.
