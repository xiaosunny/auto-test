from __future__ import annotations

from src.quota_test.executor import load_test_case


def test_quota_executor_exports_load_test_case(tmp_path):
    case_path = tmp_path / "quota_case.yaml"
    case_path.write_text(
        """
case_name: compat_quota_case
desc: compatibility loader case
steps:
  - step_name: sleep
    desc: pause
    parameter:
      seconds: 0
""".lstrip(),
        encoding="utf-8",
    )

    case = load_test_case(str(case_path))

    assert case.case_name == "compat_quota_case"
    assert case.steps[0]["step_name"] == "sleep"
