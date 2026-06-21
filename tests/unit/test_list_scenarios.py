from __future__ import annotations

from pathlib import Path

import pytest
import yaml


def write_yaml(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def scenarios_file(tmp_path: Path) -> Path:
    return write_yaml(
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
                    "profile": {
                        "client": {"cache_group": "default"},
                        "cache": {"group_name": "default"},
                    },
                    "testcases": ["testcases/remote_cache/read_cache_hit.yaml"],
                },
            ],
            "suites": {
                "smoke": {
                    "description": "Minimal smoke",
                    "scenarios": ["no-cache", "remote-read-cache"],
                },
                "full": {
                    "description": "All configured scenarios",
                    "scenarios": "*",
                },
            },
        },
    )


def test_list_scenarios_default_lists_scenario_names(
    monkeypatch,
    tmp_path: Path,
    capsys,
):
    from tools import list_scenarios

    path = scenarios_file(tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        ["list_scenarios.py", "--scenarios", str(path)],
    )

    exit_code = list_scenarios.main()

    assert exit_code == 0
    assert capsys.readouterr().out.splitlines() == [
        "no-cache",
        "remote-read-cache",
    ]


def test_list_scenarios_suites_lists_descriptions_and_expanded_members(
    monkeypatch,
    tmp_path: Path,
    capsys,
):
    from tools import list_scenarios

    path = scenarios_file(tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        ["list_scenarios.py", "--scenarios", str(path), "--suites"],
    )

    exit_code = list_scenarios.main()

    assert exit_code == 0
    assert capsys.readouterr().out.splitlines() == [
        "smoke: Minimal smoke",
        "  - no-cache",
        "  - remote-read-cache",
        "full: All configured scenarios",
        "  - no-cache",
        "  - remote-read-cache",
    ]


def test_list_scenarios_single_suite_lists_only_that_suite(
    monkeypatch,
    tmp_path: Path,
    capsys,
):
    from tools import list_scenarios

    path = scenarios_file(tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        ["list_scenarios.py", "--scenarios", str(path), "--suite", "smoke"],
    )

    exit_code = list_scenarios.main()

    assert exit_code == 0
    assert capsys.readouterr().out.splitlines() == [
        "smoke: Minimal smoke",
        "  - no-cache",
        "  - remote-read-cache",
    ]


def test_list_scenarios_unknown_suite_exits_with_error(
    monkeypatch,
    tmp_path: Path,
    capsys,
):
    from tools import list_scenarios

    path = scenarios_file(tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        ["list_scenarios.py", "--scenarios", str(path), "--suite", "missing"],
    )

    with pytest.raises(SystemExit) as exc_info:
        list_scenarios.main()

    assert exc_info.value.code == 2
    assert "unknown suite: missing" in capsys.readouterr().err
