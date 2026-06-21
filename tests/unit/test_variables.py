from framework.case.variables import resolve_value


def test_resolve_value_handles_nested_references():
    ctx = {
        "run_dir": "/run/one",
        "variables": {"path": "{run_dir}/file.bin"},
        "written": {"md5": "abc"},
    }

    assert resolve_value("{variables.path}", ctx) == "/run/one/file.bin"
    assert resolve_value("md5={written.md5}", ctx) == "md5=abc"


def test_resolve_value_preserves_object_when_whole_value_is_reference():
    metrics = {"cache_hits": 3, "cache_misses": 1}
    ctx = {"warm_read": {"metrics_before": metrics}}

    assert resolve_value("{warm_read.metrics_before}", ctx) is metrics


def test_resolve_value_recurses_through_dicts_and_lists():
    ctx = {
        "run_dir": "/run/one",
        "variables": {"file_path": "{run_dir}/a.bin"},
        "written": {"md5": "abc"},
    }

    assert resolve_value(
        {
            "path": "{variables.file_path}",
            "checks": ["{written.md5}", {"nested": "md5={written.md5}"}],
        },
        ctx,
    ) == {
        "path": "/run/one/a.bin",
        "checks": ["abc", {"nested": "md5=abc"}],
    }


def test_resolve_value_leaves_non_strings_unchanged():
    assert resolve_value(123, {}) == 123
    assert resolve_value(True, {}) is True
