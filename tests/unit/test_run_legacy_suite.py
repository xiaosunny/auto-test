from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest


def test_run_legacy_suite_invokes_legacy_runner_with_json_output_dir(
    monkeypatch,
    tmp_path: Path,
):
    from tools import run_legacy_suite

    project_root = tmp_path / "project"
    legacy_root = project_root / "legacy" / "dingofs_integration_test"
    legacy_root.mkdir(parents=True)
    (legacy_root / "run_tests.py").write_text("# legacy runner\n", encoding="utf-8")
    calls = []

    def fake_run(command, *, cwd, check=False):
        calls.append((command, cwd, check))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(run_legacy_suite, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(run_legacy_suite, "LEGACY_ROOT", legacy_root)
    monkeypatch.setattr(run_legacy_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_legacy_suite.py",
            "client",
            "--env",
            "env_40_dingofs",
            "--run-level",
            "smoke",
            "--check",
            "--run-id",
            "legacy-client-smoke",
        ],
    )

    exit_code = run_legacy_suite.main()

    output_dir = project_root / "output" / "runs" / "legacy-client-smoke" / "legacy" / "client"
    assert exit_code == 0
    assert calls == [
        (
            [
                calls[0][0][0],
                "run_tests.py",
                "client",
                "--env",
                "env_40_dingofs",
                "--run-level",
                "smoke",
                "--check",
                "--run-id",
                "legacy-client-smoke",
                "--json-output-dir",
                str(output_dir),
                "--report-dir",
                str(output_dir / "allure-results"),
            ],
            legacy_root,
            False,
        )
    ]


def test_run_legacy_suite_returns_subprocess_failure_code(
    monkeypatch,
    tmp_path: Path,
):
    from tools import run_legacy_suite

    project_root = tmp_path / "project"
    legacy_root = project_root / "legacy" / "dingofs_integration_test"
    legacy_root.mkdir(parents=True)
    (legacy_root / "run_tests.py").write_text("# legacy runner\n", encoding="utf-8")

    def fake_run(command, *, cwd, check=False):
        return subprocess.CompletedProcess(command, 23)

    monkeypatch.setattr(run_legacy_suite, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(run_legacy_suite, "LEGACY_ROOT", legacy_root)
    monkeypatch.setattr(run_legacy_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_legacy_suite.py",
            "quota",
            "--run-id",
            "legacy-quota-failure",
        ],
    )

    assert run_legacy_suite.main() == 23


@pytest.mark.parametrize("run_id", ["../escape", "/tmp/escape"])
def test_run_legacy_suite_rejects_unsafe_run_id_before_subprocess(
    monkeypatch,
    tmp_path: Path,
    run_id: str,
):
    from tools import run_legacy_suite

    project_root = tmp_path / "project"
    legacy_root = project_root / "legacy" / "dingofs_integration_test"
    legacy_root.mkdir(parents=True)
    (legacy_root / "run_tests.py").write_text("# legacy runner\n", encoding="utf-8")
    calls = []

    def fake_run(command, *, cwd, check=False):
        calls.append(command)
        raise AssertionError("subprocess must not run for unsafe run id")

    monkeypatch.setattr(run_legacy_suite, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(run_legacy_suite, "LEGACY_ROOT", legacy_root)
    monkeypatch.setattr(run_legacy_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_legacy_suite.py",
            "client",
            "--run-id",
            run_id,
        ],
    )

    with pytest.raises(SystemExit) as exc:
        run_legacy_suite.main()

    assert exc.value.code == 2
    assert calls == []


@pytest.mark.parametrize("report_dir", ["../outside", "/tmp/allure"])
def test_run_legacy_suite_rejects_unsafe_report_dir_before_subprocess(
    monkeypatch,
    tmp_path: Path,
    report_dir: str,
):
    from tools import run_legacy_suite

    project_root = tmp_path / "project"
    legacy_root = project_root / "legacy" / "dingofs_integration_test"
    legacy_root.mkdir(parents=True)
    (legacy_root / "run_tests.py").write_text("# legacy runner\n", encoding="utf-8")
    calls = []

    def fake_run(command, *, cwd, check=False):
        calls.append(command)
        raise AssertionError("subprocess must not run for unsafe report dir")

    monkeypatch.setattr(run_legacy_suite, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(run_legacy_suite, "LEGACY_ROOT", legacy_root)
    monkeypatch.setattr(run_legacy_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_legacy_suite.py",
            "client",
            "--run-id",
            "legacy-safe",
            "--report-dir",
            report_dir,
        ],
    )

    with pytest.raises(SystemExit) as exc:
        run_legacy_suite.main()

    assert exc.value.code == 2
    assert calls == []


def test_run_legacy_suite_allows_safe_custom_relative_report_dir(
    monkeypatch,
    tmp_path: Path,
):
    from tools import run_legacy_suite

    project_root = tmp_path / "project"
    legacy_root = project_root / "legacy" / "dingofs_integration_test"
    legacy_root.mkdir(parents=True)
    (legacy_root / "run_tests.py").write_text("# legacy runner\n", encoding="utf-8")
    calls = []

    def fake_run(command, *, cwd, check=False):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(run_legacy_suite, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(run_legacy_suite, "LEGACY_ROOT", legacy_root)
    monkeypatch.setattr(run_legacy_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_legacy_suite.py",
            "client",
            "--run-id",
            "legacy-custom-report",
            "--report-dir",
            "nested/allure-results",
        ],
    )

    assert run_legacy_suite.main() == 0

    output_dir = (
        project_root / "output" / "runs" / "legacy-custom-report" / "legacy" / "client"
    )
    report_dir = calls[0][calls[0].index("--report-dir") + 1]
    assert report_dir == str(output_dir / "nested" / "allure-results")


def test_run_legacy_suite_writes_fixed_fallback_artifacts_when_missing(
    monkeypatch,
    tmp_path: Path,
):
    from tools import run_legacy_suite

    project_root = tmp_path / "project"
    legacy_root = project_root / "legacy" / "dingofs_integration_test"
    legacy_root.mkdir(parents=True)
    (legacy_root / "run_tests.py").write_text("# legacy runner\n", encoding="utf-8")

    def fake_run(command, *, cwd, check=False):
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(run_legacy_suite, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(run_legacy_suite, "LEGACY_ROOT", legacy_root)
    monkeypatch.setattr(run_legacy_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_legacy_suite.py",
            "client",
            "--env",
            "env_40_dingofs",
            "--case",
            "smoke",
            "--run-level",
            "smoke",
            "--run-id",
            "legacy-fallback",
        ],
    )

    assert run_legacy_suite.main() == 0

    output_dir = project_root / "output" / "runs" / "legacy-fallback" / "legacy" / "client"
    summary = json.loads((output_dir / "legacy_summary.json").read_text(encoding="utf-8"))
    assert summary == {
        "run_id": "legacy-fallback",
        "module": "client",
        "env": "env_40_dingofs",
        "case_filter": "smoke",
        "run_level": "smoke",
        "status": "passed",
        "total": 0,
        "passed": 0,
        "failed": 0,
        "skipped": 0,
        "duration_seconds": 0.0,
        "cases": [],
        "artifacts": {
            "failures": "failures.json",
            "command_history": "command_history.json",
            "allure_results": "allure-results",
        },
    }
    assert json.loads((output_dir / "failures.json").read_text(encoding="utf-8")) == []
    assert json.loads((output_dir / "command_history.json").read_text(encoding="utf-8")) == []


def test_run_legacy_suite_forwards_and_records_skip_setup_cleanup(
    monkeypatch,
    tmp_path: Path,
):
    from tools import run_legacy_suite

    project_root = tmp_path / "project"
    legacy_root = project_root / "legacy" / "dingofs_integration_test"
    legacy_root.mkdir(parents=True)
    (legacy_root / "run_tests.py").write_text("# legacy runner\n", encoding="utf-8")
    calls = []

    def fake_run(command, *, cwd, check=False):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(run_legacy_suite, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(run_legacy_suite, "LEGACY_ROOT", legacy_root)
    monkeypatch.setattr(run_legacy_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_legacy_suite.py",
            "quota",
            "--run-id",
            "legacy-skip-flags",
            "--skip-setup",
            "--skip-cleanup",
        ],
    )

    assert run_legacy_suite.main() == 0

    assert "--skip-setup" in calls[0]
    assert "--skip-cleanup" in calls[0]
    output_dir = project_root / "output" / "runs" / "legacy-skip-flags" / "legacy" / "quota"
    legacy_args = json.loads((output_dir / "legacy_args.json").read_text(encoding="utf-8"))
    assert legacy_args["args"]["skip_setup"] is True
    assert legacy_args["args"]["skip_cleanup"] is True
