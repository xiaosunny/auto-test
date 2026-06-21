from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from framework.config.errors import ConfigError


@dataclass(frozen=True)
class VerifySpec:
    type: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class StepSpec:
    name: str
    action: str
    title: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    output: str = ""
    verify: list[VerifySpec] = field(default_factory=list)


@dataclass(frozen=True)
class CaseSpec:
    id: str
    title: str
    steps: list[StepSpec]
    description: str = ""
    tags: list[str] = field(default_factory=list)
    parallel_safe: bool = False
    allow_failure_reason: str = ""
    variables: dict[str, Any] = field(default_factory=dict)
    resource_policy: dict[str, Any] = field(default_factory=dict)
    evidence: dict[str, Any] = field(default_factory=dict)


def _require_mapping(value: Any, label: str, path: Path) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{label} must be a mapping in {path}")
    return value


def _optional_mapping(value: Any, label: str, path: Path) -> dict[str, Any]:
    if value is None:
        return {}
    return _require_mapping(value, label, path)


def _require_fields(data: dict[str, Any], fields: tuple[str, ...], label: str, path: Path) -> None:
    for field_name in fields:
        if field_name not in data:
            raise ConfigError(f"{label}.{field_name} is required in {path}")


def _load_verify(raw_verify: Any, step_index: int, path: Path) -> list[VerifySpec]:
    if raw_verify is None:
        return []
    if not isinstance(raw_verify, list):
        raise ConfigError(f"steps[{step_index}].verify must be a list in {path}")

    specs: list[VerifySpec] = []
    for verify_index, item in enumerate(raw_verify):
        label = f"steps[{step_index}].verify[{verify_index}]"
        verify = _require_mapping(item, label, path)
        _require_fields(verify, ("type",), label, path)
        params = verify.get("params")
        if params is None:
            params = {key: value for key, value in verify.items() if key != "type"}
        specs.append(
            VerifySpec(
                type=str(verify["type"]),
                params=_require_mapping(params, f"{label}.params", path),
            )
        )
    return specs


def load_case(path: Path) -> CaseSpec:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    case = _require_mapping(raw, "case root", path)
    _require_fields(case, ("id", "title", "steps"), "case", path)

    if not isinstance(case["steps"], list):
        raise ConfigError(f"case.steps must be a list in {path}")

    steps: list[StepSpec] = []
    for index, item in enumerate(case["steps"]):
        label = f"steps[{index}]"
        step = _require_mapping(item, label, path)
        _require_fields(step, ("name", "action"), label, path)
        steps.append(
            StepSpec(
                name=str(step["name"]),
                action=str(step["action"]),
                title=str(step.get("title", "")),
                params=_optional_mapping(step.get("params"), f"{label}.params", path),
                output=str(step.get("output", "")),
                verify=_load_verify(step.get("verify"), index, path),
            )
        )

    return CaseSpec(
        id=str(case["id"]),
        title=str(case["title"]),
        steps=steps,
        description=str(case.get("description", "")),
        tags=list(case.get("tags", [])),
        parallel_safe=bool(case.get("parallel_safe", False)),
        allow_failure_reason=str(case.get("allow_failure_reason") or ""),
        variables=_optional_mapping(case.get("variables"), "case.variables", path),
        resource_policy=_optional_mapping(
            case.get("resource_policy"), "case.resource_policy", path
        ),
        evidence=_optional_mapping(case.get("evidence"), "case.evidence", path),
    )
