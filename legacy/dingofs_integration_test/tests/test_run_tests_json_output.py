from __future__ import annotations

import json
import sys
from types import SimpleNamespace


def test_check_mode_writes_json_report(monkeypatch, tmp_path):
    import run_tests

    class Executor:
        cleanup_on_failure = False

        def __init__(self, env):
            self.env = env

        def get_testcase_dir(self):
            return "testcases/client_test_cases"

        def validate_cases(self, case_paths, strict_verify=False):
            return SimpleNamespace(
                total_cases=1,
                errors=[],
                warnings=[],
                issues=[],
                success=True,
            )

    monkeypatch.setitem(run_tests.MODULE_EXECUTORS, "client", Executor)
    monkeypatch.setattr(run_tests, "parse_environment", lambda env_name: object())
    monkeypatch.setattr(
        run_tests.CaseDiscovery,
        "discover_cases",
        lambda testcase_dir, case_filter=None, run_level=None: ["case.yaml"],
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_tests.py",
            "client",
            "--env",
            "env_40_dingofs",
            "--run-level",
            "smoke",
            "--check",
            "--run-id",
            "legacy-check",
            "--json-output-dir",
            str(tmp_path),
        ],
    )

    try:
        run_tests.main()
    except SystemExit as exc:
        assert exc.code == 0

    summary = json.loads((tmp_path / "legacy_summary.json").read_text())
    assert summary["run_id"] == "legacy-check"
    assert summary["module"] == "client"
    assert summary["status"] == "passed"


def test_suite_mode_writes_json_report(monkeypatch, tmp_path):
    import run_tests

    class Executor:
        cleanup_on_failure = False

        def __init__(self, env):
            self.env = env

    class Suite:
        def __init__(self, env_name, executor, report_dir):
            self.env_name = env_name
            self.executor = executor
            self.report_dir = report_dir

        def run_all(self, case_filter=None, dry_run=False, run_level=None):
            return SimpleNamespace(
                env_name="env_40_dingofs",
                total_cases=0,
                passed=0,
                failed=0,
                skipped=0,
                results=[],
                duration=0.0,
            )

    monkeypatch.setitem(run_tests.MODULE_EXECUTORS, "client", Executor)
    monkeypatch.setattr(run_tests, "parse_environment", lambda env_name: object())
    monkeypatch.setattr(run_tests, "TestSuite", Suite)
    monkeypatch.setattr(run_tests, "configure_suite_lifecycle", lambda *args, **kwargs: None)
    monkeypatch.setattr(run_tests.os.path, "exists", lambda path: False)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_tests.py",
            "client",
            "--env",
            "env_40_dingofs",
            "--run-level",
            "smoke",
            "--run-id",
            "legacy-suite",
            "--json-output-dir",
            str(tmp_path),
        ],
    )

    try:
        run_tests.main()
    except SystemExit as exc:
        assert exc.code == 0

    summary = json.loads((tmp_path / "legacy_summary.json").read_text())
    assert summary["run_id"] == "legacy-suite"
    assert summary["module"] == "client"
