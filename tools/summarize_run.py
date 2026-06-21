from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id")
    parser.add_argument("--run-dir")
    args = parser.parse_args()

    if not args.run_id and not args.run_dir:
        parser.error("one of --run-id or --run-dir is required")
    if args.run_id and args.run_dir:
        parser.error("--run-id and --run-dir are mutually exclusive")

    run_dir = (
        Path(args.run_dir) if args.run_dir else Path("output") / "runs" / args.run_id
    ).resolve()
    if not run_dir.is_dir():
        print(f"run directory not found: {run_dir}", file=sys.stderr)
        return 1

    status = summarize_run(run_dir)
    return 0 if status == "passed" else 1


def summarize_run(run_dir: Path) -> str:
    phases = _read_json(run_dir / "phases.json")
    summary = _read_json(run_dir / "run_summary.json")
    precheck = _read_json(run_dir / "precheck.json")
    run_id = str(phases.get("run_id") or summary.get("run_id") or run_dir.name)
    status = str(phases.get("status") or summary.get("status") or "missing")

    print(f"run: {run_id}")
    print(f"status: {status}")
    print()
    _print_phases(phases)
    print()
    _print_suite(summary)
    print()
    _print_precheck(precheck)
    print()
    _print_failures(summary)
    print()
    _print_artifacts(run_dir)
    return status


def _print_phases(phases: dict) -> None:
    print("phases:")
    phase_items = phases.get("phases", [])
    if not phase_items:
        print("- missing")
        return
    for phase in phase_items:
        print(
            f"- {phase.get('name', '')}: "
            f"{phase.get('status', 'missing')} ({phase.get('returncode', 'n/a')})"
        )


def _print_suite(summary: dict) -> None:
    print("suite:")
    if not summary:
        print("- missing")
        return
    counts = summary.get("counts", {})
    print(f"suite: {summary.get('suite', '')}")
    print(
        "cases: "
        f"{counts.get('cases', counts.get('total', 0))} "
        f"passed={counts.get('passed', 0)} "
        f"failed={counts.get('failed', 0)} "
        f"allowed_failure={counts.get('allowed_failure', 0)}"
    )
    if "scenarios" in counts:
        print(f"scenarios: {counts.get('scenarios', 0)}")


def _print_precheck(precheck: dict) -> None:
    print("precheck:")
    if not precheck:
        print("- missing")
        return
    print(f"status: {precheck.get('status', 'missing')}")
    checks = precheck.get("checks", [])
    failed = [check for check in checks if check.get("status") == "failed"]
    if failed:
        for check in failed:
            print(
                f"- {check.get('name', '')}: "
                f"{check.get('status', '')} {check.get('message', '')}".rstrip()
            )
    else:
        print(f"checks: {len(checks)}")


def _print_failures(summary: dict) -> None:
    failures = summary.get("failures", []) if summary else []
    if not failures:
        print("failures: none")
        return
    print("failures:")
    for failure in failures:
        scenario = failure.get("scenario", "")
        case_path = failure.get("case_path", "")
        error = failure.get("error", "")
        print(f"- {scenario} {case_path} {error}".rstrip())
        if failure.get("result_path"):
            print(f"  result: {failure['result_path']}")
        if failure.get("lifecycle_path"):
            print(f"  lifecycle: {failure['lifecycle_path']}")


def _print_artifacts(run_dir: Path) -> None:
    print("artifacts:")
    print(f"- phases: {run_dir / 'phases.json'}")
    print(f"- precheck: {run_dir / 'precheck.json'}")
    print(f"- summary: {run_dir / 'run_summary.json'}")
    print(f"- allure report: {run_dir / 'allure-report' / 'index.html'}")


def _read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    raise SystemExit(main())
