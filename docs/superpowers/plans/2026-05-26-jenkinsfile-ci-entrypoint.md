# Jenkinsfile CI Entrypoint Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a root-level Jenkinsfile that runs the existing CI wrapper as the single Jenkins entrypoint.

**Architecture:** Keep CI orchestration inside `tools/run_ci_suite.py`. The Jenkinsfile is a thin declarative Pipeline that exposes a `SUITE` parameter, runs the wrapper with stable 16-cluster config paths, and archives standard run artifacts in `post always`.

**Tech Stack:** Jenkins Declarative Pipeline, Python `pytest` static contract test.

---

### Task 1: Add Jenkinsfile Contract Test

**Files:**
- Create: `tests/unit/test_jenkinsfile_contract.py`

- [ ] **Step 1: Write the failing test**

```python
from __future__ import annotations

from pathlib import Path


def read_jenkinsfile() -> str:
    return Path("Jenkinsfile").read_text(encoding="utf-8")


def test_jenkinsfile_runs_ci_wrapper_without_manual_summary():
    content = read_jenkinsfile()

    assert "tools/run_ci_suite.py" in content
    assert "tools/summarize_run.py" not in content
    assert "--controller config/controller_sunjj_32_16.yaml" in content
    assert "--cluster config/clusters/sunjj_32_16_single_client.yaml" in content
    assert "--scenarios config/scenarios.yaml" in content
    assert '--suite "${SUITE}"' in content
    assert '--run-id "${BUILD_TAG}"' in content


def test_jenkinsfile_exposes_expected_suite_choices():
    content = read_jenkinsfile()

    assert "choice(" in content
    assert "name: 'SUITE'" in content
    assert "choices: ['smoke', 'ci-gate', 'remote', 'local', 'two-tier', 'fault', 'full', 'core']" in content


def test_jenkinsfile_archives_standard_artifacts():
    content = read_jenkinsfile()

    for artifact in [
        "output/runs/**/phases.json",
        "output/runs/**/run_summary.json",
        "output/runs/**/precheck.json",
        "output/runs/**/scenarios/**/*.json",
        "output/runs/**/allure-results/**",
        "output/runs/**/allure-report/**",
    ]:
        assert artifact in content
```

- [ ] **Step 2: Verify RED**

Run:

```bash
pytest -q tests/unit/test_jenkinsfile_contract.py
```

Expected: fail with `FileNotFoundError` because `Jenkinsfile` does not exist yet.

### Task 2: Add Jenkinsfile

**Files:**
- Create: `Jenkinsfile`

- [ ] **Step 1: Add the declarative pipeline**

```groovy
pipeline {
  agent any

  options {
    timestamps()
  }

  parameters {
    choice(
      name: 'SUITE',
      choices: ['smoke', 'ci-gate', 'remote', 'local', 'two-tier', 'fault', 'full', 'core'],
      description: 'Configured suite from config/scenarios.yaml'
    )
  }

  stages {
    stage('Run DingoFS Cache IT') {
      steps {
        sh '''
          set -euo pipefail
          python3 tools/run_ci_suite.py \
            --controller config/controller_sunjj_32_16.yaml \
            --cluster config/clusters/sunjj_32_16_single_client.yaml \
            --scenarios config/scenarios.yaml \
            --suite "${SUITE}" \
            --run-id "${BUILD_TAG}"
        '''
      }
    }
  }

  post {
    always {
      archiveArtifacts(
        artifacts: [
          'output/runs/**/phases.json',
          'output/runs/**/run_summary.json',
          'output/runs/**/precheck.json',
          'output/runs/**/scenarios/**/*.json',
          'output/runs/**/allure-results/**',
          'output/runs/**/allure-report/**'
        ].join(','),
        allowEmptyArchive: true,
        fingerprint: true
      )
    }
  }
}
```

- [ ] **Step 2: Verify GREEN**

Run:

```bash
pytest -q tests/unit/test_jenkinsfile_contract.py
```

Expected: pass.

### Task 3: Update Documentation

**Files:**
- Modify: `docs/ci/jenkins-pipeline.md`
- Modify: `README.md`

- [ ] **Step 1: Document SCM Pipeline usage**

Add a note that the repository includes `Jenkinsfile`, and a Jenkins job can use “Pipeline script from SCM” to load it directly.

- [ ] **Step 2: Keep the inline pipeline example**

Keep the existing inline example as a copyable fallback for Jenkins jobs that cannot load from SCM.

### Task 4: Verify

- [ ] **Step 1: Run focused Jenkinsfile tests**

```bash
pytest -q tests/unit/test_jenkinsfile_contract.py
```

- [ ] **Step 2: Run full tests**

```bash
pytest -q
```

- [ ] **Step 3: Check Jenkinsfile syntax-adjacent content**

Run:

```bash
python3 - <<'PY'
from pathlib import Path
content = Path("Jenkinsfile").read_text()
assert content.count("{") == content.count("}")
assert "pipeline {" in content
assert "post {" in content
PY
```

Expected: all commands exit `0`.
