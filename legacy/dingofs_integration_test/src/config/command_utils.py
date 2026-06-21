"""Helpers for preparing commands before remote execution."""

import shlex
from typing import Tuple


def parse_run_as_user(run_as_user: str) -> Tuple[str, str]:
    """
    Parse run_as_user field into (username, password).

    Format: username/password (e.g., jenkins/jenkins123)
    If no slash, the entire value is treated as username with no password.
    """
    value = str(run_as_user or "").strip()
    if not value:
        return "", ""
    if '/' in value:
        parts = value.split('/', 1)
        return parts[0], parts[1]
    return value, ""


def wrap_command_as_user(command: str, run_as_user: str = "") -> str:
    """Wrap a shell command so it runs as another user on the remote host."""
    user, _password = parse_run_as_user(run_as_user)
    if not user:
        return command
    return f"sudo -n -u {shlex.quote(user)} -- bash -lc {shlex.quote(command)}"
