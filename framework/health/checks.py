from __future__ import annotations

import json

from framework.cli.dingo import DingoCommandClient
from framework.config.models import ClusterConfig
from framework.remote.command import CommandRunner


def collect_cluster_health(
    cluster: ClusterConfig,
    runner: CommandRunner,
    *,
    dingo_bin: str,
    cache_group_name: str,
) -> dict:
    mountpoints = _collect_mountpoints(cluster, runner)
    processes = {
        "dingo-client": _collect_process(cluster, runner, "dingo-client"),
        "dingo-cache": _collect_process(cluster, runner, "dingo-cache"),
    }
    cache_members = _collect_cache_members(
        cluster,
        runner,
        dingo_bin=dingo_bin,
        cache_group_name=cache_group_name,
    )
    issues = [
        *_mountpoint_issues(mountpoints),
        *_process_issues(processes),
        *_cache_member_issues(cache_members),
    ]
    return {
        "status": "dirty" if issues else "clean",
        "mountpoints": mountpoints,
        "processes": processes,
        "cache_members": cache_members,
        "issues": issues,
    }


def _collect_mountpoints(cluster: ClusterConfig, runner: CommandRunner) -> list[dict]:
    results = []
    for client in cluster.clients:
        result = runner.run(
            f"mountpoint {client.mount_point}",
            host=client.host,
            timeout_seconds=cluster.ssh.command_timeout_seconds,
        )
        results.append(
            {
                "client": client.id,
                "host": client.host,
                "mount_point": client.mount_point,
                "mounted": result.exit_code == 0,
                "exit_code": result.exit_code,
                "stdout": result.stdout,
                "stderr": result.stderr,
            }
        )
    return results


def _collect_process(
    cluster: ClusterConfig,
    runner: CommandRunner,
    process_name: str,
) -> dict:
    hosts = sorted(
        {client.host for client in cluster.clients}
        | {cache_node.host for cache_node in cluster.cache_nodes}
    )
    by_host = {}
    all_pids = []
    for host in hosts:
        result = runner.run(
            f"pgrep -x {process_name}",
            host=host,
            timeout_seconds=cluster.ssh.command_timeout_seconds,
        )
        pids = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        by_host[host] = {
            "running": bool(pids),
            "pids": pids,
            "exit_code": result.exit_code,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
        all_pids.extend(pids)
    unique_pids = sorted(set(all_pids), key=all_pids.index)
    return {"running": bool(unique_pids), "pids": unique_pids, "hosts": by_host}


def _collect_cache_members(
    cluster: ClusterConfig,
    runner: CommandRunner,
    *,
    dingo_bin: str,
    cache_group_name: str,
) -> dict:
    if not cluster.cache_nodes:
        return {"members": [], "exit_code": None, "stdout": "", "stderr": ""}

    dingo = DingoCommandClient(
        runner=runner,
        dingo_bin=dingo_bin,
        timeout_seconds=cluster.ssh.command_timeout_seconds,
    )
    templates = cluster.command_templates.get("cache", {})
    result = dingo.cache_members(
        host=cluster.cache_nodes[0].host,
        list_members_cmd=templates.get(
            "list_members_cmd",
            "{dingo_bin} cache member list --mdsaddr {mds_addr} --group {group_name} --format json",
        ),
        mds_addr=cluster.filesystem.mds_addr,
        group_name=cache_group_name,
    )
    return {
        "members": _parse_cache_members(result.stdout),
        "exit_code": result.exit_code,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def _parse_cache_members(stdout: str) -> list[dict]:
    try:
        payload = json.loads(stdout or "{}")
    except json.JSONDecodeError:
        return []
    members = payload.get("result", {}).get("members", [])
    return members if isinstance(members, list) else []


def _mountpoint_issues(mountpoints: list[dict]) -> list[str]:
    return [
        f"mountpoint still mounted: {item['client']} {item['mount_point']}"
        for item in mountpoints
        if item["mounted"]
    ]


def _process_issues(processes: dict[str, dict]) -> list[str]:
    issues = []
    for name, process in processes.items():
        if process["running"]:
            issues.append(f"process still running: {name} {','.join(process['pids'])}")
    return issues


def _cache_member_issues(cache_members: dict) -> list[str]:
    members = cache_members.get("members", [])
    if not members:
        return []
    member_ids = [
        str(member.get("member_id", ""))
        for member in members
        if isinstance(member, dict)
    ]
    member_ids = [member_id for member_id in member_ids if member_id]
    return [f"cache members still registered: {','.join(member_ids)}"]
