from __future__ import annotations

from pathlib import Path

from framework.config.loader import load_scenarios


CI_GATE_SCENARIOS = [
    "no-cache",
    "remote-read-cache",
    "remote-write-fill",
    "remote-cache-node-recover",
]


def test_ci_gate_is_the_named_daily_quality_gate_suite():
    scenarios = load_scenarios(Path("config/scenarios.yaml"))

    assert scenarios.suites["ci-gate"].scenarios == CI_GATE_SCENARIOS
    assert "CI" in scenarios.suites["ci-gate"].description
    assert "门禁" in scenarios.suites["ci-gate"].description


def test_core_remains_deprecated_alias_for_ci_gate():
    scenarios = load_scenarios(Path("config/scenarios.yaml"))

    assert scenarios.suites["core"].scenarios == scenarios.suites["ci-gate"].scenarios
    assert "deprecated" in scenarios.suites["core"].description.lower()
    assert "ci-gate" in scenarios.suites["core"].description
