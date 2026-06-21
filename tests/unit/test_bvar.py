from pathlib import Path

from framework.observability.bvar import (
    derive_cache_bvar_endpoint,
    derive_client_bvar_endpoint,
)


def test_derive_client_endpoint_from_vfs_dummy_server_port(tmp_path: Path):
    conf = tmp_path / "client.conf"
    conf.write_text("vfs_dummy_server_port=18080\n", encoding="utf-8")

    assert (
        derive_client_bvar_endpoint("10.0.0.1", conf, "/vars")
        == "http://10.0.0.1:18080/vars"
    )


def test_derive_cache_endpoint_from_listen_port(tmp_path: Path):
    conf = tmp_path / "cache.conf"
    conf.write_text("listen_port: 9300\n", encoding="utf-8")

    assert (
        derive_cache_bvar_endpoint("10.0.0.2", conf, "/vars")
        == "http://10.0.0.2:9300/vars"
    )


def test_endpoint_derivation_returns_none_when_port_missing(tmp_path: Path):
    conf = tmp_path / "missing.conf"
    conf.write_text("cache_store=disk\n", encoding="utf-8")

    assert derive_client_bvar_endpoint("10.0.0.1", conf, "/vars") is None


def test_endpoint_derivation_normalizes_path(tmp_path: Path):
    conf = tmp_path / "client.conf"
    conf.write_text("vfs_dummy_server_port=18080\n", encoding="utf-8")

    assert (
        derive_client_bvar_endpoint("10.0.0.1", conf, "vars")
        == "http://10.0.0.1:18080/vars"
    )
