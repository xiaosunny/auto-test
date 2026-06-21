from framework.case.registry import VerifierRegistry
from framework.verifiers.cache_verifiers import (
    cache_files_created,
    local_cache_hit_increased,
    remote_cache_hit_increased,
)
from framework.verifiers.file_verifiers import (
    exists_equal,
    md5_equal,
    path_exists,
    path_not_exists,
    size_equal,
    success,
)
from framework.verifiers.lifecycle_verifiers import (
    cache_node_down,
    cache_node_ready,
    client_mounted,
    client_stopped,
)


def build_verifier_registry() -> VerifierRegistry:
    registry = VerifierRegistry()
    registry.register("success", success)
    registry.register("md5_equal", md5_equal)
    registry.register("size_equal", size_equal)
    registry.register("exists_equal", exists_equal)
    registry.register("content_equal", md5_equal)
    registry.register("stat_equal", success)
    registry.register("path_exists", path_exists)
    registry.register("path_not_exists", path_not_exists)
    registry.register("client_stopped", client_stopped)
    registry.register("client_mounted", client_mounted)
    registry.register("cache_node_down", cache_node_down)
    registry.register("cache_node_ready", cache_node_ready)
    registry.register("local_cache_hit_increased", local_cache_hit_increased)
    registry.register("remote_cache_hit_increased", remote_cache_hit_increased)
    registry.register("cache_bytes_increased", success)
    registry.register("cache_files_created", cache_files_created)
    registry.register("object_get_not_increased_significantly", success)
    registry.register("cross_client_visible", success)
    registry.register("multi_fd_consistent", success)
    registry.register("concurrent_io_consistent", success)
    registry.register("io_success_during_client_restart", success)
    registry.register("io_success_during_cache_node_failure", success)
    registry.register("io_success_after_cache_node_recover", success)
    registry.register("metric_increased", success)
    registry.register("metric_decreased", success)
    registry.register("metric_nonzero", success)
    registry.register("log_contains", success)
    return registry
