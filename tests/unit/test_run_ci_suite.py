from __future__ import annotations

import subprocess
from pathlib import Path


def write_controller(path: Path, output_dir: Path) -> Path:
    path.write_text(
        f"paths:\n  output_dir: {output_dir}\n",
        encoding="utf-8",
    )
    return path


def test_run_ci_suite_invokes_standard_pipeline_with_explicit_run_id(
    monkeypatch,
    tmp_path: Path,
    capsys,
):
    from tools import run_ci_suite

    controller_path = write_controller(tmp_path / "controller.yaml", tmp_path / "out")
    calls = []

    def fake_run(command, *, check=False):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(run_ci_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_ci_suite.py",
            "--controller",
            str(controller_path),
            "--cluster",
            "cluster.yaml",
            "--scenarios",
            "scenarios.yaml",
            "--suite",
            "smoke",
            "--run-id",
            "jenkins-smoke-42",
        ],
    )

    exit_code = run_ci_suite.main()

    assert exit_code == 0
    assert calls == [
        [
            calls[0][0],
            "tools/run_suite_with_report.py",
            "--controller",
            str(controller_path),
            "--cluster",
            "cluster.yaml",
            "--scenarios",
            "scenarios.yaml",
            "--suite",
            "smoke",
            "--run-id",
            "jenkins-smoke-42",
        ],
        [
            calls[1][0],
            "tools/summarize_run.py",
            "--run-dir",
            str(tmp_path / "out" / "runs" / "jenkins-smoke-42"),
        ],
    ]
    output = capsys.readouterr().out
    assert "ci run id: jenkins-smoke-42" in output
    assert str(tmp_path / "out" / "runs" / "jenkins-smoke-42" / "phases.json") in output
    assert str(tmp_path / "out" / "runs" / "jenkins-smoke-42" / "run_summary.json") in output
    assert str(tmp_path / "out" / "runs" / "jenkins-smoke-42" / "allure-report") in output


def test_run_ci_suite_derives_run_id_from_build_tag(
    monkeypatch,
    tmp_path: Path,
):
    from tools import run_ci_suite

    controller_path = write_controller(tmp_path / "controller.yaml", tmp_path / "out")
    calls = []

    def fake_run(command, *, check=False):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(run_ci_suite.subprocess, "run", fake_run)
    monkeypatch.setenv("BUILD_TAG", "jenkins smoke #42")
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_ci_suite.py",
            "--controller",
            str(controller_path),
            "--suite",
            "ci-gate",
        ],
    )

    exit_code = run_ci_suite.main()

    assert exit_code == 0
    run_id = calls[0][calls[0].index("--run-id") + 1]
    assert run_id == "ci-ci-gate-jenkins-smoke-42"


def test_run_ci_suite_can_skip_summary(
    monkeypatch,
    tmp_path: Path,
):
    from tools import run_ci_suite

    controller_path = write_controller(tmp_path / "controller.yaml", tmp_path / "out")
    calls = []

    def fake_run(command, *, check=False):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(run_ci_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_ci_suite.py",
            "--controller",
            str(controller_path),
            "--suite",
            "smoke",
            "--run-id",
            "ci-no-summary",
            "--skip-summary",
        ],
    )

    assert run_ci_suite.main() == 0
    assert [command[1] for command in calls] == ["tools/run_suite_with_report.py"]


def test_run_ci_suite_propagates_pipeline_return_code(
    monkeypatch,
    tmp_path: Path,
):
    from tools import run_ci_suite

    controller_path = write_controller(tmp_path / "controller.yaml", tmp_path / "out")

    def fake_run(command, *, check=False):
        if command[1] == "tools/summarize_run.py":
            return subprocess.CompletedProcess(command, 1)
        return subprocess.CompletedProcess(command, 7)

    monkeypatch.setattr(run_ci_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_ci_suite.py",
            "--controller",
            str(controller_path),
            "--suite",
            "smoke",
            "--run-id",
            "ci-fail",
        ],
    )

    assert run_ci_suite.main() == 7


def test_run_ci_suite_ignores_summary_return_code(
    monkeypatch,
    tmp_path: Path,
):
    from tools import run_ci_suite

    controller_path = write_controller(tmp_path / "controller.yaml", tmp_path / "out")

    def fake_run(command, *, check=False):
        if command[1] == "tools/summarize_run.py":
            return subprocess.CompletedProcess(command, 1)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(run_ci_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_ci_suite.py",
            "--controller",
            str(controller_path),
            "--suite",
            "smoke",
            "--run-id",
            "ci-summary-fail",
        ],
    )

    assert run_ci_suite.main() == 0
