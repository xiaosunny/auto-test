import json
from pathlib import Path

from framework.config.models import (
    CacheNode,
    ClientNode,
    ClusterConfig,
    FilesystemConfig,
    SshConfig,
)
from framework.config.models import ScenarioConfig
from framework.orchestrator.scenario_runner import ScenarioRunner
from framework.remote.command import CommandResult


ZERO_1K_MD5 = "0f343b0931126a20f133d67c2b018a3b"


def test_scenario_runner_creates_artifact_directories(tmp_path: Path):
    scenario = ScenarioConfig(
        name="no-cache",
        description="baseline",
        profile={"client": {"cache_store": "none"}},
        testcases=[],
        config_mode="conf",
        cache_cleanup=True,
        fail_fast=False,
        parallel=False,
    )
    runner = ScenarioRunner(output_dir=tmp_path)

    result = runner.prepare_scenario(scenario, run_id="run-1")

    assert result.scenario_dir == tmp_path / "runs" / "run-1" / "scenarios" / "no-cache"
    assert result.configs_dir.exists()
    assert result.cases_dir.exists()
    assert (result.scenario_dir / "logs").exists()
    assert (result.scenario_dir / "stats").exists()


class FakeRunner:
    def __init__(self):
        self.calls = []
        self.uploads = []
        self.downloads = []

    def run(self, command, *, host=None, timeout_seconds=120):
        self.calls.append(
            {"command": command, "host": host, "timeout_seconds": timeout_seconds}
        )
        stdout = ""
        if "md5sum" in command:
            stdout = f"{ZERO_1K_MD5}  /mnt/dingo/file.bin\n1024\n"
        elif "cache group list" in command:
            stdout = '{"error":{"code":0},"result":{"group_names":["default"]}}\n'
        elif "cache member list" in command:
            stdout = (
                '{"error":{"code":0},"result":{"members":['
                '{"member_id":"cache-uuid-1","group_name":"default"}]}}\n'
            )
        return CommandResult(command=command, exit_code=0, stdout=stdout, host=host)

    def put_file(self, host, local_path, remote_path):
        self.uploads.append(
            {"host": host, "local_path": Path(local_path), "remote_path": remote_path}
        )

    def get_file(self, host, remote_path, local_path):
        self.downloads.append(
            {"host": host, "remote_path": remote_path, "local_path": Path(local_path)}
        )
        Path(local_path).write_text(
            "enable_cache=true\nblock_cache.cache_store=disk\n",
            encoding="utf-8",
        )


def test_scenario_runner_runs_real_no_cache_baseline_loop(tmp_path: Path):
    base_conf = tmp_path / "base-client.conf"
    base_conf.write_text(
        "enable_cache=true\ncache_store=disk\nblock_cache.cache_store=disk\nblock_cache.stage=true\nvfs_dummy_server_port=9000\n",
        encoding="utf-8",
    )
    scenario = ScenarioConfig(
        name="no-cache",
        description="baseline",
        profile={
            "client": {
                "cache_store": "none",
                "enable_cache": False,
                "enable_stage": False,
            }
        },
        testcases=["testcases/no_cache/baseline_io.yaml"],
        config_mode="conf",
        cache_cleanup=True,
        fail_fast=False,
        parallel=False,
    )
    cluster = ClusterConfig(
        name="test-cluster",
        ssh=SshConfig(user="dingofs", command_timeout_seconds=77),
        filesystem=FilesystemConfig(
            meta_url="mds://10.0.0.1:7400/fs",
            mds_addr="10.0.0.1:7400",
        ),
        command_templates={
            "client": {
                "mount_cmd": "{dingo_bin} fs mount {meta_url} {mount_point} --conf {client_conf}",
                "umount_cmd": "{dingo_bin} fs umount {mount_point}",
            },
            "cache": {},
        },
        clients=[
            ClientNode(
                id="client-1",
                host="10.0.0.16",
                mount_point="/mnt/dingo",
                client_conf=str(base_conf),
            )
        ],
        cache_nodes=[],
        bvar_enabled=True,
        bvar_path="/vars",
    )
    runner = DelayedCacheMemberRunner()

    result = ScenarioRunner(output_dir=tmp_path).run_real_baseline(
        scenario=scenario,
        cluster=cluster,
        case_path=Path("testcases/no_cache/baseline_io.yaml"),
        run_id="run-1",
        command_runner=runner,
    )

    scenario_dir = tmp_path / "runs" / "run-1" / "scenarios" / "no-cache"
    effective_conf = scenario_dir / "configs" / "client-1.effective.conf"
    assert result["status"] == "passed"
    assert effective_conf.read_text(encoding="utf-8").splitlines() == [
        "enable_cache=false",
        "cache_store=none",
        "block_cache.cache_store=none",
        "block_cache.stage=false",
        "vfs_dummy_server_port=9000",
        "enable_stage=false",
    ]
    assert runner.uploads == [
        {
            "host": "10.0.0.16",
            "local_path": effective_conf,
            "remote_path": "/tmp/dingofs-it/run-1/no-cache/client-1.conf",
        }
    ]
    commands = [call["command"] for call in runner.calls]
    assert commands[0] == "mkdir -p /tmp/dingofs-it/run-1/no-cache"
    assert commands[1] == (
        "dingo fs mount mds://10.0.0.1:7400/fs /mnt/dingo "
        "--conf /tmp/dingofs-it/run-1/no-cache/client-1.conf"
    )
    assert "dd if=/dev/zero of=/mnt/dingo/.it/run-1/baseline_io/baseline.bin" in commands[2]
    assert commands[-1] == "dingo fs umount /mnt/dingo"
    assert (scenario_dir / "cases" / "baseline_io.result.json").exists()
    lifecycle = json.loads((scenario_dir / "lifecycle.json").read_text(encoding="utf-8"))
    assert lifecycle["client"] == "client-1"
    assert lifecycle["mount"]["exit_code"] == 0
    assert lifecycle["mount"]["command"] == commands[1]
    assert lifecycle["unmount"]["exit_code"] == 0
    assert lifecycle["unmount"]["command"] == "dingo fs umount /mnt/dingo"
    assert result["lifecycle_path"] == str(scenario_dir / "lifecycle.json")


def test_scenario_runner_mounts_clients_referenced_by_case(tmp_path: Path):
    base_conf = tmp_path / "base-client.conf"
    base_conf.write_text(
        "enable_cache=true\ncache_store=disk\nvfs_dummy_server_port=9000\n",
        encoding="utf-8",
    )
    case_path = tmp_path / "cross-client.yaml"
    case_path.write_text(
        """
id: cross_client_smoke
title: Cross client smoke
variables:
  file_path: "{run_dir}/shared.bin"
  file_size: 1KiB
steps:
  - name: write_on_client_1
    action: file.write
    params:
      client: client-1
      path: "{variables.file_path}"
      size: "{variables.file_size}"
      pattern: zero
    output: written_file
    verify:
      - type: success
  - name: read_on_client_2
    action: file.read
    params:
      client: client-2
      path: "{written_file.path}"
    output: read_file
    verify:
      - type: md5_equal
        actual: "{read_file.md5}"
        expected: "{written_file.md5}"
""".strip(),
        encoding="utf-8",
    )
    scenario = ScenarioConfig(
        name="no-cache",
        description="baseline",
        profile={
            "client": {
                "cache_store": "none",
                "enable_cache": False,
                "enable_stage": False,
            }
        },
        testcases=[str(case_path)],
        config_mode="conf",
        cache_cleanup=True,
        fail_fast=False,
        parallel=False,
    )
    cluster = ClusterConfig(
        name="test-cluster",
        ssh=SshConfig(user="dingofs", command_timeout_seconds=77),
        filesystem=FilesystemConfig(
            meta_url="mds://10.0.0.1:7400/fs",
            mds_addr="10.0.0.1:7400",
        ),
        command_templates={
            "client": {
                "mount_cmd": (
                    "{dingo_bin} fs mount {meta_url} {mount_point} --conf {client_conf} "
                    "--dummy_port {vfs_dummy_server_port}"
                ),
                "umount_cmd": "{dingo_bin} fs umount {mount_point}",
            },
            "cache": {},
        },
        clients=[
            ClientNode(
                id="client-1",
                host="10.0.0.16",
                mount_point="/mnt/client-1",
                client_conf=str(base_conf),
                mount_vars={"vfs_dummy_server_port": 18010},
            ),
            ClientNode(
                id="client-2",
                host="10.0.0.17",
                mount_point="/mnt/client-2",
                client_conf=str(base_conf),
                mount_vars={"vfs_dummy_server_port": 18020},
            ),
        ],
        cache_nodes=[],
        bvar_enabled=True,
        bvar_path="/vars",
    )
    runner = FakeRunner()

    result = ScenarioRunner(output_dir=tmp_path).run_real_baseline(
        scenario=scenario,
        cluster=cluster,
        case_path=case_path,
        run_id="run-cross-client",
        command_runner=runner,
    )

    assert result["status"] == "passed"
    commands = [call["command"] for call in runner.calls]
    mount_commands = [command for command in commands if " fs mount " in command]
    unmount_commands = [command for command in commands if " fs umount " in command]
    assert mount_commands == [
        (
            "dingo fs mount mds://10.0.0.1:7400/fs /mnt/client-1 "
            "--conf /tmp/dingofs-it/run-cross-client/no-cache/client-1.conf "
            "--dummy_port 18010"
        ),
        (
            "dingo fs mount mds://10.0.0.1:7400/fs /mnt/client-2 "
            "--conf /tmp/dingofs-it/run-cross-client/no-cache/client-2.conf "
            "--dummy_port 18020"
        ),
    ]
    assert unmount_commands == [
        "dingo fs umount /mnt/client-2",
        "dingo fs umount /mnt/client-1",
    ]
    read_calls = [
        call for call in runner.calls if call["command"].startswith("md5sum /mnt/client-2/")
    ]
    assert read_calls
    lifecycle = json.loads(
        (
            tmp_path
            / "runs"
            / "run-cross-client"
            / "scenarios"
            / "no-cache"
            / "lifecycle.json"
        ).read_text(encoding="utf-8")
    )
    assert [client["id"] for client in lifecycle["clients"]] == ["client-1", "client-2"]


def test_scenario_runner_runs_cache_lifecycle_for_cache_profile(tmp_path: Path):
    base_client_conf = tmp_path / "base-client.conf"
    base_client_conf.write_text(
        "enable_cache=false\ncache_group=\nfill_group_cache=false\nblock_prefetch=false\n",
        encoding="utf-8",
    )
    base_cache_conf = tmp_path / "base-cache.conf"
    base_cache_conf.write_text(
        "--group_name=old\n--enable_cache=false\n--cache_store=disk\n",
        encoding="utf-8",
    )
    scenario = ScenarioConfig(
        name="remote-read-cache",
        description="remote cache read path",
        profile={
            "client": {
                "cache_store": "none",
                "enable_cache": True,
                "enable_stage": False,
                "cache_group": "default",
                "fill_group_cache": False,
                "block_prefetch": False,
            },
            "cache": {
                "group_name": "default",
                "enable_cache": True,
            },
        },
        testcases=["testcases/no_cache/baseline_io.yaml"],
        config_mode="conf",
        cache_cleanup=True,
        fail_fast=False,
        parallel=False,
    )
    cluster = ClusterConfig(
        name="test-cluster",
        ssh=SshConfig(user="dingofs", command_timeout_seconds=77),
        filesystem=FilesystemConfig(
            meta_url="mds://10.0.0.1:7400/fs",
            mds_addr="10.0.0.1:7400",
        ),
        command_templates={
            "client": {
                "mount_cmd": (
                    "{dingo_bin} fs mount {meta_url} {mount_point} --conf {client_conf} "
                    "--cache_group {cache_group} --enable_cache={enable_cache}"
                ),
                "umount_cmd": "{dingo_bin} fs umount {mount_point}",
            },
            "cache": {
                "start_cmd": (
                    "{dingo_bin} cache start --conf {cache_conf} --id {cache_id} "
                    "--listen_ip {listen_ip} --listen_port {listen_port} "
                    "--mds_addrs {mds_addr} --group {group_name}"
                ),
                "list_groups_cmd": (
                    "{dingo_bin} cache group list --mdsaddr {mds_addr} --format json"
                ),
                "list_members_cmd": (
                    "{dingo_bin} cache member list --mdsaddr {mds_addr} "
                    "--group {group_name} --format json"
                ),
            },
        },
        clients=[
            ClientNode(
                id="client-1",
                host="10.0.0.16",
                mount_point="/mnt/dingo",
                client_conf=str(base_client_conf),
            )
        ],
        cache_nodes=[
            CacheNode(
                id="cache-1",
                host="10.0.0.16",
                cache_conf=str(base_cache_conf),
                stop_cmd="{dingo_bin} cache-stop {cache_id}",
                cache_id="cache-uuid-1",
                listen_ip="10.0.0.16",
                listen_port=9300,
            )
        ],
        bvar_enabled=True,
        bvar_path="/vars",
    )
    runner = DelayedCacheMemberRunner()

    result = ScenarioRunner(output_dir=tmp_path).run_real_baseline(
        scenario=scenario,
        cluster=cluster,
        case_path=Path("testcases/no_cache/baseline_io.yaml"),
        run_id="run-cache",
        command_runner=runner,
    )

    scenario_dir = tmp_path / "runs" / "run-cache" / "scenarios" / "remote-read-cache"
    effective_cache_conf = scenario_dir / "configs" / "cache-1.effective.conf"
    cache_conf_lines = effective_cache_conf.read_text(encoding="utf-8").splitlines()
    assert result["status"] == "passed"
    assert "--group_name=default" in cache_conf_lines
    assert "--enable_cache=true" in cache_conf_lines
    assert {
        "host": "10.0.0.16",
        "local_path": effective_cache_conf,
        "remote_path": "/tmp/dingofs-it/run-cache/remote-read-cache/cache-1.cache.conf",
    } in runner.uploads

    commands = [call["command"] for call in runner.calls]
    start_index = next(i for i, command in enumerate(commands) if " cache start " in command)
    group_index = next(i for i, command in enumerate(commands) if " cache group list " in command)
    member_index = next(i for i, command in enumerate(commands) if " cache member list " in command)
    mount_index = next(i for i, command in enumerate(commands) if " fs mount " in command)
    umount_index = next(i for i, command in enumerate(commands) if " fs umount " in command)
    stop_index = next(i for i, command in enumerate(commands) if " cache-stop " in command)
    assert start_index < member_index < group_index < mount_index < umount_index < stop_index
    assert "--cache_group default --enable_cache=true" in commands[mount_index]
    assert "--group default" in commands[start_index]

    lifecycle = json.loads((scenario_dir / "lifecycle.json").read_text(encoding="utf-8"))
    assert lifecycle["cache"]["enabled"] is True
    assert lifecycle["cache"]["nodes"][0]["id"] == "cache-1"
    assert lifecycle["cache"]["nodes"][0]["start"]["exit_code"] == 0
    assert lifecycle["cache"]["nodes"][0]["stop"]["command"] == "dingo cache-stop cache-uuid-1"
    assert runner.member_list_calls == 2
    assert "cache-uuid-1" in lifecycle["cache"]["member_list"]["stdout"]


def test_scenario_runner_renders_aggregate_mount_flags(tmp_path: Path):
    base_conf = tmp_path / "base-client.conf"
    base_conf.write_text(
        "enable_cache=true\ncache_group=old\nfill_group_cache=true\nblock_prefetch=true\n",
        encoding="utf-8",
    )
    scenario = ScenarioConfig(
        name="no-cache",
        description="aggregate mount flags",
        profile={
            "client": {
                "cache_store": "none",
                "enable_cache": False,
                "enable_stage": False,
                "cache_group": "",
                "fill_group_cache": False,
                "block_prefetch": False,
            }
        },
        testcases=["testcases/no_cache/baseline_io.yaml"],
        config_mode="conf",
        cache_cleanup=True,
        fail_fast=False,
        parallel=False,
    )
    cluster = ClusterConfig(
        name="test-cluster",
        ssh=SshConfig(user="dingofs", command_timeout_seconds=77),
        filesystem=FilesystemConfig(
            meta_url="mds://10.0.0.1:7400/fs",
            mds_addr="10.0.0.1:7400",
        ),
        command_templates={
            "client": {
                "mount_cmd": (
                    "{dingo_bin} fs mount {meta_url} {mount_point} "
                    "--conf {client_conf} {mount_flags}"
                ),
                "umount_cmd": "{dingo_bin} fs umount {mount_point}",
            },
            "cache": {},
        },
        clients=[
            ClientNode(
                id="client-1",
                host="10.0.0.16",
                mount_point="/mnt/dingo",
                client_conf=str(base_conf),
            )
        ],
        cache_nodes=[],
        bvar_enabled=True,
        bvar_path="/vars",
    )
    runner = FakeRunner()

    result = ScenarioRunner(output_dir=tmp_path).run_real_baseline(
        scenario=scenario,
        cluster=cluster,
        case_path=Path("testcases/no_cache/baseline_io.yaml"),
        run_id="run-mount-flags",
        command_runner=runner,
    )

    assert result["status"] == "passed"
    commands = [call["command"] for call in runner.calls]
    mount_command = next(command for command in commands if " fs mount " in command)
    assert mount_command.endswith(
        "--cache_store none --enable_cache=false --enable_stage=false "
        "--cache_group '' --fill_group_cache=false --block_prefetch=false"
    )


def test_scenario_runner_renders_aggregate_cache_flags(tmp_path: Path):
    base_client_conf = tmp_path / "base-client.conf"
    base_client_conf.write_text(
        "enable_cache=false\ncache_group=\nfill_group_cache=false\n",
        encoding="utf-8",
    )
    base_cache_conf = tmp_path / "base-cache.conf"
    base_cache_conf.write_text("--group_name=old\n", encoding="utf-8")
    scenario = ScenarioConfig(
        name="remote-read-cache",
        description="aggregate cache flags",
        profile={
            "client": {
                "cache_store": "none",
                "enable_cache": True,
                "enable_stage": False,
                "cache_group": "default",
                "fill_group_cache": False,
                "block_prefetch": False,
            },
            "cache": {
                "group_name": "default",
                "enable_cache": True,
            },
        },
        testcases=["testcases/no_cache/baseline_io.yaml"],
        config_mode="conf",
        cache_cleanup=True,
        fail_fast=False,
        parallel=False,
    )
    cluster = ClusterConfig(
        name="test-cluster",
        ssh=SshConfig(user="dingofs", command_timeout_seconds=77),
        filesystem=FilesystemConfig(
            meta_url="mds://10.0.0.1:7400/fs",
            mds_addr="10.0.0.1:7400",
        ),
        command_templates={
            "client": {
                "mount_cmd": "{dingo_bin} fs mount {meta_url} {mount_point} --conf {client_conf}",
                "umount_cmd": "{dingo_bin} fs umount {mount_point}",
            },
            "cache": {
                "start_cmd": "{dingo_bin} cache start --conf {cache_conf} {cache_flags}",
                "list_groups_cmd": (
                    "{dingo_bin} cache group list --mdsaddr {mds_addr} --format json"
                ),
                "list_members_cmd": (
                    "{dingo_bin} cache member list --mdsaddr {mds_addr} "
                    "--group {group_name} --format json"
                ),
            },
        },
        clients=[
            ClientNode(
                id="client-1",
                host="10.0.0.16",
                mount_point="/mnt/dingo",
                client_conf=str(base_client_conf),
            )
        ],
        cache_nodes=[
            CacheNode(
                id="cache-1",
                host="10.0.0.16",
                cache_conf=str(base_cache_conf),
                stop_cmd="{dingo_bin} cache-stop {cache_id}",
                cache_id="cache-uuid-1",
                listen_ip="10.0.0.16",
                listen_port=9300,
                log_dirs=["/logs/cache"],
                cache_dirs=["/cache-root"],
            )
        ],
        bvar_enabled=True,
        bvar_path="/vars",
    )
    runner = DelayedCacheMemberRunner()

    result = ScenarioRunner(output_dir=tmp_path).run_real_baseline(
        scenario=scenario,
        cluster=cluster,
        case_path=Path("testcases/no_cache/baseline_io.yaml"),
        run_id="run-cache-flags",
        command_runner=runner,
    )

    assert result["status"] == "passed"
    commands = [call["command"] for call in runner.calls]
    start_command = next(command for command in commands if " cache start " in command)
    assert start_command.endswith(
        "--id cache-uuid-1 --listen_ip 10.0.0.16 --listen_port 9300 "
        "--mds_addrs 10.0.0.1:7400 --group_name default "
        "--cache_dir /cache-root/cache-uuid-1/data --log_dir /logs/cache"
    )


def test_scenario_runner_runs_fault_case_cache_stop_and_start_actions(tmp_path: Path):
    base_client_conf = tmp_path / "base-client.conf"
    base_client_conf.write_text(
        "enable_cache=false\ncache_group=\nfill_group_cache=false\n",
        encoding="utf-8",
    )
    base_cache_conf = tmp_path / "base-cache.conf"
    base_cache_conf.write_text("--group_name=old\n", encoding="utf-8")
    case_path = Path("testcases/fault/remote_cache_node_recover.yaml")
    scenario = ScenarioConfig(
        name="remote-cache-node-recover",
        description="fault recovery",
        profile={
            "client": {
                "cache_store": "none",
                "enable_cache": True,
                "enable_stage": False,
                "cache_group": "default",
                "fill_group_cache": True,
                "block_prefetch": False,
            },
            "cache": {
                "group_name": "default",
                "enable_cache": True,
            },
        },
        testcases=[str(case_path)],
        config_mode="conf",
        cache_cleanup=True,
        fail_fast=True,
        parallel=False,
    )
    cluster = ClusterConfig(
        name="test-cluster",
        ssh=SshConfig(user="dingofs", command_timeout_seconds=77),
        filesystem=FilesystemConfig(
            meta_url="mds://10.0.0.1:7400/fs",
            mds_addr="10.0.0.1:7400",
        ),
        command_templates={
            "client": {
                "mount_cmd": (
                    "{dingo_bin} fs mount {meta_url} {mount_point} --conf {client_conf} "
                    "--cache_group {cache_group}"
                ),
                "umount_cmd": "{dingo_bin} fs umount {mount_point}",
            },
            "cache": {
                "start_cmd": (
                    "{dingo_bin} cache start --conf {cache_conf} --id {cache_id} "
                    "--listen_ip {listen_ip} --listen_port {listen_port} "
                    "--mds_addrs {mds_addr} --group {group_name}"
                ),
                "list_members_cmd": (
                    "{dingo_bin} cache member list --mdsaddr {mds_addr} "
                    "--group {group_name} --format json"
                ),
                "list_groups_cmd": (
                    "{dingo_bin} cache group list --mdsaddr {mds_addr} --format json"
                ),
            },
        },
        clients=[
            ClientNode(
                id="client-1",
                host="10.0.0.16",
                mount_point="/mnt/dingo",
                client_conf=str(base_client_conf),
            )
        ],
        cache_nodes=[
            CacheNode(
                id="cache-1",
                host="10.0.0.16",
                cache_conf=str(base_cache_conf),
                stop_cmd="{dingo_bin} cache-stop {cache_id}",
                cache_id="cache-uuid-1",
                listen_ip="10.0.0.16",
                listen_port=9300,
            )
        ],
        bvar_enabled=True,
        bvar_path="/vars",
    )
    runner = RecoveringCacheRunner()

    result = ScenarioRunner(output_dir=tmp_path).run_real_baseline(
        scenario=scenario,
        cluster=cluster,
        case_path=case_path,
        run_id="run-recover",
        command_runner=runner,
    )

    assert result["status"] == "passed"
    assert {"outage_file", "outage_read", "recovered_read"} <= set(
        result["case_result"]["outputs"]
    )
    commands = [call["command"] for call in runner.calls]
    mount_index = next(i for i, command in enumerate(commands) if " fs mount " in command)
    stop_indexes = [i for i, command in enumerate(commands) if " cache-stop " in command]
    start_indexes = [i for i, command in enumerate(commands) if " cache start " in command]
    outage_write_index = next(
        i for i, command in enumerate(commands) if " dd if=/dev/zero " in command
    )
    read_indexes = [
        i
        for i, command in enumerate(commands)
        if command.startswith("md5sum /mnt/dingo/.it/run-recover/remote_cache_node_recover/")
    ]
    umount_index = next(i for i, command in enumerate(commands) if " fs umount " in command)
    assert (
        start_indexes[0]
        < mount_index
        < stop_indexes[0]
        < outage_write_index
        < read_indexes[0]
        < start_indexes[1]
        < read_indexes[1]
        < umount_index
    )
    assert stop_indexes[1] > umount_index
    lifecycle = json.loads(
        (
            tmp_path
            / "runs"
            / "run-recover"
            / "scenarios"
            / "remote-cache-node-recover"
            / "lifecycle.json"
        ).read_text(encoding="utf-8")
    )
    assert [event["action"] for event in lifecycle["cache"]["nodes"][0]["events"]] == [
        "stop_node",
        "start_node",
    ]


def test_scenario_runner_downloads_remote_conf_when_local_path_is_inaccessible(
    tmp_path: Path,
):
    no_access_dir = tmp_path / "no-access"
    no_access_dir.mkdir()
    no_access_dir.chmod(0)
    try:
        scenario = ScenarioConfig(
            name="no-cache",
            description="baseline",
            profile={"client": {"cache_store": "none", "enable_cache": False}},
            testcases=["testcases/no_cache/baseline_io.yaml"],
            config_mode="conf",
            cache_cleanup=True,
            fail_fast=False,
            parallel=False,
        )
        cluster = ClusterConfig(
            name="test-cluster",
            ssh=SshConfig(user="dingofs"),
            filesystem=FilesystemConfig(
                meta_url="mds://10.0.0.1:7400/fs",
                mds_addr="10.0.0.1:7400",
            ),
            command_templates={
                "client": {
                    "mount_cmd": "{dingo_bin} fs mount {meta_url} {mount_point} --conf {client_conf}",
                    "umount_cmd": "{dingo_bin} fs umount {mount_point}",
                },
                "cache": {},
            },
            clients=[
                ClientNode(
                    id="client-1",
                    host="10.0.0.16",
                    mount_point="/mnt/dingo",
                    client_conf=str(no_access_dir / "client.conf"),
                )
            ],
            cache_nodes=[],
            bvar_enabled=True,
            bvar_path="/vars",
        )
        runner = FakeRunner()

        result = ScenarioRunner(output_dir=tmp_path).run_real_baseline(
            scenario=scenario,
            cluster=cluster,
            case_path=Path("testcases/no_cache/baseline_io.yaml"),
            run_id="run-remote-conf",
            command_runner=runner,
        )
    finally:
        no_access_dir.chmod(0o700)

    assert result["status"] == "passed"
    assert runner.downloads == [
        {
            "host": "10.0.0.16",
            "remote_path": str(no_access_dir / "client.conf"),
            "local_path": (
                tmp_path
                / "runs"
                / "run-remote-conf"
                / "scenarios"
                / "no-cache"
                / "configs"
                / "client-1.base.conf"
            ),
        }
    ]


def test_scenario_runner_marks_case_failure_as_allowed_when_reason_is_set(
    tmp_path: Path,
):
    base_conf = tmp_path / "base-client.conf"
    base_conf.write_text("cache_store=disk\n", encoding="utf-8")
    case_path = tmp_path / "allowed-failure.yaml"
    case_path.write_text(
        """
id: allowed_failure_case
title: Allowed failure case
allow_failure_reason: uid/gid mapping is not implemented
variables:
  file_path: "{run_dir}/allowed.bin"
steps:
  - name: write_file
    action: file.write
    params:
      path: "{variables.file_path}"
      size: 1KiB
      pattern: zero
    output: written_file
    verify:
      - type: size_equal
        actual: "{written_file.size}"
        expected: 1
""".strip(),
        encoding="utf-8",
    )
    scenario = ScenarioConfig(
        name="no-cache",
        description="baseline",
        profile={"client": {"cache_store": "none"}},
        testcases=[str(case_path)],
        config_mode="conf",
        cache_cleanup=True,
        fail_fast=False,
        parallel=False,
    )
    cluster = ClusterConfig(
        name="test-cluster",
        ssh=SshConfig(user="dingofs"),
        filesystem=FilesystemConfig(
            meta_url="mds://10.0.0.1:7400/fs",
            mds_addr="10.0.0.1:7400",
        ),
        command_templates={
            "client": {
                "mount_cmd": "{dingo_bin} fs mount {meta_url} {mount_point} --conf {client_conf}",
                "umount_cmd": "{dingo_bin} fs umount {mount_point}",
            },
            "cache": {},
        },
        clients=[
            ClientNode(
                id="client-1",
                host="10.0.0.16",
                mount_point="/mnt/dingo",
                client_conf=str(base_conf),
            )
        ],
        cache_nodes=[],
        bvar_enabled=True,
        bvar_path="/vars",
    )
    runner = FakeRunner()

    result = ScenarioRunner(output_dir=tmp_path).run_real_baseline(
        scenario=scenario,
        cluster=cluster,
        case_path=case_path,
        run_id="run-allowed-failure",
        command_runner=runner,
    )

    assert result["status"] == "allowed_failure"
    assert result["case_result"]["original_status"] == "failed"
    assert (
        result["case_result"]["allowed_failure_reason"]
        == "uid/gid mapping is not implemented"
    )
    result_payload = json.loads(Path(result["result_path"]).read_text(encoding="utf-8"))
    assert result_payload["status"] == "allowed_failure"
    assert (
        tmp_path
        / "runs"
        / "run-allowed-failure"
        / "scenarios"
        / "no-cache"
        / "cases"
        / "allowed_failure_case.lifecycle.json"
    ).exists()


class FailingMountRunner(FakeRunner):
    def run(self, command, *, host=None, timeout_seconds=120):
        self.calls.append(
            {"command": command, "host": host, "timeout_seconds": timeout_seconds}
        )
        if " fs mount " in command:
            return CommandResult(
                command=command,
                exit_code=1,
                stderr="mount left a stale endpoint",
                host=host,
            )
        self.calls.pop()
        return super().run(command, host=host, timeout_seconds=timeout_seconds)


class DelayedCacheMemberRunner(FakeRunner):
    def __init__(self):
        super().__init__()
        self.member_list_calls = 0

    def run(self, command, *, host=None, timeout_seconds=120):
        if "cache member list" not in command:
            return super().run(command, host=host, timeout_seconds=timeout_seconds)

        self.calls.append(
            {"command": command, "host": host, "timeout_seconds": timeout_seconds}
        )
        self.member_list_calls += 1
        if self.member_list_calls == 1:
            stdout = '{"error":{"code":0},"result":{}}\n'
        else:
            stdout = (
                '{"error":{"code":0},"result":{"members":['
                '{"member_id":"cache-uuid-1","group_name":"default"}]}}\n'
            )
        return CommandResult(command=command, exit_code=0, stdout=stdout, host=host)


class RecoveringCacheRunner(FakeRunner):
    def __init__(self):
        super().__init__()
        self.cache_running = False

    def run(self, command, *, host=None, timeout_seconds=120):
        self.calls.append(
            {"command": command, "host": host, "timeout_seconds": timeout_seconds}
        )
        if " cache start " in command:
            self.cache_running = True
            return CommandResult(command=command, exit_code=0, stdout="started", host=host)
        if " cache-stop " in command:
            self.cache_running = False
            return CommandResult(command=command, exit_code=0, stdout="stopped", host=host)
        if "cache group list" in command:
            return CommandResult(
                command=command,
                exit_code=0,
                stdout='{"error":{"code":0},"result":{"group_names":["default"]}}\n',
                host=host,
            )
        if "cache member list" in command:
            members = (
                '[{"member_id":"cache-uuid-1","group_name":"default"}]'
                if self.cache_running
                else "[]"
            )
            return CommandResult(
                command=command,
                exit_code=0,
                stdout=f'{{"error":{{"code":0}},"result":{{"members":{members}}}}}\n',
                host=host,
            )
        self.calls.pop()
        return super().run(command, host=host, timeout_seconds=timeout_seconds)


class StdoutFailingMountRunner(FakeRunner):
    def run(self, command, *, host=None, timeout_seconds=120):
        self.calls.append(
            {"command": command, "host": host, "timeout_seconds": timeout_seconds}
        )
        if " fs mount " in command:
            return CommandResult(
                command=command,
                exit_code=1,
                stdout="mountpoint /mnt/dingo was not reached\n",
                stderr="",
                host=host,
            )
        return CommandResult(command=command, exit_code=0, stdout="", host=host)


def test_scenario_runner_unmounts_after_failed_mount_attempt(tmp_path: Path):
    base_conf = tmp_path / "base-client.conf"
    base_conf.write_text("cache_store=disk\n", encoding="utf-8")
    scenario = ScenarioConfig(
        name="no-cache",
        description="baseline",
        profile={"client": {"cache_store": "none"}},
        testcases=["testcases/no_cache/baseline_io.yaml"],
        config_mode="conf",
        cache_cleanup=True,
        fail_fast=False,
        parallel=False,
    )
    cluster = ClusterConfig(
        name="test-cluster",
        ssh=SshConfig(user="dingofs"),
        filesystem=FilesystemConfig(
            meta_url="mds://10.0.0.1:7400/fs",
            mds_addr="10.0.0.1:7400",
        ),
        command_templates={
            "client": {
                "mount_cmd": "{dingo_bin} fs mount {meta_url} {mount_point} --conf {client_conf}",
                "umount_cmd": "{dingo_bin} fs umount {mount_point}",
            },
            "cache": {},
        },
        clients=[
            ClientNode(
                id="client-1",
                host="10.0.0.16",
                mount_point="/mnt/dingo",
                client_conf=str(base_conf),
            )
        ],
        cache_nodes=[],
        bvar_enabled=True,
        bvar_path="/vars",
    )
    runner = FailingMountRunner()

    result = ScenarioRunner(output_dir=tmp_path).run_real_baseline(
        scenario=scenario,
        cluster=cluster,
        case_path=Path("testcases/no_cache/baseline_io.yaml"),
        run_id="failed-mount",
        command_runner=runner,
    )

    assert result["status"] == "failed"
    assert runner.calls[-1]["command"] == "dingo fs umount /mnt/dingo"


def test_scenario_runner_preserves_stdout_for_failed_lifecycle_command(
    tmp_path: Path,
):
    base_conf = tmp_path / "base-client.conf"
    base_conf.write_text("cache_store=disk\n", encoding="utf-8")
    scenario = ScenarioConfig(
        name="no-cache",
        description="baseline",
        profile={"client": {"cache_store": "none"}},
        testcases=["testcases/no_cache/baseline_io.yaml"],
        config_mode="conf",
        cache_cleanup=True,
        fail_fast=False,
        parallel=False,
    )
    cluster = ClusterConfig(
        name="test-cluster",
        ssh=SshConfig(user="dingofs"),
        filesystem=FilesystemConfig(
            meta_url="mds://10.0.0.1:7400/fs",
            mds_addr="10.0.0.1:7400",
        ),
        command_templates={
            "client": {
                "mount_cmd": "{dingo_bin} fs mount {meta_url} {mount_point} --conf {client_conf}",
                "umount_cmd": "{dingo_bin} fs umount {mount_point}",
            },
            "cache": {},
        },
        clients=[
            ClientNode(
                id="client-1",
                host="10.0.0.16",
                mount_point="/mnt/dingo",
                client_conf=str(base_conf),
            )
        ],
        cache_nodes=[],
        bvar_enabled=True,
        bvar_path="/vars",
    )
    runner = StdoutFailingMountRunner()

    result = ScenarioRunner(output_dir=tmp_path).run_real_baseline(
        scenario=scenario,
        cluster=cluster,
        case_path=Path("testcases/no_cache/baseline_io.yaml"),
        run_id="failed-mount-stdout",
        command_runner=runner,
    )

    assert result["status"] == "failed"
    assert "mountpoint /mnt/dingo was not reached" in result["case_result"]["error"]
