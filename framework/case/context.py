from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class CaseContext:
    values: dict[str, Any]
    outputs: dict[str, Any] = field(default_factory=dict)

    def as_mapping(self) -> dict[str, Any]:
        merged = dict(self.values)
        merged.update(self.outputs)
        return merged
