from __future__ import annotations

import json
from pathlib import Path

from framework.report.archive import ensure_dir


def write_real_summary(
    *,
    scenario_dir: Path,
    run_id: str,
    scenario_name: str,
    case_paths: list[Path],
    results: list[dict],
    duration_seconds: float,
    health: dict | None = None,
) -> Path:
    summary = build_real_summary(
        run_id=run_id,
        scenario_name=scenario_name,
        case_paths=case_paths,
        results=results,
        duration_seconds=duration_seconds,
        health=health,
    )
    ensure_dir(scenario_dir)
    summary_path = scenario_dir / "summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    return summary_path


def write_run_summary(
    *,
    run_dir: Path,
    run_id: str,
    suite: str,
    scenario_summaries: list[dict],
    duration_seconds: float,
) -> Path:
    summary = build_run_summary(
        run_id=run_id,
        suite=suite,
        scenario_summaries=scenario_summaries,
        duration_seconds=duration_seconds,
    )
    ensure_dir(run_dir)
    summary_path = run_dir / "run_summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    return summary_path


def build_run_summary(
    *,
    run_id: str,
    suite: str,
    scenario_summaries: list[dict],
    duration_seconds: float,
) -> dict:
    counts = {
        "scenarios": len(scenario_summaries),
        "cases": sum(int(summary["counts"]["total"]) for summary in scenario_summaries),
        "passed": sum(int(summary["counts"]["passed"]) for summary in scenario_summaries),
        "failed": sum(int(summary["counts"]["failed"]) for summary in scenario_summaries),
        "allowed_failure": sum(
            int(summary["counts"]["allowed_failure"])
            for summary in scenario_summaries
        ),
    }
    return {
        "run_id": run_id,
        "suite": suite,
        "status": _run_status(counts, scenario_summaries),
        "counts": counts,
        "duration_seconds": round(duration_seconds, 3),
        "scenarios": [
            {
                "name": summary["scenario"],
                "status": summary["status"],
                "counts": summary["counts"],
                "duration_seconds": summary["duration_seconds"],
                "summary_path": summary.get("summary_path", ""),
            }
            for summary in scenario_summaries
        ],
        "failures": [
            failure
            for summary in scenario_summaries
            for failure in _scenario_failures(summary)
        ],
    }


def build_real_summary(
    *,
    run_id: str,
    scenario_name: str,
    case_paths: list[Path],
    results: list[dict],
    duration_seconds: float,
    health: dict | None = None,
) -> dict:
    cases = [
        _case_summary(case_path, result)
        for case_path, result in zip(case_paths, results)
    ]
    counts = {
        "total": len(cases),
        "passed": _count_status(cases, "passed"),
        "failed": _count_status(cases, "failed"),
        "allowed_failure": _count_status(cases, "allowed_failure"),
    }
    summary = {
        "run_id": run_id,
        "scenario": scenario_name,
        "status": _overall_status(counts, health),
        "counts": counts,
        "duration_seconds": round(duration_seconds, 3),
        "cases": cases,
    }
    if health is not None:
        summary["health"] = health
    return summary


def _run_status(counts: dict[str, int], scenario_summaries: list[dict]) -> str:
    if counts["failed"]:
        return "failed"
    if any(summary.get("status") == "failed" for summary in scenario_summaries):
        return "failed"
    if counts["allowed_failure"]:
        return "allowed_failure"
    return "passed"


def _scenario_failures(summary: dict) -> list[dict]:
    failures = _health_failures(summary)
    for case in summary["cases"]:
        if case["status"] != "failed":
            continue
        failures.append(
            {
                "scenario": summary["scenario"],
                "case_path": case["case_path"],
                "status": case["status"],
                "error": case["error"],
                "result_path": case["result_path"],
                "lifecycle_path": case["lifecycle_path"],
            }
        )
    return failures


def _health_failures(summary: dict) -> list[dict]:
    error = _health_error(summary.get("health"))
    if not error:
        return []
    return [
        {
            "scenario": summary["scenario"],
            "case_path": "",
            "status": "failed",
            "error": error,
            "result_path": "",
            "lifecycle_path": "",
        }
    ]


def _case_summary(case_path: Path, result: dict) -> dict:
    case_result = result.get("case_result") or {}
    return {
        "case_path": str(case_path),
        "status": str(result.get("status", "failed")),
        "result_path": str(result.get("result_path", "")),
        "lifecycle_path": str(
            result.get("case_lifecycle_path") or result.get("lifecycle_path", "")
        ),
        "error": _case_error(case_result),
        "allowed_failure_reason": str(case_result.get("allowed_failure_reason", "")),
    }


def _count_status(cases: list[dict], status: str) -> int:
    return sum(1 for case in cases if case["status"] == status)


def _overall_status(counts: dict[str, int], health: dict | None = None) -> str:
    if counts["failed"]:
        return "failed"
    if _health_error(health):
        return "failed"
    if counts["allowed_failure"]:
        return "allowed_failure"
    return "passed"


def _case_error(case_result: dict) -> str:
    if "error" in case_result:
        return str(case_result["error"])
    if "failed_step" in case_result:
        return f"failed_step: {case_result['failed_step']}"
    return ""


def _health_error(health: dict | None) -> str:
    if not health:
        return ""
    issues = []
    ordered_phases = [
        phase for phase in ("health_only", "preflight", "postflight") if phase in health
    ]
    ordered_phases.extend(
        phase
        for phase in sorted(health)
        if phase not in {"health_only", "preflight", "postflight"}
    )
    for phase in ordered_phases:
        phase_health = health.get(phase, {})
        if not isinstance(phase_health, dict):
            continue
        if phase_health.get("status") != "dirty":
            continue
        phase_issues = [
            str(issue)
            for issue in phase_health.get("issues", [])
            if str(issue)
        ]
        if phase_issues:
            issues.append(f"{phase}: {', '.join(phase_issues)}")
        else:
            issues.append(f"{phase}: dirty")
    if not issues:
        return ""
    return f"health check failed: {'; '.join(issues)}"
