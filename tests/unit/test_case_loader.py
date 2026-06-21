from pathlib import Path

import pytest

from framework.case.loader import load_case
from framework.config.errors import ConfigError


def test_load_case_reads_required_fields(tmp_path: Path):
    path = tmp_path / "case.yaml"
    path.write_text(
        """
id: c1
title: Case One
description: verifies yaml schema surface
tags: [smoke, cache]
variables:
  file_path: "{run_dir}/a.bin"
resource_policy:
  exclusive: false
evidence:
  collect: [stats]
allow_failure_reason: uid/gid mapping is not implemented
steps:
  - name: write
    title: Write file
    action: file.write
    params:
      path: "{variables.file_path}"
""",
        encoding="utf-8",
    )

    case = load_case(path)

    assert case.id == "c1"
    assert case.title == "Case One"
    assert case.description == "verifies yaml schema surface"
    assert case.tags == ["smoke", "cache"]
    assert case.parallel_safe is False
    assert case.resource_policy == {"exclusive": False}
    assert case.evidence == {"collect": ["stats"]}
    assert case.allow_failure_reason == "uid/gid mapping is not implemented"
    assert case.steps[0].title == "Write file"
    assert case.steps[0].action == "file.write"


def test_load_case_reads_step_params_output_and_verify(tmp_path: Path):
    path = tmp_path / "case.yaml"
    path.write_text(
        """
id: c1
title: Case One
parallel_safe: true
steps:
  - name: write
    action: file.write
    params:
      path: /tmp/a.bin
      size: 4096
    output: written
    verify:
      - type: file.md5
        path: /tmp/a.bin
        expected: "{written.md5}"
""",
        encoding="utf-8",
    )

    case = load_case(path)

    assert case.parallel_safe is True
    assert case.steps[0].params == {"path": "/tmp/a.bin", "size": 4096}
    assert case.steps[0].output == "written"
    assert case.steps[0].verify[0].type == "file.md5"
    assert case.steps[0].verify[0].params == {
        "path": "/tmp/a.bin",
        "expected": "{written.md5}",
    }


def test_load_case_rejects_malformed_root(tmp_path: Path):
    path = tmp_path / "bad.yaml"
    path.write_text("- not\n- a mapping\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="case root must be a mapping"):
        load_case(path)


@pytest.mark.parametrize("field", ["id", "title", "steps"])
def test_load_case_rejects_missing_required_case_fields(tmp_path: Path, field: str):
    data = {"id": "c1", "title": "Bad", "steps": [{"name": "x", "action": "a"}]}
    data.pop(field)
    path = tmp_path / "bad.yaml"
    path.write_text(
        "\n".join(
            [
                *(f"{key}: {value}" for key, value in data.items() if key != "steps"),
                *(
                    ["steps:", "  - name: x", "    action: a"]
                    if "steps" in data
                    else []
                ),
            ]
        ),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match=field):
        load_case(path)


def test_load_case_rejects_missing_step_action(tmp_path: Path):
    path = tmp_path / "bad.yaml"
    path.write_text("id: c1\ntitle: Bad\nsteps:\n  - name: missing\n", encoding="utf-8")

    with pytest.raises(ConfigError, match=r"steps\[0\]\.action"):
        load_case(path)


def test_load_case_rejects_missing_verify_type(tmp_path: Path):
    path = tmp_path / "bad.yaml"
    path.write_text(
        "id: c1\ntitle: Bad\nsteps:\n  - name: x\n    action: a\n    verify:\n      - path: p\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match=r"steps\[0\]\.verify\[0\]\.type"):
        load_case(path)
