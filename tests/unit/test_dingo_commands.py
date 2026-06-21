from framework.cli.dingo import DingoCommandClient
from framework.remote.command import CommandResult


class FakeRunner:
    def __init__(self):
        self.calls = []

    def run(self, command, *, host=None, timeout_seconds=120):
        self.calls.append(
            {"command": command, "host": host, "timeout_seconds": timeout_seconds}
        )
        return CommandResult(command=command, exit_code=0, stdout="ok", host=host)


def test_fs_mount_runs_expected_command():
    runner = FakeRunner()
    client = DingoCommandClient(runner=runner)

    result = client.fs_mount(
        host="client-1",
        meta_url="mds://10.0.0.10:6700/fs",
        mount_point="/mnt/dingo",
        client_conf="/etc/dingo/client.conf",
    )

    assert result.ok
    assert runner.calls == [
        {
            "command": "dingo fs mount mds://10.0.0.10:6700/fs /mnt/dingo --conf /etc/dingo/client.conf",
            "host": "client-1",
            "timeout_seconds": 120,
        }
    ]


def test_fs_unmount_uses_explicit_template():
    runner = FakeRunner()
    client = DingoCommandClient(runner=runner)

    client.fs_unmount(
        host="client-1",
        unmount_cmd="{dingo_bin} fs umount {mount_point}",
        mount_point="/mnt/dingo",
    )

    assert runner.calls[0]["command"] == "dingo fs umount /mnt/dingo"


def test_fs_stats_runs_ufbor_single_count_command():
    runner = FakeRunner()
    client = DingoCommandClient(runner=runner)

    client.fs_stats(host="client-1", mount_point="/mnt/dingo")

    assert (
        runner.calls[0]["command"]
        == "dingo fs stats /mnt/dingo --schema ufbor --count 1"
    )


def test_cache_start_defaults_to_dingo_cache_start_with_conf():
    runner = FakeRunner()
    client = DingoCommandClient(runner=runner)

    client.cache_start(host="cache-1", cache_conf="/etc/dingo/cache.conf")

    assert runner.calls[0]["command"] == "dingo cache start --conf /etc/dingo/cache.conf"


def test_cache_start_can_use_spec_shaped_configured_template():
    runner = FakeRunner()
    client = DingoCommandClient(runner=runner)

    client.cache_start(
        host="cache-1",
        cache_conf="/etc/dingo/cache.conf",
        cache_id="cache-1-uuid",
        group_name="default",
        listen_ip="10.0.0.2",
        listen_port=9300,
        start_cmd=(
            "{dingo_bin} cache start --conf {cache_conf} --id {cache_id} "
            "--listen_ip {listen_ip} --listen_port {listen_port} --group {group_name}"
        ),
    )

    assert (
        runner.calls[0]["command"]
        == "dingo cache start --conf /etc/dingo/cache.conf --id cache-1-uuid "
        "--listen_ip 10.0.0.2 --listen_port 9300 --group default"
    )


def test_cache_member_and_group_listing_use_templates():
    runner = FakeRunner()
    client = DingoCommandClient(runner=runner)

    client.cache_members(
        host="cache-1",
        list_members_cmd=(
            "{dingo_bin} cache member list --mdsaddr {mds_addr} "
            "--group {group_name} --format json"
        ),
        mds_addr="10.0.0.10:6700",
        group_name="g1",
    )
    client.cache_groups(
        host="cache-1",
        list_groups_cmd="{dingo_bin} cache group list --mdsaddr {mds_addr} --format json",
        mds_addr="10.0.0.10:6700",
    )

    assert (
        runner.calls[0]["command"]
        == "dingo cache member list --mdsaddr 10.0.0.10:6700 --group g1 --format json"
    )
    assert (
        runner.calls[1]["command"]
        == "dingo cache group list --mdsaddr 10.0.0.10:6700 --format json"
    )


def test_cache_stop_requires_configured_template():
    runner = FakeRunner()
    client = DingoCommandClient(runner=runner)

    client.cache_stop(
        host="cache-1",
        stop_cmd="systemctl stop dingo-cache@{host}",
    )

    assert runner.calls[0]["command"] == "systemctl stop dingo-cache@cache-1"
