from __future__ import annotations

from pathlib import Path

import yaml


def write_yaml(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def write_case(path: Path) -> Path:
    return write_yaml(
        path,
        {
            "id": path.stem,
            "title": path.stem,
            "steps": [
                {
                    "name": "marker",
                    "action": "client.wait_mounted",
                }
            ],
        },
    )


def valid_cluster() -> dict:
    return {
        "cluster": {"name": "c1"},
        "ssh": {"user": "u"},
        "filesystem": {
            "meta_url": "mds://127.0.0.1:7400/fs",
            "mds_addr": "127.0.0.1:7400",
        },
        "command_templates": {
            "client": {
                "mount_cmd": "{dingo_bin} fs mount {meta_url} {mount_point} --conf {client_conf}",
                "umount_cmd": "{dingo_bin} fs umount {mount_point}",
                "stats_cmd": "{dingo_bin} fs stats {mount_point}",
            },
            "cache": {
                "start_cmd": "{dingo_bin} cache start --conf {cache_conf} {cache_flags}",
                "list_groups_cmd": "{dingo_bin} cache group list --mdsaddr {mds_addr}",
                "list_members_cmd": "{dingo_bin} cache member list --mdsaddr {mds_addr} --group {group_name}",
            },
        },
        "clients": [
            {
                "id": "client-1",
                "host": "127.0.0.1",
                "mount_point": "/mnt/client-1",
                "client_conf": "/etc/dingo/client.conf",
            }
        ],
        "cache_nodes": [
            {
                "id": "cache-1",
                "host": "127.0.0.1",
                "cache_conf": "/etc/dingo/cache.conf",
                "stop_cmd": "pkill dingo-cache",
            }
        ],
        "metrics": {"bvar": {"enabled": True, "path": "/vars"}},
    }


def scenarios(case_path: str, *, client_group: str = "default", cache_group: str = "default") -> dict:
    return {
        "scenarios": [
            {
                "name": "remote-read-cache",
                "profile": {
                    "client": {
                        "cache_group": client_group,
                        "enable_cache": True,
                    },
                    "cache": {
                        "group_name": cache_group,
                        "enable_cache": True,
                    },
                },
                "testcases": [case_path],
            }
        ],
        "suites": {"smoke": {"scenarios": ["remote-read-cache"]}},
    }


def test_validate_config_accepts_valid_static_config(tmp_path: Path):
    from tools.validate_config import validate_config

    case_path = write_case(tmp_path / "testcases" / "remote_cache" / "read.yaml")
    controller_path = write_yaml(tmp_path / "controller.yaml", {})
    cluster_path = write_yaml(tmp_path / "cluster.yaml", valid_cluster())
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        scenarios(str(case_path.relative_to(tmp_path))),
    )

    issues = validate_config(
        controller_path=controller_path,
        cluster_path=cluster_path,
        scenarios_path=scenarios_path,
        project_root=tmp_path,
    )

    assert issues == []


def test_validate_config_reports_missing_command_template(tmp_path: Path):
    from tools.validate_config import validate_config

    case_path = write_case(tmp_path / "testcases" / "remote_cache" / "read.yaml")
    cluster_data = valid_cluster()
    del cluster_data["command_templates"]["client"]["mount_cmd"]
    controller_path = write_yaml(tmp_path / "controller.yaml", {})
    cluster_path = write_yaml(tmp_path / "cluster.yaml", cluster_data)
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        scenarios(str(case_path.relative_to(tmp_path))),
    )

    issues = validate_config(
        controller_path=controller_path,
        cluster_path=cluster_path,
        scenarios_path=scenarios_path,
        project_root=tmp_path,
    )

    assert "missing command_templates.client.mount_cmd" in issues


def test_validate_config_reports_missing_testcase_file(tmp_path: Path):
    from tools.validate_config import validate_config

    controller_path = write_yaml(tmp_path / "controller.yaml", {})
    cluster_path = write_yaml(tmp_path / "cluster.yaml", valid_cluster())
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        scenarios("testcases/remote_cache/missing.yaml"),
    )

    issues = validate_config(
        controller_path=controller_path,
        cluster_path=cluster_path,
        scenarios_path=scenarios_path,
        project_root=tmp_path,
    )

    assert (
        "scenario remote-read-cache references missing testcase: "
        "testcases/remote_cache/missing.yaml"
    ) in issues


def test_validate_config_reports_cache_scenario_without_cache_nodes(tmp_path: Path):
    from tools.validate_config import validate_config

    case_path = write_case(tmp_path / "testcases" / "remote_cache" / "read.yaml")
    cluster_data = valid_cluster()
    cluster_data["cache_nodes"] = []
    controller_path = write_yaml(tmp_path / "controller.yaml", {})
    cluster_path = write_yaml(tmp_path / "cluster.yaml", cluster_data)
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        scenarios(str(case_path.relative_to(tmp_path))),
    )

    issues = validate_config(
        controller_path=controller_path,
        cluster_path=cluster_path,
        scenarios_path=scenarios_path,
        project_root=tmp_path,
    )

    assert "scenario remote-read-cache uses cache but cluster has no cache_nodes" in issues


def test_validate_config_reports_mismatched_cache_group(tmp_path: Path):
    from tools.validate_config import validate_config

    case_path = write_case(tmp_path / "testcases" / "remote_cache" / "read.yaml")
    controller_path = write_yaml(tmp_path / "controller.yaml", {})
    cluster_path = write_yaml(tmp_path / "cluster.yaml", valid_cluster())
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        scenarios(
            str(case_path.relative_to(tmp_path)),
            client_group="client-group",
            cache_group="cache-group",
        ),
    )

    issues = validate_config(
        controller_path=controller_path,
        cluster_path=cluster_path,
        scenarios_path=scenarios_path,
        project_root=tmp_path,
    )

    assert (
        "scenario remote-read-cache client.cache_group client-group "
        "does not match cache.group_name cache-group"
    ) in issues


def test_validate_config_cli_prints_failures(monkeypatch, tmp_path: Path, capsys):
    from tools import validate_config

    controller_path = write_yaml(tmp_path / "controller.yaml", {})
    cluster_path = write_yaml(tmp_path / "cluster.yaml", valid_cluster())
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        scenarios("testcases/remote_cache/missing.yaml"),
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        [
            "validate_config.py",
            "--controller",
            str(controller_path),
            "--cluster",
            str(cluster_path),
            "--scenarios",
            str(scenarios_path),
        ],
    )

    exit_code = validate_config.main()

    assert exit_code == 1
    output = capsys.readouterr().out
    assert "config validation: failed" in output
    assert "- scenario remote-read-cache references missing testcase" in output
