from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ToolsConfig:
    dingo_bin: str = "dingo"


@dataclass(frozen=True)
class PathsConfig:
    output_dir: Path
    temp_dir: Path


@dataclass(frozen=True)
class ControllerConfig:
    tools: ToolsConfig
    paths: PathsConfig
    logging_level: str = "INFO"


@dataclass(frozen=True)
class SshConfig:
    user: str
    port: int = 22
    key_file: str = "~/.ssh/id_rsa"
    connect_timeout_seconds: int = 10
    command_timeout_seconds: int = 120


@dataclass(frozen=True)
class FilesystemConfig:
    meta_url: str
    mds_addr: str
    fs_name: str = ""


@dataclass(frozen=True)
class ClientNode:
    id: str
    host: str
    mount_point: str
    client_conf: str
    mount_vars: dict[str, Any] = field(default_factory=dict)
    log_dirs: list[str] = field(default_factory=list)
    cache_dirs: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CacheNode:
    id: str
    host: str
    cache_conf: str
    stop_cmd: str
    cache_id: str = ""
    listen_ip: str = ""
    listen_port: int = 0
    log_dirs: list[str] = field(default_factory=list)
    cache_dirs: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ClusterConfig:
    name: str
    ssh: SshConfig
    filesystem: FilesystemConfig
    command_templates: dict[str, dict[str, str]]
    clients: list[ClientNode]
    cache_nodes: list[CacheNode]
    bvar_enabled: bool
    bvar_path: str


@dataclass(frozen=True)
class ScenarioDefaults:
    config_mode: str = "conf"
    cache_cleanup: bool = True
    fail_fast: bool = False
    parallel: bool = False
    operation_retry: dict[str, Any] = field(
        default_factory=lambda: {
            "attempts": 3,
            "interval_seconds": 5,
            "timeout_seconds": 60,
        }
    )


@dataclass(frozen=True)
class ScenarioConfig:
    name: str
    description: str
    profile: dict[str, Any]
    testcases: list[str]
    config_mode: str
    cache_cleanup: bool
    fail_fast: bool
    parallel: bool


@dataclass(frozen=True)
class TestSuiteConfig:
    name: str
    description: str
    scenarios: list[str] | str


@dataclass(frozen=True)
class ScenariosConfig:
    defaults: ScenarioDefaults
    items: list[ScenarioConfig]
    suites: dict[str, TestSuiteConfig] = field(default_factory=dict)
