from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

import tools.run_matrix as run_matrix


def write_yaml(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def install_clean_health(monkeypatch):
    def fake_collect_health(cluster, runner, *, dingo_bin, cache_group_name):
        return {"status": "clean", "issues": []}

    monkeypatch.setattr(run_matrix, "collect_cluster_health", fake_collect_health)


def test_run_matrix_real_mode_runs_selected_baseline(monkeypatch, tmp_path: Path):
    controller_path = write_yaml(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    cluster_path = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "test-cluster"},
            "ssh": {"user": "dingofs"},
            "filesystem": {
                "meta_url": "mds://10.0.0.1:7400/fs",
                "mds_addr": "10.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [
                {
                    "id": "client-1",
                    "host": "10.0.0.16",
                    "mount_point": "/mnt/dingo",
                    "client_conf": "/opt/dingofs/conf/client.conf",
                }
            ],
            "cache_nodes": [],
        },
    )
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "no-cache",
                    "profile": {"client": {"enable_cache": False}},
                    "testcases": ["testcases/no_cache/baseline_io.yaml"],
                },
                {
                    "name": "remote-read-cache",
                    "profile": {"client": {"enable_cache": True}},
                    "testcases": ["testcases/remote_cache/read_cache_hit.yaml"],
                },
            ]
        },
    )
    calls = []

    class FakeScenarioRunner:
        def __init__(self, output_dir):
            self.output_dir = output_dir

        def run_real_baseline(self, **kwargs):
            calls.append({"output_dir": self.output_dir, **kwargs})
            return {"status": "passed", "scenario_dir": str(tmp_path / "out")}

    monkeypatch.setattr(run_matrix, "ScenarioRunner", FakeScenarioRunner)
    install_clean_health(monkeypatch)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_matrix.py",
            "--real",
            "--controller",
            str(controller_path),
            "--cluster",
            str(cluster_path),
            "--scenarios",
            str(scenarios_path),
            "--scenario",
            "no-cache",
            "--case",
            "testcases/no_cache/baseline_io.yaml",
            "--run-id",
            "real-smoke",
        ],
    )

    exit_code = run_matrix.main()

    assert exit_code == 0
    assert len(calls) == 1
    call = calls[0]
    assert call["output_dir"] == tmp_path / "out"
    assert call["scenario"].name == "no-cache"
    assert call["cluster"].name == "test-cluster"
    assert call["case_path"] == Path("testcases/no_cache/baseline_io.yaml")
    assert call["run_id"] == "real-smoke"


def test_run_matrix_real_mode_runs_all_scenario_cases_when_case_is_omitted(
    monkeypatch,
    tmp_path: Path,
):
    controller_path = write_yaml(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    cluster_path = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "test-cluster"},
            "ssh": {"user": "dingofs"},
            "filesystem": {
                "meta_url": "mds://10.0.0.1:7400/fs",
                "mds_addr": "10.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [
                {
                    "id": "client-1",
                    "host": "10.0.0.16",
                    "mount_point": "/mnt/dingo",
                    "client_conf": "/opt/dingofs/conf/client.conf",
                }
            ],
            "cache_nodes": [],
        },
    )
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "no-cache",
                    "profile": {"client": {"enable_cache": False}},
                    "testcases": [
                        "testcases/no_cache/baseline_io.yaml",
                        "testcases/no_cache/cross_client_consistency.yaml",
                    ],
                }
            ]
        },
    )
    calls = []
    statuses = ["passed", "allowed_failure"]

    class FakeScenarioRunner:
        def __init__(self, output_dir):
            self.output_dir = output_dir

        def run_real_baseline(self, **kwargs):
            calls.append({"output_dir": self.output_dir, **kwargs})
            return {
                "status": statuses[len(calls) - 1],
                "scenario_dir": str(tmp_path / "out"),
            }

    monkeypatch.setattr(run_matrix, "ScenarioRunner", FakeScenarioRunner)
    install_clean_health(monkeypatch)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_matrix.py",
            "--real",
            "--controller",
            str(controller_path),
            "--cluster",
            str(cluster_path),
            "--scenarios",
            str(scenarios_path),
            "--scenario",
            "no-cache",
            "--run-id",
            "real-scenario",
        ],
    )

    exit_code = run_matrix.main()

    assert exit_code == 0
    assert [call["case_path"] for call in calls] == [
        Path("testcases/no_cache/baseline_io.yaml"),
        Path("testcases/no_cache/cross_client_consistency.yaml"),
    ]
    assert [call["run_id"] for call in calls] == ["real-scenario", "real-scenario"]


def test_run_matrix_real_mode_writes_scenario_summary(monkeypatch, tmp_path: Path):
    controller_path = write_yaml(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    cluster_path = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "test-cluster"},
            "ssh": {"user": "dingofs"},
            "filesystem": {
                "meta_url": "mds://10.0.0.1:7400/fs",
                "mds_addr": "10.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [
                {
                    "id": "client-1",
                    "host": "10.0.0.16",
                    "mount_point": "/mnt/dingo",
                    "client_conf": "/opt/dingofs/conf/client.conf",
                }
            ],
            "cache_nodes": [],
        },
    )
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "no-cache",
                    "profile": {"client": {"enable_cache": False}},
                    "testcases": [
                        "testcases/no_cache/baseline_io.yaml",
                        "testcases/no_cache/cross_client_consistency.yaml",
                    ],
                }
            ]
        },
    )
    scenario_dir = tmp_path / "out" / "runs" / "real-scenario" / "scenarios" / "no-cache"
    results = [
        {
            "status": "passed",
            "scenario_dir": str(scenario_dir),
            "result_path": str(scenario_dir / "cases" / "baseline_io.result.json"),
            "case_lifecycle_path": str(
                scenario_dir / "cases" / "baseline_io.lifecycle.json"
            ),
            "case_result": {"status": "passed"},
        },
        {
            "status": "allowed_failure",
            "scenario_dir": str(scenario_dir),
            "result_path": str(
                scenario_dir / "cases" / "cross_client_consistency.result.json"
            ),
            "case_lifecycle_path": str(
                scenario_dir / "cases" / "cross_client_consistency.lifecycle.json"
            ),
            "case_result": {
                "status": "allowed_failure",
                "original_status": "failed",
                "allowed_failure_reason": "uid/gid mapping is not implemented",
                "error": "PermissionError: denied",
            },
        },
    ]
    calls = []

    class FakeScenarioRunner:
        def __init__(self, output_dir):
            self.output_dir = output_dir

        def run_real_baseline(self, **kwargs):
            calls.append({"output_dir": self.output_dir, **kwargs})
            return results[len(calls) - 1]

    monkeypatch.setattr(run_matrix, "ScenarioRunner", FakeScenarioRunner)
    install_clean_health(monkeypatch)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_matrix.py",
            "--real",
            "--controller",
            str(controller_path),
            "--cluster",
            str(cluster_path),
            "--scenarios",
            str(scenarios_path),
            "--scenario",
            "no-cache",
            "--run-id",
            "real-scenario",
        ],
    )

    exit_code = run_matrix.main()

    assert exit_code == 0
    summary = json.loads((scenario_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["run_id"] == "real-scenario"
    assert summary["scenario"] == "no-cache"
    assert summary["status"] == "allowed_failure"
    assert summary["counts"] == {
        "total": 2,
        "passed": 1,
        "failed": 0,
        "allowed_failure": 1,
    }
    assert summary["duration_seconds"] >= 0
    assert summary["cases"] == [
        {
            "case_path": "testcases/no_cache/baseline_io.yaml",
            "status": "passed",
            "result_path": str(scenario_dir / "cases" / "baseline_io.result.json"),
            "lifecycle_path": str(
                scenario_dir / "cases" / "baseline_io.lifecycle.json"
            ),
            "error": "",
            "allowed_failure_reason": "",
        },
        {
            "case_path": "testcases/no_cache/cross_client_consistency.yaml",
            "status": "allowed_failure",
            "result_path": str(
                scenario_dir / "cases" / "cross_client_consistency.result.json"
            ),
            "lifecycle_path": str(
                scenario_dir / "cases" / "cross_client_consistency.lifecycle.json"
            ),
            "error": "PermissionError: denied",
            "allowed_failure_reason": "uid/gid mapping is not implemented",
        },
    ]


def test_run_matrix_real_mode_writes_health_checks_to_scenario_summary(
    monkeypatch,
    tmp_path: Path,
):
    controller_path = write_yaml(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    cluster_path = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "test-cluster"},
            "ssh": {"user": "dingofs"},
            "filesystem": {
                "meta_url": "mds://10.0.0.1:7400/fs",
                "mds_addr": "10.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [
                {
                    "id": "client-1",
                    "host": "10.0.0.16",
                    "mount_point": "/mnt/dingo",
                    "client_conf": "/opt/dingofs/conf/client.conf",
                }
            ],
            "cache_nodes": [],
        },
    )
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "no-cache",
                    "profile": {"client": {"enable_cache": False}},
                    "testcases": ["testcases/no_cache/baseline_io.yaml"],
                }
            ]
        },
    )
    scenario_dir = tmp_path / "out" / "runs" / "real-health" / "scenarios" / "no-cache"

    class FakeScenarioRunner:
        def __init__(self, output_dir):
            self.output_dir = output_dir

        def run_real_baseline(self, **kwargs):
            return {
                "status": "passed",
                "scenario_dir": str(scenario_dir),
                "result_path": str(scenario_dir / "cases" / "baseline_io.result.json"),
                "case_lifecycle_path": str(
                    scenario_dir / "cases" / "baseline_io.lifecycle.json"
                ),
                "case_result": {"status": "passed"},
            }

    health_calls = []

    def fake_collect_health(cluster, runner, *, dingo_bin, cache_group_name):
        health_calls.append(
            {
                "cluster": cluster.name,
                "dingo_bin": dingo_bin,
                "cache_group_name": cache_group_name,
            }
        )
        status = "clean" if len(health_calls) == 1 else "dirty"
        return {"status": status, "issues": [] if status == "clean" else ["leftover"]}

    sleeps = []

    monkeypatch.setattr(run_matrix, "ScenarioRunner", FakeScenarioRunner)
    monkeypatch.setattr(run_matrix, "collect_cluster_health", fake_collect_health)
    monkeypatch.setattr(run_matrix, "POSTFLIGHT_HEALTH_ATTEMPTS", 2)
    monkeypatch.setattr(run_matrix.time, "sleep", sleeps.append)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_matrix.py",
            "--real",
            "--controller",
            str(controller_path),
            "--cluster",
            str(cluster_path),
            "--scenarios",
            str(scenarios_path),
            "--scenario",
            "no-cache",
            "--run-id",
            "real-health",
        ],
    )

    exit_code = run_matrix.main()

    assert exit_code == 1
    assert len(health_calls) == 3
    assert sleeps == [5]
    summary = json.loads((scenario_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["status"] == "failed"
    assert summary["health"] == {
        "preflight": {"status": "clean", "issues": []},
        "postflight": {"status": "dirty", "issues": ["leftover"]},
    }


def test_run_matrix_real_mode_retries_dirty_postflight_health(
    monkeypatch,
    tmp_path: Path,
):
    controller_path = write_yaml(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    cluster_path = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "test-cluster"},
            "ssh": {"user": "dingofs"},
            "filesystem": {
                "meta_url": "mds://10.0.0.1:7400/fs",
                "mds_addr": "10.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [
                {
                    "id": "client-1",
                    "host": "10.0.0.16",
                    "mount_point": "/mnt/dingo",
                    "client_conf": "/opt/dingofs/conf/client.conf",
                }
            ],
            "cache_nodes": [],
        },
    )
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "remote-write-fill",
                    "profile": {"client": {"enable_cache": True}},
                    "testcases": ["testcases/remote_cache/write_fill_cross_client.yaml"],
                }
            ]
        },
    )
    scenario_dir = (
        tmp_path / "out" / "runs" / "real-health-retry" / "scenarios" / "remote-write-fill"
    )

    class FakeScenarioRunner:
        def __init__(self, output_dir):
            self.output_dir = output_dir

        def run_real_baseline(self, **kwargs):
            return {
                "status": "passed",
                "scenario_dir": str(scenario_dir),
                "result_path": str(
                    scenario_dir / "cases" / "write_fill_cross_client.result.json"
                ),
                "case_lifecycle_path": str(
                    scenario_dir / "cases" / "write_fill_cross_client.lifecycle.json"
                ),
                "case_result": {"status": "passed"},
            }

    health_results = [
        {"status": "clean", "issues": []},
        {"status": "dirty", "issues": ["cache member still visible"]},
        {"status": "clean", "issues": []},
    ]
    health_calls = []

    def fake_collect_health(cluster, runner, *, dingo_bin, cache_group_name):
        health_calls.append(cache_group_name)
        return health_results[len(health_calls) - 1]

    sleeps = []

    monkeypatch.setattr(run_matrix, "ScenarioRunner", FakeScenarioRunner)
    monkeypatch.setattr(run_matrix, "collect_cluster_health", fake_collect_health)
    monkeypatch.setattr(run_matrix.time, "sleep", sleeps.append)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_matrix.py",
            "--real",
            "--controller",
            str(controller_path),
            "--cluster",
            str(cluster_path),
            "--scenarios",
            str(scenarios_path),
            "--scenario",
            "remote-write-fill",
            "--run-id",
            "real-health-retry",
        ],
    )

    exit_code = run_matrix.main()

    assert exit_code == 0
    assert len(health_calls) == 3
    assert sleeps == [5]
    summary = json.loads((scenario_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["health"] == {
        "preflight": {"status": "clean", "issues": []},
        "postflight": {"status": "clean", "issues": []},
    }


def test_run_matrix_real_mode_returns_failed_when_postflight_stays_dirty(
    monkeypatch,
    tmp_path: Path,
):
    controller_path = write_yaml(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    cluster_path = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "test-cluster"},
            "ssh": {"user": "dingofs"},
            "filesystem": {
                "meta_url": "mds://10.0.0.1:7400/fs",
                "mds_addr": "10.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [
                {
                    "id": "client-1",
                    "host": "10.0.0.16",
                    "mount_point": "/mnt/dingo",
                    "client_conf": "/opt/dingofs/conf/client.conf",
                }
            ],
            "cache_nodes": [],
        },
    )
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "remote-write-fill",
                    "profile": {"client": {"enable_cache": True}},
                    "testcases": ["testcases/remote_cache/write_fill_cross_client.yaml"],
                }
            ]
        },
    )
    scenario_dir = (
        tmp_path / "out" / "runs" / "real-health-dirty" / "scenarios" / "remote-write-fill"
    )

    class FakeScenarioRunner:
        def __init__(self, output_dir):
            self.output_dir = output_dir

        def run_real_baseline(self, **kwargs):
            return {
                "status": "passed",
                "scenario_dir": str(scenario_dir),
                "result_path": str(
                    scenario_dir / "cases" / "write_fill_cross_client.result.json"
                ),
                "case_lifecycle_path": str(
                    scenario_dir / "cases" / "write_fill_cross_client.lifecycle.json"
                ),
                "case_result": {"status": "passed"},
            }

    health_results = [
        {"status": "clean", "issues": []},
        {"status": "dirty", "issues": ["cache member still visible"]},
        {"status": "dirty", "issues": ["cache member still visible"]},
    ]
    health_calls = []

    def fake_collect_health(cluster, runner, *, dingo_bin, cache_group_name):
        health_calls.append(cache_group_name)
        return health_results[len(health_calls) - 1]

    monkeypatch.setattr(run_matrix, "ScenarioRunner", FakeScenarioRunner)
    monkeypatch.setattr(run_matrix, "collect_cluster_health", fake_collect_health)
    monkeypatch.setattr(run_matrix, "POSTFLIGHT_HEALTH_ATTEMPTS", 2)
    monkeypatch.setattr(run_matrix.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_matrix.py",
            "--real",
            "--controller",
            str(controller_path),
            "--cluster",
            str(cluster_path),
            "--scenarios",
            str(scenarios_path),
            "--scenario",
            "remote-write-fill",
            "--run-id",
            "real-health-dirty",
        ],
    )

    exit_code = run_matrix.main()

    assert exit_code == 1
    summary = json.loads((scenario_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["status"] == "failed"
    assert summary["counts"] == {
        "total": 1,
        "passed": 1,
        "failed": 0,
        "allowed_failure": 0,
    }


def test_run_matrix_real_health_only_writes_dirty_summary_without_running_cases(
    monkeypatch,
    tmp_path: Path,
):
    controller_path = write_yaml(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    cluster_path = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "test-cluster"},
            "ssh": {"user": "dingofs"},
            "filesystem": {
                "meta_url": "mds://10.0.0.1:7400/fs",
                "mds_addr": "10.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [
                {
                    "id": "client-1",
                    "host": "10.0.0.16",
                    "mount_point": "/mnt/dingo",
                    "client_conf": "/opt/dingofs/conf/client.conf",
                }
            ],
            "cache_nodes": [],
        },
    )
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "no-cache",
                    "profile": {"client": {"enable_cache": False}},
                    "testcases": ["testcases/no_cache/baseline_io.yaml"],
                }
            ]
        },
    )
    scenario_dir = tmp_path / "out" / "runs" / "real-health-only" / "scenarios" / "no-cache"

    class FakeScenarioRunner:
        def __init__(self, output_dir):
            self.output_dir = output_dir

        def run_real_baseline(self, **kwargs):
            raise AssertionError("health-only must not run test cases")

    health = {"status": "dirty", "issues": ["mountpoint still mounted: client-1 /mnt/dingo"]}
    health_calls = []

    def fake_collect_health(cluster, runner, *, dingo_bin, cache_group_name):
        health_calls.append(cache_group_name)
        return health

    monkeypatch.setattr(run_matrix, "ScenarioRunner", FakeScenarioRunner)
    monkeypatch.setattr(run_matrix, "collect_cluster_health", fake_collect_health)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_matrix.py",
            "--real",
            "--health-only",
            "--controller",
            str(controller_path),
            "--cluster",
            str(cluster_path),
            "--scenarios",
            str(scenarios_path),
            "--scenario",
            "no-cache",
            "--run-id",
            "real-health-only",
        ],
    )

    exit_code = run_matrix.main()

    assert exit_code == 1
    assert health_calls == ["default"]
    summary = json.loads((scenario_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["status"] == "failed"
    assert summary["counts"] == {
        "total": 0,
        "passed": 0,
        "failed": 0,
        "allowed_failure": 0,
    }
    assert summary["cases"] == []
    assert summary["health"] == {"health_only": health}


def test_run_matrix_real_health_only_suite_writes_run_summary(
    monkeypatch,
    tmp_path: Path,
):
    controller_path = write_yaml(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    cluster_path = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "test-cluster"},
            "ssh": {"user": "dingofs"},
            "filesystem": {
                "meta_url": "mds://10.0.0.1:7400/fs",
                "mds_addr": "10.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [
                {
                    "id": "client-1",
                    "host": "10.0.0.16",
                    "mount_point": "/mnt/dingo",
                    "client_conf": "/opt/dingofs/conf/client.conf",
                }
            ],
            "cache_nodes": [],
        },
    )
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "no-cache",
                    "profile": {"client": {"enable_cache": False}},
                    "testcases": ["testcases/no_cache/baseline_io.yaml"],
                },
                {
                    "name": "remote-read-cache",
                    "profile": {"client": {"enable_cache": True}},
                    "testcases": ["testcases/remote_cache/read_cache_hit.yaml"],
                },
                {
                    "name": "remote-write-fill",
                    "profile": {"client": {"enable_cache": True}},
                    "testcases": ["testcases/remote_cache/write_fill_cross_client.yaml"],
                },
                {
                    "name": "remote-cache-node-recover",
                    "profile": {"client": {"enable_cache": True}},
                    "testcases": ["testcases/fault/remote_cache_node_recover.yaml"],
                },
            ],
            "suites": {
                "core": {
                    "scenarios": [
                        "no-cache",
                        "remote-read-cache",
                        "remote-write-fill",
                        "remote-cache-node-recover",
                    ],
                }
            },
        },
    )

    class FakeScenarioRunner:
        def __init__(self, output_dir):
            self.output_dir = output_dir

        def run_real_baseline(self, **kwargs):
            raise AssertionError("health-only must not run test cases")

    health_by_group = {
        "no-cache": {"status": "clean", "issues": []},
        "remote-read-cache": {"status": "clean", "issues": []},
        "remote-write-fill": {
            "status": "dirty",
            "issues": ["process still running: dingo-cache 1234"],
        },
        "remote-cache-node-recover": {"status": "clean", "issues": []},
    }
    scenario_names = []

    def fake_collect_health(cluster, runner, *, dingo_bin, cache_group_name):
        scenario_names.append(cache_group_name)
        return health_by_group[cache_group_name]

    def fake_cache_group_name(scenario):
        return scenario.name

    monkeypatch.setattr(run_matrix, "ScenarioRunner", FakeScenarioRunner)
    monkeypatch.setattr(run_matrix, "collect_cluster_health", fake_collect_health)
    monkeypatch.setattr(run_matrix, "_cache_group_name", fake_cache_group_name)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_matrix.py",
            "--real",
            "--health-only",
            "--suite",
            "core",
            "--controller",
            str(controller_path),
            "--cluster",
            str(cluster_path),
            "--scenarios",
            str(scenarios_path),
            "--run-id",
            "real-health-only-core",
        ],
    )

    exit_code = run_matrix.main()

    assert exit_code == 1
    assert scenario_names == [
        "no-cache",
        "remote-read-cache",
        "remote-write-fill",
        "remote-cache-node-recover",
    ]
    summary = json.loads(
        (tmp_path / "out" / "runs" / "real-health-only-core" / "run_summary.json")
        .read_text(encoding="utf-8")
    )
    assert summary["status"] == "failed"
    assert summary["counts"] == {
        "scenarios": 4,
        "cases": 0,
        "passed": 0,
        "failed": 0,
        "allowed_failure": 0,
    }
    assert summary["failures"] == [
        {
            "scenario": "remote-write-fill",
            "case_path": "",
            "status": "failed",
            "error": (
                "health check failed: health_only: "
                "process still running: dingo-cache 1234"
            ),
            "result_path": "",
            "lifecycle_path": "",
        }
    ]


def test_run_matrix_real_suite_core_writes_run_summary(monkeypatch, tmp_path: Path):
    controller_path = write_yaml(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    cluster_path = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "test-cluster"},
            "ssh": {"user": "dingofs"},
            "filesystem": {
                "meta_url": "mds://10.0.0.1:7400/fs",
                "mds_addr": "10.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [
                {
                    "id": "client-1",
                    "host": "10.0.0.16",
                    "mount_point": "/mnt/dingo",
                    "client_conf": "/opt/dingofs/conf/client.conf",
                }
            ],
            "cache_nodes": [],
        },
    )
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "remote-write-fill",
                    "profile": {"client": {"enable_cache": True}},
                    "testcases": ["testcases/remote_cache/write_fill_cross_client.yaml"],
                },
                {
                    "name": "remote-cache-node-recover",
                    "profile": {"client": {"enable_cache": True}},
                    "testcases": ["testcases/fault/remote_cache_node_recover.yaml"],
                    "fail_fast": True,
                },
                {
                    "name": "no-cache",
                    "profile": {"client": {"enable_cache": False}},
                    "testcases": ["testcases/no_cache/baseline_io.yaml"],
                },
                {
                    "name": "remote-read-cache",
                    "profile": {"client": {"enable_cache": True}},
                    "testcases": ["testcases/remote_cache/read_cache_hit.yaml"],
                },
            ],
            "suites": {
                "core": {
                    "scenarios": [
                        "no-cache",
                        "remote-read-cache",
                        "remote-write-fill",
                        "remote-cache-node-recover",
                    ],
                }
            },
        },
    )
    statuses = ["passed", "passed", "allowed_failure", "failed"]
    calls = []

    class FakeScenarioRunner:
        def __init__(self, output_dir):
            self.output_dir = output_dir

        def run_real_baseline(self, **kwargs):
            calls.append({"output_dir": self.output_dir, **kwargs})
            scenario_dir = (
                tmp_path
                / "out"
                / "runs"
                / "real-core"
                / "scenarios"
                / kwargs["scenario"].name
            )
            case_stem = kwargs["case_path"].stem
            status = statuses[len(calls) - 1]
            case_result = {"status": status}
            if status == "allowed_failure":
                case_result["allowed_failure_reason"] = "known environment limitation"
            if status == "failed":
                case_result["error"] = "RuntimeError: cache did not recover"
            return {
                "status": status,
                "scenario_dir": str(scenario_dir),
                "result_path": str(scenario_dir / "cases" / f"{case_stem}.result.json"),
                "case_lifecycle_path": str(
                    scenario_dir / "cases" / f"{case_stem}.lifecycle.json"
                ),
                "case_result": case_result,
            }

    monkeypatch.setattr(run_matrix, "ScenarioRunner", FakeScenarioRunner)
    install_clean_health(monkeypatch)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_matrix.py",
            "--real",
            "--suite",
            "core",
            "--controller",
            str(controller_path),
            "--cluster",
            str(cluster_path),
            "--scenarios",
            str(scenarios_path),
            "--run-id",
            "real-core",
        ],
    )

    exit_code = run_matrix.main()

    assert exit_code == 1
    assert [call["scenario"].name for call in calls] == [
        "no-cache",
        "remote-read-cache",
        "remote-write-fill",
        "remote-cache-node-recover",
    ]
    summary = json.loads(
        (tmp_path / "out" / "runs" / "real-core" / "run_summary.json").read_text(
            encoding="utf-8"
        )
    )
    assert summary["run_id"] == "real-core"
    assert summary["suite"] == "core"
    assert summary["status"] == "failed"
    assert summary["counts"] == {
        "scenarios": 4,
        "cases": 4,
        "passed": 2,
        "failed": 1,
        "allowed_failure": 1,
    }
    assert [scenario["name"] for scenario in summary["scenarios"]] == [
        "no-cache",
        "remote-read-cache",
        "remote-write-fill",
        "remote-cache-node-recover",
    ]
    assert summary["failures"] == [
        {
            "scenario": "remote-cache-node-recover",
            "case_path": "testcases/fault/remote_cache_node_recover.yaml",
            "status": "failed",
            "error": "RuntimeError: cache did not recover",
            "result_path": str(
                tmp_path
                / "out"
                / "runs"
                / "real-core"
                / "scenarios"
                / "remote-cache-node-recover"
                / "cases"
                / "remote_cache_node_recover.result.json"
            ),
            "lifecycle_path": str(
                tmp_path
                / "out"
                / "runs"
                / "real-core"
                / "scenarios"
                / "remote-cache-node-recover"
                / "cases"
                / "remote_cache_node_recover.lifecycle.json"
            ),
        }
    ]


def test_run_matrix_real_mode_uses_configured_suite(monkeypatch, tmp_path: Path):
    controller_path = write_yaml(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    cluster_path = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "test-cluster"},
            "ssh": {"user": "dingofs"},
            "filesystem": {
                "meta_url": "mds://10.0.0.1:7400/fs",
                "mds_addr": "10.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [
                {
                    "id": "client-1",
                    "host": "10.0.0.16",
                    "mount_point": "/mnt/dingo",
                    "client_conf": "/opt/dingofs/conf/client.conf",
                }
            ],
            "cache_nodes": [],
        },
    )
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "no-cache",
                    "profile": {"client": {"enable_cache": False}},
                    "testcases": ["testcases/no_cache/baseline_io.yaml"],
                },
                {
                    "name": "remote-read-cache",
                    "profile": {"client": {"enable_cache": True}},
                    "testcases": ["testcases/remote_cache/read_cache_hit.yaml"],
                },
                {
                    "name": "remote-write-fill",
                    "profile": {"client": {"enable_cache": True}},
                    "testcases": ["testcases/remote_cache/write_fill_cross_client.yaml"],
                },
            ],
            "suites": {
                "smoke": {
                    "scenarios": ["no-cache", "remote-read-cache"],
                }
            },
        },
    )
    calls = []

    class FakeScenarioRunner:
        def __init__(self, output_dir):
            self.output_dir = output_dir

        def run_real_baseline(self, **kwargs):
            calls.append({"output_dir": self.output_dir, **kwargs})
            scenario_dir = (
                tmp_path
                / "out"
                / "runs"
                / "real-smoke-suite"
                / "scenarios"
                / kwargs["scenario"].name
            )
            return {
                "status": "passed",
                "scenario_dir": str(scenario_dir),
                "result_path": str(scenario_dir / "cases" / "case.result.json"),
                "case_lifecycle_path": str(
                    scenario_dir / "cases" / "case.lifecycle.json"
                ),
                "case_result": {"status": "passed"},
            }

    monkeypatch.setattr(run_matrix, "ScenarioRunner", FakeScenarioRunner)
    install_clean_health(monkeypatch)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_matrix.py",
            "--real",
            "--suite",
            "smoke",
            "--controller",
            str(controller_path),
            "--cluster",
            str(cluster_path),
            "--scenarios",
            str(scenarios_path),
            "--run-id",
            "real-smoke-suite",
        ],
    )

    exit_code = run_matrix.main()

    assert exit_code == 0
    assert [call["scenario"].name for call in calls] == [
        "no-cache",
        "remote-read-cache",
    ]
    summary = json.loads(
        (tmp_path / "out" / "runs" / "real-smoke-suite" / "run_summary.json")
        .read_text(encoding="utf-8")
    )
    assert summary["suite"] == "smoke"
    assert [scenario["name"] for scenario in summary["scenarios"]] == [
        "no-cache",
        "remote-read-cache",
    ]


def test_run_matrix_real_mode_suite_star_selects_all_scenarios(
    monkeypatch,
    tmp_path: Path,
):
    controller_path = write_yaml(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    cluster_path = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "test-cluster"},
            "ssh": {"user": "dingofs"},
            "filesystem": {
                "meta_url": "mds://10.0.0.1:7400/fs",
                "mds_addr": "10.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [
                {
                    "id": "client-1",
                    "host": "10.0.0.16",
                    "mount_point": "/mnt/dingo",
                    "client_conf": "/opt/dingofs/conf/client.conf",
                }
            ],
            "cache_nodes": [],
        },
    )
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "no-cache",
                    "profile": {"client": {"enable_cache": False}},
                    "testcases": ["testcases/no_cache/baseline_io.yaml"],
                },
                {
                    "name": "local-read-cache",
                    "profile": {"client": {"enable_cache": True}},
                    "testcases": ["testcases/local_cache/read_cache_hit.yaml"],
                },
                {
                    "name": "remote-read-cache",
                    "profile": {"client": {"enable_cache": True}},
                    "testcases": ["testcases/remote_cache/read_cache_hit.yaml"],
                },
            ],
            "suites": {
                "full": {"scenarios": "*"},
            },
        },
    )
    calls = []

    class FakeScenarioRunner:
        def __init__(self, output_dir):
            self.output_dir = output_dir

        def run_real_baseline(self, **kwargs):
            calls.append({"output_dir": self.output_dir, **kwargs})
            scenario_dir = (
                tmp_path
                / "out"
                / "runs"
                / "real-full-suite"
                / "scenarios"
                / kwargs["scenario"].name
            )
            return {
                "status": "passed",
                "scenario_dir": str(scenario_dir),
                "result_path": str(scenario_dir / "cases" / "case.result.json"),
                "case_lifecycle_path": str(
                    scenario_dir / "cases" / "case.lifecycle.json"
                ),
                "case_result": {"status": "passed"},
            }

    monkeypatch.setattr(run_matrix, "ScenarioRunner", FakeScenarioRunner)
    install_clean_health(monkeypatch)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_matrix.py",
            "--real",
            "--suite",
            "full",
            "--controller",
            str(controller_path),
            "--cluster",
            str(cluster_path),
            "--scenarios",
            str(scenarios_path),
            "--run-id",
            "real-full-suite",
        ],
    )

    exit_code = run_matrix.main()

    assert exit_code == 0
    assert [call["scenario"].name for call in calls] == [
        "no-cache",
        "local-read-cache",
        "remote-read-cache",
    ]


def test_run_matrix_real_mode_exports_allure_results_when_requested(
    monkeypatch,
    tmp_path: Path,
):
    controller_path = write_yaml(
        tmp_path / "controller.yaml",
        {"paths": {"output_dir": str(tmp_path / "out")}},
    )
    cluster_path = write_yaml(
        tmp_path / "cluster.yaml",
        {
            "cluster": {"name": "test-cluster"},
            "ssh": {"user": "dingofs"},
            "filesystem": {
                "meta_url": "mds://10.0.0.1:7400/fs",
                "mds_addr": "10.0.0.1:7400",
            },
            "command_templates": {"client": {}, "cache": {}},
            "clients": [
                {
                    "id": "client-1",
                    "host": "10.0.0.16",
                    "mount_point": "/mnt/dingo",
                    "client_conf": "/opt/dingofs/conf/client.conf",
                }
            ],
            "cache_nodes": [],
        },
    )
    scenarios_path = write_yaml(
        tmp_path / "scenarios.yaml",
        {
            "scenarios": [
                {
                    "name": "no-cache",
                    "profile": {"client": {"enable_cache": False}},
                    "testcases": ["testcases/no_cache/baseline_io.yaml"],
                }
            ]
        },
    )
    scenario_dir = tmp_path / "out" / "runs" / "real-allure" / "scenarios" / "no-cache"

    class FakeScenarioRunner:
        def __init__(self, output_dir):
            self.output_dir = output_dir

        def run_real_baseline(self, **kwargs):
            return {
                "status": "passed",
                "scenario_dir": str(scenario_dir),
                "result_path": str(scenario_dir / "cases" / "baseline_io.result.json"),
                "case_lifecycle_path": str(
                    scenario_dir / "cases" / "baseline_io.lifecycle.json"
                ),
                "case_result": {"status": "passed"},
            }

    export_calls = []

    def fake_export_run_to_allure(run_dir, results_dir=None, *, clean=True):
        export_calls.append(
            {
                "run_dir": run_dir,
                "results_dir": results_dir,
                "clean": clean,
            }
        )
        return results_dir

    monkeypatch.setattr(run_matrix, "ScenarioRunner", FakeScenarioRunner)
    install_clean_health(monkeypatch)
    monkeypatch.setattr(
        run_matrix,
        "export_run_to_allure",
        fake_export_run_to_allure,
        raising=False,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_matrix.py",
            "--real",
            "--scenario",
            "no-cache",
            "--export-allure",
            "--controller",
            str(controller_path),
            "--cluster",
            str(cluster_path),
            "--scenarios",
            str(scenarios_path),
            "--run-id",
            "real-allure",
        ],
    )

    exit_code = run_matrix.main()

    assert exit_code == 0
    assert export_calls == [
        {
            "run_dir": tmp_path / "out" / "runs" / "real-allure",
            "results_dir": tmp_path / "out" / "runs" / "real-allure" / "allure-results",
            "clean": True,
        }
    ]
