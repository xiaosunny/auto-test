import pytest

from framework.actions import build_action_registry
from framework.actions.file_ops import parse_size
from framework.verifiers import build_verifier_registry


def test_file_write_and_read_actions(tmp_path):
    actions = build_action_registry()
    verifiers = build_verifier_registry()
    path = tmp_path / "file.bin"

    write_result = actions.get("file.write").handler(
        {}, {"path": str(path), "size": "1KiB", "pattern": "zero"}
    )
    read_result = actions.get("file.read").handler({}, {"path": str(path)})

    assert verifiers.get("md5_equal").handler(
        {}, {"actual": read_result["md5"], "expected": write_result["md5"]}
    )
    assert verifiers.get("size_equal").handler(
        {}, {"actual": read_result["size"], "expected": 1024}
    )


def test_disruptive_actions_are_registered():
    actions = build_action_registry()

    assert actions.get("cache.stop_node").disruptive is True
    assert actions.get("cache.clear_local").disruptive is True
    assert actions.get("client.restart").disruptive is True


def test_cache_metric_verifiers_detect_increases():
    verifiers = build_verifier_registry()

    assert verifiers.get("local_cache_hit_increased").handler(
        {}, {"before": {"local_cache_hit": 1}, "after": {"local_cache_hit": 2}}
    )
    assert not verifiers.get("remote_cache_hit_increased").handler(
        {}, {"before": {"remote_cache_hit": 2}, "after": {"remote_cache_hit": 2}}
    )


def test_exists_equal_verifier_compares_boolean_values():
    verifiers = build_verifier_registry()

    assert verifiers.get("exists_equal").handler(
        {}, {"actual": False, "expected": False}
    )
    assert not verifiers.get("exists_equal").handler(
        {}, {"actual": True, "expected": False}
    )


def test_unsupported_remote_actions_fail_loudly():
    actions = build_action_registry()

    with pytest.raises(RuntimeError, match="requires scenario runner context"):
        actions.get("file.open_fd").handler({}, {})


def test_parse_size_supports_binary_units():
    assert parse_size("1KiB") == 1024
    assert parse_size("2MiB") == 2 * 1024 * 1024
    assert parse_size(7) == 7
