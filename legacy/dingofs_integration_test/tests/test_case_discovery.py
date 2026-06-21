"""Tests for testcase discovery edge cases."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from src.test_runner.case_discovery import CaseDiscovery


def test_comment_only_yaml_is_not_discoverable(tmp_path):
    case_path = tmp_path / "disabled.yaml"
    case_path.write_text("# case_id: disabled\n# steps:\n", encoding="utf-8")

    assert CaseDiscovery._is_discoverable_case(str(case_path)) is False


def test_yaml_with_steps_is_discoverable(tmp_path):
    case_path = tmp_path / "case.yaml"
    case_path.write_text(
        "case_name: demo\nrun_level: smoke\nsteps:\n  - step_name: verify_mount\n",
        encoding="utf-8",
    )

    assert CaseDiscovery._is_discoverable_case(str(case_path)) is True
