from __future__ import annotations

import subprocess
import shlex
from collections import UserDict
from dataclasses import dataclass
from typing import Any, Protocol

from framework.config.errors import ConfigError


class _StrictFormatMap(UserDict):
    def __missing__(self, key: str) -> str:
        raise ConfigError(f"missing command template variable: {key}")


def render_command_template(template: str, variables: dict[str, Any]) -> str:
    values = {key: _format_template_value(value) for key, value in variables.items()}
    return template.format_map(_StrictFormatMap(values))


def render_command_flags(flags: list[tuple[str, Any, str]]) -> str:
    rendered: list[str] = []
    for name, value, style in flags:
        flag_value = shlex.quote(_format_template_value(value))
        if style == "space":
            rendered.append(f"--{name} {flag_value}")
        elif style == "equals":
            rendered.append(f"--{name}={flag_value}")
        else:
            raise ConfigError(f"unknown command flag style: {style}")
    return " ".join(rendered)


def _format_template_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


@dataclass(frozen=True)
class CommandResult:
    command: str
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    host: str | None = None

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


class CommandRunner(Protocol):
    def run(
        self,
        command: str,
        *,
        host: str | None = None,
        timeout_seconds: int = 120,
    ) -> CommandResult:
        ...


class LocalCommandRunner:
    def run(
        self,
        command: str,
        *,
        host: str | None = None,
        timeout_seconds: int = 120,
    ) -> CommandResult:
        completed = subprocess.run(
            command,
            shell=True,
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_seconds,
        )
        return CommandResult(
            command=command,
            exit_code=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
            host=host,
        )
