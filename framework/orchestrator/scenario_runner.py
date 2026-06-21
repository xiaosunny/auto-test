from __future__ import annotations

import json
import shlex
import time
from dataclasses import dataclass
from pathlib import Path

from framework.actions import build_action_registry
from framework.case.executor import CaseExecutor
from framework.case.loader import load_case
from framework.cli.dingo import DingoCommandClient
from framework.config.conf_overlay import generate_effective_conf
from framework.config.models import CacheNode, ClientNode, ClusterConfig, ScenarioConfig
from framework.remote.command import CommandRunner, render_command_flags
from framework.remote.ssh import SshCommandRunner
from framework.report.archive import ensure_dir
from framework.verifiers import build_verifier_registry


@dataclass(frozen=True)
class PreparedScenario:
    scenario_dir: Path
    configs_dir: Path
    cases_dir: Path


class ScenarioRunner:
    def __init__(self, output_dir: Path):
        self.output_dir = output_dir

    def prepare_scenario(self, scenario: ScenarioConfig, run_id: str) -> PreparedScenario:
        scenario_dir = self.output_dir / "runs" / run_id / "scenarios" / scenario.name
        configs_dir = ensure_dir(scenario_dir / "configs")
        cases_dir = ensure_dir(scenario_dir / "cases")
        ensure_dir(scenario_dir / "logs")
        ensure_dir(scenario_dir / "stats")
        return PreparedScenario(
            scenario_dir=scenario_dir,
            configs_dir=configs_dir,
            cases_dir=cases_dir,
        )

    def run_real_baseline(
        self,
        *,
        scenario: ScenarioConfig,
        cluster: ClusterConfig,
        case_path: Path,
        run_id: str,
        command_runner: CommandRunner | None = None,
        client_id: str = "client-1",
        dingo_bin: str = "dingo",
    ) -> dict:
        runner = command_runner or SshCommandRunner(cluster.ssh)
        prepared = self.prepare_scenario(scenario, run_id)
        case = load_case(case_path)
        client = _find_client(cluster, client_id)
        active_clients = _clients_for_case(cluster, case, client.id)
        remote_conf_dir = f"/tmp/dingofs-it/{run_id}/{scenario.name}"
        remote_client_conf = f"{remote_conf_dir}/{client.id}.conf"
        local_effective_conf = prepared.configs_dir / f"{client.id}.effective.conf"

        case_result: dict | None = None
        lifecycle: dict[str, object] = {
            "scenario": scenario.name,
            "client": client.id,
            "host": client.host,
            "mount_point": client.mount_point,
            "mount": None,
            "unmount": None,
            "clients": [],
            "cache": {
                "enabled": _scenario_uses_cache(scenario),
                "group_name": _cache_group_name(scenario),
                "nodes": [],
                "group_list": None,
                "member_list": None,
            },
        }
        cache_runtime: list[tuple[CacheNode, dict[str, object], str]] = []
        client_runtime: list[tuple[ClientNode, dict[str, object], str]] = []
        client_configs: list[tuple[ClientNode, Path, str, dict[str, object]]] = []
        unmount_result = None
        try:
            _require_success(
                runner.run(
                    f"mkdir -p {shlex.quote(remote_conf_dir)}",
                    host=client.host,
                    timeout_seconds=cluster.ssh.command_timeout_seconds,
                )
            )
            client_records = lifecycle["clients"]
            assert isinstance(client_records, list)
            for active_client in active_clients:
                active_local_conf = (
                    prepared.configs_dir / f"{active_client.id}.effective.conf"
                )
                active_remote_conf = f"{remote_conf_dir}/{active_client.id}.conf"
                base_conf = _prepare_base_conf(
                    runner=runner,
                    client=active_client,
                    configs_dir=prepared.configs_dir,
                )
                generate_effective_conf(
                    base_conf,
                    active_local_conf,
                    _client_conf_overrides(scenario),
                )
                if active_client.id == client.id:
                    local_effective_conf = active_local_conf
                    remote_client_conf = active_remote_conf
                client_record: dict[str, object] = {
                    "id": active_client.id,
                    "host": active_client.host,
                    "mount_point": active_client.mount_point,
                    "local_effective_conf": str(active_local_conf),
                    "remote_effective_conf": active_remote_conf,
                    "mount": None,
                    "unmount": None,
                }
                client_records.append(client_record)
                client_configs.append(
                    (
                        active_client,
                        active_local_conf,
                        active_remote_conf,
                        client_record,
                    )
                )
                _put_file(
                    runner,
                    active_client.host,
                    active_local_conf,
                    active_remote_conf,
                )

            _write_effective_config(
                prepared.scenario_dir,
                scenario,
                client_configs,
            )

            dingo = DingoCommandClient(
                runner=runner,
                dingo_bin=dingo_bin,
                timeout_seconds=cluster.ssh.command_timeout_seconds,
            )
            client_templates = cluster.command_templates.get("client", {})
            if _scenario_uses_cache(scenario):
                _start_cache_nodes(
                    runner=runner,
                    dingo=dingo,
                    cluster=cluster,
                    scenario=scenario,
                    prepared=prepared,
                    remote_conf_dir=remote_conf_dir,
                    lifecycle=lifecycle,
                    cache_runtime=cache_runtime,
                )
            for active_client, _, active_remote_conf, client_record in client_configs:
                mount_result = dingo.fs_mount(
                    host=active_client.host,
                    meta_url=cluster.filesystem.meta_url,
                    mount_point=active_client.mount_point,
                    client_conf=active_remote_conf,
                    mount_cmd=client_templates.get("mount_cmd"),
                    extra_vars=_client_mount_vars(scenario, active_client),
                )
                mount_payload = _command_result_payload(mount_result)
                client_record["mount"] = mount_payload
                if active_client.id == client.id:
                    lifecycle["mount"] = mount_payload
                client_runtime.append((active_client, client_record, active_remote_conf))
                _require_success(mount_result)

            executor = CaseExecutor(build_action_registry(), build_verifier_registry())
            case_result = executor.run(
                case,
                {
                    "cluster": cluster,
                    "command_runner": runner,
                    "dingo_bin": dingo_bin,
                    "cache_group_name": _cache_group_name(scenario),
                    "cache_runtime": _cache_runtime_by_id(cache_runtime),
                    "cache_templates": cluster.command_templates.get("cache", {}),
                    "default_client": client.id,
                    "run_dir": f"{client.mount_point.rstrip('/')}/.it/{run_id}/{case.id}",
                },
            )
            case_result = _apply_allowed_failure(case, case_result)
        except Exception as exc:
            case_result = {
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
            }
        finally:
            if client_runtime:
                dingo = DingoCommandClient(
                    runner=runner,
                    dingo_bin=dingo_bin,
                    timeout_seconds=cluster.ssh.command_timeout_seconds,
                )
                client_templates = cluster.command_templates.get("client", {})
                for active_client, client_record, active_remote_conf in reversed(
                    client_runtime
                ):
                    current_unmount_result = dingo.fs_unmount(
                        host=active_client.host,
                        unmount_cmd=client_templates.get(
                            "umount_cmd", "{dingo_bin} fs umount {mount_point}"
                        ),
                        mount_point=active_client.mount_point,
                        client_conf=active_remote_conf,
                        meta_url=cluster.filesystem.meta_url,
                    )
                    unmount_payload = _command_result_payload(current_unmount_result)
                    client_record["unmount"] = unmount_payload
                    if active_client.id == client.id:
                        unmount_result = current_unmount_result
                        lifecycle["unmount"] = unmount_payload
            if cache_runtime:
                dingo = DingoCommandClient(
                    runner=runner,
                    dingo_bin=dingo_bin,
                    timeout_seconds=cluster.ssh.command_timeout_seconds,
                )
                for cache_node, cache_record, remote_cache_conf in reversed(
                    cache_runtime
                ):
                    stop_result = dingo.cache_stop(
                        host=cache_node.host,
                        stop_cmd=cache_node.stop_cmd,
                        cache_conf=remote_cache_conf,
                        cache_id=cache_node.cache_id,
                    )
                    cache_record["stop"] = _command_result_payload(stop_result)

        lifecycle_path = prepared.scenario_dir / "lifecycle.json"
        lifecycle_path.write_text(
            json.dumps(lifecycle, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        case_lifecycle_path = prepared.cases_dir / f"{case.id}.lifecycle.json"
        case_lifecycle_path.write_text(
            json.dumps(lifecycle, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        result_path = prepared.cases_dir / f"{case.id}.result.json"
        result_path.write_text(
            json.dumps(case_result, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        return {
            "status": case_result.get("status", "failed"),
            "scenario_dir": str(prepared.scenario_dir),
            "effective_client_conf": str(local_effective_conf),
            "remote_client_conf": remote_client_conf,
            "result_path": str(result_path),
            "lifecycle_path": str(lifecycle_path),
            "case_lifecycle_path": str(case_lifecycle_path),
            "case_result": case_result,
            "unmount_exit_code": (
                None if unmount_result is None else unmount_result.exit_code
            ),
        }


def _find_client(cluster: ClusterConfig, client_id: str) -> ClientNode:
    for client in cluster.clients:
        if client.id == client_id:
            return client
    raise RuntimeError(f"unknown client: {client_id}")


def _clients_for_case(
    cluster: ClusterConfig,
    case,
    default_client_id: str,
) -> list[ClientNode]:
    client_ids = [default_client_id]
    for step in case.steps:
        step_client_id = step.params.get("client")
        if step_client_id is None:
            continue
        step_client_id = str(step_client_id)
        if step_client_id not in client_ids:
            client_ids.append(step_client_id)

    return [_find_client(cluster, client_id) for client_id in client_ids]


def _cache_runtime_by_id(
    cache_runtime: list[tuple[CacheNode, dict[str, object], str]],
) -> dict[str, dict[str, object]]:
    return {
        cache_node.id: {
            "node": cache_node,
            "record": cache_record,
            "remote_conf": remote_cache_conf,
        }
        for cache_node, cache_record, remote_cache_conf in cache_runtime
    }


def _apply_allowed_failure(case, case_result: dict[str, object]) -> dict[str, object]:
    if case_result.get("status") == "passed" or not case.allow_failure_reason:
        return case_result
    return {
        **case_result,
        "status": "allowed_failure",
        "original_status": case_result.get("status", "failed"),
        "allowed_failure_reason": case.allow_failure_reason,
    }


def _prepare_base_conf(
    *,
    runner: CommandRunner,
    client: ClientNode,
    configs_dir: Path,
) -> Path:
    configured_path = Path(client.client_conf).expanduser()
    try:
        if configured_path.is_file():
            return configured_path
    except OSError:
        pass

    base_conf = configs_dir / f"{client.id}.base.conf"
    get_file = getattr(runner, "get_file", None)
    if get_file is None:
        raise RuntimeError(
            f"client base conf is remote and runner cannot download it: {client.client_conf}"
        )
    get_file(client.host, client.client_conf, base_conf)
    return base_conf


def _prepare_cache_base_conf(
    *,
    runner: CommandRunner,
    cache_node: CacheNode,
    configs_dir: Path,
) -> Path:
    configured_path = Path(cache_node.cache_conf).expanduser()
    try:
        if configured_path.is_file():
            return configured_path
    except OSError:
        pass

    base_conf = configs_dir / f"{cache_node.id}.cache.base.conf"
    get_file = getattr(runner, "get_file", None)
    if get_file is None:
        raise RuntimeError(
            f"cache base conf is remote and runner cannot download it: {cache_node.cache_conf}"
        )
    get_file(cache_node.host, cache_node.cache_conf, base_conf)
    return base_conf


def _put_file(
    runner: CommandRunner,
    host: str,
    local_path: Path,
    remote_path: str,
) -> None:
    put_file = getattr(runner, "put_file", None)
    if put_file is None:
        raise RuntimeError("runner cannot upload effective client conf")
    put_file(host, local_path, remote_path)


def _client_conf_overrides(scenario: ScenarioConfig) -> dict:
    overrides = dict(scenario.profile.get("client", {}))
    if "cache_store" in overrides:
        overrides.setdefault("block_cache.cache_store", overrides["cache_store"])
    if "enable_stage" in overrides:
        overrides.setdefault("block_cache.stage", overrides["enable_stage"])
    return overrides


def _cache_conf_overrides(scenario: ScenarioConfig) -> dict:
    return {
        f"--{key}": value
        for key, value in dict(scenario.profile.get("cache", {})).items()
    }


def _scenario_uses_cache(scenario: ScenarioConfig) -> bool:
    return bool(scenario.profile.get("cache"))


def _cache_group_name(scenario: ScenarioConfig) -> str:
    cache_profile = dict(scenario.profile.get("cache", {}))
    client_profile = dict(scenario.profile.get("client", {}))
    return str(
        cache_profile.get("group_name")
        or client_profile.get("cache_group")
        or "default"
    )


def _client_mount_vars(scenario: ScenarioConfig, client: ClientNode) -> dict:
    client_profile = dict(scenario.profile.get("client", {}))
    mount_vars = {
        "cache_store": client_profile.get("cache_store", ""),
        "enable_cache": client_profile.get("enable_cache", False),
        "enable_stage": client_profile.get("enable_stage", False),
        "cache_group": client_profile.get("cache_group", ""),
        "fill_group_cache": client_profile.get("fill_group_cache", False),
        "block_prefetch": client_profile.get("block_prefetch", False),
    }
    mount_vars.update(client.mount_vars)
    mount_vars["mount_flags"] = _client_mount_flags(mount_vars)
    return mount_vars


def _client_mount_flags(mount_vars: dict) -> str:
    return render_command_flags(
        [
            ("cache_store", mount_vars.get("cache_store", ""), "space"),
            ("enable_cache", mount_vars.get("enable_cache", False), "equals"),
            ("enable_stage", mount_vars.get("enable_stage", False), "equals"),
            ("cache_group", mount_vars.get("cache_group", ""), "space"),
            ("fill_group_cache", mount_vars.get("fill_group_cache", False), "equals"),
            ("block_prefetch", mount_vars.get("block_prefetch", False), "equals"),
        ]
    )


def _cache_start_flags(
    cluster: ClusterConfig, scenario: ScenarioConfig, cache_node: CacheNode
) -> str:
    flags: list[tuple[str, object, str]] = []
    if cache_node.cache_id:
        flags.append(("id", cache_node.cache_id, "space"))
    if cache_node.listen_ip:
        flags.append(("listen_ip", cache_node.listen_ip, "space"))
    if cache_node.listen_port:
        flags.append(("listen_port", cache_node.listen_port, "space"))
    if cluster.filesystem.mds_addr:
        flags.append(("mds_addrs", cluster.filesystem.mds_addr, "space"))

    group_name = _cache_group_name(scenario)
    if group_name:
        flags.append(("group_name", group_name, "space"))

    cache_dir = _cache_data_dir(cache_node)
    if cache_dir:
        flags.append(("cache_dir", cache_dir, "space"))
    log_dir = _cache_log_dir(cache_node)
    if log_dir:
        flags.append(("log_dir", log_dir, "space"))
    return render_command_flags(flags)


def _cache_data_dir(cache_node: CacheNode) -> str:
    if not cache_node.cache_dirs or not cache_node.cache_id:
        return ""
    return f"{cache_node.cache_dirs[0].rstrip('/')}/{cache_node.cache_id}/data"


def _cache_log_dir(cache_node: CacheNode) -> str:
    if not cache_node.log_dirs:
        return ""
    return cache_node.log_dirs[0]


def _start_cache_nodes(
    *,
    runner: CommandRunner,
    dingo: DingoCommandClient,
    cluster: ClusterConfig,
    scenario: ScenarioConfig,
    prepared: PreparedScenario,
    remote_conf_dir: str,
    lifecycle: dict[str, object],
    cache_runtime: list[tuple[CacheNode, dict[str, object], str]],
) -> None:
    if not cluster.cache_nodes:
        raise RuntimeError(
            f"scenario {scenario.name} uses cache but cluster has no cache_nodes"
        )

    cache_templates = cluster.command_templates.get("cache", {})
    group_name = _cache_group_name(scenario)
    cache_lifecycle = lifecycle["cache"]
    assert isinstance(cache_lifecycle, dict)
    cache_node_records = cache_lifecycle["nodes"]
    assert isinstance(cache_node_records, list)

    for cache_node in cluster.cache_nodes:
        local_effective_conf = (
            prepared.configs_dir / f"{cache_node.id}.effective.conf"
        )
        remote_cache_conf = f"{remote_conf_dir}/{cache_node.id}.cache.conf"
        base_conf = _prepare_cache_base_conf(
            runner=runner,
            cache_node=cache_node,
            configs_dir=prepared.configs_dir,
        )
        generate_effective_conf(
            base_conf,
            local_effective_conf,
            _cache_conf_overrides(scenario),
        )
        _put_file(runner, cache_node.host, local_effective_conf, remote_cache_conf)
        cache_record: dict[str, object] = {
            "id": cache_node.id,
            "host": cache_node.host,
            "cache_id": cache_node.cache_id,
            "listen_ip": cache_node.listen_ip,
            "listen_port": cache_node.listen_port,
            "local_effective_conf": str(local_effective_conf),
            "remote_effective_conf": remote_cache_conf,
            "start": None,
            "stop": None,
        }
        cache_node_records.append(cache_record)
        cache_runtime.append((cache_node, cache_record, remote_cache_conf))

        start_result = dingo.cache_start(
            host=cache_node.host,
            cache_conf=remote_cache_conf,
            cache_id=cache_node.cache_id,
            group_name=group_name,
            listen_ip=cache_node.listen_ip,
            listen_port=cache_node.listen_port,
            cache_flags=_cache_start_flags(cluster, scenario, cache_node),
            start_cmd=cache_templates.get("start_cmd"),
            mds_addr=cluster.filesystem.mds_addr,
        )
        cache_record["start"] = _command_result_payload(start_result)
        _require_success(start_result)

    member_result = _wait_for_cache_members(
        dingo=dingo,
        host=cluster.cache_nodes[0].host,
        list_members_cmd=cache_templates.get(
            "list_members_cmd",
            "{dingo_bin} cache member list --mdsaddr {mds_addr} --group {group_name} --format json",
        ),
        mds_addr=cluster.filesystem.mds_addr,
        group_name=group_name,
        expected_member_ids=[node.cache_id for node in cluster.cache_nodes],
    )
    cache_lifecycle["member_list"] = _command_result_payload(member_result)
    _require_success(member_result)

    group_result = dingo.cache_groups(
        host=cluster.cache_nodes[0].host,
        list_groups_cmd=cache_templates.get(
            "list_groups_cmd",
            "{dingo_bin} cache group list --mdsaddr {mds_addr} --format json",
        ),
        mds_addr=cluster.filesystem.mds_addr,
    )
    cache_lifecycle["group_list"] = _command_result_payload(group_result)
    _require_success(group_result)


def _wait_for_cache_members(
    *,
    dingo: DingoCommandClient,
    host: str,
    list_members_cmd: str,
    mds_addr: str,
    group_name: str,
    expected_member_ids: list[str],
    attempts: int = 10,
    interval_seconds: float = 1.0,
):
    last_result = None
    expected = {member_id for member_id in expected_member_ids if member_id}
    for attempt in range(attempts):
        last_result = dingo.cache_members(
            host=host,
            list_members_cmd=list_members_cmd,
            mds_addr=mds_addr,
            group_name=group_name,
        )
        _require_success(last_result)
        if _cache_members_ready(last_result.stdout, expected):
            return last_result
        if attempt < attempts - 1:
            time.sleep(interval_seconds)

    missing = ", ".join(sorted(expected)) or "<none>"
    raise RuntimeError(
        f"cache members not ready for group {group_name}: expected {missing}\n"
        f"{'' if last_result is None else last_result.stdout}"
    )


def _cache_members_ready(stdout: str, expected_member_ids: set[str]) -> bool:
    if not expected_member_ids:
        return True
    try:
        payload = json.loads(stdout or "{}")
    except json.JSONDecodeError:
        return False

    members = payload.get("result", {}).get("members", [])
    found = {
        str(member.get("member_id", ""))
        for member in members
        if isinstance(member, dict)
    }
    return expected_member_ids.issubset(found)


def _require_success(result):
    if not result.ok:
        output = _command_failure_text(result)
        raise RuntimeError(
            f"command failed on {result.host}: {result.command}\n{output}"
        )


def _command_failure_text(result) -> str:
    return result.stderr.strip() or result.stdout.strip() or "<no command output>"


def _command_result_payload(result) -> dict[str, object]:
    return {
        "host": result.host,
        "command": result.command,
        "exit_code": result.exit_code,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def _write_effective_config(
    scenario_dir: Path,
    scenario: ScenarioConfig,
    client_configs: list[tuple[ClientNode, Path, str, dict[str, object]]],
) -> None:
    clients = [
        {
            "id": client.id,
            "host": client.host,
            "mount_point": client.mount_point,
            "local_effective_conf": str(local_effective_conf),
            "remote_effective_conf": remote_client_conf,
        }
        for client, local_effective_conf, remote_client_conf, _ in client_configs
    ]
    primary = clients[0] if clients else {}
    payload = {
        "scenario": scenario.name,
        "client": primary.get("id", ""),
        "host": primary.get("host", ""),
        "mount_point": primary.get("mount_point", ""),
        "local_effective_conf": primary.get("local_effective_conf", ""),
        "remote_effective_conf": primary.get("remote_effective_conf", ""),
        "clients": clients,
        "profile": scenario.profile,
    }
    (scenario_dir / "effective_config.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
