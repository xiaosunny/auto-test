from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework.config.loader import load_scenarios


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenarios", default="config/scenarios.yaml")
    display = parser.add_mutually_exclusive_group()
    display.add_argument("--suites", action="store_true")
    display.add_argument("--suite")
    display.add_argument("--scenarios-only", action="store_true")
    args = parser.parse_args()

    config = load_scenarios(Path(args.scenarios))
    if args.suites:
        for suite_name, suite_config in config.suites.items():
            _print_suite(config, suite_name, suite_config)
        return 0

    if args.suite:
        suite_config = config.suites.get(args.suite)
        if suite_config is None:
            parser.error(f"unknown suite: {args.suite}")
        _print_suite(config, args.suite, suite_config)
        return 0

    for scenario in config.items:
        print(scenario.name)
    return 0


def _print_suite(config, suite_name: str, suite_config) -> None:
    description = suite_config.description
    print(f"{suite_name}: {description}" if description else suite_name)
    for scenario_name in _suite_scenarios(config, suite_config):
        print(f"  - {scenario_name}")


def _suite_scenarios(config, suite_config) -> list[str]:
    if suite_config.scenarios == "*":
        return [scenario.name for scenario in config.items]
    return [str(name) for name in suite_config.scenarios]


if __name__ == "__main__":
    raise SystemExit(main())
