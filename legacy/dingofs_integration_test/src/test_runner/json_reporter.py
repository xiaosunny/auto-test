"""Structured JSON reporting for legacy test runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def write_suite_json_report(
    *,
    output_dir: Path,
    run_id: str,
    module: str,
    env_name: str,
    case_filter: str | None,
    run_level: str | None,
    suite_result,
) -> None:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    summary = _suite_summary(
        run_id=run_id,
        module=module,
        env_name=env_name,
        case_filter=case_filter,
        run_level=run_level,
        suite_result=suite_result,
    )
    failures = _suite_failures(module, suite_result)
    command_history = _suite_command_history(module, suite_result)

    _write_json(output_dir / "legacy_summary.json", summary)
    _write_json(output_dir / "failures.json", failures)
    _write_json(output_dir / "command_history.json", command_history)


def write_validation_json_report(
    *,
    output_dir: Path,
    run_id: str,
    module: str,
    env_name: str,
    case_filter: str | None,
    run_level: str | None,
    validation_summary,
) -> None:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    status = "passed" if validation_summary.success else "failed"
    total_cases = int(validation_summary.total_cases)
    summary = {
        "run_id": run_id,
        "module": module,
        "env": env_name,
        "case_filter": case_filter,
        "run_level": run_level,
        "status": status,
        "total": total_cases,
        "passed": total_cases if status == "passed" else 0,
        "failed": 0 if status == "passed" else total_cases,
        "skipped": 0,
        "duration_seconds": 0.0,
        "cases": [],
        "artifacts": _artifacts(),
    }
    failures = [
        {
            "module": module,
            "case_path": getattr(issue, "case_path", ""),
            "severity": getattr(issue, "severity", ""),
            "error": getattr(issue, "message", issue.format()),
            "formatted": issue.format(),
        }
        for issue in validation_summary.issues
        if getattr(issue, "severity", "") == "error"
    ]

    _write_json(output_dir / "legacy_summary.json", summary)
    _write_json(output_dir / "failures.json", failures)
    _write_json(output_dir / "command_history.json", [])


def _suite_summary(
    *,
    run_id: str,
    module: str,
    env_name: str,
    case_filter: str | None,
    run_level: str | None,
    suite_result,
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "module": module,
        "env": env_name,
        "case_filter": case_filter,
        "run_level": run_level,
        "status": "failed" if suite_result.failed else "passed",
        "total": int(suite_result.total_cases),
        "passed": int(suite_result.passed),
        "failed": int(suite_result.failed),
        "skipped": int(suite_result.skipped),
        "duration_seconds": round(float(suite_result.duration), 3),
        "cases": [_case_summary(case) for case in suite_result.results],
        "artifacts": _artifacts(),
    }


def _case_summary(case) -> dict[str, Any]:
    failed_step = None
    for step in case.step_results:
        if not step.success:
            failed_step = step.step_name
            break

    return {
        "case_name": case.case_name,
        "case_path": case.case_path,
        "status": "passed" if case.success else "failed",
        "duration_seconds": round(float(case.duration), 3),
        "failed_step": failed_step,
    }


def _suite_failures(module: str, suite_result) -> list[dict[str, Any]]:
    failures = []
    for case in suite_result.results:
        if case.success:
            continue

        failed_step = None
        failed_command = ""
        for step in case.step_results:
            if not step.success and failed_step is None:
                failed_step = step.step_name
                failed_command = step.command

        failures.append(
            {
                "module": module,
                "case_name": case.case_name,
                "case_path": case.case_path,
                "failed_step": failed_step,
                "message": case.error_message,
                "command": failed_command,
            }
        )

    return failures


def _suite_command_history(module: str, suite_result) -> list[dict[str, Any]]:
    history = []
    for case in suite_result.results:
        for step in case.step_results:
            for item in step.command_history:
                record = dict(item)
                record.setdefault("module", module)
                record.setdefault("case_name", case.case_name)
                record.setdefault("case_path", case.case_path)
                record.setdefault("step_name", step.step_name)
                history.append(record)

            if not step.command_history and step.command:
                history.append(
                    {
                        "module": module,
                        "case_name": case.case_name,
                        "case_path": case.case_path,
                        "step_name": step.step_name,
                        "command": step.command,
                        "stdout": step.output,
                        "stderr": "",
                        "returncode": 0 if step.success else 1,
                    }
                )

    return history


def _artifacts() -> dict[str, str]:
    return {
        "failures": "failures.json",
        "command_history": "command_history.json",
        "allure_results": "allure-results",
    }


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
