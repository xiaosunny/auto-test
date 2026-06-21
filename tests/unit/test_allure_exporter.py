from __future__ import annotations

import json
from pathlib import Path

from framework.report.allure_exporter import export_run_to_allure
from tools.export_allure import main as export_allure_main


def write_json(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def write_text(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def result_by_parameter(results_dir: Path, parameter_name: str) -> dict[str, dict]:
    results = {}
    for path in results_dir.glob("*-result.json"):
        result = json.loads(path.read_text(encoding="utf-8"))
        parameters = {
            item["name"]: item["value"] for item in result.get("parameters", [])
        }
        if parameter_name in parameters:
            results[parameters[parameter_name]] = result
    return results


def labels(result: dict) -> dict[str, str]:
    return {item["name"]: item["value"] for item in result.get("labels", [])}


def test_export_run_summary_to_allure_results(tmp_path: Path):
    run_dir = tmp_path / "output" / "runs" / "real-smoke"
    scenario_dir = run_dir / "scenarios" / "remote-read-cache"
    passed_result = write_json(
        scenario_dir / "cases" / "read_cache_hit.result.json",
        {"status": "passed", "steps": [{"name": "read", "action": "file.read"}]},
    )
    passed_lifecycle = write_json(
        scenario_dir / "cases" / "read_cache_hit.lifecycle.json",
        {"operations": [{"name": "mount_client", "status": "passed"}]},
    )
    failed_result = write_json(
        scenario_dir / "cases" / "write_fill.result.json",
        {"status": "failed", "failed_step": "read_after_write"},
    )
    allowed_result = write_json(
        scenario_dir / "cases" / "known_gap.result.json",
        {"status": "allowed_failure", "allowed_failure_reason": "known gap"},
    )
    scenario_summary_path = write_json(
        scenario_dir / "summary.json",
        {
            "run_id": "real-smoke",
            "scenario": "remote-read-cache",
            "status": "failed",
            "counts": {"total": 3, "passed": 1, "failed": 1, "allowed_failure": 1},
            "duration_seconds": 12.3,
            "cases": [
                {
                    "case_path": "testcases/remote_cache/read_cache_hit.yaml",
                    "status": "passed",
                    "result_path": str(passed_result),
                    "lifecycle_path": str(passed_lifecycle),
                    "error": "",
                    "allowed_failure_reason": "",
                },
                {
                    "case_path": "testcases/remote_cache/write_fill.yaml",
                    "status": "failed",
                    "result_path": str(failed_result),
                    "lifecycle_path": "",
                    "error": "RuntimeError: cache miss",
                    "allowed_failure_reason": "",
                },
                {
                    "case_path": "testcases/shared_fs_semantics/known_gap.yaml",
                    "status": "allowed_failure",
                    "result_path": str(allowed_result),
                    "lifecycle_path": "",
                    "error": "",
                    "allowed_failure_reason": "known environment gap",
                },
            ],
            "health": {
                "preflight": {"status": "clean", "issues": []},
                "postflight": {"status": "clean", "issues": []},
            },
        },
    )
    write_json(
        run_dir / "run_summary.json",
        {
            "run_id": "real-smoke",
            "suite": "smoke",
            "status": "failed",
            "counts": {"scenarios": 1, "cases": 3, "passed": 1, "failed": 1},
            "duration_seconds": 12.3,
            "scenarios": [
                {
                    "name": "remote-read-cache",
                    "status": "failed",
                    "summary_path": str(scenario_summary_path),
                }
            ],
            "failures": [],
        },
    )

    results_dir = export_run_to_allure(run_dir)

    assert results_dir == run_dir / "allure-results"
    by_case = result_by_parameter(results_dir, "case_path")
    assert by_case["testcases/remote_cache/read_cache_hit.yaml"]["status"] == "passed"
    assert by_case["testcases/remote_cache/write_fill.yaml"]["status"] == "failed"
    assert by_case["testcases/shared_fs_semantics/known_gap.yaml"]["status"] == "skipped"
    assert (
        by_case["testcases/remote_cache/write_fill.yaml"]["statusDetails"]["message"]
        == "RuntimeError: cache miss"
    )
    assert (
        by_case["testcases/shared_fs_semantics/known_gap.yaml"]["statusDetails"]["message"]
        == "known environment gap"
    )
    assert labels(by_case["testcases/remote_cache/read_cache_hit.yaml"]) == {
        "epic": "DingoFS Cache Integration",
        "feature": "smoke",
        "story": "remote-read-cache",
        "parentSuite": "real-smoke",
        "suite": "smoke",
        "subSuite": "remote-read-cache",
        "framework": "dingofs-cache-it",
        "language": "python",
    }
    attachment_names = {
        attachment["name"]
        for attachment in by_case[
            "testcases/remote_cache/read_cache_hit.yaml"
        ]["attachments"]
    }
    assert attachment_names == {
        "case result",
        "case lifecycle",
        "scenario summary",
        "run summary",
    }
    assert (results_dir / "environment.properties").exists()
    assert (results_dir / "executor.json").exists()


def test_export_health_only_summary_as_allure_test(tmp_path: Path):
    run_dir = tmp_path / "output" / "runs" / "health-run"
    scenario_dir = run_dir / "scenarios" / "remote-read-cache"
    scenario_summary_path = write_json(
        scenario_dir / "summary.json",
        {
            "run_id": "health-run",
            "scenario": "remote-read-cache",
            "status": "failed",
            "counts": {"total": 0, "passed": 0, "failed": 0, "allowed_failure": 0},
            "duration_seconds": 1.2,
            "cases": [],
            "health": {
                "health_only": {
                    "status": "dirty",
                    "issues": ["process still running: dingo-cache 1234"],
                }
            },
        },
    )
    write_json(
        run_dir / "run_summary.json",
        {
            "run_id": "health-run",
            "suite": "smoke",
            "status": "failed",
            "counts": {"scenarios": 1, "cases": 0},
            "duration_seconds": 1.2,
            "scenarios": [
                {
                    "name": "remote-read-cache",
                    "status": "failed",
                    "summary_path": str(scenario_summary_path),
                }
            ],
            "failures": [],
        },
    )

    results_dir = export_run_to_allure(run_dir)

    by_health = result_by_parameter(results_dir, "check")
    health_result = by_health["health"]
    assert health_result["name"] == "health check"
    assert health_result["status"] == "failed"
    assert (
        health_result["statusDetails"]["message"]
        == "health_only: process still running: dingo-cache 1234"
    )
    assert labels(health_result)["story"] == "remote-read-cache"


def test_export_without_run_summary_scans_scenario_summaries(tmp_path: Path):
    run_dir = tmp_path / "output" / "runs" / "scenario-only"
    result_path = write_text(
        run_dir / "scenarios" / "no-cache" / "cases" / "baseline_io.result.json",
        '{"status": "passed"}',
    )
    write_json(
        run_dir / "scenarios" / "no-cache" / "summary.json",
        {
            "run_id": "scenario-only",
            "scenario": "no-cache",
            "status": "passed",
            "counts": {"total": 1, "passed": 1, "failed": 0, "allowed_failure": 0},
            "duration_seconds": 2.0,
            "cases": [
                {
                    "case_path": "testcases/no_cache/baseline_io.yaml",
                    "status": "passed",
                    "result_path": str(result_path),
                    "lifecycle_path": "",
                    "error": "",
                    "allowed_failure_reason": "",
                }
            ],
        },
    )

    results_dir = export_run_to_allure(run_dir)

    by_case = result_by_parameter(results_dir, "case_path")
    result = by_case["testcases/no_cache/baseline_io.yaml"]
    assert result["status"] == "passed"
    assert labels(result)["feature"] == "scenario"


def test_export_run_summary_without_summary_path_uses_default_scenario_path(
    tmp_path: Path,
):
    run_dir = tmp_path / "output" / "runs" / "missing-summary-path"
    result_path = write_json(
        run_dir / "scenarios" / "no-cache" / "cases" / "baseline_io.result.json",
        {"status": "passed"},
    )
    write_json(
        run_dir / "scenarios" / "no-cache" / "summary.json",
        {
            "run_id": "missing-summary-path",
            "scenario": "no-cache",
            "status": "passed",
            "counts": {"total": 1, "passed": 1, "failed": 0, "allowed_failure": 0},
            "duration_seconds": 1.0,
            "cases": [
                {
                    "case_path": "testcases/no_cache/baseline_io.yaml",
                    "status": "passed",
                    "result_path": str(result_path),
                    "lifecycle_path": "",
                    "error": "",
                    "allowed_failure_reason": "",
                }
            ],
        },
    )
    write_json(
        run_dir / "run_summary.json",
        {
            "run_id": "missing-summary-path",
            "suite": "smoke",
            "status": "passed",
            "counts": {"scenarios": 1, "cases": 1},
            "duration_seconds": 1.0,
            "scenarios": [{"name": "no-cache", "status": "passed"}],
            "failures": [],
        },
    )

    results_dir = export_run_to_allure(run_dir)

    by_case = result_by_parameter(results_dir, "case_path")
    assert by_case["testcases/no_cache/baseline_io.yaml"]["status"] == "passed"


def test_export_allure_cli_exports_run_dir(monkeypatch, tmp_path: Path):
    run_dir = tmp_path / "output" / "runs" / "cli-run"
    result_path = write_json(
        run_dir / "scenarios" / "no-cache" / "cases" / "baseline_io.result.json",
        {"status": "passed"},
    )
    write_json(
        run_dir / "scenarios" / "no-cache" / "summary.json",
        {
            "run_id": "cli-run",
            "scenario": "no-cache",
            "status": "passed",
            "counts": {"total": 1, "passed": 1, "failed": 0, "allowed_failure": 0},
            "duration_seconds": 1.0,
            "cases": [
                {
                    "case_path": "testcases/no_cache/baseline_io.yaml",
                    "status": "passed",
                    "result_path": str(result_path),
                    "lifecycle_path": "",
                    "error": "",
                    "allowed_failure_reason": "",
                }
            ],
        },
    )
    output_dir = tmp_path / "allure-output"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        [
            "export_allure.py",
            "--run-dir",
            str(run_dir),
            "--output-dir",
            str(output_dir),
        ],
    )

    exit_code = export_allure_main()

    assert exit_code == 0
    assert len(list(output_dir.glob("*-result.json"))) == 1


def test_generate_allure_report_cli_exports_results_and_generates_html(
    monkeypatch,
    tmp_path: Path,
    capsys,
):
    from tools import generate_allure_report

    run_dir = tmp_path / "output" / "runs" / "html-run"
    export_calls = []
    run_commands = []

    def fake_export_run_to_allure(run_dir_arg, results_dir=None, *, clean=True):
        export_calls.append(
            {
                "run_dir": run_dir_arg,
                "results_dir": results_dir,
                "clean": clean,
            }
        )
        results_dir.mkdir(parents=True, exist_ok=True)
        return results_dir

    def fake_which(name):
        return "/usr/bin/allure" if name == "allure" else None

    def fake_run(command, *, check):
        run_commands.append({"command": command, "check": check})
        report_dir = Path(command[command.index("-o") + 1])
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "index.html").write_text("<html></html>", encoding="utf-8")

    monkeypatch.setattr(generate_allure_report, "export_run_to_allure", fake_export_run_to_allure)
    monkeypatch.setattr(generate_allure_report.shutil, "which", fake_which)
    monkeypatch.setattr(generate_allure_report.subprocess, "run", fake_run)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        [
            "generate_allure_report.py",
            "--run-id",
            "html-run",
        ],
    )

    exit_code = generate_allure_report.main()

    assert exit_code == 0
    assert export_calls == [
        {
            "run_dir": run_dir,
            "results_dir": run_dir / "allure-results",
            "clean": True,
        }
    ]
    assert run_commands == [
        {
            "command": [
                "allure",
                "generate",
                str(run_dir / "allure-results"),
                "-o",
                str(run_dir / "allure-report"),
                "--clean",
            ],
            "check": True,
        }
    ]
    assert capsys.readouterr().out.strip() == str(run_dir / "allure-report")


def test_generate_allure_report_falls_back_to_npx_when_allure_is_missing(
    monkeypatch,
    tmp_path: Path,
):
    from tools import generate_allure_report

    run_dir = tmp_path / "runs" / "npx-run"
    run_commands = []

    def fake_export_run_to_allure(run_dir_arg, results_dir=None, *, clean=True):
        results_dir.mkdir(parents=True, exist_ok=True)
        return results_dir

    def fake_which(name):
        if name == "npx":
            return "/usr/bin/npx"
        return None

    def fake_run(command, *, check):
        run_commands.append(command)
        report_dir = Path(command[command.index("-o") + 1])
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "index.html").write_text("<html></html>", encoding="utf-8")

    monkeypatch.setattr(generate_allure_report, "export_run_to_allure", fake_export_run_to_allure)
    monkeypatch.setattr(generate_allure_report.shutil, "which", fake_which)
    monkeypatch.setattr(generate_allure_report.subprocess, "run", fake_run)

    report_dir = generate_allure_report.generate_report(run_dir)

    assert report_dir == run_dir / "allure-report"
    assert run_commands[0][:4] == [
        "npx",
        "--yes",
        "allure-commandline",
        "generate",
    ]
