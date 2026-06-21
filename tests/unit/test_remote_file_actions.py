from __future__ import annotations

from framework.actions import build_action_registry
from framework.actions.file_ops import file_read, file_write
from framework.config.models import (
    ClientNode,
    ClusterConfig,
    FilesystemConfig,
    SshConfig,
)
from framework.remote.command import CommandResult


ZERO_1K_MD5 = "0f343b0931126a20f133d67c2b018a3b"


class FakeRunner:
    def __init__(self):
        self.calls = []

    def run(self, command, *, host=None, timeout_seconds=120):
        self.calls.append(
            {"command": command, "host": host, "timeout_seconds": timeout_seconds}
        )
        return CommandResult(
            command=command,
            exit_code=0,
            stdout=f"{ZERO_1K_MD5}  /mnt/dingo/baseline.bin\n1024\n",
            host=host,
        )


class SizeAwareRunner:
    def __init__(self):
        self.calls = []

    def run(self, command, *, host=None, timeout_seconds=120):
        self.calls.append(
            {"command": command, "host": host, "timeout_seconds": timeout_seconds}
        )
        size = 512 if "count=512" in command or "truncate -s 512 " in command else 2048
        md5 = "bf619eac0cdf3f68d496ea9344137e8b" if size == 512 else "c99a74c555371a433d121f551d6c6398"
        return CommandResult(
            command=command,
            exit_code=0,
            stdout=f"{md5}  /mnt/dingo/file.bin\n{size}\n",
            host=host,
        )


class MetadataRunner:
    def __init__(self):
        self.calls = []

    def run(self, command, *, host=None, timeout_seconds=120):
        self.calls.append(
            {"command": command, "host": host, "timeout_seconds": timeout_seconds}
        )
        if command.startswith("rm -f "):
            return CommandResult(command=command, exit_code=0, stdout="", host=host)
        return CommandResult(
            command=command,
            exit_code=0,
            stdout=f"{ZERO_1K_MD5}  /mnt/dingo/file.bin\n1024\n",
            host=host,
        )


class EventuallyMissingRunner:
    def __init__(self):
        self.calls = []

    def run(self, command, *, host=None, timeout_seconds=120):
        self.calls.append(
            {"command": command, "host": host, "timeout_seconds": timeout_seconds}
        )
        if len(self.calls) == 1:
            stdout = f"{ZERO_1K_MD5}  /mnt/dingo2/wait.bin\n1024\n"
        else:
            stdout = "__MISSING__\n"
        return CommandResult(command=command, exit_code=0, stdout=stdout, host=host)


def build_cluster() -> ClusterConfig:
    return ClusterConfig(
        name="test-cluster",
        ssh=SshConfig(user="dingofs"),
        filesystem=FilesystemConfig(meta_url="mds://10.0.0.1:7400/fs", mds_addr="10.0.0.1:7400"),
        command_templates={"client": {}, "cache": {}},
        clients=[
            ClientNode(
                id="client-1",
                host="10.0.0.16",
                mount_point="/mnt/dingo",
                client_conf="/etc/dingo/client.conf",
            ),
            ClientNode(
                id="client-2",
                host="10.0.0.17",
                mount_point="/mnt/dingo2",
                client_conf="/etc/dingo/client.conf",
            )
        ],
        cache_nodes=[],
        bvar_enabled=True,
        bvar_path="/vars",
    )


def test_file_write_uses_remote_client_when_client_param_is_set():
    runner = FakeRunner()
    ctx = {"cluster": build_cluster(), "command_runner": runner}

    result = file_write(
        ctx,
        {
            "client": "client-1",
            "path": "baseline.bin",
            "size": "1KiB",
            "pattern": "zero",
        },
    )

    assert result == {
        "client": "client-1",
        "path": "/mnt/dingo/baseline.bin",
        "size": 1024,
        "md5": ZERO_1K_MD5,
    }
    assert runner.calls[0]["host"] == "10.0.0.16"
    assert "dd if=/dev/zero of=/mnt/dingo/baseline.bin bs=1 count=1024" in runner.calls[0]["command"]
    assert "md5sum /mnt/dingo/baseline.bin" in runner.calls[0]["command"]
    assert "stat -c %s /mnt/dingo/baseline.bin" in runner.calls[0]["command"]


def test_file_read_uses_remote_client_when_client_param_is_set():
    runner = FakeRunner()
    ctx = {"cluster": build_cluster(), "command_runner": runner}

    result = file_read(ctx, {"client": "client-1", "path": "baseline.bin"})

    assert result == {
        "client": "client-1",
        "path": "/mnt/dingo/baseline.bin",
        "size": 1024,
        "md5": ZERO_1K_MD5,
    }
    assert runner.calls == [
        {
            "command": "md5sum /mnt/dingo/baseline.bin && stat -c %s /mnt/dingo/baseline.bin",
            "host": "10.0.0.16",
            "timeout_seconds": 120,
        }
    ]


def test_file_read_translates_other_client_mount_path_to_target_client():
    runner = FakeRunner()
    ctx = {"cluster": build_cluster(), "command_runner": runner}

    result = file_read(
        ctx,
        {"client": "client-2", "path": "/mnt/dingo/.it/run-1/shared.bin"},
    )

    assert result["client"] == "client-2"
    assert result["path"] == "/mnt/dingo2/.it/run-1/shared.bin"
    assert runner.calls == [
        {
            "command": (
                "md5sum /mnt/dingo2/.it/run-1/shared.bin && "
                "stat -c %s /mnt/dingo2/.it/run-1/shared.bin"
            ),
            "host": "10.0.0.17",
            "timeout_seconds": 120,
        }
    ]


def test_file_overwrite_truncates_remote_file_and_reports_new_size():
    runner = SizeAwareRunner()
    ctx = {"cluster": build_cluster(), "command_runner": runner}

    result = build_action_registry().get("file.overwrite").handler(
        ctx,
        {
            "client": "client-1",
            "path": "overwrite.bin",
            "size": "512B",
            "pattern": "zero",
        },
    )

    assert result["client"] == "client-1"
    assert result["path"] == "/mnt/dingo/overwrite.bin"
    assert result["size"] == 512
    assert "dd if=/dev/zero of=/mnt/dingo/overwrite.bin bs=1 count=512" in runner.calls[0]["command"]
    assert "md5sum /mnt/dingo/overwrite.bin" in runner.calls[0]["command"]
    assert "stat -c %s /mnt/dingo/overwrite.bin" in runner.calls[0]["command"]


def test_file_truncate_resizes_remote_file_and_reports_new_size():
    runner = SizeAwareRunner()
    ctx = {"cluster": build_cluster(), "command_runner": runner}

    result = build_action_registry().get("file.truncate").handler(
        ctx,
        {
            "client": "client-2",
            "path": "/mnt/dingo/.it/run-1/truncate.bin",
            "size": "2KiB",
        },
    )

    assert result["client"] == "client-2"
    assert result["path"] == "/mnt/dingo2/.it/run-1/truncate.bin"
    assert result["size"] == 2048
    assert runner.calls == [
        {
            "command": (
                "truncate -s 2048 /mnt/dingo2/.it/run-1/truncate.bin && "
                "md5sum /mnt/dingo2/.it/run-1/truncate.bin && "
                "stat -c %s /mnt/dingo2/.it/run-1/truncate.bin"
            ),
            "host": "10.0.0.17",
            "timeout_seconds": 120,
        }
    ]


def test_file_stat_reports_remote_file_metadata():
    runner = MetadataRunner()
    ctx = {"cluster": build_cluster(), "command_runner": runner}

    result = build_action_registry().get("file.stat").handler(
        ctx,
        {"client": "client-1", "path": "stat.bin"},
    )

    assert result == {
        "client": "client-1",
        "path": "/mnt/dingo/stat.bin",
        "exists": True,
        "size": 1024,
        "md5": ZERO_1K_MD5,
    }
    assert runner.calls == [
        {
            "command": (
                "if test -e /mnt/dingo/stat.bin; then "
                "md5sum /mnt/dingo/stat.bin && stat -c %s /mnt/dingo/stat.bin; "
                "else echo __MISSING__; fi"
            ),
            "host": "10.0.0.16",
            "timeout_seconds": 120,
        }
    ]


def test_file_rename_moves_remote_file_and_reports_destination_metadata():
    runner = MetadataRunner()
    ctx = {"cluster": build_cluster(), "command_runner": runner}

    result = build_action_registry().get("file.rename").handler(
        ctx,
        {
            "client": "client-2",
            "path": "/mnt/dingo/.it/run-1/source.bin",
            "new_path": "/mnt/dingo/.it/run-1/renamed.bin",
        },
    )

    assert result == {
        "client": "client-2",
        "path": "/mnt/dingo2/.it/run-1/renamed.bin",
        "old_path": "/mnt/dingo2/.it/run-1/source.bin",
        "size": 1024,
        "md5": ZERO_1K_MD5,
    }
    assert runner.calls == [
        {
            "command": (
                "mkdir -p /mnt/dingo2/.it/run-1 && "
                "mv /mnt/dingo2/.it/run-1/source.bin /mnt/dingo2/.it/run-1/renamed.bin && "
                "md5sum /mnt/dingo2/.it/run-1/renamed.bin && "
                "stat -c %s /mnt/dingo2/.it/run-1/renamed.bin"
            ),
            "host": "10.0.0.17",
            "timeout_seconds": 120,
        }
    ]


def test_file_delete_removes_remote_file():
    runner = MetadataRunner()
    ctx = {"cluster": build_cluster(), "command_runner": runner}

    result = build_action_registry().get("file.delete").handler(
        ctx,
        {"client": "client-1", "path": "delete.bin"},
    )

    assert result == {
        "client": "client-1",
        "path": "/mnt/dingo/delete.bin",
        "deleted": True,
        "exists": False,
    }
    assert runner.calls == [
        {
            "command": "rm -f /mnt/dingo/delete.bin && test ! -e /mnt/dingo/delete.bin",
            "host": "10.0.0.16",
            "timeout_seconds": 120,
        }
    ]


def test_file_wait_not_exists_polls_until_remote_path_disappears():
    runner = EventuallyMissingRunner()
    ctx = {"cluster": build_cluster(), "command_runner": runner}

    result = build_action_registry().get("file.wait_not_exists").handler(
        ctx,
        {
            "client": "client-2",
            "path": "/mnt/dingo/wait.bin",
            "attempts": 2,
            "interval_seconds": 0,
        },
    )

    assert result == {
        "client": "client-2",
        "path": "/mnt/dingo2/wait.bin",
        "exists": False,
        "attempts": 2,
    }
    assert runner.calls == [
        {
            "command": (
                "if test -e /mnt/dingo2/wait.bin; then "
                "md5sum /mnt/dingo2/wait.bin && stat -c %s /mnt/dingo2/wait.bin; "
                "else echo __MISSING__; fi"
            ),
            "host": "10.0.0.17",
            "timeout_seconds": 120,
        },
        {
            "command": (
                "if test -e /mnt/dingo2/wait.bin; then "
                "md5sum /mnt/dingo2/wait.bin && stat -c %s /mnt/dingo2/wait.bin; "
                "else echo __MISSING__; fi"
            ),
            "host": "10.0.0.17",
            "timeout_seconds": 120,
        },
    ]
