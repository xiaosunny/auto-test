from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

from framework.remote.command import CommandResult


def write_yaml(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def controller_yaml(tmp_path: Path, dingo_bin: str = "/opt/dingo/bin/dingo") -> Path:
    return write_yaml(
        tmp_path / "controller.yaml",
        {
            "tools": {"dingo_bin": dingo_bin},
            "paths": {"output_dir": str(tmp_path / "out")},
        },
    )


def cluster_yaml(tmp_path: Path) -> Path:
    return write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "test-cluster"},
            "ssh": {"user": "dingofs", "command_timeout_seconds": 30},
            "filesystem": {
                "meta_url": "mds://10.0.0.1:7400/fs",
                "mds_addr": "10.0.0.1:7400",
            },
            "command_templates": {
                "client": {},
                "cache": {
                    "list_members_cmd": (
                        "{dingo_bin} cache member list --mdsaddr {mds_addr} "
                        "--group {group_name} --format json"
                    )
                },
            },
            "clients": [
                {
                    "id": "client-1",
                    "host": "10.0.0.16",
                    "mount_point": "/mnt/dingo/client-1",
                    "client_conf": "/etc/dingo/client.conf",
                }
            ],
            "cache_nodes": [
                {
                    "id": "cache-1",
                    "host": "10.0.0.17",
                    "cache_conf": "/etc/dingo/cache.conf",
                    "stop_cmd": "true",
                    "cache_id": "cache-1",
                }
            ],
        },
    )


def test_precheck_env_reports_passed_checks(monkeypatch, tmp_path: Path):
    from tools import precheck_env

    dingo_bin = tmp_path / "bin" / "dingo"
    dingo_bin.parent.mkdir(parents=True, exist_ok=True)
    dingo_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    dingo_bin.chmod(0o755)
    controller = controller_yaml(tmp_path, dingo_bin=str(dingo_bin))
    cluster = cluster_yaml(tmp_path)
    commands = []

    class FakeRunner:
        def __init__(self, ssh_config):
            self.ssh_config = ssh_config

        def run(self, command, *, host=None, timeout_seconds=120):
            commands.append({"command": command, "host": host})
            if "mountpoint" in command:
                return CommandResult(command=command, host=host, exit_code=32)
            if "pgrep -x" in command:
                return CommandResult(command=command, host=host, exit_code=1)
            if "cache member list" in command:
                return CommandResult(command=command, host=host, exit_code=0, stdout='{"result":{}}')
            return CommandResult(command=command, host=host, exit_code=0)

    monkeypatch.setattr(precheck_env, "SshCommandRunner", FakeRunner)
    monkeypatch.setattr(precheck_env.shutil, "which", lambda name: f"/usr/bin/{name}")

    report = precheck_env.run_prechecks(
        controller_path=controller,
        cluster_path=cluster,
        cache_group_name="default",
    )

    assert report["status"] == "passed"
    assert {check["name"] for check in report["checks"]} == {
        "dingo binary",
        "allure command",
        "ssh connectivity",
        "remote client conf",
        "remote cache conf",
        "remote mount parent",
        "cluster health",
    }
    assert any(item["command"] == "true" for item in commands)
    assert any(item["command"] == f"test -x {dingo_bin}" for item in commands)
    assert any(item["command"] == "test -r /etc/dingo/client.conf" for item in commands)
    assert any(item["command"] == "test -r /etc/dingo/cache.conf" for item in commands)
    assert any(item["command"] == "test -d /mnt/dingo -a -w /mnt/dingo" for item in commands)


def test_precheck_env_reports_failures(monkeypatch, tmp_path: Path):
    from tools import precheck_env

    controller = controller_yaml(tmp_path, dingo_bin="/missing/dingo")
    cluster = cluster_yaml(tmp_path)

    class FakeRunner:
        def __init__(self, ssh_config):
            self.ssh_config = ssh_config

        def run(self, command, *, host=None, timeout_seconds=120):
            if command == "true":
                return CommandResult(command=command, host=host, exit_code=255, stderr="denied")
            if command.startswith("test -r"):
                return CommandResult(command=command, host=host, exit_code=1)
            if "mountpoint" in command:
                return CommandResult(command=command, host=host, exit_code=0)
            if "pgrep -x dingo-client" in command:
                return CommandResult(command=command, host=host, exit_code=0, stdout="123\n")
            if "pgrep -x dingo-cache" in command:
                return CommandResult(command=command, host=host, exit_code=1)
            if "cache member list" in command:
                return CommandResult(
                    command=command,
                    host=host,
                    exit_code=0,
                    stdout='{"result":{"members":[{"member_id":"cache-1"}]}}',
                )
            return CommandResult(command=command, host=host, exit_code=1)

    monkeypatch.setattr(precheck_env, "SshCommandRunner", FakeRunner)
    monkeypatch.setattr(precheck_env.shutil, "which", lambda name: None)

    report = precheck_env.run_prechecks(
        controller_path=controller,
        cluster_path=cluster,
        cache_group_name="default",
    )

    failed = {check["name"]: check for check in report["checks"] if check["status"] == "failed"}
    assert report["status"] == "failed"
    assert failed["dingo binary"]["message"] == "10.0.0.16:/missing/dingo; 10.0.0.17:/missing/dingo"
    assert failed["allure command"]["message"] == "neither allure nor npx is available"
    assert "10.0.0.16" in failed["ssh connectivity"]["message"]
    assert "client-1" in failed["remote client conf"]["message"]
    assert "cache-1" in failed["remote cache conf"]["message"]
    assert failed["cluster health"]["message"].startswith("mountpoint still mounted")


def test_precheck_env_cli_writes_json_report(monkeypatch, tmp_path: Path):
    from tools import precheck_env

    output_path = tmp_path / "precheck.json"

    def fake_run_prechecks(**kwargs):
        return {
            "status": "passed",
            "checks": [{"name": "dingo binary", "status": "passed", "message": "ok"}],
        }

    monkeypatch.setattr(precheck_env, "run_prechecks", fake_run_prechecks)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "precheck_env.py",
            "--controller",
            "controller.yaml",
            "--cluster",
            "cluster.yaml",
            "--json-output",
            str(output_path),
        ],
    )

    exit_code = precheck_env.main()

    assert exit_code == 0
    assert json.loads(output_path.read_text(encoding="utf-8"))["status"] == "passed"
