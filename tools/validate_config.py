from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework.case.loader import load_case
from framework.config.errors import ConfigError
from framework.config.loader import load_cluster, load_controller, load_scenarios


CLIENT_TEMPLATE_KEYS = ("mount_cmd", "umount_cmd", "stats_cmd")
CACHE_TEMPLATE_KEYS = ("start_cmd", "list_groups_cmd", "list_members_cmd")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--controller", default="config/controller.yaml")
    parser.add_argument("--cluster", default="config/clusters/default_3c3cache.yaml")
    parser.add_argument("--scenarios", default="config/scenarios.yaml")
    args = parser.parse_args()

    project_root = Path.cwd()
    try:
        issues = validate_config(
            controller_path=Path(args.controller),
            cluster_path=Path(args.cluster),
            scenarios_path=Path(args.scenarios),
            project_root=project_root,
        )
    except ConfigError as exc:
        issues = [str(exc)]

    if issues:
        print("config validation: failed")
        for issue in issues:
            print(f"- {issue}")
        return 1

    print("config validation: passed")
    return 0


def validate_config(
    *,
    controller_path: Path,
    cluster_path: Path,
    scenarios_path: Path,
    project_root: Path,
) -> list[str]:
    load_controller(controller_path, project_root)
    cluster = load_cluster(cluster_path)
    scenarios = load_scenarios(scenarios_path)

    issues: list[str] = []
    issues.extend(_validate_command_templates(cluster, scenarios.items))
    issues.extend(_validate_cluster_paths(cluster))
    issues.extend(_validate_scenarios(scenarios.items, project_root))
    issues.extend(_validate_cache_compatibility(cluster, scenarios.items))
    return issues


def _validate_command_templates(cluster, scenario_items) -> list[str]:
    issues: list[str] = []
    templates = cluster.command_templates
    client_templates = templates.get("client", {})
    for key in CLIENT_TEMPLATE_KEYS:
        if not str(client_templates.get(key, "")).strip():
            issues.append(f"missing command_templates.client.{key}")

    if cluster.cache_nodes or any(_scenario_uses_cache(scenario) for scenario in scenario_items):
        cache_templates = templates.get("cache", {})
        for key in CACHE_TEMPLATE_KEYS:
            if not str(cache_templates.get(key, "")).strip():
                issues.append(f"missing command_templates.cache.{key}")
    return issues


def _validate_cluster_paths(cluster) -> list[str]:
    issues: list[str] = []
    for client in cluster.clients:
        if not str(client.client_conf).strip():
            issues.append(f"client {client.id} has empty client_conf")
        if not str(client.mount_point).strip():
            issues.append(f"client {client.id} has empty mount_point")
    for cache_node in cluster.cache_nodes:
        if not str(cache_node.cache_conf).strip():
            issues.append(f"cache node {cache_node.id} has empty cache_conf")
        if not str(cache_node.stop_cmd).strip():
            issues.append(f"cache node {cache_node.id} has empty stop_cmd")
    return issues


def _validate_scenarios(scenario_items, project_root: Path) -> list[str]:
    issues: list[str] = []
    case_ids: dict[str, str] = {}
    for scenario in scenario_items:
        for case_path_text in scenario.testcases:
            case_path = _resolve_project_path(project_root, str(case_path_text))
            if not case_path.is_file():
                issues.append(
                    f"scenario {scenario.name} references missing testcase: {case_path_text}"
                )
                continue
            try:
                case = load_case(case_path)
            except ConfigError as exc:
                issues.append(f"scenario {scenario.name} has invalid testcase {case_path_text}: {exc}")
                continue
            previous_path = case_ids.get(case.id)
            if previous_path is not None and previous_path != str(case_path_text):
                issues.append(
                    f"duplicate testcase id {case.id}: {previous_path}, {case_path_text}"
                )
            else:
                case_ids[case.id] = str(case_path_text)
    return issues


def _validate_cache_compatibility(cluster, scenario_items) -> list[str]:
    issues: list[str] = []
    for scenario in scenario_items:
        client_profile = dict(scenario.profile.get("client", {}))
        cache_profile = dict(scenario.profile.get("cache", {}))
        if _scenario_uses_cache(scenario) and not cluster.cache_nodes:
            issues.append(
                f"scenario {scenario.name} uses cache but cluster has no cache_nodes"
            )

        client_group = str(client_profile.get("cache_group") or "")
        cache_group = str(cache_profile.get("group_name") or "")
        if client_group and cache_group and client_group != cache_group:
            issues.append(
                f"scenario {scenario.name} client.cache_group {client_group} "
                f"does not match cache.group_name {cache_group}"
            )
        if client_group and not cache_profile:
            issues.append(
                f"scenario {scenario.name} sets client.cache_group but has no cache profile"
            )
    return issues


def _scenario_uses_cache(scenario) -> bool:
    client_profile = dict(scenario.profile.get("client", {}))
    return bool(scenario.profile.get("cache")) or bool(client_profile.get("cache_group"))


def _resolve_project_path(project_root: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else project_root / path


if __name__ == "__main__":
    raise SystemExit(main())
