from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework.config.loader import load_controller


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--controller", default="config/controller.yaml")
    parser.add_argument("--cluster", default="config/clusters/default_3c3cache.yaml")
    parser.add_argument("--scenarios", default="config/scenarios.yaml")
    parser.add_argument("--suite", required=True)
    parser.add_argument("--run-id")
    parser.add_argument("--health-run-id")
    parser.add_argument("--skip-validate-config", action="store_true")
    parser.add_argument("--skip-precheck", action="store_true")
    parser.add_argument("--skip-health-only", action="store_true")
    parser.add_argument("--skip-report", action="store_true")
    args = parser.parse_args()

    run_id = args.run_id or _default_run_id(args.suite)
    health_run_id = args.health_run_id or f"{run_id}-health-only"
    output_dir = load_controller(Path(args.controller), Path.cwd()).paths.output_dir
    run_dir = output_dir / "runs" / run_id
    health_run_dir = output_dir / "runs" / health_run_id
    phases: list[dict] = []
    validate_result = None
    precheck_report = None
    precheck_result = None

    if not args.skip_validate_config:
        validate_result = _run_validate_config(
            controller=args.controller,
            cluster=args.cluster,
            scenarios=args.scenarios,
        )
        phases.append(_phase_result("validate-config", validate_result))
        _write_phases(run_dir, run_id, phases)
        if validate_result.returncode != 0:
            _print_phase_status("validate-config", validate_result)
            return 1

    if not args.skip_precheck:
        precheck_path = run_dir / "precheck.json"
        precheck_result = _run_precheck(
            controller=args.controller,
            cluster=args.cluster,
            json_output=precheck_path,
        )
        phases.append(_phase_result("precheck", precheck_result, artifact=precheck_path))
        _write_phases(run_dir, run_id, phases)
        precheck_report = _read_summary(precheck_path)
        if precheck_result.returncode != 0:
            _print_precheck_summary(precheck_report)
            return 1

    suite_result = _run_matrix(
        controller=args.controller,
        cluster=args.cluster,
        scenarios=args.scenarios,
        suite=args.suite,
        run_id=run_id,
        health_only=False,
    )
    phases.append(_phase_result("suite", suite_result, artifact=run_dir / "run_summary.json"))
    _write_phases(run_dir, run_id, phases)

    health_result = None
    if not args.skip_health_only:
        health_result = _run_matrix(
            controller=args.controller,
            cluster=args.cluster,
            scenarios=args.scenarios,
            suite=args.suite,
            run_id=health_run_id,
            health_only=True,
        )
        phases.append(
            _phase_result(
                "health-only",
                health_result,
                artifact=health_run_dir / "run_summary.json",
            )
        )
        _write_phases(run_dir, run_id, phases)

    report_dir = None
    report_result = None
    if not args.skip_report:
        report_result = _generate_report(run_id)
        report_dir = run_dir / "allure-report"
        phases.append(_phase_result("allure-report", report_result, artifact=report_dir))
        _write_phases(run_dir, run_id, phases)
        if report_result.returncode == 0:
            _require_report_index(report_dir)

    suite_summary = _read_summary(run_dir / "run_summary.json")
    health_summary = _read_summary(health_run_dir / "run_summary.json")
    _print_summary(
        validate_result=validate_result,
        precheck_report=precheck_report,
        suite_summary=suite_summary,
        health_summary=health_summary if health_result is not None else None,
        report_dir=report_dir,
    )

    return 0 if _success(
        [validate_result, precheck_result, suite_result, health_result, report_result]
    ) else 1


def _run_validate_config(
    *,
    controller: str,
    cluster: str,
    scenarios: str,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            "tools/validate_config.py",
            "--controller",
            controller,
            "--cluster",
            cluster,
            "--scenarios",
            scenarios,
        ],
        check=False,
    )


def _run_precheck(
    *,
    controller: str,
    cluster: str,
    json_output: Path,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            "tools/precheck_env.py",
            "--controller",
            controller,
            "--cluster",
            cluster,
            "--json-output",
            str(json_output),
        ],
        check=False,
    )


def _run_matrix(
    *,
    controller: str,
    cluster: str,
    scenarios: str,
    suite: str,
    run_id: str,
    health_only: bool,
) -> subprocess.CompletedProcess:
    command = [
        sys.executable,
        "tools/run_matrix.py",
        "--real",
        "--controller",
        controller,
        "--cluster",
        cluster,
        "--scenarios",
        scenarios,
        "--suite",
        suite,
        "--run-id",
        run_id,
    ]
    if health_only:
        command.append("--health-only")
    return subprocess.run(command, check=False)


def _generate_report(run_id: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            "tools/generate_allure_report.py",
            "--run-id",
            run_id,
        ],
        check=False,
    )


def _read_summary(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _write_phases(run_dir: Path, run_id: str, phases: list[dict]) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "run_id": run_id,
        "status": "failed"
        if any(phase["status"] == "failed" for phase in phases)
        else "passed",
        "phases": phases,
    }
    path = run_dir / "phases.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _phase_result(
    name: str,
    result: subprocess.CompletedProcess,
    *,
    artifact: Path | None = None,
) -> dict:
    args = result.args if isinstance(result.args, list) else [str(result.args)]
    return {
        "name": name,
        "status": "passed" if result.returncode == 0 else "failed",
        "returncode": result.returncode,
        "command": args,
        "artifact": "" if artifact is None else str(artifact),
    }


def _print_precheck_summary(precheck_report: dict) -> None:
    print(f"precheck status: {precheck_report.get('status', 'missing')}")
    for check in precheck_report.get("checks", []):
        print(
            f"{check.get('status', 'unknown')}: "
            f"{check.get('name', '')} - {check.get('message', '')}"
        )


def _print_phase_status(name: str, result: subprocess.CompletedProcess) -> None:
    status = "passed" if result.returncode == 0 else "failed"
    print(f"{name} status: {status}")


def _print_summary(
    *,
    validate_result: subprocess.CompletedProcess | None,
    precheck_report: dict | None,
    suite_summary: dict,
    health_summary: dict | None,
    report_dir: Path | None,
) -> None:
    if validate_result is not None:
        _print_phase_status("validate-config", validate_result)
    if precheck_report is not None:
        print(f"precheck status: {precheck_report.get('status', 'missing')}")
    print(f"suite status: {suite_summary.get('status', 'missing')}")
    if health_summary is not None:
        print(f"health-only status: {health_summary.get('status', 'missing')}")
    if report_dir is not None:
        print(f"allure report: {report_dir}")
    failures = suite_summary.get("failures", [])
    if failures:
        print("failures:")
        for failure in failures:
            scenario = failure.get("scenario", "")
            case_path = failure.get("case_path", "")
            error = failure.get("error", "")
            print(f"- {scenario} {case_path} {error}".rstrip())


def _require_report_index(report_dir: Path) -> None:
    index_path = report_dir / "index.html"
    if not index_path.is_file():
        raise RuntimeError(f"Allure report index not found: {index_path}")


def _success(results: list[subprocess.CompletedProcess | None]) -> bool:
    return all(result is None or result.returncode == 0 for result in results)


def _default_run_id(suite: str) -> str:
    return f"real-{suite}-{time.strftime('%Y%m%d-%H%M%S')}"


if __name__ == "__main__":
    raise SystemExit(main())
