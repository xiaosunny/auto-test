from __future__ import annotations

from pathlib import Path

import pytest

from framework.config.models import SshConfig
from framework.remote.ssh import SshCommandRunner


class FakeChannel:
    def recv_exit_status(self):
        return 0


class FakeStream:
    def __init__(self, data: bytes = b""):
        self._data = data
        self.channel = FakeChannel()

    def read(self):
        return self._data


class FakeSftp:
    def __init__(self):
        self.put_calls = []
        self.get_calls = []

    def put(self, local_path, remote_path):
        self.put_calls.append((local_path, remote_path))

    def get(self, remote_path, local_path):
        self.get_calls.append((remote_path, local_path))

    def close(self):
        pass


class FakeSshClient:
    def __init__(self):
        self.connect_kwargs = None
        self.commands = []
        self.sftp = FakeSftp()
        self.closed = False

    def set_missing_host_key_policy(self, policy):
        self.policy = policy

    def connect(self, **kwargs):
        self.connect_kwargs = kwargs

    def exec_command(self, command, timeout=None):
        self.commands.append((command, timeout))
        return (
            FakeStream(),
            FakeStream(b"remote-out\n"),
            FakeStream(b"remote-err\n"),
        )

    def open_sftp(self):
        return self.sftp

    def close(self):
        self.closed = True


class FakeParamiko:
    def __init__(self):
        self.client = FakeSshClient()

    class AutoAddPolicy:
        pass

    def SSHClient(self):
        return self.client


def test_ssh_runner_requires_host():
    runner = SshCommandRunner(SshConfig(user="dingofs"))

    with pytest.raises(ValueError, match="host is required"):
        runner.run("id", host=None)


def test_ssh_runner_executes_command_with_cluster_ssh_config(tmp_path: Path):
    fake_paramiko = FakeParamiko()
    key_file = tmp_path / "id_rsa"
    key_file.write_text("key", encoding="utf-8")
    runner = SshCommandRunner(
        SshConfig(
            user="dingofs",
            port=2222,
            key_file=str(key_file),
            connect_timeout_seconds=7,
        ),
        paramiko_module=fake_paramiko,
    )

    result = runner.run("echo ok", host="10.0.0.16", timeout_seconds=33)

    assert result.exit_code == 0
    assert result.stdout == "remote-out\n"
    assert result.stderr == "remote-err\n"
    assert result.host == "10.0.0.16"
    assert fake_paramiko.client.connect_kwargs == {
        "hostname": "10.0.0.16",
        "username": "dingofs",
        "port": 2222,
        "timeout": 7,
        "key_filename": str(key_file),
    }
    assert fake_paramiko.client.commands == [("echo ok", 33)]
    assert fake_paramiko.client.closed is True


def test_ssh_runner_uploads_file_with_sftp(tmp_path: Path):
    fake_paramiko = FakeParamiko()
    local_file = tmp_path / "client.conf"
    local_file.write_text("enable_cache=false\n", encoding="utf-8")
    runner = SshCommandRunner(SshConfig(user="dingofs"), paramiko_module=fake_paramiko)

    runner.put_file("10.0.0.16", local_file, "/tmp/client.conf")

    assert fake_paramiko.client.sftp.put_calls == [
        (str(local_file), "/tmp/client.conf")
    ]
    assert fake_paramiko.client.closed is True


def test_ssh_runner_downloads_file_with_sftp(tmp_path: Path):
    fake_paramiko = FakeParamiko()
    local_file = tmp_path / "client.conf"
    runner = SshCommandRunner(SshConfig(user="dingofs"), paramiko_module=fake_paramiko)

    runner.get_file("10.0.0.16", "/opt/dingofs/conf/client.conf", local_file)

    assert fake_paramiko.client.sftp.get_calls == [
        ("/opt/dingofs/conf/client.conf", str(local_file))
    ]
    assert fake_paramiko.client.closed is True
