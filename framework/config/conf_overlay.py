from __future__ import annotations

from pathlib import Path
from typing import Any


def _format_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _split_assignment(line: str) -> tuple[str, str, str] | None:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    for sep in ("=", ":"):
        if sep in line:
            key, value = line.split(sep, 1)
            key = key.strip()
            if key:
                return key, sep, value.strip()
    return None


def generate_effective_conf(
    base_conf: Path, output_conf: Path, overrides: dict[str, Any]
) -> Path:
    lines = base_conf.read_text(encoding="utf-8").splitlines(keepends=True)
    remaining = dict(overrides)
    rendered: list[str] = []

    for line in lines:
        assignment = _split_assignment(line)
        if assignment is None:
            rendered.append(line)
            continue

        key, sep, _old_value = assignment
        if key in remaining:
            rendered.append(f"{key}{sep}{_format_value(remaining.pop(key))}\n")
        else:
            rendered.append(line)

    for key in sorted(remaining):
        rendered.append(f"{key}={_format_value(remaining[key])}\n")

    output_conf.parent.mkdir(parents=True, exist_ok=True)
    output_conf.write_text("".join(rendered), encoding="utf-8")
    return output_conf


def read_conf_value(conf_path: Path, key: str) -> str | None:
    for line in conf_path.read_text(encoding="utf-8").splitlines():
        assignment = _split_assignment(line)
        if assignment is None:
            continue

        current_key, _sep, value = assignment
        if current_key == key:
            return value

    return None
