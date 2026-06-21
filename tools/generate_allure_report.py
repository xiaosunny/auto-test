from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework.report.allure_exporter import export_run_to_allure


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id")
    parser.add_argument("--run-dir")
    parser.add_argument("--results-dir")
    parser.add_argument("--report-dir")
    parser.add_argument("--no-clean", action="store_true")
    parser.add_argument("--no-export", action="store_true")
    args = parser.parse_args()

    if not args.run_id and not args.run_dir:
        parser.error("one of --run-id or --run-dir is required")
    if args.run_id and args.run_dir:
        parser.error("--run-id and --run-dir are mutually exclusive")

    run_dir = Path(args.run_dir) if args.run_dir else Path("output") / "runs" / args.run_id
    results_dir = Path(args.results_dir) if args.results_dir else None
    report_dir = Path(args.report_dir) if args.report_dir else None
    generated_report_dir = generate_report(
        run_dir,
        results_dir=results_dir,
        report_dir=report_dir,
        clean=not args.no_clean,
        export_results=not args.no_export,
    )
    print(generated_report_dir)
    return 0


def generate_report(
    run_dir: Path,
    *,
    results_dir: Path | None = None,
    report_dir: Path | None = None,
    clean: bool = True,
    export_results: bool = True,
) -> Path:
    run_dir = Path(run_dir).resolve()
    resolved_results_dir = (
        Path(results_dir).resolve() if results_dir else run_dir / "allure-results"
    )
    resolved_report_dir = (
        Path(report_dir).resolve() if report_dir else run_dir / "allure-report"
    )

    if export_results:
        export_run_to_allure(
            run_dir,
            results_dir=resolved_results_dir,
            clean=clean,
        )
    _run_allure_generate(
        results_dir=resolved_results_dir,
        report_dir=resolved_report_dir,
        clean=clean,
    )
    index_path = resolved_report_dir / "index.html"
    if not index_path.is_file():
        raise RuntimeError(f"Allure report index not found: {index_path}")
    return resolved_report_dir


def _run_allure_generate(*, results_dir: Path, report_dir: Path, clean: bool) -> None:
    command = _allure_command()
    command.extend(["generate", str(results_dir), "-o", str(report_dir)])
    if clean:
        command.append("--clean")
    subprocess.run(command, check=True)


def _allure_command() -> list[str]:
    if shutil.which("allure"):
        return ["allure"]
    if shutil.which("npx"):
        return ["npx", "--yes", "allure-commandline"]
    raise RuntimeError("allure CLI not found and npx is unavailable")


if __name__ == "__main__":
    raise SystemExit(main())
