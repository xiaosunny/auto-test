from framework.config.models import (
    CacheNode,
    ClientNode,
    ClusterConfig,
    FilesystemConfig,
    SshConfig,
)
from framework.health.checks import collect_cluster_health
from framework.remote.command import CommandResult


class HealthRunner:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def run(self, command, *, host=None, timeout_seconds=120):
        self.calls.append(
            {"command": command, "host": host, "timeout_seconds": timeout_seconds}
        )
        for pattern, result in self.responses:
            if pattern in command:
                return CommandResult(command=command, host=host, **result)
        return CommandResult(command=command, exit_code=0, stdout="", host=host)


def build_cluster():
    return ClusterConfig(
        name="test-cluster",
        ssh=SshConfig(user="dingofs", command_timeout_seconds=77),
        filesystem=FilesystemConfig(
            meta_url="mds://10.0.0.1:7400/fs",
            mds_addr="10.0.0.1:7400",
        ),
        command_templates={
            "client": {},
            "cache": {
                "list_members_cmd": (
                    "{dingo_bin} cache member list --mdsaddr {mds_addr} "
                    "--group {group_name} --format json"
                )
            },
        },
        clients=[
            ClientNode(
                id="client-1",
                host="10.0.0.16",
                mount_point="/mnt/client-1",
                client_conf="/conf/client.conf",
            ),
            ClientNode(
                id="client-2",
                host="10.0.0.17",
                mount_point="/mnt/client-2",
                client_conf="/conf/client.conf",
            ),
        ],
        cache_nodes=[
            CacheNode(
                id="cache-1",
                host="10.0.0.18",
                cache_conf="/conf/cache.conf",
                stop_cmd="stop-cache",
                cache_id="cache-uuid-1",
            )
        ],
        bvar_enabled=True,
        bvar_path="/vars",
    )


def test_collect_cluster_health_reports_clean_state():
    runner = HealthRunner(
        [
            ("mountpoint /mnt/client-1", {"exit_code": 32, "stdout": "not mounted"}),
            ("mountpoint /mnt/client-2", {"exit_code": 32, "stdout": "not mounted"}),
            ("pgrep -x dingo-client", {"exit_code": 1, "stdout": ""}),
            ("pgrep -x dingo-cache", {"exit_code": 1, "stdout": ""}),
            ("cache member list", {"exit_code": 0, "stdout": '{"result":{}}\n'}),
        ]
    )

    health = collect_cluster_health(
        build_cluster(),
        runner,
        dingo_bin="dingo",
        cache_group_name="default",
    )

    assert health["status"] == "clean"
    assert [item["mounted"] for item in health["mountpoints"]] == [False, False]
    assert health["processes"]["dingo-client"]["running"] is False
    assert health["processes"]["dingo-cache"]["running"] is False
    assert health["cache_members"]["members"] == []
    assert health["issues"] == []


def test_collect_cluster_health_reports_leftover_mount_process_and_cache_member():
    runner = HealthRunner(
        [
            ("mountpoint /mnt/client-1", {"exit_code": 0, "stdout": "mounted"}),
            ("mountpoint /mnt/client-2", {"exit_code": 32, "stdout": "not mounted"}),
            ("pgrep -x dingo-client", {"exit_code": 0, "stdout": "1234\n"}),
            ("pgrep -x dingo-cache", {"exit_code": 1, "stdout": ""}),
            (
                "cache member list",
                {
                    "exit_code": 0,
                    "stdout": (
                        '{"result":{"members":['
                        '{"member_id":"cache-uuid-1","state":1}'
                        ']}}\n'
                    ),
                },
            ),
        ]
    )

    health = collect_cluster_health(
        build_cluster(),
        runner,
        dingo_bin="dingo",
        cache_group_name="default",
    )

    assert health["status"] == "dirty"
    assert health["mountpoints"][0]["mounted"] is True
    assert health["processes"]["dingo-client"]["pids"] == ["1234"]
    assert health["cache_members"]["members"] == [
        {"member_id": "cache-uuid-1", "state": 1}
    ]
    assert health["issues"] == [
        "mountpoint still mounted: client-1 /mnt/client-1",
        "process still running: dingo-client 1234",
        "cache members still registered: cache-uuid-1",
    ]
