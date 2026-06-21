from __future__ import annotations

import json
from pathlib import Path


def write_json(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def passed_run(run_dir: Path) -> None:
    write_json(
        run_dir / "phases.json",
        {
            "run_id": run_dir.name,
            "status": "passed",
            "phases": [
                {"name": "validate-config", "status": "passed", "returncode": 0},
                {"name": "precheck", "status": "passed", "returncode": 0},
                {"name": "suite", "status": "passed", "returncode": 0},
                {"name": "health-only", "status": "passed", "returncode": 0},
                {"name": "allure-report", "status": "passed", "returncode": 0},
            ],
        },
    )
    write_json(
        run_dir / "precheck.json",
        {"status": "passed", "checks": [{"name": "ssh", "status": "passed"}]},
    )
    write_json(
        run_dir / "run_summary.json",
        {
            "run_id": run_dir.name,
            "suite": "smoke",
            "status": "passed",
            "counts": {
                "scenarios": 2,
                "cases": 7,
                "passed": 7,
                "failed": 0,
                "allowed_failure": 0,
            },
            "failures": [],
        },
    )
    (run_dir / "allure-report").mkdir(parents=True)
    (run_dir / "allure-report" / "index.html").write_text(
        "<html></html>",
        encoding="utf-8",
    )


def failed_run(run_dir: Path) -> None:
    write_json(
        run_dir / "phases.json",
        {
            "run_id": run_dir.name,
            "status": "failed",
            "phases": [
                {"name": "validate-config", "status": "passed", "returncode": 0},
                {"name": "precheck", "status": "passed", "returncode": 0},
                {"name": "suite", "status": "failed", "returncode": 1},
            ],
        },
    )
    write_json(
        run_dir / "run_summary.json",
        {
            "run_id": run_dir.name,
            "suite": "core",
            "status": "failed",
            "counts": {
                "scenarios": 1,
                "cases": 2,
                "passed": 1,
                "failed": 1,
                "allowed_failure": 0,
            },
            "failures": [
                {
                    "scenario": "remote-read-cache",
                    "case_path": "testcases/remote_cache/read_cache_hit.yaml",
                    "error": "failed_step: warm_read",
                    "result_path": "cases/read_cache_hit.result.json",
                    "lifecycle_path": "cases/read_cache_hit.lifecycle.json",
                }
            ],
        },
    )


def test_summarize_run_prints_passed_summary(monkeypatch, tmp_path: Path, capsys):
    from tools import summarize_run

    run_dir = tmp_path / "output" / "runs" / "real-smoke"
    passed_run(run_dir)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        ["summarize_run.py", "--run-id", "real-smoke"],
    )

    exit_code = summarize_run.main()

    assert exit_code == 0
    output = capsys.readouterr().out
    assert "run: real-smoke" in output
    assert "status: passed" in output
    assert "- validate-config: passed (0)" in output
    assert "suite: smoke" in output
    assert "cases: 7 passed=7 failed=0 allowed_failure=0" in output
    assert "failures: none" in output
    assert str(run_dir / "allure-report" / "index.html") in output


def test_summarize_run_prints_failed_phase_and_case_details(
    monkeypatch,
    tmp_path: Path,
    capsys,
):
    from tools import summarize_run

    run_dir = tmp_path / "custom-run"
    failed_run(run_dir)
    monkeypatch.setattr(
        "sys.argv",
        ["summarize_run.py", "--run-dir", str(run_dir)],
    )

    exit_code = summarize_run.main()

    assert exit_code == 1
    output = capsys.readouterr().out
    assert "status: failed" in output
    assert "- suite: failed (1)" in output
    assert "failures:" in output
    assert "- remote-read-cache testcases/remote_cache/read_cache_hit.yaml failed_step: warm_read" in output
    assert "result: cases/read_cache_hit.result.json" in output
    assert "lifecycle: cases/read_cache_hit.lifecycle.json" in output


def test_summarize_run_missing_run_dir_returns_failure(
    monkeypatch,
    tmp_path: Path,
    capsys,
):
    from tools import summarize_run

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        ["summarize_run.py", "--run-id", "missing"],
    )

    exit_code = summarize_run.main()

    assert exit_code == 1
    assert "run directory not found" in capsys.readouterr().err
