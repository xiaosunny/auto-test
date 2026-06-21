from __future__ import annotations

import json
from pathlib import Path
from urllib.request import urlopen

from framework.config.conf_overlay import read_conf_value


def _endpoint(host: str, port: str | None, path: str) -> str | None:
    if not port:
        return None
    normalized_path = path if path.startswith("/") else f"/{path}"
    return f"http://{host}:{port}{normalized_path}"


def derive_client_bvar_endpoint(
    host: str, effective_client_conf: Path, path: str = "/vars"
) -> str | None:
    return _endpoint(
        host,
        read_conf_value(effective_client_conf, "vfs_dummy_server_port"),
        path,
    )


def derive_cache_bvar_endpoint(
    host: str, effective_cache_conf: Path, path: str = "/vars"
) -> str | None:
    return _endpoint(
        host,
        read_conf_value(effective_cache_conf, "listen_port"),
        path,
    )


def fetch_bvar_json(endpoint: str, timeout_seconds: int = 5) -> dict:
    with urlopen(endpoint, timeout=timeout_seconds) as response:
        raw = response.read().decode("utf-8")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"raw": raw}
