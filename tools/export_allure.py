from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework.report.allure_exporter import export_run_to_allure


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id")
    parser.add_argument("--run-dir")
    parser.add_argument("--output-dir")
    parser.add_argument("--no-clean", action="store_true")
    args = parser.parse_args()

    if not args.run_id and not args.run_dir:
        parser.error("one of --run-id or --run-dir is required")
    if args.run_id and args.run_dir:
        parser.error("--run-id and --run-dir are mutually exclusive")

    run_dir = Path(args.run_dir) if args.run_dir else Path("output") / "runs" / args.run_id
    output_dir = Path(args.output_dir) if args.output_dir else None
    results_dir = export_run_to_allure(
        run_dir,
        results_dir=output_dir,
        clean=not args.no_clean,
    )
    print(results_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
