from pathlib import Path

from framework.case.loader import load_case

EXPECTED_SEED_CASES = {
    Path("testcases/no_cache/baseline_io.yaml"),
    Path("testcases/no_cache/cross_client_consistency.yaml"),
    Path("testcases/local_cache/read_cache_hit.yaml"),
    Path("testcases/local_cache/cache_dir_created.yaml"),
    Path("testcases/local_cache/stage_writeback.yaml"),
    Path("testcases/local_cache/stage_recover_read.yaml"),
    Path("testcases/local_cache/read_stage.yaml"),
    Path("testcases/remote_cache/read_cache_hit.yaml"),
    Path("testcases/remote_cache/cross_client_remote_read.yaml"),
    Path("testcases/remote_cache/write_fill_cross_client.yaml"),
    Path("testcases/remote_cache/prefetch.yaml"),
    Path("testcases/two_tier_cache/local_then_remote.yaml"),
    Path("testcases/two_tier_cache/clear_local_then_remote_hit.yaml"),
    Path("testcases/two_tier_cache/stage_fill_consistency.yaml"),
    Path("testcases/fault/remote_cache_node_recover.yaml"),
    Path("testcases/shared_fs_semantics/multi_fd_consistency.yaml"),
    Path("testcases/shared_fs_semantics/read_correctness.yaml"),
    Path("testcases/shared_fs_semantics/readahead_invalidate.yaml"),
    Path("testcases/shared_fs_semantics/concurrent_flush.yaml"),
    Path("testcases/shared_fs_semantics/truncate_shrink_grow.yaml"),
    Path("testcases/shared_fs_semantics/overwrite_otrunc.yaml"),
}


def test_all_seed_cases_load():
    paths = set(Path("testcases").glob("**/*.yaml"))

    assert EXPECTED_SEED_CASES <= paths
    loaded_ids = [load_case(path).id for path in sorted(paths)]
    assert len(loaded_ids) == len(set(loaded_ids))
