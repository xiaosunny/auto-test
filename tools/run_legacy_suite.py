#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LEGACY_ROOT = PROJECT_ROOT / "legacy" / "dingofs_integration_test"
MODULES = ("quota", "client", "cache_node", "fault")


def main() -> int:
    parser = _build_parser()
    args = parser.parse_args()

    if not (LEGACY_ROOT / "run_tests.py").exists():
        parser.error(f"legacy runner not found: {LEGACY_ROOT / 'run_tests.py'}")

    run_id = args.run_id or _default_run_id(args.module)
    if not _is_safe_segment(run_id):
        parser.error("--run-id must be a single safe path segment")

    output_dir = PROJECT_ROOT / "output" / "runs" / run_id / "legacy" / args.module
    output_dir.mkdir(parents=True, exist_ok=True)

    report_dir = _resolve_report_dir(parser, args.report_dir, output_dir)

    legacy_command = _legacy_command(args, run_id, output_dir, report_dir)
    _write_legacy_args(output_dir, args, run_id, legacy_command, report_dir)

    result = subprocess.run(
        legacy_command,
        cwd=LEGACY_ROOT,
        check=False,
    )

    _ensure_legacy_artifacts(output_dir)
    _ensure_legacy_summary(output_dir, args, run_id, report_dir, result.returncode)
    print(f"legacy output: {output_dir}")
    return result.returncode


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run vendored legacy DingoFS suites")
    parser.add_argument("module", choices=MODULES)
    parser.add_argument("--env")
    parser.add_argument("--case")
    parser.add_argument("--run-level")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--simulate-commands", action="store_true")
    parser.add_argument("--strict-validate", action="store_true")
    parser.add_argument("--cleanup-on-failure", action="store_true")
    parser.add_argument("--skip-setup", action="store_true")
    parser.add_argument("--skip-cleanup", action="store_true")
    parser.add_argument("--run-id")
    parser.add_argument("--report-dir")
    return parser


def _default_run_id(module: str) -> str:
    return f"legacy-{module}-{time.strftime('%Y%m%d-%H%M%S')}"


def _is_safe_segment(value: str) -> bool:
    return bool(value) and value not in {".", ".."} and "/" not in value and "\\" not in value


def _resolve_report_dir(
    parser: argparse.ArgumentParser,
    value: str | None,
    output_dir: Path,
) -> Path:
    if not value:
        return output_dir / "allure-results"
    report_path = Path(value)
    if report_path.is_absolute() or ".." in report_path.parts:
        parser.error("--report-dir must be relative to the legacy module output dir")
    return output_dir / report_path


def _legacy_command(
    args: argparse.Namespace,
    run_id: str,
    output_dir: Path,
    report_dir: Path,
) -> list[str]:
    command = [
        sys.executable,
        "run_tests.py",
        args.module,
    ]
    for flag in ("env", "case", "run_level"):
        value = getattr(args, flag)
        if value:
            command.extend([f"--{flag.replace('_', '-')}", value])
    for flag in (
        "check",
        "validate_only",
        "simulate_commands",
        "strict_validate",
        "cleanup_on_failure",
        "skip_setup",
        "skip_cleanup",
    ):
        if getattr(args, flag):
            command.append(f"--{flag.replace('_', '-')}")
    command.extend(
        [
            "--run-id",
            run_id,
            "--json-output-dir",
            str(output_dir),
            "--report-dir",
            str(report_dir),
        ]
    )
    return command


def _write_legacy_args(
    output_dir: Path,
    args: argparse.Namespace,
    run_id: str,
    legacy_command: list[str],
    report_dir: Path,
) -> Path:
    payload = {
        "module": args.module,
        "run_id": run_id,
        "legacy_root": str(LEGACY_ROOT),
        "output_dir": str(output_dir),
        "report_dir": str(report_dir),
        "args": vars(args),
        "legacy_command": legacy_command,
    }
    path = output_dir / "legacy_args.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _ensure_legacy_artifacts(output_dir: Path) -> None:
    for name in ("failures.json", "command_history.json"):
        path = output_dir / name
        if not path.exists():
            path.write_text("[]\n", encoding="utf-8")


def _ensure_legacy_summary(
    output_dir: Path,
    args: argparse.Namespace,
    run_id: str,
    report_dir: Path,
    returncode: int,
) -> Path:
    path = output_dir / "legacy_summary.json"
    if path.exists():
        return path
    payload = {
        "run_id": run_id,
        "module": args.module,
        "env": args.env,
        "case_filter": args.case,
        "run_level": args.run_level,
        "status": "passed" if returncode == 0 else "failed",
        "total": 0,
        "passed": 0,
        "failed": 0,
        "skipped": 0,
        "duration_seconds": 0.0,
        "cases": [],
        "artifacts": {
            "failures": "failures.json",
            "command_history": "command_history.json",
            "allure_results": str(report_dir.relative_to(output_dir)),
        },
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    raise SystemExit(main())
