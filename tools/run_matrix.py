from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework.config.loader import load_cluster, load_controller, load_scenarios
from framework.health.checks import collect_cluster_health
from framework.orchestrator.scenario_runner import ScenarioRunner
from framework.remote.ssh import SshCommandRunner
from framework.report.allure_exporter import export_run_to_allure
from framework.report.summary import (
    build_real_summary,
    write_real_summary,
    write_run_summary,
)


POSTFLIGHT_HEALTH_ATTEMPTS = 6
POSTFLIGHT_HEALTH_INTERVAL_SECONDS = 5


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--controller", default="config/controller.yaml")
    parser.add_argument("--cluster", default="config/clusters/default_3c3cache.yaml")
    parser.add_argument("--scenarios", default="config/scenarios.yaml")
    parser.add_argument("--scenario")
    parser.add_argument("--suite")
    parser.add_argument("--case", dest="case_path")
    parser.add_argument("--run-id", default="manual-run")
    parser.add_argument("--real", action="store_true")
    parser.add_argument("--health-only", action="store_true")
    parser.add_argument("--export-allure", action="store_true")
    parser.add_argument("--allure-results")
    args = parser.parse_args()

    if args.health_only and not args.real:
        parser.error("--health-only requires --real")
    if (args.export_allure or args.allure_results) and not args.real:
        parser.error("--export-allure and --allure-results require --real")

    project_root = Path.cwd()
    controller = load_controller(Path(args.controller), project_root)
    scenarios = load_scenarios(Path(args.scenarios))
    runner = ScenarioRunner(controller.paths.output_dir)

    selected = scenarios.items
    if args.scenario:
        selected = [scenario for scenario in selected if scenario.name == args.scenario]
        if not selected:
            parser.error(f"unknown scenario: {args.scenario}")

    if args.real:
        if not args.scenario and not args.suite:
            parser.error("--real requires --scenario or --suite")
        if args.scenario and args.suite:
            parser.error("--real accepts only one of --scenario or --suite")
        if args.suite and args.case_path:
            parser.error("--case can only be used with --scenario")
        if args.health_only and args.case_path:
            parser.error("--health-only cannot be used with --case")
        cluster = load_cluster(Path(args.cluster))
        health_runner = SshCommandRunner(cluster.ssh)
        real_scenarios = _select_real_scenarios(
            scenarios.items,
            scenario_name=args.scenario,
            suite=args.suite,
            suites=scenarios.suites,
            parser=parser,
        )
        suite_start_time = time.monotonic()
        scenario_summaries = []
        statuses = []
        for scenario in real_scenarios:
            if args.health_only:
                summary = _run_health_only_scenario(
                    controller_output_dir=controller.paths.output_dir,
                    cluster=cluster,
                    health_runner=health_runner,
                    scenario=scenario,
                    run_id=args.run_id,
                    dingo_bin=controller.tools.dingo_bin,
                )
            else:
                summary = _run_real_scenario(
                    runner=runner,
                    controller_output_dir=controller.paths.output_dir,
                    cluster=cluster,
                    health_runner=health_runner,
                    scenario=scenario,
                    run_id=args.run_id,
                    case_path=Path(args.case_path) if args.case_path else None,
                    dingo_bin=controller.tools.dingo_bin,
                )
            scenario_summaries.append(summary)
            statuses.append(str(summary["status"]))
        if args.suite:
            write_run_summary(
                run_dir=controller.paths.output_dir / "runs" / args.run_id,
                run_id=args.run_id,
                suite=args.suite,
                scenario_summaries=scenario_summaries,
                duration_seconds=time.monotonic() - suite_start_time,
            )
        if args.export_allure or args.allure_results:
            run_dir = controller.paths.output_dir / "runs" / args.run_id
            results_dir = (
                Path(args.allure_results)
                if args.allure_results
                else run_dir / "allure-results"
            )
            export_run_to_allure(run_dir, results_dir=results_dir, clean=True)
        return 0 if all(_real_status_ok(status) for status in statuses) else 1

    for scenario in selected:
        prepared = runner.prepare_scenario(scenario, args.run_id)
        print(f"{scenario.name}: {prepared.scenario_dir}")
    return 0


def _run_health_only_scenario(
    *,
    controller_output_dir: Path,
    cluster,
    health_runner,
    scenario,
    run_id: str,
    dingo_bin: str,
) -> dict:
    start_time = time.monotonic()
    health = {
        "health_only": collect_cluster_health(
            cluster,
            health_runner,
            dingo_bin=dingo_bin,
            cache_group_name=_cache_group_name(scenario),
        )
    }
    scenario_dir = controller_output_dir / "runs" / run_id / "scenarios" / scenario.name
    duration_seconds = time.monotonic() - start_time
    summary_path = write_real_summary(
        scenario_dir=scenario_dir,
        run_id=run_id,
        scenario_name=scenario.name,
        case_paths=[],
        results=[],
        duration_seconds=duration_seconds,
        health=health,
    )
    summary = build_real_summary(
        run_id=run_id,
        scenario_name=scenario.name,
        case_paths=[],
        results=[],
        duration_seconds=duration_seconds,
        health=health,
    )
    summary["summary_path"] = str(summary_path)
    print(f"{scenario.name}: health-only {summary['status']} {scenario_dir}")
    return summary


def _run_real_scenario(
    *,
    runner: ScenarioRunner,
    controller_output_dir: Path,
    cluster,
    health_runner,
    scenario,
    run_id: str,
    case_path: Path | None,
    dingo_bin: str,
) -> dict:
    case_paths = (
        [case_path] if case_path else [Path(path) for path in scenario.testcases]
    )
    start_time = time.monotonic()
    preflight = collect_cluster_health(
        cluster,
        health_runner,
        dingo_bin=dingo_bin,
        cache_group_name=_cache_group_name(scenario),
    )
    executed_case_paths = []
    results = []
    for current_case_path in case_paths:
        result = runner.run_real_baseline(
            scenario=scenario,
            cluster=cluster,
            case_path=current_case_path,
            run_id=run_id,
            dingo_bin=dingo_bin,
        )
        executed_case_paths.append(current_case_path)
        results.append(result)
        print(
            f"{scenario.name}: {result['status']} "
            f"{current_case_path} {result['scenario_dir']}"
        )
        if result["status"] == "failed" and scenario.fail_fast:
            break

    scenario_dir = controller_output_dir / "runs" / run_id / "scenarios" / scenario.name
    if results:
        scenario_dir = Path(str(results[-1]["scenario_dir"]))
    duration_seconds = time.monotonic() - start_time
    postflight = _collect_postflight_health(
        cluster,
        health_runner,
        dingo_bin=dingo_bin,
        cache_group_name=_cache_group_name(scenario),
    )
    health = {"preflight": preflight, "postflight": postflight}
    write_real_summary(
        scenario_dir=scenario_dir,
        run_id=run_id,
        scenario_name=scenario.name,
        case_paths=executed_case_paths,
        results=results,
        duration_seconds=duration_seconds,
        health=health,
    )
    summary = build_real_summary(
        run_id=run_id,
        scenario_name=scenario.name,
        case_paths=executed_case_paths,
        results=results,
        duration_seconds=duration_seconds,
        health=health,
    )
    summary["summary_path"] = str(scenario_dir / "summary.json")
    return summary


def _collect_postflight_health(
    cluster,
    health_runner,
    *,
    dingo_bin: str,
    cache_group_name: str,
) -> dict:
    health = {}
    for attempt in range(POSTFLIGHT_HEALTH_ATTEMPTS):
        health = collect_cluster_health(
            cluster,
            health_runner,
            dingo_bin=dingo_bin,
            cache_group_name=cache_group_name,
        )
        if health.get("status") == "clean":
            return health
        if attempt < POSTFLIGHT_HEALTH_ATTEMPTS - 1:
            time.sleep(POSTFLIGHT_HEALTH_INTERVAL_SECONDS)
    return health


def _select_real_scenarios(all_scenarios, *, scenario_name, suite, suites, parser):
    if scenario_name:
        selected = [
            scenario for scenario in all_scenarios if scenario.name == scenario_name
        ]
        if not selected:
            parser.error(f"unknown scenario: {scenario_name}")
        return selected

    suite_config = suites.get(suite)
    if suite_config is None:
        parser.error(f"unknown suite: {suite}")
    if suite_config.scenarios == "*":
        return list(all_scenarios)

    names = suite_config.scenarios
    by_name = {scenario.name: scenario for scenario in all_scenarios}
    missing = [name for name in names if name not in by_name]
    if missing:
        parser.error(
            f"suite {suite} references unknown scenarios: {', '.join(missing)}"
        )
    return [by_name[name] for name in names]


def _cache_group_name(scenario) -> str:
    cache_profile = dict(scenario.profile.get("cache", {}))
    client_profile = dict(scenario.profile.get("client", {}))
    return str(
        cache_profile.get("group_name")
        or client_profile.get("cache_group")
        or "default"
    )


def _real_status_ok(status: str) -> bool:
    return status in {"passed", "allowed_failure"}


if __name__ == "__main__":
    raise SystemExit(main())
