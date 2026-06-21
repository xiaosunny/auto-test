from __future__ import annotations

import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from src.test_runner.json_reporter import (
    write_suite_json_report,
    write_validation_json_report,
)
from src.test_runner.models import StepResult, SuiteResult, TestResult as LegacyTestResult


class Issue:
    def __init__(self, severity: str, case_path: str, message: str):
        self.severity = severity
        self.case_path = case_path
        self.message = message

    def format(self):
        return f"{self.severity}: {self.case_path}: {self.message}"


class ValidationSummary:
    total_cases = 2
    errors = [Issue("error", "case-a.yaml", "bad step")]
    warnings = [Issue("warning", "case-b.yaml", "unknown verify")]
    issues = errors + warnings
    success = False


def test_write_suite_json_report(tmp_path):
    step = StepResult(
        step_index=1,
        step_name="mount_client",
        desc="mount",
        success=False,
        message="mount failed",
        command="dingo fs mount",
        output="stdout text",
        duration=1.25,
        command_history=[
            {
                "command": "dingo fs mount",
                "stdout": "stdout text",
                "stderr": "stderr text",
                "returncode": 1,
            }
        ],
    )
    case = LegacyTestResult(
        case_name="smoke_mount",
        case_path="testcases/client_test_cases/smoke/mount_basic.yaml",
        success=False,
        step_results=[step],
        error_message="Step 1 failed",
        start_time=datetime(2026, 5, 28, 1, 2, 3),
        end_time=datetime(2026, 5, 28, 1, 2, 5),
        duration=2.0,
    )
    suite = SuiteResult(
        env_name="env_40_dingofs",
        total_cases=1,
        passed=0,
        failed=1,
        skipped=0,
        results=[case],
        duration=2.0,
    )

    write_suite_json_report(
        output_dir=tmp_path,
        run_id="legacy-client-smoke",
        module="client",
        env_name="env_40_dingofs",
        case_filter=None,
        run_level="smoke",
        suite_result=suite,
    )

    summary = json.loads((tmp_path / "legacy_summary.json").read_text())
    failures = json.loads((tmp_path / "failures.json").read_text())
    history = json.loads((tmp_path / "command_history.json").read_text())

    assert summary["run_id"] == "legacy-client-smoke"
    assert summary["module"] == "client"
    assert summary["env"] == "env_40_dingofs"
    assert summary["case_filter"] is None
    assert summary["run_level"] == "smoke"
    assert summary["status"] == "failed"
    assert summary["total"] == 1
    assert summary["passed"] == 0
    assert summary["failed"] == 1
    assert summary["skipped"] == 0
    assert summary["duration_seconds"] == 2.0
    assert summary["artifacts"]["failures"] == "failures.json"
    assert summary["artifacts"]["command_history"] == "command_history.json"
    assert summary["cases"][0]["failed_step"] == "mount_client"
    assert failures[0]["case_name"] == "smoke_mount"
    assert failures[0]["failed_step"] == "mount_client"
    assert failures[0]["command"] == "dingo fs mount"
    assert failures[0]["message"] == "Step 1 failed"
    assert history[0]["module"] == "client"
    assert history[0]["case_name"] == "smoke_mount"
    assert history[0]["step_name"] == "mount_client"
    assert history[0]["command"] == "dingo fs mount"
    assert history[0]["returncode"] == 1


def test_write_validation_json_report(tmp_path):
    write_validation_json_report(
        output_dir=tmp_path,
        run_id="legacy-check-client",
        module="client",
        env_name="env_40_dingofs",
        case_filter=None,
        run_level="smoke",
        validation_summary=ValidationSummary(),
    )

    summary = json.loads((tmp_path / "legacy_summary.json").read_text())
    failures = json.loads((tmp_path / "failures.json").read_text())
    history = json.loads((tmp_path / "command_history.json").read_text())

    assert summary["status"] == "failed"
    assert summary["total"] == 2
    assert summary["failed"] == 2
    assert summary["cases"] == []
    assert summary["artifacts"]["failures"] == "failures.json"
    assert summary["artifacts"]["command_history"] == "command_history.json"
    assert failures[0]["case_path"] == "case-a.yaml"
    assert failures[0]["severity"] == "error"
    assert failures[0]["error"] == "bad step"
    assert history == []
