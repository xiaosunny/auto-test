from __future__ import annotations

import json
import time

from framework.cli.dingo import DingoCommandClient
from framework.remote.command import render_command_flags


def cache_warm_read(ctx, params):
    from framework.actions.file_ops import file_read

    before = ctx.get("metrics_before", {})
    read_result = file_read(ctx, params)
    after = ctx.get("metrics_after", {})
    return {**read_result, "metrics_before": before, "metrics_after": after}


def cache_stop_node(ctx, params):
    entry = _cache_runtime_entry(ctx, params)
    node = entry["node"]
    record = entry["record"]
    remote_conf = str(entry["remote_conf"])
    dingo = _dingo(ctx)
    result = dingo.cache_stop(
        host=node.host,
        stop_cmd=node.stop_cmd,
        cache_conf=remote_conf,
        cache_id=node.cache_id,
    )
    event = {
        "action": "stop_node",
        "result": _command_result_payload(result),
        "member_list": None,
    }
    _record_event(record, event)
    _require_success(result)
    member_result = _wait_for_cache_member_state(ctx, node.cache_id, ready=False)
    event["member_list"] = _command_result_payload(member_result)
    return {
        "cache_node": node.id,
        "cache_id": node.cache_id,
        "down": True,
        "stop": event["result"],
        "member_list": event["member_list"],
    }


def cache_start_node(ctx, params):
    entry = _cache_runtime_entry(ctx, params)
    node = entry["node"]
    record = entry["record"]
    remote_conf = str(entry["remote_conf"])
    dingo = _dingo(ctx)
    templates = _cache_templates(ctx)
    cluster = ctx.get("cluster")
    result = dingo.cache_start(
        host=node.host,
        cache_conf=remote_conf,
        cache_id=node.cache_id,
        group_name=_cache_group_name(ctx),
        listen_ip=node.listen_ip,
        listen_port=node.listen_port,
        cache_flags=_cache_start_flags(ctx, node),
        start_cmd=templates.get("start_cmd"),
        mds_addr=cluster.filesystem.mds_addr,
    )
    event = {
        "action": "start_node",
        "result": _command_result_payload(result),
        "member_list": None,
    }
    _record_event(record, event)
    _require_success(result)
    member_result = _wait_for_cache_member_state(ctx, node.cache_id, ready=True)
    event["member_list"] = _command_result_payload(member_result)
    return {
        "cache_node": node.id,
        "cache_id": node.cache_id,
        "ready": True,
        "start": event["result"],
        "member_list": event["member_list"],
    }


def cache_wait_member_ready(ctx, params):
    entry = _cache_runtime_entry(ctx, params)
    node = entry["node"]
    member_result = _wait_for_cache_member_state(ctx, node.cache_id, ready=True)
    return {
        "cache_node": node.id,
        "cache_id": node.cache_id,
        "ready": True,
        "member_list": _command_result_payload(member_result),
    }


def cache_wait_member_down(ctx, params):
    entry = _cache_runtime_entry(ctx, params)
    node = entry["node"]
    member_result = _wait_for_cache_member_state(ctx, node.cache_id, ready=False)
    return {
        "cache_node": node.id,
        "cache_id": node.cache_id,
        "down": True,
        "member_list": _command_result_payload(member_result),
    }


def unsupported_remote_action(ctx, params):
    raise RuntimeError("remote action requires scenario runner context")


def _cache_runtime_entry(ctx, params):
    cache_node_id = str(params.get("cache_node") or params.get("node") or "")
    if not cache_node_id:
        raise RuntimeError("cache action requires cache_node")
    cache_runtime = ctx.get("cache_runtime")
    if not isinstance(cache_runtime, dict):
        raise RuntimeError("cache action requires scenario runner cache context")
    if cache_node_id not in cache_runtime:
        raise RuntimeError(f"unknown active cache node: {cache_node_id}")
    return cache_runtime[cache_node_id]


def _dingo(ctx) -> DingoCommandClient:
    runner = ctx.get("command_runner")
    if runner is None:
        raise RuntimeError("cache action requires command_runner context")
    cluster = ctx.get("cluster")
    timeout = getattr(getattr(cluster, "ssh", None), "command_timeout_seconds", 120)
    return DingoCommandClient(
        runner=runner,
        dingo_bin=str(ctx.get("dingo_bin", "dingo")),
        timeout_seconds=timeout,
    )


def _cache_templates(ctx) -> dict:
    templates = ctx.get("cache_templates")
    if isinstance(templates, dict):
        return templates
    cluster = ctx.get("cluster")
    return dict(getattr(cluster, "command_templates", {}).get("cache", {}))


def _cache_group_name(ctx) -> str:
    return str(ctx.get("cache_group_name") or "default")


def _cache_start_flags(ctx, node) -> str:
    cluster = ctx.get("cluster")
    flags: list[tuple[str, object, str]] = []
    if node.cache_id:
        flags.append(("id", node.cache_id, "space"))
    if node.listen_ip:
        flags.append(("listen_ip", node.listen_ip, "space"))
    if node.listen_port:
        flags.append(("listen_port", node.listen_port, "space"))
    mds_addr = getattr(getattr(cluster, "filesystem", None), "mds_addr", "")
    if mds_addr:
        flags.append(("mds_addrs", mds_addr, "space"))
    group_name = _cache_group_name(ctx)
    if group_name:
        flags.append(("group_name", group_name, "space"))
    cache_dir = _cache_data_dir(node)
    if cache_dir:
        flags.append(("cache_dir", cache_dir, "space"))
    log_dir = _cache_log_dir(node)
    if log_dir:
        flags.append(("log_dir", log_dir, "space"))
    return render_command_flags(flags)


def _cache_data_dir(node) -> str:
    if not node.cache_dirs or not node.cache_id:
        return ""
    return f"{node.cache_dirs[0].rstrip('/')}/{node.cache_id}/data"


def _cache_log_dir(node) -> str:
    if not node.log_dirs:
        return ""
    return node.log_dirs[0]


def _wait_for_cache_member_state(
    ctx,
    cache_id: str,
    *,
    ready: bool,
    attempts: int = 10,
    interval_seconds: float = 1.0,
):
    last_result = None
    for attempt in range(attempts):
        last_result = _list_cache_members(ctx)
        _require_success(last_result)
        present = cache_id in _cache_member_ids(last_result.stdout)
        if present is ready:
            return last_result
        if attempt < attempts - 1:
            time.sleep(interval_seconds)

    state = "ready" if ready else "down"
    raise RuntimeError(
        f"cache member {cache_id} did not become {state}\n"
        f"{'' if last_result is None else last_result.stdout}"
    )


def _list_cache_members(ctx):
    cluster = ctx.get("cluster")
    cache_runtime = ctx.get("cache_runtime")
    if not isinstance(cache_runtime, dict) or not cache_runtime:
        raise RuntimeError("cache action requires active cache nodes")
    first_entry = next(iter(cache_runtime.values()))
    node = first_entry["node"]
    templates = _cache_templates(ctx)
    return _dingo(ctx).cache_members(
        host=node.host,
        list_members_cmd=templates.get(
            "list_members_cmd",
            "{dingo_bin} cache member list --mdsaddr {mds_addr} --group {group_name} --format json",
        ),
        mds_addr=cluster.filesystem.mds_addr,
        group_name=_cache_group_name(ctx),
    )


def _cache_member_ids(stdout: str) -> set[str]:
    try:
        payload = json.loads(stdout or "{}")
    except json.JSONDecodeError:
        return set()
    members = payload.get("result", {}).get("members", [])
    return {
        str(member.get("member_id", ""))
        for member in members
        if isinstance(member, dict)
    }


def _record_event(record, event: dict) -> None:
    events = record.setdefault("events", [])
    if isinstance(events, list):
        events.append(event)


def _require_success(result) -> None:
    if not result.ok:
        output = result.stderr.strip() or result.stdout.strip() or "<no command output>"
        raise RuntimeError(
            f"command failed on {result.host}: {result.command}\n{output}"
        )


def _command_result_payload(result) -> dict[str, object]:
    return {
        "host": result.host,
        "command": result.command,
        "exit_code": result.exit_code,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }
