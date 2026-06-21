from __future__ import annotations

from pathlib import Path


SHARED_FS_SEMANTICS_CASES = [
    "concurrent_flush.yaml",
    "multi_fd_consistency.yaml",
    "overwrite_otrunc.yaml",
    "read_correctness.yaml",
    "readahead_invalidate.yaml",
    "truncate_shrink_grow.yaml",
]


def test_active_scenarios_use_shared_fs_semantics_taxonomy():
    scenarios = Path("config/scenarios.yaml").read_text(encoding="utf-8")

    assert "testcases/regression/" not in scenarios
    assert "testcases/common_fs_semantics/" not in scenarios
    for filename in SHARED_FS_SEMANTICS_CASES:
        assert f"testcases/shared_fs_semantics/{filename}" in scenarios


def test_shared_fs_semantics_cases_exist_without_old_directories():
    assert not Path("testcases/regression").exists()
    assert not Path("testcases/common_fs_semantics").exists()
    for filename in SHARED_FS_SEMANTICS_CASES:
        assert Path("testcases/shared_fs_semantics", filename).is_file()
