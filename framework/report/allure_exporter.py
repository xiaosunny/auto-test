from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any
from uuid import uuid4

from framework.report.archive import ensure_dir


ALLURE_EPIC = "DingoFS Cache Integration"
ALLURE_FRAMEWORK = "dingofs-cache-it"


def export_run_to_allure(
    run_dir: Path, results_dir: Path | None = None, *, clean: bool = True
) -> Path:
    run_dir = Path(run_dir)
    output_dir = Path(results_dir) if results_dir is not None else run_dir / "allure-results"
    if clean and output_dir.exists():
        shutil.rmtree(output_dir)
    ensure_dir(output_dir)

    run_summary = _load_run_summary(run_dir)
    scenario_summaries = _load_scenario_summaries(run_dir, run_summary)
    run_id = str(
        run_summary.get("run_id")
        or (scenario_summaries[0].get("run_id") if scenario_summaries else run_dir.name)
    )
    suite = str(run_summary.get("suite") or "scenario")

    run_summary_path = run_dir / "run_summary.json"
    for scenario_summary in scenario_summaries:
        scenario_name = str(scenario_summary.get("scenario", "unknown-scenario"))
        scenario_summary_path = _scenario_summary_path(run_dir, scenario_name)
        base_attachments = []
        if scenario_summary_path.exists():
            base_attachments.append(("scenario summary", scenario_summary_path))
        if run_summary_path.exists():
            base_attachments.append(("run summary", run_summary_path))

        for case in scenario_summary.get("cases", []):
            _write_case_result(
                output_dir=output_dir,
                run_id=run_id,
                suite=suite,
                scenario_name=scenario_name,
                case=case,
                base_attachments=base_attachments,
            )
        if "health" in scenario_summary:
            _write_health_result(
                output_dir=output_dir,
                run_id=run_id,
                suite=suite,
                scenario_name=scenario_name,
                health=dict(scenario_summary.get("health", {})),
                base_attachments=base_attachments,
            )

    _write_environment(output_dir, run_id=run_id, suite=suite, run_summary=run_summary)
    _write_executor(output_dir)
    return output_dir


def _load_run_summary(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "run_summary.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _load_scenario_summaries(
    run_dir: Path, run_summary: dict[str, Any]
) -> list[dict[str, Any]]:
    if run_summary:
        summaries = []
        for scenario in run_summary.get("scenarios", []):
            scenario_name = str(scenario.get("name", ""))
            summary_path_text = str(scenario.get("summary_path", ""))
            if summary_path_text:
                summary_path = Path(summary_path_text)
            else:
                summary_path = _scenario_summary_path(run_dir, scenario_name)
            summaries.append(json.loads(summary_path.read_text(encoding="utf-8")))
        return summaries

    scenario_root = run_dir / "scenarios"
    return [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(scenario_root.glob("*/summary.json"))
    ]


def _write_case_result(
    *,
    output_dir: Path,
    run_id: str,
    suite: str,
    scenario_name: str,
    case: dict[str, Any],
    base_attachments: list[tuple[str, Path]],
) -> None:
    case_path = str(case.get("case_path", "unknown-case"))
    result_uuid = str(uuid4())
    status = _allure_status(str(case.get("status", "failed")))
    result = {
        "uuid": result_uuid,
        "historyId": _stable_id(scenario_name, case_path),
        "testCaseId": _stable_id("case", scenario_name, case_path),
        "name": Path(case_path).stem,
        "fullName": f"{scenario_name}::{case_path}",
        "status": status,
        "stage": "finished",
        "labels": _labels(run_id=run_id, suite=suite, scenario_name=scenario_name),
        "parameters": [
            {"name": "run_id", "value": run_id},
            {"name": "scenario", "value": scenario_name},
            {"name": "case_path", "value": case_path},
        ],
        "attachments": _attachments(
            output_dir,
            [
                ("case result", _optional_path(case.get("result_path", ""))),
                ("case lifecycle", _optional_path(case.get("lifecycle_path", ""))),
                *base_attachments,
            ],
        ),
    }
    message = _case_status_message(case)
    if message:
        result["statusDetails"] = {"message": message}
    _write_result(output_dir, result_uuid, result)


def _write_health_result(
    *,
    output_dir: Path,
    run_id: str,
    suite: str,
    scenario_name: str,
    health: dict[str, Any],
    base_attachments: list[tuple[str, Path]],
) -> None:
    result_uuid = str(uuid4())
    error = _health_error(health)
    result = {
        "uuid": result_uuid,
        "historyId": _stable_id(scenario_name, "health"),
        "testCaseId": _stable_id("health", scenario_name),
        "name": "health check",
        "fullName": f"{scenario_name}::health",
        "status": "failed" if error else "passed",
        "stage": "finished",
        "labels": [
            *_labels(run_id=run_id, suite=suite, scenario_name=scenario_name),
            {"name": "tag", "value": "health"},
        ],
        "parameters": [
            {"name": "run_id", "value": run_id},
            {"name": "scenario", "value": scenario_name},
            {"name": "check", "value": "health"},
        ],
        "attachments": _attachments(output_dir, base_attachments),
    }
    if error:
        result["statusDetails"] = {"message": error}
    _write_result(output_dir, result_uuid, result)


def _allure_status(status: str) -> str:
    if status == "passed":
        return "passed"
    if status == "allowed_failure":
        return "skipped"
    return "failed"


def _case_status_message(case: dict[str, Any]) -> str:
    if str(case.get("status")) == "allowed_failure":
        return str(case.get("allowed_failure_reason", "allowed failure"))
    return str(case.get("error", ""))


def _health_error(health: dict[str, Any]) -> str:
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
        phase_issues = [str(issue) for issue in phase_health.get("issues", []) if issue]
        if phase_issues:
            issues.append(f"{phase}: {', '.join(phase_issues)}")
        else:
            issues.append(f"{phase}: dirty")
    return "; ".join(issues)


def _labels(*, run_id: str, suite: str, scenario_name: str) -> list[dict[str, str]]:
    return [
        {"name": "epic", "value": ALLURE_EPIC},
        {"name": "feature", "value": suite},
        {"name": "story", "value": scenario_name},
        {"name": "parentSuite", "value": run_id},
        {"name": "suite", "value": suite},
        {"name": "subSuite", "value": scenario_name},
        {"name": "framework", "value": ALLURE_FRAMEWORK},
        {"name": "language", "value": "python"},
    ]


def _attachments(
    output_dir: Path, sources: list[tuple[str, Path | None]]
) -> list[dict[str, str]]:
    attachments = []
    for name, source in sources:
        if source is None or not source.is_file():
            continue
        attachment_uuid = str(uuid4())
        suffix = source.suffix or ".txt"
        target_name = f"{attachment_uuid}-attachment{suffix}"
        shutil.copyfile(source, output_dir / target_name)
        attachments.append(
            {
                "name": name,
                "source": target_name,
                "type": _mime_type(source),
            }
        )
    return attachments


def _optional_path(value: Any) -> Path | None:
    path_text = str(value or "")
    return Path(path_text) if path_text else None


def _mime_type(path: Path) -> str:
    if path.suffix == ".json":
        return "application/json"
    if path.suffix in {".yaml", ".yml"}:
        return "application/yaml"
    return "text/plain"


def _write_result(output_dir: Path, result_uuid: str, result: dict[str, Any]) -> None:
    (output_dir / f"{result_uuid}-result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _write_environment(
    output_dir: Path, *, run_id: str, suite: str, run_summary: dict[str, Any]
) -> None:
    counts = run_summary.get("counts", {})
    lines = [
        f"run_id={run_id}",
        f"suite={suite}",
        f"status={run_summary.get('status', '')}",
    ]
    for key in sorted(counts):
        lines.append(f"count.{key}={counts[key]}")
    (output_dir / "environment.properties").write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )


def _write_executor(output_dir: Path) -> None:
    executor = {
        "name": "DingoFS Cache IT",
        "type": "allure",
    }
    (output_dir / "executor.json").write_text(
        json.dumps(executor, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _scenario_summary_path(run_dir: Path, scenario_name: str) -> Path:
    return run_dir / "scenarios" / scenario_name / "summary.json"


def _stable_id(*parts: str) -> str:
    digest = hashlib.sha1()
    for part in parts:
        digest.update(part.encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()
