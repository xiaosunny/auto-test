from __future__ import annotations

import json
import subprocess
from pathlib import Path


def write_json(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def test_run_suite_with_report_runs_validate_config_before_precheck_and_writes_phases(
    monkeypatch,
    tmp_path: Path,
):
    from tools import run_suite_with_report

    controller_path = write_json(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    commands = []

    def fake_run(command, *, check=False):
        commands.append(command)
        if command[1] == "tools/validate_config.py":
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/precheck_env.py":
            precheck_path = Path(command[command.index("--json-output") + 1])
            write_json(precheck_path, {"status": "passed", "checks": []})
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/run_matrix.py":
            run_id = command[command.index("--run-id") + 1]
            write_json(
                tmp_path / "out" / "runs" / run_id / "run_summary.json",
                {
                    "run_id": run_id,
                    "suite": "smoke",
                    "status": "passed",
                    "counts": {"scenarios": 2, "cases": 0, "failed": 0},
                    "failures": [],
                },
            )
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/generate_allure_report.py":
            report_dir = tmp_path / "out" / "runs" / "real-smoke" / "allure-report"
            report_dir.mkdir(parents=True, exist_ok=True)
            (report_dir / "index.html").write_text("<html></html>", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0)
        raise AssertionError(command)

    monkeypatch.setattr(run_suite_with_report.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_suite_with_report.py",
            "--controller",
            str(controller_path),
            "--cluster",
            "cluster.yaml",
            "--scenarios",
            "scenarios.yaml",
            "--suite",
            "smoke",
            "--run-id",
            "real-smoke",
        ],
    )

    exit_code = run_suite_with_report.main()

    assert exit_code == 0
    assert [command[1] for command in commands] == [
        "tools/validate_config.py",
        "tools/precheck_env.py",
        "tools/run_matrix.py",
        "tools/run_matrix.py",
        "tools/generate_allure_report.py",
    ]
    assert commands[0] == [
        commands[0][0],
        "tools/validate_config.py",
        "--controller",
        str(controller_path),
        "--cluster",
        "cluster.yaml",
        "--scenarios",
        "scenarios.yaml",
    ]
    phases = json.loads(
        (tmp_path / "out" / "runs" / "real-smoke" / "phases.json").read_text(
            encoding="utf-8"
        )
    )
    assert [phase["name"] for phase in phases["phases"]] == [
        "validate-config",
        "precheck",
        "suite",
        "health-only",
        "allure-report",
    ]


def test_run_suite_with_report_stops_when_validate_config_fails(
    monkeypatch,
    tmp_path: Path,
    capsys,
):
    from tools import run_suite_with_report

    controller_path = write_json(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    commands = []

    def fake_run(command, *, check=False):
        commands.append(command)
        if command[1] == "tools/validate_config.py":
            return subprocess.CompletedProcess(command, 1)
        if command[1] in {
            "tools/precheck_env.py",
            "tools/run_matrix.py",
            "tools/generate_allure_report.py",
        }:
            raise AssertionError(command)
        raise AssertionError(command)

    monkeypatch.setattr(run_suite_with_report.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_suite_with_report.py",
            "--controller",
            str(controller_path),
            "--cluster",
            "cluster.yaml",
            "--scenarios",
            "scenarios.yaml",
            "--suite",
            "smoke",
            "--run-id",
            "real-validate-fail",
        ],
    )

    exit_code = run_suite_with_report.main()

    assert exit_code == 1
    assert [command[1] for command in commands] == ["tools/validate_config.py"]
    run_dir = tmp_path / "out" / "runs" / "real-validate-fail"
    phases = json.loads((run_dir / "phases.json").read_text(encoding="utf-8"))
    assert phases == {
        "run_id": "real-validate-fail",
        "status": "failed",
        "phases": [
            {
                "name": "validate-config",
                "status": "failed",
                "returncode": 1,
                "command": commands[0],
                "artifact": "",
            }
        ],
    }
    assert "validate-config status: failed" in capsys.readouterr().out


def test_run_suite_with_report_runs_precheck_before_suite_and_writes_phases(
    monkeypatch,
    tmp_path: Path,
):
    from tools import run_suite_with_report

    controller_path = write_json(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    commands = []

    def fake_run(command, *, check=False):
        commands.append(command)
        if command[1] == "tools/validate_config.py":
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/precheck_env.py":
            precheck_path = Path(command[command.index("--json-output") + 1])
            write_json(precheck_path, {"status": "passed", "checks": []})
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/run_matrix.py" and "--health-only" not in command:
            write_json(
                tmp_path / "out" / "runs" / "real-smoke" / "run_summary.json",
                {
                    "run_id": "real-smoke",
                    "suite": "smoke",
                    "status": "passed",
                    "counts": {"scenarios": 2, "cases": 7, "failed": 0},
                    "failures": [],
                },
            )
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/run_matrix.py" and "--health-only" in command:
            write_json(
                tmp_path / "out" / "runs" / "real-smoke-health-only" / "run_summary.json",
                {
                    "run_id": "real-smoke-health-only",
                    "suite": "smoke",
                    "status": "passed",
                    "counts": {"scenarios": 2, "cases": 0, "failed": 0},
                    "failures": [],
                },
            )
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/generate_allure_report.py":
            report_dir = tmp_path / "out" / "runs" / "real-smoke" / "allure-report"
            report_dir.mkdir(parents=True, exist_ok=True)
            (report_dir / "index.html").write_text("<html></html>", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0)
        raise AssertionError(command)

    monkeypatch.setattr(run_suite_with_report.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_suite_with_report.py",
            "--controller",
            str(controller_path),
            "--cluster",
            "cluster.yaml",
            "--scenarios",
            "scenarios.yaml",
            "--suite",
            "smoke",
            "--run-id",
            "real-smoke",
        ],
    )

    exit_code = run_suite_with_report.main()

    assert exit_code == 0
    assert [command[1] for command in commands] == [
        "tools/validate_config.py",
        "tools/precheck_env.py",
        "tools/run_matrix.py",
        "tools/run_matrix.py",
        "tools/generate_allure_report.py",
    ]
    run_dir = tmp_path / "out" / "runs" / "real-smoke"
    assert commands[1][-2:] == ["--json-output", str(run_dir / "precheck.json")]
    phases = json.loads((run_dir / "phases.json").read_text(encoding="utf-8"))
    assert [phase["name"] for phase in phases["phases"]] == [
        "validate-config",
        "precheck",
        "suite",
        "health-only",
        "allure-report",
    ]
    assert [phase["status"] for phase in phases["phases"]] == [
        "passed",
        "passed",
        "passed",
        "passed",
        "passed",
    ]
    assert phases["phases"][1]["artifact"] == str(run_dir / "precheck.json")
    assert phases["phases"][4]["artifact"] == str(run_dir / "allure-report")


def test_run_suite_with_report_stops_when_precheck_fails(
    monkeypatch,
    tmp_path: Path,
    capsys,
):
    from tools import run_suite_with_report

    controller_path = write_json(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    commands = []

    def fake_run(command, *, check=False):
        commands.append(command)
        if command[1] == "tools/validate_config.py":
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/precheck_env.py":
            precheck_path = Path(command[command.index("--json-output") + 1])
            write_json(
                precheck_path,
                {
                    "status": "failed",
                    "checks": [
                        {
                            "name": "ssh connectivity",
                            "status": "failed",
                            "message": "10.0.0.1 denied",
                        }
                    ],
                },
            )
            return subprocess.CompletedProcess(command, 1)
        if command[1] == "tools/run_matrix.py":
            write_json(
                tmp_path / "out" / "runs" / "real-precheck-fail" / "run_summary.json",
                {
                    "run_id": "real-precheck-fail",
                    "suite": "smoke",
                    "status": "passed",
                    "counts": {"scenarios": 2, "cases": 7, "failed": 0},
                    "failures": [],
                },
            )
            return subprocess.CompletedProcess(command, 0)
        raise AssertionError(command)

    monkeypatch.setattr(run_suite_with_report.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_suite_with_report.py",
            "--controller",
            str(controller_path),
            "--cluster",
            "cluster.yaml",
            "--scenarios",
            "scenarios.yaml",
            "--suite",
            "smoke",
            "--run-id",
            "real-precheck-fail",
            "--skip-health-only",
            "--skip-report",
        ],
    )

    exit_code = run_suite_with_report.main()

    assert exit_code == 1
    assert [command[1] for command in commands] == [
        "tools/validate_config.py",
        "tools/precheck_env.py",
    ]
    run_dir = tmp_path / "out" / "runs" / "real-precheck-fail"
    phases = json.loads((run_dir / "phases.json").read_text(encoding="utf-8"))
    assert phases["status"] == "failed"
    assert phases["phases"] == [
        {
            "name": "validate-config",
            "status": "passed",
            "returncode": 0,
            "command": commands[0],
            "artifact": "",
        },
        {
            "name": "precheck",
            "status": "failed",
            "returncode": 1,
            "command": commands[1],
            "artifact": str(run_dir / "precheck.json"),
        }
    ]
    output = capsys.readouterr().out
    assert "precheck status: failed" in output


def test_run_suite_with_report_runs_suite_health_and_report(
    monkeypatch,
    tmp_path: Path,
    capsys,
):
    from tools import run_suite_with_report

    controller_path = write_json(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    commands = []

    def fake_run(command, *, check=False):
        commands.append(command)
        if command[1] == "tools/validate_config.py":
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/precheck_env.py":
            precheck_path = Path(command[command.index("--json-output") + 1])
            write_json(precheck_path, {"status": "passed", "checks": []})
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/run_matrix.py" and "--health-only" not in command:
            write_json(
                tmp_path / "out" / "runs" / "real-smoke" / "run_summary.json",
                {
                    "run_id": "real-smoke",
                    "suite": "smoke",
                    "status": "passed",
                    "counts": {"scenarios": 2, "cases": 7, "failed": 0},
                    "failures": [],
                },
            )
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/run_matrix.py" and "--health-only" in command:
            write_json(
                tmp_path / "out" / "runs" / "real-smoke-health-only" / "run_summary.json",
                {
                    "run_id": "real-smoke-health-only",
                    "suite": "smoke",
                    "status": "passed",
                    "counts": {"scenarios": 2, "cases": 0, "failed": 0},
                    "failures": [],
                },
            )
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/generate_allure_report.py":
            report_dir = tmp_path / "out" / "runs" / "real-smoke" / "allure-report"
            report_dir.mkdir(parents=True, exist_ok=True)
            (report_dir / "index.html").write_text("<html></html>", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0)
        raise AssertionError(command)

    monkeypatch.setattr(run_suite_with_report.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_suite_with_report.py",
            "--controller",
            str(controller_path),
            "--cluster",
            "cluster.yaml",
            "--scenarios",
            "scenarios.yaml",
            "--suite",
            "smoke",
            "--run-id",
            "real-smoke",
        ],
    )

    exit_code = run_suite_with_report.main()

    assert exit_code == 0
    assert [command[1] for command in commands] == [
        "tools/validate_config.py",
        "tools/precheck_env.py",
        "tools/run_matrix.py",
        "tools/run_matrix.py",
        "tools/generate_allure_report.py",
    ]
    assert "--health-only" not in commands[2]
    assert "--health-only" in commands[3]
    assert commands[4][-2:] == ["--run-id", "real-smoke"]
    output = capsys.readouterr().out
    assert "validate-config status: passed" in output
    assert "precheck status: passed" in output
    assert "suite status: passed" in output
    assert "health-only status: passed" in output
    assert str(tmp_path / "out" / "runs" / "real-smoke" / "allure-report") in output


def test_run_suite_with_report_still_runs_health_and_report_when_suite_fails(
    monkeypatch,
    tmp_path: Path,
):
    from tools import run_suite_with_report

    controller_path = write_json(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    commands = []

    def fake_run(command, *, check=False):
        commands.append(command)
        if command[1] == "tools/validate_config.py":
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/precheck_env.py":
            precheck_path = Path(command[command.index("--json-output") + 1])
            write_json(precheck_path, {"status": "passed", "checks": []})
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/run_matrix.py" and "--health-only" not in command:
            write_json(
                tmp_path / "out" / "runs" / "real-core" / "run_summary.json",
                {
                    "run_id": "real-core",
                    "suite": "core",
                    "status": "failed",
                    "counts": {"scenarios": 4, "cases": 11, "failed": 1},
                    "failures": [{"scenario": "remote-read-cache", "error": "failed"}],
                },
            )
            return subprocess.CompletedProcess(command, 1)
        if command[1] == "tools/run_matrix.py" and "--health-only" in command:
            write_json(
                tmp_path / "out" / "runs" / "real-core-health-only" / "run_summary.json",
                {
                    "run_id": "real-core-health-only",
                    "suite": "core",
                    "status": "passed",
                    "counts": {"scenarios": 4, "cases": 0, "failed": 0},
                    "failures": [],
                },
            )
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/generate_allure_report.py":
            report_dir = tmp_path / "out" / "runs" / "real-core" / "allure-report"
            report_dir.mkdir(parents=True, exist_ok=True)
            (report_dir / "index.html").write_text("<html></html>", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0)
        raise AssertionError(command)

    monkeypatch.setattr(run_suite_with_report.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_suite_with_report.py",
            "--controller",
            str(controller_path),
            "--suite",
            "core",
            "--run-id",
            "real-core",
        ],
    )

    exit_code = run_suite_with_report.main()

    assert exit_code == 1
    assert len(commands) == 5
    assert commands[0][1] == "tools/validate_config.py"
    assert commands[1][1] == "tools/precheck_env.py"
    assert "--health-only" in commands[3]
    assert commands[4][1] == "tools/generate_allure_report.py"


def test_run_suite_with_report_returns_failed_when_report_generation_fails(
    monkeypatch,
    tmp_path: Path,
):
    from tools import run_suite_with_report

    controller_path = write_json(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )

    def fake_run(command, *, check=False):
        if command[1] == "tools/validate_config.py":
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/precheck_env.py":
            precheck_path = Path(command[command.index("--json-output") + 1])
            write_json(precheck_path, {"status": "passed", "checks": []})
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/run_matrix.py":
            run_id = command[command.index("--run-id") + 1]
            write_json(
                tmp_path / "out" / "runs" / run_id / "run_summary.json",
                {
                    "run_id": run_id,
                    "suite": "smoke",
                    "status": "passed",
                    "counts": {"scenarios": 2, "cases": 0, "failed": 0},
                    "failures": [],
                },
            )
            return subprocess.CompletedProcess(command, 0)
        if command[1] == "tools/generate_allure_report.py":
            return subprocess.CompletedProcess(command, 1)
        raise AssertionError(command)

    monkeypatch.setattr(run_suite_with_report.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_suite_with_report.py",
            "--controller",
            str(controller_path),
            "--suite",
            "smoke",
            "--run-id",
            "real-report-fail",
        ],
    )

    exit_code = run_suite_with_report.main()

    assert exit_code == 1
