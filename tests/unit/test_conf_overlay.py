from pathlib import Path

from framework.config.conf_overlay import generate_effective_conf, read_conf_value


def test_generate_effective_conf_updates_existing_keys_and_appends_new(tmp_path):
    base = tmp_path / "client.conf"
    out = tmp_path / "generated" / "client.conf"
    base.write_text(
        "# client config\n"
        "cache_store=disk\n"
        "enable_cache=true\n"
        "vfs_dummy_server_port: 18080\n",
        encoding="utf-8",
    )

    generate_effective_conf(
        base,
        out,
        {"cache_store": "none", "enable_stage": False, "cache_group": ""},
    )

    text = out.read_text(encoding="utf-8")
    assert "cache_store=none\n" in text
    assert "enable_cache=true\n" in text
    assert "vfs_dummy_server_port: 18080\n" in text
    assert "enable_stage=false\n" in text
    assert "cache_group=\n" in text


def test_read_conf_value_supports_equal_and_colon(tmp_path):
    path = tmp_path / "cache.conf"
    path.write_text("listen_port: 9300\ngroup_name=default\n", encoding="utf-8")

    assert read_conf_value(path, "listen_port") == "9300"
    assert read_conf_value(path, "group_name") == "default"
