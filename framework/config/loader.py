from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from framework.config.errors import ConfigError
from framework.config.models import (
    CacheNode,
    ClientNode,
    ClusterConfig,
    ControllerConfig,
    FilesystemConfig,
    PathsConfig,
    ScenarioConfig,
    ScenarioDefaults,
    ScenariosConfig,
    SshConfig,
    TestSuiteConfig,
    ToolsConfig,
)


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError as exc:
        raise ConfigError(f"config file not found: {path}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"config root must be a mapping: {path}")
    return raw


def _resolve_project_path(project_root: Path, value: str) -> Path:
    p = Path(value).expanduser()
    return p if p.is_absolute() else project_root / p


def load_controller(path: Path, project_root: Path) -> ControllerConfig:
    if path.exists():
        raw = _read_yaml(path)
    else:
        raw = {}
    tools_raw = raw.get("tools", {})
    paths_raw = raw.get("paths", {})
    logging_raw = raw.get("logging", {})
    return ControllerConfig(
        tools=ToolsConfig(dingo_bin=str(tools_raw.get("dingo_bin", "dingo"))),
        paths=PathsConfig(
            output_dir=_resolve_project_path(
                project_root, str(paths_raw.get("output_dir", "output"))
            ),
            temp_dir=_resolve_project_path(
                project_root, str(paths_raw.get("temp_dir", ".tmp"))
            ),
        ),
        logging_level=str(logging_raw.get("level", "INFO")),
    )


def load_cluster(path: Path) -> ClusterConfig:
    raw = _read_yaml(path)
    cluster_raw = raw.get("cluster", {})
    if "name" not in cluster_raw:
        raise ConfigError("cluster.name is required")
    ssh_raw = raw.get("ssh", {})
    if "user" not in ssh_raw:
        raise ConfigError("ssh.user is required")
    fs_raw = raw.get("filesystem", {})
    if "meta_url" not in fs_raw:
        raise ConfigError("filesystem.meta_url is required")
    if "mds_addr" not in fs_raw:
        raise ConfigError("filesystem.mds_addr is required")

    clients = []
    for index, item in enumerate(raw.get("clients", [])):
        for field in ("id", "host", "mount_point", "client_conf"):
            if field not in item:
                raise ConfigError(f"clients[{index}].{field} is required")
        clients.append(
            ClientNode(
                id=str(item["id"]),
                host=str(item["host"]),
                mount_point=str(item["mount_point"]),
                client_conf=str(item["client_conf"]),
                mount_vars=dict(item.get("mount_vars", {})),
                log_dirs=list(item.get("log_dirs", [])),
                cache_dirs=list(item.get("cache_dirs", [])),
            )
        )

    cache_nodes = []
    for index, item in enumerate(raw.get("cache_nodes", [])):
        for field in ("id", "host", "cache_conf", "stop_cmd"):
            if field not in item:
                raise ConfigError(f"cache_nodes[{index}].{field} is required")
        cache_nodes.append(
            CacheNode(
                id=str(item["id"]),
                host=str(item["host"]),
                cache_conf=str(item["cache_conf"]),
                stop_cmd=str(item["stop_cmd"]),
                cache_id=str(item.get("cache_id", "")),
                listen_ip=str(item.get("listen_ip", "")),
                listen_port=int(item.get("listen_port", 0) or 0),
                log_dirs=list(item.get("log_dirs", [])),
                cache_dirs=list(item.get("cache_dirs", [])),
            )
        )

    metrics_raw = raw.get("metrics", {}).get("bvar", {})
    return ClusterConfig(
        name=str(cluster_raw["name"]),
        ssh=SshConfig(
            user=str(ssh_raw["user"]),
            port=int(ssh_raw.get("port", 22)),
            key_file=str(ssh_raw.get("key_file", "~/.ssh/id_rsa")),
            connect_timeout_seconds=int(
                ssh_raw.get("connect_timeout_seconds", 10)
            ),
            command_timeout_seconds=int(ssh_raw.get("command_timeout_seconds", 120)),
        ),
        filesystem=FilesystemConfig(
            fs_name=str(fs_raw.get("fs_name", "")),
            meta_url=str(fs_raw["meta_url"]),
            mds_addr=str(fs_raw["mds_addr"]),
        ),
        command_templates=dict(raw.get("command_templates", {})),
        clients=clients,
        cache_nodes=cache_nodes,
        bvar_enabled=bool(metrics_raw.get("enabled", True)),
        bvar_path=str(metrics_raw.get("path", "/vars")),
    )


def load_scenarios(path: Path) -> ScenariosConfig:
    raw = _read_yaml(path)
    defaults_raw = raw.get("defaults", {})
    defaults = ScenarioDefaults(
        config_mode=str(defaults_raw.get("config_mode", "conf")),
        cache_cleanup=bool(defaults_raw.get("cache_cleanup", True)),
        fail_fast=bool(defaults_raw.get("fail_fast", False)),
        parallel=bool(defaults_raw.get("parallel", False)),
        operation_retry=dict(
            defaults_raw.get(
                "operation_retry",
                {"attempts": 3, "interval_seconds": 5, "timeout_seconds": 60},
            )
        ),
    )

    items = []
    for index, item in enumerate(raw.get("scenarios", [])):
        for field in ("name", "profile", "testcases"):
            if field not in item:
                raise ConfigError(f"scenarios[{index}].{field} is required")
        items.append(
            ScenarioConfig(
                name=str(item["name"]),
                description=str(item.get("description", "")),
                profile=dict(item["profile"]),
                testcases=list(item["testcases"]),
                config_mode=str(item.get("config_mode", defaults.config_mode)),
                cache_cleanup=bool(
                    item.get("cache_cleanup", defaults.cache_cleanup)
                ),
                fail_fast=bool(item.get("fail_fast", defaults.fail_fast)),
                parallel=bool(item.get("parallel", defaults.parallel)),
            )
        )

    if not items:
        raise ConfigError("scenarios must contain at least one item")

    suites = _load_suites(raw.get("suites", {}), items)
    return ScenariosConfig(defaults=defaults, items=items, suites=suites)


def _load_suites(
    raw_suites: Any, scenario_items: list[ScenarioConfig]
) -> dict[str, TestSuiteConfig]:
    if raw_suites is None:
        return {}
    if not isinstance(raw_suites, dict):
        raise ConfigError("suites must be a mapping")

    known_scenarios = {scenario.name for scenario in scenario_items}
    suites: dict[str, TestSuiteConfig] = {}
    for suite_name, suite_raw in raw_suites.items():
        if not isinstance(suite_raw, dict):
            raise ConfigError(f"suites.{suite_name} must be a mapping")
        suite_scenarios = suite_raw.get("scenarios")
        if suite_scenarios == "*":
            scenarios: list[str] | str = "*"
        elif isinstance(suite_scenarios, list):
            scenarios = [str(name) for name in suite_scenarios]
            missing = [name for name in scenarios if name not in known_scenarios]
            if missing:
                raise ConfigError(
                    f"suites.{suite_name} references unknown scenarios: "
                    f"{', '.join(missing)}"
                )
        else:
            raise ConfigError(f"suites.{suite_name}.scenarios must be a list or '*'")
        suites[str(suite_name)] = TestSuiteConfig(
            name=str(suite_name),
            description=str(suite_raw.get("description", "")),
            scenarios=scenarios,
        )
    return suites
