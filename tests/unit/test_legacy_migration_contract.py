from __future__ import annotations

from pathlib import Path


def test_legacy_runtime_artifacts_are_ignored():
    content = Path(".gitignore").read_text(encoding="utf-8")

    for pattern in [
        "legacy/dingofs_integration_test/log/",
        "legacy/dingofs_integration_test/allure-results/",
        "legacy/dingofs_integration_test/allure-report/",
        "legacy/dingofs_integration_test/.pytest_cache/",
        "legacy/dingofs_integration_test/**/__pycache__/",
        "legacy/dingofs_integration_test/**/*.pyc",
    ]:
        assert pattern in content


def test_legacy_dependencies_are_declared():
    content = Path("pyproject.toml").read_text(encoding="utf-8")

    assert '"requests>=2.28.0"' in content
    assert '"pytest-rerunfailures>=10.0"' in content


def test_readme_documents_legacy_runner():
    content = Path("README.md").read_text(encoding="utf-8")

    assert "tools/run_legacy_suite.py" in content
    assert "legacy/dingofs_integration_test" in content
    assert "output/runs/<run_id>/legacy/<module>/" in content


def test_legacy_quota_pytest_modules_require_explicit_opt_in():
    for path in [
        Path("legacy/dingofs_integration_test/tests/test_quota.py"),
        Path("legacy/dingofs_integration_test/tests/test_quota_pytest.py"),
    ]:
        content = path.read_text(encoding="utf-8")
        assert "RUN_LEGACY_QUOTA_PYTEST" in content
        assert "allow_module_level=True" in content
