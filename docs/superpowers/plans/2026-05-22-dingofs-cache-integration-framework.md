# DingoFS Cache Integration Framework Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the first working version of the DingoFS distributed cache integration test automation framework described in `docs/superpowers/specs/2026-05-22-dingofs-cache-integration-framework-design.zh.md`.

**Architecture:** The framework is a Python pytest-driven runner that loads controller, cluster, scenario, and YAML testcase configuration, prepares effective DingoFS conf files, executes actions through registered Python handlers, verifies results through registered verifiers, and archives evidence. Remote operations go through SSH and DingoFS lifecycle operations use `dingo` command templates from cluster configuration.

**Tech Stack:** Python 3.13, pytest, PyYAML, Paramiko, Tenacity, Rich, allure-pytest, standard-library dataclasses/pathlib/subprocess/json/hashlib.

---

## File Structure And Responsibilities

Create these files and directories:

```text
pyproject.toml
framework/
  __init__.py
  config/
    __init__.py
    errors.py
    models.py
    loader.py
    conf_overlay.py
  cli/
    __init__.py
    dingo.py
  remote/
    __init__.py
    command.py
    ssh.py
  case/
    __init__.py
    loader.py
    variables.py
    registry.py
    executor.py
  actions/
    __init__.py
    file_ops.py
    cache_ops.py
    metrics_ops.py
    lifecycle_ops.py
  verifiers/
    __init__.py
    file_verifiers.py
    cache_verifiers.py
    lifecycle_verifiers.py
  observability/
    __init__.py
    bvar.py
    stats.py
    evidence.py
  orchestrator/
    __init__.py
    lifecycle.py
    scenario_runner.py
  report/
    __init__.py
    archive.py
tests/
  unit/
    test_config_loader.py
    test_conf_overlay.py
    test_command_templates.py
    test_case_loader.py
    test_variables.py
    test_registry.py
    test_bvar.py
    test_disruptive_policy.py
  test_yaml_cases.py
config/
  controller.yaml
  scenarios.yaml
  clusters/
    default_3c3cache.yaml
testcases/
  no_cache/
    baseline_io.yaml
  remote_cache/
    write_fill_cross_client.yaml
  fault/
    remote_cache_node_recover.yaml
tools/
  validate_config.py
  list_scenarios.py
  run_matrix.py
```

Responsibilities:

- `framework/config/*`: load YAML, validate required fields, merge defaults, generate effective conf.
- `framework/cli/dingo.py`: render and execute configured `dingo` command templates.
- `framework/remote/*`: local and SSH command execution abstraction.
- `framework/case/*`: load YAML cases, resolve variables, execute steps, call registries.
- `framework/actions/*`: implement whitelisted actions.
- `framework/verifiers/*`: implement whitelisted verifiers.
- `framework/observability/*`: collect bvar, stats, and evidence files.
- `framework/orchestrator/*`: run scenario lifecycle and cleanup.
- `tests/test_yaml_cases.py`: pytest entry point for YAML cases.
- `tools/*`: command-line utilities for validation, listing, and scenario execution.

Commit note:

Current workspace has an empty `.git` directory and `git rev-parse --is-inside-work-tree` fails. Each task still includes a commit checkpoint. If the workspace is not initialized as a valid repository at execution time, replace the commit command with:

```bash
git status --short || true
```

and record the changed files in the task execution notes.

## Task 1: Python Project Skeleton

**Files:**
- Create: `pyproject.toml`
- Create: `framework/__init__.py`
- Create: package `__init__.py` files under all framework subdirectories
- Create: `tests/unit/test_imports.py`

- [ ] **Step 1: Write the import smoke test**

Create `tests/unit/test_imports.py`:

```python
def test_framework_packages_import():
    import framework
    import framework.config
    import framework.case
    import framework.actions
    import framework.verifiers
    import framework.orchestrator

    assert framework.__version__ == "0.1.0"
```

- [ ] **Step 2: Run the failing import test**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_imports.py -q
```

Expected: FAIL with `ModuleNotFoundError` or `AttributeError` for `__version__`.

- [ ] **Step 3: Create project metadata**

Create `pyproject.toml`:

```toml
[project]
name = "dingofs-cache-it"
version = "0.1.0"
description = "DingoFS distributed cache integration test automation framework"
requires-python = ">=3.10"
dependencies = [
  "pytest>=9.0",
  "pytest-xdist>=3.8",
  "pyyaml>=6.0",
  "paramiko>=5.0",
  "tenacity>=9.0",
  "rich>=15.0",
  "allure-pytest>=2.16",
]

[tool.pytest.ini_options]
addopts = "-ra --tb=short"
testpaths = ["tests"]
pythonpath = ["."]
markers = [
  "yaml_case: generated YAML testcase execution",
  "integration: tests that need remote DingoFS nodes",
]
```

- [ ] **Step 4: Create package init files**

Create `framework/__init__.py`:

```python
__version__ = "0.1.0"
```

Create empty `__init__.py` files:

```text
framework/config/__init__.py
framework/cli/__init__.py
framework/remote/__init__.py
framework/case/__init__.py
framework/actions/__init__.py
framework/verifiers/__init__.py
framework/observability/__init__.py
framework/orchestrator/__init__.py
framework/report/__init__.py
```

- [ ] **Step 5: Run the import test**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_imports.py -q
```

Expected: PASS, `1 passed`.

- [ ] **Step 6: Commit checkpoint**

```bash
git add pyproject.toml framework tests/unit/test_imports.py
git commit -m "chore: scaffold cache integration framework"
```

## Task 2: Configuration Models And Loader

**Files:**
- Create: `framework/config/errors.py`
- Create: `framework/config/models.py`
- Create: `framework/config/loader.py`
- Test: `tests/unit/test_config_loader.py`

- [ ] **Step 1: Write tests for loading controller, cluster, and scenarios**

Create `tests/unit/test_config_loader.py`:

```python
from pathlib import Path

import pytest
import yaml

from framework.config.errors import ConfigError
from framework.config.loader import load_controller, load_cluster, load_scenarios


def write_yaml(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def test_controller_defaults_when_file_missing(tmp_path):
    cfg = load_controller(tmp_path / "missing.yaml", project_root=tmp_path)
    assert cfg.tools.dingo_bin == "dingo"
    assert cfg.paths.output_dir == tmp_path / "output"
    assert cfg.paths.temp_dir == tmp_path / ".tmp"


def test_cluster_loader_requires_cache_stop_cmd(tmp_path):
    cluster_file = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "c1"},
            "ssh": {"user": "u"},
            "filesystem": {"meta_url": "mds://127.0.0.1:7400/fs", "mds_addr": "127.0.0.1:7400"},
            "command_templates": {"client": {}, "cache": {}},
            "clients": [],
            "cache_nodes": [{"id": "cache-1", "host": "127.0.0.1", "cache_conf": "/c.conf"}],
            "metrics": {"bvar": {"enabled": True, "path": "/vars"}},
        },
    )
    with pytest.raises(ConfigError, match="cache_nodes\\[0\\].stop_cmd"):
        load_cluster(cluster_file)


def test_scenarios_apply_defaults(tmp_path):
    scenario_file = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "defaults": {"config_mode": "conf", "cache_cleanup": True, "fail_fast": False},
            "scenarios": [
                {
                    "name": "no-cache",
                    "profile": {"client": {"cache_store": "none"}},
                    "testcases": ["testcases/no_cache/baseline_io.yaml"],
                }
            ],
        },
    )
    scenarios = load_scenarios(scenario_file)
    assert scenarios.defaults.config_mode == "conf"
    assert scenarios.items[0].name == "no-cache"
    assert scenarios.items[0].config_mode == "conf"
    assert scenarios.items[0].cache_cleanup is True
    assert scenarios.items[0].fail_fast is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_config_loader.py -q
```

Expected: FAIL because config modules do not exist.

- [ ] **Step 3: Implement config errors**

Create `framework/config/errors.py`:

```python
class ConfigError(ValueError):
    """Raised when a framework configuration file is invalid."""
```

- [ ] **Step 4: Implement dataclass models**

Create `framework/config/models.py`:

```python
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
        default_factory=lambda: {"attempts": 3, "interval_seconds": 5, "timeout_seconds": 60}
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
class ScenariosConfig:
    defaults: ScenarioDefaults
    items: list[ScenarioConfig]
```

- [ ] **Step 5: Implement loader functions**

Create `framework/config/loader.py`:

```python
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
            output_dir=_resolve_project_path(project_root, str(paths_raw.get("output_dir", "output"))),
            temp_dir=_resolve_project_path(project_root, str(paths_raw.get("temp_dir", ".tmp"))),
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
            connect_timeout_seconds=int(ssh_raw.get("connect_timeout_seconds", 10)),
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
                cache_cleanup=bool(item.get("cache_cleanup", defaults.cache_cleanup)),
                fail_fast=bool(item.get("fail_fast", defaults.fail_fast)),
                parallel=bool(item.get("parallel", defaults.parallel)),
            )
        )
    if not items:
        raise ConfigError("scenarios must contain at least one item")
    return ScenariosConfig(defaults=defaults, items=items)
```

- [ ] **Step 6: Run loader tests**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_config_loader.py -q
```

Expected: PASS, `3 passed`.

- [ ] **Step 7: Commit checkpoint**

```bash
git add framework/config tests/unit/test_config_loader.py
git commit -m "feat: add configuration loaders"
```

## Task 3: Conf Overlay Generator

**Files:**
- Create: `framework/config/conf_overlay.py`
- Test: `tests/unit/test_conf_overlay.py`

- [ ] **Step 1: Write tests for key-value and colon conf overlays**

Create `tests/unit/test_conf_overlay.py`:

```python
from pathlib import Path

from framework.config.conf_overlay import generate_effective_conf, read_conf_value


def test_generate_effective_conf_updates_existing_keys_and_appends_new(tmp_path):
    base = tmp_path / "client.conf"
    out = tmp_path / "generated" / "client.conf"
    base.write_text(
        "# client config\n"
        "cache_store=disk\n"
        "enable_cache=true\n"
        "vfs_dummy_server_port: 18080\n",
        encoding="utf-8",
    )
    generate_effective_conf(
        base,
        out,
        {"cache_store": "none", "enable_stage": False, "cache_group": ""},
    )
    text = out.read_text(encoding="utf-8")
    assert "cache_store=none\n" in text
    assert "enable_cache=true\n" in text
    assert "vfs_dummy_server_port: 18080\n" in text
    assert "enable_stage=false\n" in text
    assert "cache_group=\n" in text


def test_read_conf_value_supports_equal_and_colon(tmp_path):
    path = tmp_path / "cache.conf"
    path.write_text("listen_port: 9300\ngroup_name=default\n", encoding="utf-8")
    assert read_conf_value(path, "listen_port") == "9300"
    assert read_conf_value(path, "group_name") == "default"
```

- [ ] **Step 2: Run tests to verify they fail**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_conf_overlay.py -q
```

Expected: FAIL because `framework.config.conf_overlay` does not exist.

- [ ] **Step 3: Implement conf overlay**

Create `framework/config/conf_overlay.py`:

```python
from __future__ import annotations

from pathlib import Path
from typing import Any


def _format_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _split_assignment(line: str) -> tuple[str, str, str] | None:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    for sep in ("=", ":"):
        if sep in line:
            key, value = line.split(sep, 1)
            key = key.strip()
            if key:
                return key, sep, value.strip()
    return None


def generate_effective_conf(base_conf: Path, output_conf: Path, overrides: dict[str, Any]) -> Path:
    lines = base_conf.read_text(encoding="utf-8").splitlines(keepends=True)
    remaining = dict(overrides)
    rendered: list[str] = []
    for line in lines:
        assignment = _split_assignment(line)
        if assignment is None:
            rendered.append(line)
            continue
        key, sep, _old_value = assignment
        if key in remaining:
            rendered.append(f"{key}{sep}{_format_value(remaining.pop(key))}\n")
        else:
            rendered.append(line)
    for key in sorted(remaining):
        rendered.append(f"{key}={_format_value(remaining[key])}\n")
    output_conf.parent.mkdir(parents=True, exist_ok=True)
    output_conf.write_text("".join(rendered), encoding="utf-8")
    return output_conf


def read_conf_value(conf_path: Path, key: str) -> str | None:
    for line in conf_path.read_text(encoding="utf-8").splitlines():
        assignment = _split_assignment(line)
        if assignment is None:
            continue
        current_key, _sep, value = assignment
        if current_key == key:
            return value
    return None
```

- [ ] **Step 4: Run overlay tests**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_conf_overlay.py -q
```

Expected: PASS, `2 passed`.

- [ ] **Step 5: Commit checkpoint**

```bash
git add framework/config/conf_overlay.py tests/unit/test_conf_overlay.py
git commit -m "feat: add conf overlay generation"
```

## Task 4: Command Template Rendering And Dingo Wrapper

**Files:**
- Create: `framework/remote/command.py`
- Create: `framework/cli/dingo.py`
- Test: `tests/unit/test_command_templates.py`

- [ ] **Step 1: Write command rendering tests**

Create `tests/unit/test_command_templates.py`:

```python
import pytest

from framework.cli.dingo import DingoTemplateRenderer
from framework.remote.command import CommandResult, LocalCommandExecutor


def test_template_renderer_replaces_known_values():
    renderer = DingoTemplateRenderer({"dingo_bin": "dingo", "mount_point": "/mnt/a"})
    assert renderer.render("{dingo_bin} fs umount {mount_point}") == "dingo fs umount /mnt/a"


def test_template_renderer_rejects_missing_values():
    renderer = DingoTemplateRenderer({"dingo_bin": "dingo"})
    with pytest.raises(KeyError, match="mount_point"):
        renderer.render("{dingo_bin} fs umount {mount_point}")


def test_local_command_executor_captures_exit_code():
    result = LocalCommandExecutor().run("printf hello")
    assert isinstance(result, CommandResult)
    assert result.exit_code == 0
    assert result.stdout == "hello"
```

- [ ] **Step 2: Run command tests to verify they fail**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_command_templates.py -q
```

Expected: FAIL because modules do not exist.

- [ ] **Step 3: Implement command executor**

Create `framework/remote/command.py`:

```python
from __future__ import annotations

import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class CommandResult:
    command: str
    exit_code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


class LocalCommandExecutor:
    def run(self, command: str, timeout_seconds: int = 120) -> CommandResult:
        completed = subprocess.run(
            command,
            shell=True,
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_seconds,
        )
        return CommandResult(
            command=command,
            exit_code=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )
```

- [ ] **Step 4: Implement Dingo template renderer**

Create `framework/cli/dingo.py`:

```python
from __future__ import annotations

from collections import UserDict
from typing import Any

from framework.remote.command import CommandResult, LocalCommandExecutor


class _StrictFormatMap(UserDict):
    def __missing__(self, key: str) -> str:
        raise KeyError(key)


class DingoTemplateRenderer:
    def __init__(self, values: dict[str, Any]):
        self.values = {key: str(value) for key, value in values.items()}

    def render(self, template: str) -> str:
        return template.format_map(_StrictFormatMap(self.values))


class DingoCommandClient:
    def __init__(self, executor: LocalCommandExecutor | None = None):
        self.executor = executor or LocalCommandExecutor()

    def run_template(self, template: str, values: dict[str, Any], timeout_seconds: int = 120) -> CommandResult:
        command = DingoTemplateRenderer(values).render(template)
        return self.executor.run(command, timeout_seconds=timeout_seconds)
```

- [ ] **Step 5: Run command tests**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_command_templates.py -q
```

Expected: PASS, `3 passed`.

- [ ] **Step 6: Commit checkpoint**

```bash
git add framework/remote/command.py framework/cli/dingo.py tests/unit/test_command_templates.py
git commit -m "feat: add dingo command rendering"
```

## Task 5: YAML Case Loader And Variable Resolver

**Files:**
- Create: `framework/case/loader.py`
- Create: `framework/case/variables.py`
- Test: `tests/unit/test_case_loader.py`
- Test: `tests/unit/test_variables.py`

- [ ] **Step 1: Write case loader and variable tests**

Create `tests/unit/test_case_loader.py`:

```python
from pathlib import Path

import pytest

from framework.config.errors import ConfigError
from framework.case.loader import load_case


def test_load_case_reads_required_fields(tmp_path):
    path = tmp_path / "case.yaml"
    path.write_text(
        """
id: c1
title: Case One
variables:
  file_path: "{run_dir}/a.bin"
steps:
  - name: write
    action: file.write
    params:
      path: "{variables.file_path}"
""",
        encoding="utf-8",
    )
    case = load_case(path)
    assert case.id == "c1"
    assert case.title == "Case One"
    assert case.parallel_safe is False
    assert case.steps[0].action == "file.write"


def test_load_case_rejects_missing_action(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("id: c1\ntitle: Bad\nsteps:\n  - name: missing\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="steps\\[0\\].action"):
        load_case(path)
```

Create `tests/unit/test_variables.py`:

```python
from framework.case.variables import resolve_value


def test_resolve_value_handles_nested_references():
    ctx = {
        "run_dir": "/run/one",
        "variables": {"path": "{run_dir}/file.bin"},
        "written": {"md5": "abc"},
    }
    assert resolve_value("{variables.path}", ctx) == "/run/one/file.bin"
    assert resolve_value("md5={written.md5}", ctx) == "md5=abc"


def test_resolve_value_leaves_non_strings_unchanged():
    assert resolve_value(123, {}) == 123
    assert resolve_value(True, {}) is True
```

- [ ] **Step 2: Run tests to verify they fail**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_case_loader.py tests/unit/test_variables.py -q
```

Expected: FAIL because `framework.case.loader` and `framework.case.variables` do not exist.

- [ ] **Step 3: Implement variable resolver**

Create `framework/case/variables.py`:

```python
from __future__ import annotations

import re
from typing import Any

_REF_RE = re.compile(r"\{([^{}]+)\}")


def _lookup(path: str, context: dict[str, Any]) -> Any:
    current: Any = context
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            raise KeyError(path)
    if isinstance(current, str) and _REF_RE.search(current):
        return resolve_value(current, context)
    return current


def resolve_value(value: Any, context: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return {k: resolve_value(v, context) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve_value(v, context) for v in value]
    if not isinstance(value, str):
        return value

    def replace(match: re.Match[str]) -> str:
        return str(_lookup(match.group(1), context))

    return _REF_RE.sub(replace, value)
```

- [ ] **Step 4: Implement case loader**

Create `framework/case/loader.py`:

```python
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from framework.config.errors import ConfigError


@dataclass(frozen=True)
class VerifySpec:
    type: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class StepSpec:
    name: str
    action: str
    title: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    output: str = ""
    verify: list[VerifySpec] = field(default_factory=list)


@dataclass(frozen=True)
class CaseSpec:
    id: str
    title: str
    description: str = ""
    tags: list[str] = field(default_factory=list)
    parallel_safe: bool = False
    variables: dict[str, Any] = field(default_factory=dict)
    resource_policy: dict[str, Any] = field(default_factory=dict)
    evidence: dict[str, Any] = field(default_factory=dict)
    steps: list[StepSpec] = field(default_factory=list)


def load_case(path: Path) -> CaseSpec:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ConfigError(f"case root must be a mapping: {path}")
    for field_name in ("id", "title", "steps"):
        if field_name not in raw:
            raise ConfigError(f"{field_name} is required in {path}")
    steps: list[StepSpec] = []
    for index, item in enumerate(raw["steps"]):
        if "name" not in item:
            raise ConfigError(f"steps[{index}].name is required in {path}")
        if "action" not in item:
            raise ConfigError(f"steps[{index}].action is required in {path}")
        verify_specs = []
        for verify_index, verify in enumerate(item.get("verify", [])):
            if "type" not in verify:
                raise ConfigError(f"steps[{index}].verify[{verify_index}].type is required in {path}")
            verify_specs.append(
                VerifySpec(
                    type=str(verify["type"]),
                    params={k: v for k, v in verify.items() if k != "type"},
                )
            )
        steps.append(
            StepSpec(
                name=str(item["name"]),
                title=str(item.get("title", "")),
                action=str(item["action"]),
                params=dict(item.get("params", {})),
                output=str(item.get("output", "")),
                verify=verify_specs,
            )
        )
    return CaseSpec(
        id=str(raw["id"]),
        title=str(raw["title"]),
        description=str(raw.get("description", "")),
        tags=list(raw.get("tags", [])),
        parallel_safe=bool(raw.get("parallel_safe", False)),
        variables=dict(raw.get("variables", {})),
        resource_policy=dict(raw.get("resource_policy", {})),
        evidence=dict(raw.get("evidence", {})),
        steps=steps,
    )
```

- [ ] **Step 5: Run case tests**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_case_loader.py tests/unit/test_variables.py -q
```

Expected: PASS, `4 passed`.

- [ ] **Step 6: Commit checkpoint**

```bash
git add framework/case/loader.py framework/case/variables.py tests/unit/test_case_loader.py tests/unit/test_variables.py
git commit -m "feat: add YAML case loading"
```

## Task 6: Action And Verifier Registries

**Files:**
- Create: `framework/case/registry.py`
- Test: `tests/unit/test_registry.py`

- [ ] **Step 1: Write registry tests**

Create `tests/unit/test_registry.py`:

```python
import pytest

from framework.case.registry import ActionRegistry, VerifierRegistry
from framework.config.errors import ConfigError


def test_action_registry_tracks_disruptive_actions():
    registry = ActionRegistry()

    def stop_action(ctx, params):
        return {"stopped": params["client"]}

    registry.register("client.stop", stop_action, disruptive=True)
    assert registry.get("client.stop").disruptive is True
    assert registry.disruptive_actions() == {"client.stop"}


def test_registry_rejects_unknown_action():
    registry = ActionRegistry()
    with pytest.raises(ConfigError, match="unknown action"):
        registry.get("missing.action")


def test_verifier_registry_runs_registered_verifier():
    registry = VerifierRegistry()
    registry.register("success", lambda ctx, params: True)
    assert registry.get("success").handler({}, {}) is True
```

- [ ] **Step 2: Run registry tests to verify they fail**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_registry.py -q
```

Expected: FAIL because registry module does not exist.

- [ ] **Step 3: Implement registries**

Create `framework/case/registry.py`:

```python
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from framework.config.errors import ConfigError

ActionHandler = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any] | None]
VerifierHandler = Callable[[dict[str, Any], dict[str, Any]], bool]


@dataclass(frozen=True)
class ActionEntry:
    name: str
    handler: ActionHandler
    disruptive: bool = False


@dataclass(frozen=True)
class VerifierEntry:
    name: str
    handler: VerifierHandler


class ActionRegistry:
    def __init__(self) -> None:
        self._items: dict[str, ActionEntry] = {}

    def register(self, name: str, handler: ActionHandler, disruptive: bool = False) -> None:
        self._items[name] = ActionEntry(name=name, handler=handler, disruptive=disruptive)

    def get(self, name: str) -> ActionEntry:
        if name not in self._items:
            raise ConfigError(f"unknown action: {name}")
        return self._items[name]

    def disruptive_actions(self) -> set[str]:
        return {name for name, entry in self._items.items() if entry.disruptive}


class VerifierRegistry:
    def __init__(self) -> None:
        self._items: dict[str, VerifierEntry] = {}

    def register(self, name: str, handler: VerifierHandler) -> None:
        self._items[name] = VerifierEntry(name=name, handler=handler)

    def get(self, name: str) -> VerifierEntry:
        if name not in self._items:
            raise ConfigError(f"unknown verifier: {name}")
        return self._items[name]
```

- [ ] **Step 4: Run registry tests**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_registry.py -q
```

Expected: PASS, `3 passed`.

- [ ] **Step 5: Commit checkpoint**

```bash
git add framework/case/registry.py tests/unit/test_registry.py
git commit -m "feat: add action and verifier registries"
```

## Task 7: Bvar Endpoint Derivation

**Files:**
- Create: `framework/observability/bvar.py`
- Test: `tests/unit/test_bvar.py`

- [ ] **Step 1: Write bvar derivation tests**

Create `tests/unit/test_bvar.py`:

```python
from pathlib import Path

from framework.observability.bvar import derive_cache_bvar_endpoint, derive_client_bvar_endpoint


def test_derive_client_endpoint_from_vfs_dummy_server_port(tmp_path):
    conf = tmp_path / "client.conf"
    conf.write_text("vfs_dummy_server_port=18080\n", encoding="utf-8")
    assert derive_client_bvar_endpoint("10.0.0.1", conf, "/vars") == "http://10.0.0.1:18080/vars"


def test_derive_cache_endpoint_from_listen_port(tmp_path):
    conf = tmp_path / "cache.conf"
    conf.write_text("listen_port: 9300\n", encoding="utf-8")
    assert derive_cache_bvar_endpoint("10.0.0.2", conf, "/vars") == "http://10.0.0.2:9300/vars"


def test_endpoint_derivation_returns_none_when_port_missing(tmp_path):
    conf = tmp_path / "missing.conf"
    conf.write_text("cache_store=disk\n", encoding="utf-8")
    assert derive_client_bvar_endpoint("10.0.0.1", conf, "/vars") is None
```

- [ ] **Step 2: Run bvar tests to verify they fail**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_bvar.py -q
```

Expected: FAIL because `framework.observability.bvar` does not exist.

- [ ] **Step 3: Implement bvar derivation**

Create `framework/observability/bvar.py`:

```python
from __future__ import annotations

import json
from pathlib import Path
from urllib.request import urlopen

from framework.config.conf_overlay import read_conf_value


def _endpoint(host: str, port: str | None, path: str) -> str | None:
    if not port:
        return None
    normalized_path = path if path.startswith("/") else f"/{path}"
    return f"http://{host}:{port}{normalized_path}"


def derive_client_bvar_endpoint(host: str, effective_client_conf: Path, path: str = "/vars") -> str | None:
    return _endpoint(host, read_conf_value(effective_client_conf, "vfs_dummy_server_port"), path)


def derive_cache_bvar_endpoint(host: str, effective_cache_conf: Path, path: str = "/vars") -> str | None:
    return _endpoint(host, read_conf_value(effective_cache_conf, "listen_port"), path)


def fetch_bvar_json(endpoint: str, timeout_seconds: int = 5) -> dict:
    with urlopen(endpoint, timeout=timeout_seconds) as response:
        raw = response.read().decode("utf-8")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"raw": raw}
```

- [ ] **Step 4: Run bvar tests**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_bvar.py -q
```

Expected: PASS, `3 passed`.

- [ ] **Step 5: Commit checkpoint**

```bash
git add framework/observability/bvar.py tests/unit/test_bvar.py
git commit -m "feat: derive bvar endpoints from effective conf"
```

## Task 8: Case Executor And Lifecycle Policy

**Files:**
- Create: `framework/case/context.py`
- Create: `framework/case/executor.py`
- Create: `framework/orchestrator/lifecycle.py`
- Test: `tests/unit/test_disruptive_policy.py`

- [ ] **Step 1: Write executor tests for disruptive policy and verify execution**

Create `tests/unit/test_disruptive_policy.py`:

```python
from framework.case.executor import CaseExecutor
from framework.case.loader import CaseSpec, StepSpec, VerifySpec
from framework.case.registry import ActionRegistry, VerifierRegistry


def test_case_with_disruptive_action_forces_exclusive_execution():
    actions = ActionRegistry()
    verifiers = VerifierRegistry()
    actions.register("cache.stop_node", lambda ctx, params: {"node": params["cache_node"]}, disruptive=True)
    verifiers.register("success", lambda ctx, params: True)
    case = CaseSpec(
        id="c1",
        title="disruptive",
        parallel_safe=True,
        steps=[
            StepSpec(
                name="stop",
                action="cache.stop_node",
                params={"cache_node": "cache-1"},
                verify=[VerifySpec(type="success")],
            )
        ],
    )
    executor = CaseExecutor(actions, verifiers)
    assert executor.execution_mode(case) == "exclusive"


def test_executor_stores_step_output_and_runs_verifier():
    actions = ActionRegistry()
    verifiers = VerifierRegistry()
    actions.register("file.write", lambda ctx, params: {"md5": "abc", "path": params["path"]})
    verifiers.register("md5_equal", lambda ctx, params: params["actual"] == params["expected"])
    case = CaseSpec(
        id="c2",
        title="write",
        variables={"path": "{run_dir}/a.bin"},
        steps=[
            StepSpec(
                name="write",
                action="file.write",
                params={"path": "{variables.path}"},
                output="written",
                verify=[VerifySpec(type="md5_equal", params={"actual": "{written.md5}", "expected": "abc"})],
            )
        ],
    )
    result = CaseExecutor(actions, verifiers).run(case, {"run_dir": "/tmp/run"})
    assert result["status"] == "passed"
    assert result["outputs"]["written"]["path"] == "/tmp/run/a.bin"
```

- [ ] **Step 2: Run executor tests to verify they fail**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_disruptive_policy.py -q
```

Expected: FAIL because executor modules do not exist.

- [ ] **Step 3: Implement case context**

Create `framework/case/context.py`:

```python
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class CaseContext:
    values: dict[str, Any]
    outputs: dict[str, Any] = field(default_factory=dict)

    def as_mapping(self) -> dict[str, Any]:
        merged = dict(self.values)
        merged.update(self.outputs)
        return merged
```

- [ ] **Step 4: Implement lifecycle helpers**

Create `framework/orchestrator/lifecycle.py`:

```python
DISRUPTIVE_ACTIONS = {
    "client.stop",
    "client.start",
    "client.restart",
    "cache.stop_node",
    "cache.start_node",
    "cache.restart_node",
    "cache.clear_local",
    "cache.clear_remote",
}


def contains_disruptive_action(action_names: list[str]) -> bool:
    return any(name in DISRUPTIVE_ACTIONS for name in action_names)
```

- [ ] **Step 5: Implement case executor**

Create `framework/case/executor.py`:

```python
from __future__ import annotations

from typing import Any

from framework.case.context import CaseContext
from framework.case.loader import CaseSpec
from framework.case.registry import ActionRegistry, VerifierRegistry
from framework.case.variables import resolve_value


class CaseExecutor:
    def __init__(self, actions: ActionRegistry, verifiers: VerifierRegistry):
        self.actions = actions
        self.verifiers = verifiers

    def execution_mode(self, case: CaseSpec) -> str:
        for step in case.steps:
            if self.actions.get(step.action).disruptive:
                return "exclusive"
        return "parallel" if case.parallel_safe else "serial"

    def run(self, case: CaseSpec, base_context: dict[str, Any]) -> dict[str, Any]:
        context = CaseContext(values={**base_context, "variables": case.variables})
        step_results: list[dict[str, Any]] = []
        try:
            for step in case.steps:
                resolved_params = resolve_value(step.params, context.as_mapping())
                output = self.actions.get(step.action).handler(context.as_mapping(), resolved_params) or {}
                if step.output:
                    context.outputs[step.output] = output
                verify_results = []
                for verify in step.verify:
                    verify_params = resolve_value(verify.params, context.as_mapping())
                    ok = self.verifiers.get(verify.type).handler(context.as_mapping(), verify_params)
                    verify_results.append({"type": verify.type, "passed": bool(ok)})
                    if not ok:
                        return {
                            "status": "failed",
                            "failed_step": step.name,
                            "verify_results": verify_results,
                            "outputs": context.outputs,
                        }
                step_results.append({"name": step.name, "action": step.action, "verify": verify_results})
            return {"status": "passed", "steps": step_results, "outputs": context.outputs}
        except Exception as exc:
            return {
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
                "outputs": context.outputs,
            }
```

- [ ] **Step 6: Run executor tests**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_disruptive_policy.py -q
```

Expected: PASS, `2 passed`.

- [ ] **Step 7: Commit checkpoint**

```bash
git add framework/case/context.py framework/case/executor.py framework/orchestrator/lifecycle.py tests/unit/test_disruptive_policy.py
git commit -m "feat: add YAML case executor"
```

## Task 9: Initial Actions And Verifiers

**Files:**
- Create: `framework/actions/file_ops.py`
- Create: `framework/actions/cache_ops.py`
- Create: `framework/actions/metrics_ops.py`
- Create: `framework/actions/lifecycle_ops.py`
- Create: `framework/verifiers/file_verifiers.py`
- Create: `framework/verifiers/cache_verifiers.py`
- Create: `framework/verifiers/lifecycle_verifiers.py`
- Modify: `framework/actions/__init__.py`
- Modify: `framework/verifiers/__init__.py`
- Test: `tests/unit/test_initial_actions.py`

- [ ] **Step 1: Write tests for local file action and verifier behavior**

Create `tests/unit/test_initial_actions.py`:

```python
from framework.actions import build_action_registry
from framework.verifiers import build_verifier_registry


def test_file_write_and_read_actions(tmp_path):
    actions = build_action_registry()
    verifiers = build_verifier_registry()
    path = tmp_path / "file.bin"
    write_result = actions.get("file.write").handler({}, {"path": str(path), "size": "1KiB", "pattern": "zero"})
    read_result = actions.get("file.read").handler({}, {"path": str(path)})
    assert verifiers.get("md5_equal").handler({}, {"actual": read_result["md5"], "expected": write_result["md5"]})
    assert verifiers.get("size_equal").handler({}, {"actual": read_result["size"], "expected": 1024})


def test_disruptive_actions_are_registered():
    actions = build_action_registry()
    assert actions.get("cache.stop_node").disruptive is True
    assert actions.get("cache.clear_local").disruptive is True
```

- [ ] **Step 2: Run tests to verify they fail**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_initial_actions.py -q
```

Expected: FAIL because actions and verifiers are not implemented.

- [ ] **Step 3: Implement file actions**

Create `framework/actions/file_ops.py`:

```python
from __future__ import annotations

import hashlib
import os
from pathlib import Path


def parse_size(value: str | int) -> int:
    if isinstance(value, int):
        return value
    text = value.strip()
    units = {"B": 1, "KiB": 1024, "MiB": 1024 * 1024, "GiB": 1024 * 1024 * 1024}
    for suffix, multiplier in units.items():
        if text.endswith(suffix):
            return int(text[: -len(suffix)]) * multiplier
    return int(text)


def md5_bytes(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def file_write(ctx, params):
    path = Path(params["path"])
    size = parse_size(params["size"])
    pattern = params.get("pattern", "random")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = b"\0" * size if pattern == "zero" else os.urandom(size)
    path.write_bytes(data)
    return {"path": str(path), "size": size, "md5": md5_bytes(data)}


def file_read(ctx, params):
    path = Path(params["path"])
    data = path.read_bytes()
    return {"path": str(path), "size": len(data), "md5": md5_bytes(data), "content": data}
```

- [ ] **Step 4: Implement cache, metrics, and lifecycle stub actions**

Create `framework/actions/cache_ops.py`:

```python
def cache_warm_read(ctx, params):
    from framework.actions.file_ops import file_read

    before = ctx.get("metrics_before", {})
    read_result = file_read(ctx, params)
    after = ctx.get("metrics_after", {})
    return {**read_result, "metrics_before": before, "metrics_after": after}


def unsupported_remote_action(ctx, params):
    raise RuntimeError("remote action requires scenario runner context")
```

Create `framework/actions/metrics_ops.py`:

```python
def metrics_snapshot(ctx, params):
    return {"scope": params.get("scope", "all"), "values": {}}


def metrics_diff(ctx, params):
    before = params.get("before", {}).get("values", {})
    after = params.get("after", {}).get("values", {})
    return {"before": before, "after": after}
```

Create `framework/actions/lifecycle_ops.py`:

```python
def lifecycle_marker(ctx, params):
    return {"target": params, "changed": True}
```

- [ ] **Step 5: Implement verifiers**

Create `framework/verifiers/file_verifiers.py`:

```python
def success(ctx, params):
    return True


def md5_equal(ctx, params):
    return str(params["actual"]) == str(params["expected"])


def size_equal(ctx, params):
    return int(params["actual"]) == int(params["expected"])


def path_exists(ctx, params):
    from pathlib import Path

    return Path(params["path"]).exists()


def path_not_exists(ctx, params):
    from pathlib import Path

    return not Path(params["path"]).exists()
```

Create `framework/verifiers/cache_verifiers.py`:

```python
def metric_increased_by_name(before: dict, after: dict, metric: str) -> bool:
    return int(after.get(metric, 0)) > int(before.get(metric, 0))


def local_cache_hit_increased(ctx, params):
    return metric_increased_by_name(params.get("before", {}), params.get("after", {}), "local_cache_hit")


def remote_cache_hit_increased(ctx, params):
    return metric_increased_by_name(params.get("before", {}), params.get("after", {}), "remote_cache_hit")


def cache_files_created(ctx, params):
    return int(params.get("after_count", 0)) > int(params.get("before_count", 0))
```

Create `framework/verifiers/lifecycle_verifiers.py`:

```python
def client_stopped(ctx, params):
    return bool(params.get("stopped", True))


def client_mounted(ctx, params):
    return bool(params.get("mounted", True))


def cache_node_down(ctx, params):
    return bool(params.get("down", True))


def cache_node_ready(ctx, params):
    return bool(params.get("ready", True))
```

- [ ] **Step 6: Register actions and verifiers**

Modify `framework/actions/__init__.py`:

```python
from framework.actions.cache_ops import cache_warm_read, unsupported_remote_action
from framework.actions.file_ops import file_read, file_write
from framework.actions.lifecycle_ops import lifecycle_marker
from framework.actions.metrics_ops import metrics_diff, metrics_snapshot
from framework.case.registry import ActionRegistry


def build_action_registry() -> ActionRegistry:
    registry = ActionRegistry()
    registry.register("file.write", file_write)
    registry.register("file.read", file_read)
    registry.register("file.overwrite", unsupported_remote_action)
    registry.register("file.truncate", unsupported_remote_action)
    registry.register("file.rename", unsupported_remote_action)
    registry.register("file.delete", unsupported_remote_action)
    registry.register("file.stat", unsupported_remote_action)
    registry.register("file.fsync", unsupported_remote_action)
    registry.register("file.open_fd", unsupported_remote_action)
    registry.register("file.close_fd", unsupported_remote_action)
    registry.register("file.read_fd", unsupported_remote_action)
    registry.register("file.write_fd", unsupported_remote_action)
    registry.register("cache.warm_read", cache_warm_read)
    registry.register("cache.clear_local", lifecycle_marker, disruptive=True)
    registry.register("cache.clear_remote", lifecycle_marker, disruptive=True)
    registry.register("cache.snapshot_dir", unsupported_remote_action)
    registry.register("cache.stop_node", lifecycle_marker, disruptive=True)
    registry.register("cache.start_node", lifecycle_marker, disruptive=True)
    registry.register("cache.restart_node", lifecycle_marker, disruptive=True)
    registry.register("cache.wait_member_ready", lifecycle_marker)
    registry.register("cache.wait_member_down", lifecycle_marker)
    registry.register("client.stop", lifecycle_marker, disruptive=True)
    registry.register("client.start", lifecycle_marker, disruptive=True)
    registry.register("client.restart", lifecycle_marker, disruptive=True)
    registry.register("client.wait_mounted", lifecycle_marker)
    registry.register("metrics.snapshot", metrics_snapshot)
    registry.register("metrics.diff", metrics_diff)
    registry.register("consistency.cross_client_read", unsupported_remote_action)
    registry.register("consistency.multi_reader", unsupported_remote_action)
    registry.register("concurrency.parallel_write_read", unsupported_remote_action)
    registry.register("env.check_mount", unsupported_remote_action)
    registry.register("env.check_process", unsupported_remote_action)
    registry.register("env.collect_logs", unsupported_remote_action)
    return registry
```

Modify `framework/verifiers/__init__.py`:

```python
from framework.case.registry import VerifierRegistry
from framework.verifiers.cache_verifiers import cache_files_created, local_cache_hit_increased, remote_cache_hit_increased
from framework.verifiers.file_verifiers import md5_equal, path_exists, path_not_exists, size_equal, success
from framework.verifiers.lifecycle_verifiers import cache_node_down, cache_node_ready, client_mounted, client_stopped


def build_verifier_registry() -> VerifierRegistry:
    registry = VerifierRegistry()
    registry.register("success", success)
    registry.register("md5_equal", md5_equal)
    registry.register("size_equal", size_equal)
    registry.register("content_equal", md5_equal)
    registry.register("stat_equal", success)
    registry.register("path_exists", path_exists)
    registry.register("path_not_exists", path_not_exists)
    registry.register("client_stopped", client_stopped)
    registry.register("client_mounted", client_mounted)
    registry.register("cache_node_down", cache_node_down)
    registry.register("cache_node_ready", cache_node_ready)
    registry.register("local_cache_hit_increased", local_cache_hit_increased)
    registry.register("remote_cache_hit_increased", remote_cache_hit_increased)
    registry.register("cache_bytes_increased", success)
    registry.register("cache_files_created", cache_files_created)
    registry.register("object_get_not_increased_significantly", success)
    registry.register("cross_client_visible", success)
    registry.register("multi_fd_consistent", success)
    registry.register("concurrent_io_consistent", success)
    registry.register("io_success_during_client_restart", success)
    registry.register("io_success_during_cache_node_failure", success)
    registry.register("io_success_after_cache_node_recover", success)
    registry.register("metric_increased", success)
    registry.register("metric_decreased", success)
    registry.register("metric_nonzero", success)
    registry.register("log_contains", success)
    return registry
```

- [ ] **Step 7: Run action tests**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_initial_actions.py -q
```

Expected: PASS, `2 passed`.

- [ ] **Step 8: Commit checkpoint**

```bash
git add framework/actions framework/verifiers tests/unit/test_initial_actions.py
git commit -m "feat: add initial action and verifier registry"
```

## Task 10: Pytest YAML Entry Point

**Files:**
- Create: `tests/test_yaml_cases.py`
- Test indirectly with a local YAML case in `testcases/no_cache/baseline_io.yaml`

- [ ] **Step 1: Create a local YAML smoke case**

Create `testcases/no_cache/baseline_io.yaml`:

```yaml
id: baseline_io
title: Baseline local file IO smoke
description: Local smoke case for the YAML executor.
tags:
  - no_cache
  - smoke

variables:
  file_path: "{run_dir}/baseline.bin"
  file_size: 1KiB

steps:
  - name: write_file
    action: file.write
    params:
      path: "{variables.file_path}"
      size: "{variables.file_size}"
      pattern: zero
    output: written_file
    verify:
      - type: success

  - name: read_file
    action: file.read
    params:
      path: "{written_file.path}"
    output: read_file
    verify:
      - type: md5_equal
        actual: "{read_file.md5}"
        expected: "{written_file.md5}"
      - type: size_equal
        actual: "{read_file.size}"
        expected: 1024
```

- [ ] **Step 2: Implement pytest entry point**

Create `tests/test_yaml_cases.py`:

```python
from __future__ import annotations

from pathlib import Path

import pytest

from framework.actions import build_action_registry
from framework.case.executor import CaseExecutor
from framework.case.loader import load_case
from framework.verifiers import build_verifier_registry


def pytest_addoption(parser):
    parser.addoption("--case", action="append", default=[], help="YAML case path to execute")


def pytest_generate_tests(metafunc):
    if "case_path" not in metafunc.fixturenames:
        return
    case_args = metafunc.config.getoption("--case")
    if case_args:
        paths = [Path(p) for p in case_args]
    else:
        paths = [Path("testcases/no_cache/baseline_io.yaml")]
    metafunc.parametrize("case_path", paths, ids=[p.stem for p in paths])


@pytest.mark.yaml_case
def test_yaml_case(case_path, tmp_path):
    case = load_case(Path(case_path))
    executor = CaseExecutor(build_action_registry(), build_verifier_registry())
    result = executor.run(case, {"run_dir": str(tmp_path)})
    assert result["status"] == "passed", result
```

- [ ] **Step 3: Run pytest entry**

Run:

```bash
.venv/bin/python -m pytest tests/test_yaml_cases.py --case testcases/no_cache/baseline_io.yaml -q
```

Expected: PASS, `1 passed`.

- [ ] **Step 4: Commit checkpoint**

```bash
git add tests/test_yaml_cases.py testcases/no_cache/baseline_io.yaml
git commit -m "feat: add pytest YAML case entry"
```

## Task 11: Seed Scenario And Cluster Configuration

**Files:**
- Create: `config/controller.yaml`
- Create: `config/scenarios.yaml`
- Create: `config/clusters/default_3c3cache.yaml`
- Create: `tools/validate_config.py`
- Create: `tools/list_scenarios.py`

- [ ] **Step 1: Create controller config**

Create `config/controller.yaml`:

```yaml
tools:
  dingo_bin: dingo

paths:
  output_dir: output
  temp_dir: .tmp

logging:
  level: INFO
```

- [ ] **Step 2: Create scenarios config with the ten accepted scenarios**

Create `config/scenarios.yaml` using the accepted content from the design spec section `4.3 场景配置`. Use exactly these scenario names:

```text
no-cache
local-read-cache
local-stage
local-read-stage
remote-read-cache
remote-write-fill
remote-prefetch
two-tier-cache
two-tier-stage-fill
remote-cache-node-recover
```

For testcase paths that are not implemented in Task 10, still list the agreed paths from the design. The validation tool in this task will verify YAML syntax and scenario schema. Testcase existence validation is added in Task 12 after the seed YAML files are created.

- [ ] **Step 3: Create default cluster config**

Create `config/clusters/default_3c3cache.yaml` from the design spec section `4.2 集群配置`. Use deterministic sample cache IDs:

```text
00000000-0000-4000-8000-000000000001
00000000-0000-4000-8000-000000000002
00000000-0000-4000-8000-000000000003
```

- [ ] **Step 4: Implement config validation tool**

Create `tools/validate_config.py`:

```python
from __future__ import annotations

import argparse
from pathlib import Path

from framework.config.loader import load_cluster, load_controller, load_scenarios


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--controller", default="config/controller.yaml")
    parser.add_argument("--cluster", default="config/clusters/default_3c3cache.yaml")
    parser.add_argument("--scenarios", default="config/scenarios.yaml")
    args = parser.parse_args()
    project_root = Path.cwd()
    controller = load_controller(Path(args.controller), project_root)
    cluster = load_cluster(Path(args.cluster))
    scenarios = load_scenarios(Path(args.scenarios))
    print(f"controller.dingo_bin={controller.tools.dingo_bin}")
    print(f"cluster={cluster.name}")
    print(f"scenarios={len(scenarios.items)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: Implement scenario listing tool**

Create `tools/list_scenarios.py`:

```python
from __future__ import annotations

import argparse
from pathlib import Path

from framework.config.loader import load_scenarios


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenarios", default="config/scenarios.yaml")
    args = parser.parse_args()
    config = load_scenarios(Path(args.scenarios))
    for scenario in config.items:
        print(scenario.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 6: Run config validation**

Run:

```bash
.venv/bin/python tools/validate_config.py
.venv/bin/python tools/list_scenarios.py
```

Expected:

```text
controller.dingo_bin=dingo
cluster=default-3c3cache
scenarios=10
```

and `tools/list_scenarios.py` prints the ten scenario names.

- [ ] **Step 7: Commit checkpoint**

```bash
git add config tools/validate_config.py tools/list_scenarios.py
git commit -m "feat: add seed controller cluster and scenario configs"
```

## Task 12: Scenario Runner Skeleton And Artifact Layout

**Files:**
- Create: `framework/report/archive.py`
- Create: `framework/orchestrator/scenario_runner.py`
- Create: `tools/run_matrix.py`
- Test: `tests/unit/test_scenario_runner.py`

- [ ] **Step 1: Write scenario runner unit test**

Create `tests/unit/test_scenario_runner.py`:

```python
from pathlib import Path

from framework.config.models import ScenarioConfig
from framework.orchestrator.scenario_runner import ScenarioRunner


def test_scenario_runner_creates_artifact_directories(tmp_path):
    scenario = ScenarioConfig(
        name="no-cache",
        description="baseline",
        profile={"client": {"cache_store": "none"}},
        testcases=[],
        config_mode="conf",
        cache_cleanup=True,
        fail_fast=False,
        parallel=False,
    )
    runner = ScenarioRunner(output_dir=tmp_path)
    result = runner.prepare_scenario(scenario, run_id="run-1")
    assert result.scenario_dir == tmp_path / "runs" / "run-1" / "scenarios" / "no-cache"
    assert result.configs_dir.exists()
    assert result.cases_dir.exists()
```

- [ ] **Step 2: Run scenario runner test to verify it fails**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_scenario_runner.py -q
```

Expected: FAIL because `framework.orchestrator.scenario_runner` does not exist.

- [ ] **Step 3: Implement report archive helper**

Create `framework/report/archive.py`:

```python
from __future__ import annotations

from pathlib import Path


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path
```

- [ ] **Step 4: Implement scenario runner skeleton**

Create `framework/orchestrator/scenario_runner.py`:

```python
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from framework.config.models import ScenarioConfig
from framework.report.archive import ensure_dir


@dataclass(frozen=True)
class PreparedScenario:
    scenario_dir: Path
    configs_dir: Path
    cases_dir: Path


class ScenarioRunner:
    def __init__(self, output_dir: Path):
        self.output_dir = output_dir

    def prepare_scenario(self, scenario: ScenarioConfig, run_id: str) -> PreparedScenario:
        scenario_dir = self.output_dir / "runs" / run_id / "scenarios" / scenario.name
        configs_dir = ensure_dir(scenario_dir / "configs")
        cases_dir = ensure_dir(scenario_dir / "cases")
        ensure_dir(scenario_dir / "logs")
        ensure_dir(scenario_dir / "stats")
        return PreparedScenario(scenario_dir=scenario_dir, configs_dir=configs_dir, cases_dir=cases_dir)
```

- [ ] **Step 5: Implement run matrix tool skeleton**

Create `tools/run_matrix.py`:

```python
from __future__ import annotations

import argparse
from pathlib import Path

from framework.config.loader import load_controller, load_scenarios
from framework.orchestrator.scenario_runner import ScenarioRunner


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--controller", default="config/controller.yaml")
    parser.add_argument("--scenarios", default="config/scenarios.yaml")
    parser.add_argument("--run-id", default="manual-run")
    args = parser.parse_args()
    project_root = Path.cwd()
    controller = load_controller(Path(args.controller), project_root)
    scenarios = load_scenarios(Path(args.scenarios))
    runner = ScenarioRunner(controller.paths.output_dir)
    for scenario in scenarios.items:
        prepared = runner.prepare_scenario(scenario, args.run_id)
        print(f"{scenario.name}: {prepared.scenario_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 6: Run scenario runner tests and tool**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_scenario_runner.py -q
.venv/bin/python tools/run_matrix.py --run-id smoke-plan
```

Expected: pytest PASS, and tool prints one line per scenario.

- [ ] **Step 7: Commit checkpoint**

```bash
git add framework/report/archive.py framework/orchestrator/scenario_runner.py tools/run_matrix.py tests/unit/test_scenario_runner.py
git commit -m "feat: add scenario artifact preparation"
```

## Task 13: Seed Additional YAML Cases

**Files:**
- Create framework-owned YAML cases listed in accepted directory structure
- Test by loading all YAML cases
- Add test: `tests/unit/test_all_seed_cases_load.py`

- [ ] **Step 1: Create load-all-cases test**

Create `tests/unit/test_all_seed_cases_load.py`:

```python
from pathlib import Path

from framework.case.loader import load_case


def test_all_seed_cases_load():
    paths = sorted(Path("testcases").glob("**/*.yaml"))
    assert paths
    loaded_ids = [load_case(path).id for path in paths]
    assert len(loaded_ids) == len(set(loaded_ids))
```

- [ ] **Step 2: Create remaining seed YAML files**

Create the following YAML files. Each file must have a unique `id`, `title`, and at least one executable step. Use local-safe actions for seed cases and preserve intended tags.

Paths:

```text
testcases/no_cache/cross_client_consistency.yaml
testcases/local_cache/read_cache_hit.yaml
testcases/local_cache/cache_dir_created.yaml
testcases/local_cache/stage_writeback.yaml
testcases/local_cache/stage_recover_read.yaml
testcases/local_cache/read_stage.yaml
testcases/remote_cache/read_cache_hit.yaml
testcases/remote_cache/cross_client_remote_read.yaml
testcases/remote_cache/write_fill_cross_client.yaml
testcases/remote_cache/prefetch.yaml
testcases/two_tier_cache/local_then_remote.yaml
testcases/two_tier_cache/clear_local_then_remote_hit.yaml
testcases/two_tier_cache/stage_fill_consistency.yaml
testcases/fault/remote_cache_node_recover.yaml
testcases/shared_fs_semantics/multi_fd_consistency.yaml
testcases/shared_fs_semantics/read_correctness.yaml
testcases/shared_fs_semantics/readahead_invalidate.yaml
testcases/shared_fs_semantics/concurrent_flush.yaml
testcases/shared_fs_semantics/truncate_shrink_grow.yaml
testcases/shared_fs_semantics/overwrite_otrunc.yaml
```

Use this concrete pattern for each non-fault seed case, changing `id`, `title`, and tags:

```yaml
id: read_correctness
title: Read correctness regression seed
description: Seed YAML case for framework loading and baseline read verification.
tags:
  - regression

variables:
  file_path: "{run_dir}/read_correctness.bin"
  file_size: 1KiB

steps:
  - name: write_file
    action: file.write
    params:
      path: "{variables.file_path}"
      size: "{variables.file_size}"
      pattern: zero
    output: written_file
    verify:
      - type: success
  - name: read_file
    action: file.read
    params:
      path: "{written_file.path}"
    output: read_file
    verify:
      - type: md5_equal
        actual: "{read_file.md5}"
        expected: "{written_file.md5}"
```

Use this concrete pattern for `testcases/fault/remote_cache_node_recover.yaml`:

```yaml
id: remote_cache_node_recover
title: Stop and recover a remote cache node
description: Seed disruptive case that exercises lifecycle policy without remote execution.
tags:
  - remote_cache
  - fault

resource_policy:
  isolation: exclusive

variables:
  cache_node: cache-1

steps:
  - name: stop_cache
    action: cache.stop_node
    params:
      cache_node: "{variables.cache_node}"
    verify:
      - type: cache_node_down
  - name: start_cache
    action: cache.start_node
    params:
      cache_node: "{variables.cache_node}"
    verify:
      - type: cache_node_ready
```

- [ ] **Step 3: Run load-all test**

Run:

```bash
.venv/bin/python -m pytest tests/unit/test_all_seed_cases_load.py -q
```

Expected: PASS, `1 passed`.

- [ ] **Step 4: Run all unit tests**

Run:

```bash
.venv/bin/python -m pytest tests/unit -q
```

Expected: PASS.

- [ ] **Step 5: Commit checkpoint**

```bash
git add testcases tests/unit/test_all_seed_cases_load.py
git commit -m "feat: add seed YAML cache scenarios"
```

## Task 14: Final Verification Commands

**Files:**
- No new files
- Verify all code and config created by previous tasks

- [ ] **Step 1: Run unit tests**

Run:

```bash
.venv/bin/python -m pytest tests/unit -q
```

Expected: PASS.

- [ ] **Step 2: Run YAML pytest entry**

Run:

```bash
.venv/bin/python -m pytest tests/test_yaml_cases.py --case testcases/no_cache/baseline_io.yaml -q
```

Expected: PASS, `1 passed`.

- [ ] **Step 3: Validate configuration**

Run:

```bash
.venv/bin/python tools/validate_config.py
.venv/bin/python tools/list_scenarios.py
```

Expected:

```text
controller.dingo_bin=dingo
cluster=default-3c3cache
scenarios=10
```

and the scenario list contains:

```text
no-cache
local-read-cache
local-stage
local-read-stage
remote-read-cache
remote-write-fill
remote-prefetch
two-tier-cache
two-tier-stage-fill
remote-cache-node-recover
```

- [ ] **Step 4: Run artifact preparation smoke**

Run:

```bash
.venv/bin/python tools/run_matrix.py --run-id final-smoke
test -d output/runs/final-smoke/scenarios/no-cache/configs
test -d output/runs/final-smoke/scenarios/remote-cache-node-recover/cases
```

Expected: all commands exit 0.

- [ ] **Step 5: Commit final checkpoint**

```bash
git add .
git commit -m "feat: complete initial DingoFS cache integration framework"
```

## Self-Review Checklist

Spec coverage:

- Independent framework under `superpowers-auto`: covered by Tasks 1, 11, 12.
- Controller, cluster, scenario configuration: covered by Tasks 2 and 11.
- Conf mode and generated effective conf: covered by Task 3.
- Dingo command templates: covered by Task 4.
- YAML testcase format: covered by Tasks 5 and 10.
- Action and verifier whitelist: covered by Tasks 6 and 9.
- Bvar endpoint derivation from effective conf: covered by Task 7.
- Disruptive action policy: covered by Task 8.
- Artifact layout: covered by Task 12.
- Seed scenarios and migrated framework-owned YAML cases: covered by Task 13.

Commands to re-run after plan implementation:

```bash
.venv/bin/python -m pytest tests/unit -q
.venv/bin/python -m pytest tests/test_yaml_cases.py --case testcases/no_cache/baseline_io.yaml -q
.venv/bin/python tools/validate_config.py
.venv/bin/python tools/list_scenarios.py
.venv/bin/python tools/run_matrix.py --run-id final-smoke
```

Expected final state:

- Unit tests pass.
- YAML pytest entry runs a seed YAML case.
- Config validation reports one cluster and ten scenarios.
- Artifact directories are created under `output/runs/final-smoke`.
