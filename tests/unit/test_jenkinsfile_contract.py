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
        "output/runs/**/legacy/**/*.json",
        "output/runs/**/legacy/**/allure-results/**",
        "output/runs/**/allure-results/**",
        "output/runs/**/allure-report/**",
    ]:
        assert artifact in content
