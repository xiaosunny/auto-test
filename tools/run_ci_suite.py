from __future__ import annotations

import argparse
import os
import re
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
    parser.add_argument("--skip-validate-config", action="store_true")
    parser.add_argument("--skip-precheck", action="store_true")
    parser.add_argument("--skip-health-only", action="store_true")
    parser.add_argument("--skip-report", action="store_true")
    parser.add_argument("--skip-summary", action="store_true")
    args = parser.parse_args()

    run_id = args.run_id or _default_ci_run_id(args.suite, os.environ)
    output_dir = load_controller(Path(args.controller), Path.cwd()).paths.output_dir
    run_dir = output_dir / "runs" / run_id

    _print_artifacts(run_id, run_dir)
    result = subprocess.run(
        _suite_command(args, run_id),
        check=False,
    )
    if not args.skip_summary:
        summary_result = subprocess.run(_summary_command(run_dir), check=False)
        if summary_result.returncode != 0:
            print(f"summary status: failed with exit code {summary_result.returncode} (ignored)")
    return result.returncode


def _suite_command(args, run_id: str) -> list[str]:
    command = [
        sys.executable,
        "tools/run_suite_with_report.py",
        "--controller",
        args.controller,
        "--cluster",
        args.cluster,
        "--scenarios",
        args.scenarios,
        "--suite",
        args.suite,
        "--run-id",
        run_id,
    ]
    if args.skip_validate_config:
        command.append("--skip-validate-config")
    if args.skip_precheck:
        command.append("--skip-precheck")
    if args.skip_health_only:
        command.append("--skip-health-only")
    if args.skip_report:
        command.append("--skip-report")
    return command


def _summary_command(run_dir: Path) -> list[str]:
    return [
        sys.executable,
        "tools/summarize_run.py",
        "--run-dir",
        str(run_dir),
    ]


def _default_ci_run_id(suite: str, environ: dict[str, str]) -> str:
    ci_token = environ.get("BUILD_TAG") or environ.get("BUILD_NUMBER") or ""
    if ci_token:
        return f"ci-{_slug(suite)}-{_slug(ci_token)}"
    return f"ci-{_slug(suite)}-{time.strftime('%Y%m%d-%H%M%S')}"


def _slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", value.strip()).strip("-").lower()
    return slug or "run"


def _print_artifacts(run_id: str, run_dir: Path) -> None:
    print(f"ci run id: {run_id}")
    print(f"phases: {run_dir / 'phases.json'}")
    print(f"summary: {run_dir / 'run_summary.json'}")
    print(f"allure report: {run_dir / 'allure-report'}")


if __name__ == "__main__":
    raise SystemExit(main())
