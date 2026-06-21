from __future__ import annotations

from pathlib import Path

import pytest

from framework.actions import build_action_registry
from framework.case.executor import CaseExecutor
from framework.case.loader import load_case
from framework.verifiers import build_verifier_registry


@pytest.mark.yaml_case
def test_yaml_case(case_path, tmp_path):
    case = load_case(Path(case_path))
    executor = CaseExecutor(build_action_registry(), build_verifier_registry())
    result = executor.run(case, {"run_dir": str(tmp_path)})
    assert result["status"] == "passed", result
