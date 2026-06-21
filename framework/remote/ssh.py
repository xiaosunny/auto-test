from __future__ import annotations

from pathlib import Path
from typing import Any

from framework.config.models import SshConfig
from framework.remote.command import CommandResult


class SshCommandRunner:
    def __init__(self, ssh_config: SshConfig, *, paramiko_module: Any | None = None):
        self.ssh_config = ssh_config
        self._paramiko = paramiko_module

    def run(
        self,
        command: str,
        *,
        host: str | None = None,
        timeout_seconds: int = 120,
    ) -> CommandResult:
        if not host:
            raise ValueError("host is required for SSH command execution")

        client = self._connect(host)
        try:
            _stdin, stdout, stderr = client.exec_command(
                command, timeout=timeout_seconds
            )
            exit_code = int(stdout.channel.recv_exit_status())
            return CommandResult(
                command=command,
                exit_code=exit_code,
                stdout=_decode_stream(stdout),
                stderr=_decode_stream(stderr),
                host=host,
            )
        finally:
            client.close()

    def put_file(self, host: str, local_path: Path, remote_path: str) -> None:
        client = self._connect(host)
        try:
            sftp = client.open_sftp()
            try:
                sftp.put(str(local_path), remote_path)
            finally:
                sftp.close()
        finally:
            client.close()

    def get_file(self, host: str, remote_path: str, local_path: Path) -> None:
        local_path.parent.mkdir(parents=True, exist_ok=True)
        client = self._connect(host)
        try:
            sftp = client.open_sftp()
            try:
                sftp.get(remote_path, str(local_path))
            finally:
                sftp.close()
        finally:
            client.close()

    def _connect(self, host: str):
        paramiko = self._load_paramiko()
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        connect_kwargs = {
            "hostname": host,
            "username": self.ssh_config.user,
            "port": self.ssh_config.port,
            "timeout": self.ssh_config.connect_timeout_seconds,
        }
        key_file = str(Path(self.ssh_config.key_file).expanduser())
        if key_file:
            connect_kwargs["key_filename"] = key_file
        client.connect(**connect_kwargs)
        return client

    def _load_paramiko(self):
        if self._paramiko is not None:
            return self._paramiko

        import paramiko

        self._paramiko = paramiko
        return paramiko


def _decode_stream(stream) -> str:
    data = stream.read()
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return str(data)
