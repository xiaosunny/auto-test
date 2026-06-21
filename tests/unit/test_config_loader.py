from pathlib import Path

import pytest
import yaml

from framework.config.errors import ConfigError
from framework.config.loader import load_cluster, load_controller, load_scenarios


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
            "filesystem": {
                "meta_url": "mds://127.0.0.1:7400/fs",
                "mds_addr": "127.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [],
            "cache_nodes": [
                {"id": "cache-1", "host": "127.0.0.1", "cache_conf": "/c.conf"}
            ],
            "metrics": {"bvar": {"enabled": True, "path": "/vars"}},
        },
    )
    with pytest.raises(ConfigError, match="cache_nodes\\[0\\].stop_cmd"):
        load_cluster(cluster_file)


def test_cluster_loader_preserves_client_mount_vars(tmp_path):
    cluster_file = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "c1"},
            "ssh": {"user": "u"},
            "filesystem": {
                "meta_url": "mds://127.0.0.1:7400/fs",
                "mds_addr": "127.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [
                {
                    "id": "client-2",
                    "host": "127.0.0.1",
                    "mount_point": "/mnt/client-2",
                    "client_conf": "/client.conf",
                    "mount_vars": {"vfs_dummy_server_port": 18020},
                }
            ],
            "cache_nodes": [],
            "metrics": {"bvar": {"enabled": True, "path": "/vars"}},
        },
    )

    cluster = load_cluster(cluster_file)

    assert cluster.clients[0].mount_vars == {"vfs_dummy_server_port": 18020}


def test_scenarios_apply_defaults(tmp_path):
    scenario_file = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "defaults": {
                "config_mode": "conf",
                "cache_cleanup": True,
                "fail_fast": False,
            },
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


def test_scenarios_loader_preserves_configured_suites(tmp_path):
    scenario_file = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "no-cache",
                    "profile": {"client": {"cache_store": "none"}},
                    "testcases": ["testcases/no_cache/baseline_io.yaml"],
                },
                {
                    "name": "remote-read-cache",
                    "profile": {"client": {"cache_group": "default"}},
                    "testcases": ["testcases/remote_cache/read_cache_hit.yaml"],
                },
            ],
            "suites": {
                "smoke": {
                    "description": "Minimal smoke",
                    "scenarios": ["no-cache", "remote-read-cache"],
                },
                "full": {"scenarios": "*"},
            },
        },
    )

    scenarios = load_scenarios(scenario_file)

    assert scenarios.suites["smoke"].description == "Minimal smoke"
    assert scenarios.suites["smoke"].scenarios == [
        "no-cache",
        "remote-read-cache",
    ]
    assert scenarios.suites["full"].scenarios == "*"


def test_scenarios_loader_rejects_suite_with_unknown_scenario(tmp_path):
    scenario_file = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "no-cache",
                    "profile": {"client": {"cache_store": "none"}},
                    "testcases": ["testcases/no_cache/baseline_io.yaml"],
                }
            ],
            "suites": {
                "bad": {
                    "scenarios": ["no-cache", "missing-scenario"],
                }
            },
        },
    )

    with pytest.raises(
        ConfigError,
        match="suites.bad references unknown scenarios: missing-scenario",
    ):
        load_scenarios(scenario_file)
