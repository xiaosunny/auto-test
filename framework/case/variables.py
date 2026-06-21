from __future__ import annotations

import re
from typing import Any

_REF_RE = re.compile(r"\{([^{}]+)\}")


def _lookup(path: str, context: dict[str, Any]) -> Any:
    current: Any = context
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
            continue
        raise KeyError(path)
    if isinstance(current, str) and _REF_RE.search(current):
        return resolve_value(current, context)
    return current


def resolve_value(value: Any, context: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return {key: resolve_value(item, context) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_value(item, context) for item in value]
    if not isinstance(value, str):
        return value

    whole_ref = _REF_RE.fullmatch(value)
    if whole_ref:
        return _lookup(whole_ref.group(1), context)

    def replace(match: re.Match[str]) -> str:
        return str(_lookup(match.group(1), context))

    return _REF_RE.sub(replace, value)
