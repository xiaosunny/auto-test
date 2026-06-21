from pathlib import Path

from framework.report.summary import build_real_summary, build_run_summary


def test_dirty_health_marks_real_summary_failed_without_changing_case_counts():
    summary = build_real_summary(
        run_id="real-health",
        scenario_name="remote-write-fill",
        case_paths=[Path("testcases/remote_cache/write_fill_cross_client.yaml")],
        results=[
            {
                "status": "passed",
                "result_path": "/tmp/result.json",
                "case_lifecycle_path": "/tmp/lifecycle.json",
                "case_result": {"status": "passed"},
            }
        ],
        duration_seconds=1.234,
        health={
            "preflight": {"status": "clean", "issues": []},
            "postflight": {
                "status": "dirty",
                "issues": ["cache members still registered: cache-uuid"],
            },
        },
    )

    assert summary["status"] == "failed"
    assert summary["counts"] == {
        "total": 1,
        "passed": 1,
        "failed": 0,
        "allowed_failure": 0,
    }


def test_run_summary_failed_when_scenario_has_only_health_failure():
    scenario_summary = build_real_summary(
        run_id="real-health",
        scenario_name="remote-write-fill",
        case_paths=[Path("testcases/remote_cache/write_fill_cross_client.yaml")],
        results=[
            {
                "status": "passed",
                "result_path": "/tmp/result.json",
                "case_lifecycle_path": "/tmp/lifecycle.json",
                "case_result": {"status": "passed"},
            }
        ],
        duration_seconds=1.234,
        health={
            "preflight": {"status": "clean", "issues": []},
            "postflight": {
                "status": "dirty",
                "issues": ["cache members still registered: cache-uuid"],
            },
        },
    )
    scenario_summary["summary_path"] = "/tmp/summary.json"

    run_summary = build_run_summary(
        run_id="real-health",
        suite="core",
        scenario_summaries=[scenario_summary],
        duration_seconds=2.345,
    )

    assert run_summary["status"] == "failed"
    assert run_summary["counts"] == {
        "scenarios": 1,
        "cases": 1,
        "passed": 1,
        "failed": 0,
        "allowed_failure": 0,
    }
    assert run_summary["failures"] == [
        {
            "scenario": "remote-write-fill",
            "case_path": "",
            "status": "failed",
            "error": (
                "health check failed: postflight: "
                "cache members still registered: cache-uuid"
            ),
            "result_path": "",
            "lifecycle_path": "",
        }
    ]
