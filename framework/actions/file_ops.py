from __future__ import annotations

import hashlib
import os
from pathlib import Path
from pathlib import PurePosixPath
import shlex
import time


def parse_size(value: str | int) -> int:
    if isinstance(value, int):
        return value
    text = value.strip()
    units = {
        "GiB": 1024 * 1024 * 1024,
        "MiB": 1024 * 1024,
        "KiB": 1024,
        "B": 1,
    }
    for suffix, multiplier in units.items():
        if text.endswith(suffix):
            return int(text[: -len(suffix)]) * multiplier
    return int(text)


def md5_bytes(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def _data_for_pattern(size: int, pattern: str) -> bytes:
    return b"\0" * size if pattern == "zero" else os.urandom(size)


def file_write(ctx, params):
    client_id = params.get("client") or ctx.get("default_client")
    if client_id:
        return _remote_file_write(ctx, params, str(client_id))

    path = Path(params["path"])
    size = parse_size(params["size"])
    pattern = params.get("pattern", "random")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _data_for_pattern(size, pattern)
    path.write_bytes(data)
    return {"path": str(path), "size": size, "md5": md5_bytes(data)}


def file_overwrite(ctx, params):
    client_id = params.get("client") or ctx.get("default_client")
    if client_id:
        return _remote_file_overwrite(ctx, params, str(client_id))

    path = Path(params["path"])
    size = parse_size(params["size"])
    pattern = params.get("pattern", "random")
    data = _data_for_pattern(size, pattern)
    path.write_bytes(data)
    return {"path": str(path), "size": size, "md5": md5_bytes(data)}


def file_truncate(ctx, params):
    client_id = params.get("client") or ctx.get("default_client")
    if client_id:
        return _remote_file_truncate(ctx, params, str(client_id))

    path = Path(params["path"])
    size = parse_size(params["size"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as file_handle:
        file_handle.truncate(size)
    data = path.read_bytes()
    return {"path": str(path), "size": len(data), "md5": md5_bytes(data)}


def file_stat(ctx, params):
    client_id = params.get("client") or ctx.get("default_client")
    if client_id:
        return _remote_file_stat(ctx, params, str(client_id))

    path = Path(params["path"])
    if not path.exists():
        return {"path": str(path), "exists": False}
    data = path.read_bytes()
    return {
        "path": str(path),
        "exists": True,
        "size": len(data),
        "md5": md5_bytes(data),
    }


def file_rename(ctx, params):
    client_id = params.get("client") or ctx.get("default_client")
    if client_id:
        return _remote_file_rename(ctx, params, str(client_id))

    source = Path(params["path"])
    target = Path(params["new_path"])
    target.parent.mkdir(parents=True, exist_ok=True)
    source.rename(target)
    data = target.read_bytes()
    return {
        "old_path": str(source),
        "path": str(target),
        "size": len(data),
        "md5": md5_bytes(data),
    }


def file_delete(ctx, params):
    client_id = params.get("client") or ctx.get("default_client")
    if client_id:
        return _remote_file_delete(ctx, params, str(client_id))

    path = Path(params["path"])
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    return {"path": str(path), "deleted": True, "exists": path.exists()}


def file_wait_not_exists(ctx, params):
    attempts = int(params.get("attempts", 5))
    interval_seconds = float(params.get("interval_seconds", 1))
    if attempts < 1:
        raise ValueError("attempts must be >= 1")

    result = {}
    for attempt in range(1, attempts + 1):
        result = file_stat(ctx, params)
        if not result.get("exists", False):
            return {**result, "attempts": attempt}
        if attempt < attempts:
            time.sleep(interval_seconds)
    return {**result, "attempts": attempts}


def file_read(ctx, params):
    client_id = params.get("client") or ctx.get("default_client")
    if client_id:
        return _remote_file_read(ctx, params, str(client_id))

    path = Path(params["path"])
    data = path.read_bytes()
    return {
        "path": str(path),
        "size": len(data),
        "md5": md5_bytes(data),
        "content": data,
    }


def _remote_file_write(ctx, params, client_id: str):
    client = _get_client(ctx, client_id)
    remote_path = _remote_path(ctx, client, str(params["path"]))
    size = parse_size(params["size"])
    pattern = params.get("pattern", "random")
    source = "/dev/zero" if pattern == "zero" else "/dev/urandom"
    quoted_path = shlex.quote(remote_path)
    quoted_dir = shlex.quote(str(PurePosixPath(remote_path).parent))
    command = (
        f"mkdir -p {quoted_dir} && "
        f"dd if={source} of={quoted_path} bs=1 count={size} status=none && "
        f"md5sum {quoted_path} && "
        f"stat -c %s {quoted_path}"
    )
    result = _run_remote(ctx, client.host, command)
    md5, actual_size = _parse_md5_size(result.stdout)
    return {
        "client": client_id,
        "path": remote_path,
        "size": actual_size,
        "md5": md5,
    }


def _remote_file_overwrite(ctx, params, client_id: str):
    client = _get_client(ctx, client_id)
    remote_path = _remote_path(ctx, client, str(params["path"]))
    size = parse_size(params["size"])
    pattern = params.get("pattern", "random")
    source = "/dev/zero" if pattern == "zero" else "/dev/urandom"
    quoted_path = shlex.quote(remote_path)
    command = (
        f"dd if={source} of={quoted_path} bs=1 count={size} status=none && "
        f"md5sum {quoted_path} && "
        f"stat -c %s {quoted_path}"
    )
    result = _run_remote(ctx, client.host, command)
    md5, actual_size = _parse_md5_size(result.stdout)
    return {
        "client": client_id,
        "path": remote_path,
        "size": actual_size,
        "md5": md5,
    }


def _remote_file_truncate(ctx, params, client_id: str):
    client = _get_client(ctx, client_id)
    remote_path = _remote_path(ctx, client, str(params["path"]))
    size = parse_size(params["size"])
    quoted_path = shlex.quote(remote_path)
    command = (
        f"truncate -s {size} {quoted_path} && "
        f"md5sum {quoted_path} && "
        f"stat -c %s {quoted_path}"
    )
    result = _run_remote(ctx, client.host, command)
    md5, actual_size = _parse_md5_size(result.stdout)
    return {
        "client": client_id,
        "path": remote_path,
        "size": actual_size,
        "md5": md5,
    }


def _remote_file_stat(ctx, params, client_id: str):
    client = _get_client(ctx, client_id)
    remote_path = _remote_path(ctx, client, str(params["path"]))
    quoted_path = shlex.quote(remote_path)
    command = (
        f"if test -e {quoted_path}; then "
        f"md5sum {quoted_path} && stat -c %s {quoted_path}; "
        "else echo __MISSING__; fi"
    )
    result = _run_remote(ctx, client.host, command)
    if result.stdout.strip() == "__MISSING__":
        return {"client": client_id, "path": remote_path, "exists": False}
    md5, actual_size = _parse_md5_size(result.stdout)
    return {
        "client": client_id,
        "path": remote_path,
        "exists": True,
        "size": actual_size,
        "md5": md5,
    }


def _remote_file_rename(ctx, params, client_id: str):
    client = _get_client(ctx, client_id)
    old_path = _remote_path(ctx, client, str(params["path"]))
    new_path = _remote_path(ctx, client, str(params["new_path"]))
    quoted_old = shlex.quote(old_path)
    quoted_new = shlex.quote(new_path)
    quoted_new_dir = shlex.quote(str(PurePosixPath(new_path).parent))
    command = (
        f"mkdir -p {quoted_new_dir} && "
        f"mv {quoted_old} {quoted_new} && "
        f"md5sum {quoted_new} && "
        f"stat -c %s {quoted_new}"
    )
    result = _run_remote(ctx, client.host, command)
    md5, actual_size = _parse_md5_size(result.stdout)
    return {
        "client": client_id,
        "old_path": old_path,
        "path": new_path,
        "size": actual_size,
        "md5": md5,
    }


def _remote_file_delete(ctx, params, client_id: str):
    client = _get_client(ctx, client_id)
    remote_path = _remote_path(ctx, client, str(params["path"]))
    quoted_path = shlex.quote(remote_path)
    command = f"rm -f {quoted_path} && test ! -e {quoted_path}"
    _run_remote(ctx, client.host, command)
    return {
        "client": client_id,
        "path": remote_path,
        "deleted": True,
        "exists": False,
    }


def _remote_file_read(ctx, params, client_id: str):
    client = _get_client(ctx, client_id)
    remote_path = _remote_path(ctx, client, str(params["path"]))
    quoted_path = shlex.quote(remote_path)
    result = _run_remote(
        ctx,
        client.host,
        f"md5sum {quoted_path} && stat -c %s {quoted_path}",
    )
    md5, size = _parse_md5_size(result.stdout)
    return {
        "client": client_id,
        "path": remote_path,
        "size": size,
        "md5": md5,
    }


def _get_client(ctx, client_id: str):
    cluster = ctx.get("cluster")
    if cluster is None:
        raise RuntimeError("remote file action requires cluster context")
    for client in cluster.clients:
        if client.id == client_id:
            return client
    raise RuntimeError(f"unknown client: {client_id}")


def _remote_path(ctx, client, path: str) -> str:
    mount = client.mount_point.rstrip("/")
    if path == mount or path.startswith(f"{mount}/"):
        return path

    cluster = ctx.get("cluster")
    if cluster is not None:
        for other_client in cluster.clients:
            other_mount = other_client.mount_point.rstrip("/")
            if path == other_mount:
                return mount
            if path.startswith(f"{other_mount}/"):
                return f"{mount}{path[len(other_mount):]}"

    if path.startswith("/"):
        return path
    return f"{mount}/{path.lstrip('/')}"


def _run_remote(ctx, host: str, command: str):
    runner = ctx.get("command_runner")
    if runner is None:
        raise RuntimeError("remote file action requires command_runner context")
    cluster = ctx.get("cluster")
    timeout = getattr(getattr(cluster, "ssh", None), "command_timeout_seconds", 120)
    result = runner.run(command, host=host, timeout_seconds=timeout)
    if not result.ok:
        raise RuntimeError(
            f"remote command failed on {host}: {command}\n{result.stderr}"
        )
    return result


def _parse_md5_size(stdout: str) -> tuple[str, int]:
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    if len(lines) < 2:
        raise RuntimeError(f"expected md5sum and stat output, got: {stdout!r}")
    return lines[0].split()[0], int(lines[1].split()[0])
