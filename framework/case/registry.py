from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from framework.config.errors import ConfigError

ActionHandler = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any] | None]
VerifierHandler = Callable[[dict[str, Any], dict[str, Any]], bool]


@dataclass(frozen=True)
class ActionEntry:
    name: str
    handler: ActionHandler
    disruptive: bool = False


@dataclass(frozen=True)
class VerifierEntry:
    name: str
    handler: VerifierHandler


class ActionRegistry:
    def __init__(self) -> None:
        self._items: dict[str, ActionEntry] = {}

    def register(self, name: str, handler: ActionHandler, disruptive: bool = False) -> None:
        self._items[name] = ActionEntry(name=name, handler=handler, disruptive=disruptive)

    def get(self, name: str) -> ActionEntry:
        if name not in self._items:
            raise ConfigError(f"unknown action: {name}")
        return self._items[name]

    def disruptive_actions(self) -> set[str]:
        return {name for name, entry in self._items.items() if entry.disruptive}


class VerifierRegistry:
    def __init__(self) -> None:
        self._items: dict[str, VerifierEntry] = {}

    def register(self, name: str, handler: VerifierHandler) -> None:
        self._items[name] = VerifierEntry(name=name, handler=handler)

    def get(self, name: str) -> VerifierEntry:
        if name not in self._items:
            raise ConfigError(f"unknown verifier: {name}")
        return self._items[name]
