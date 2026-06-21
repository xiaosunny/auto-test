from framework.actions.cache_ops import (
    cache_start_node,
    cache_stop_node,
    cache_wait_member_down,
    cache_wait_member_ready,
    cache_warm_read,
    unsupported_remote_action,
)
from framework.actions.file_ops import (
    file_delete,
    file_overwrite,
    file_read,
    file_rename,
    file_stat,
    file_truncate,
    file_wait_not_exists,
    file_write,
)
from framework.actions.lifecycle_ops import lifecycle_marker
from framework.actions.metrics_ops import metrics_diff, metrics_snapshot
from framework.case.registry import ActionRegistry


def build_action_registry() -> ActionRegistry:
    registry = ActionRegistry()
    registry.register("file.write", file_write)
    registry.register("file.read", file_read)
    registry.register("file.overwrite", file_overwrite)
    registry.register("file.truncate", file_truncate)
    registry.register("file.rename", file_rename)
    registry.register("file.delete", file_delete)
    registry.register("file.stat", file_stat)
    registry.register("file.wait_not_exists", file_wait_not_exists)
    registry.register("file.fsync", unsupported_remote_action)
    registry.register("file.open_fd", unsupported_remote_action)
    registry.register("file.close_fd", unsupported_remote_action)
    registry.register("file.read_fd", unsupported_remote_action)
    registry.register("file.write_fd", unsupported_remote_action)
    registry.register("cache.warm_read", cache_warm_read)
    registry.register("cache.clear_local", lifecycle_marker, disruptive=True)
    registry.register("cache.clear_remote", lifecycle_marker, disruptive=True)
    registry.register("cache.snapshot_dir", unsupported_remote_action)
    registry.register("cache.stop_node", cache_stop_node, disruptive=True)
    registry.register("cache.start_node", cache_start_node, disruptive=True)
    registry.register("cache.restart_node", lifecycle_marker, disruptive=True)
    registry.register("cache.wait_member_ready", cache_wait_member_ready)
    registry.register("cache.wait_member_down", cache_wait_member_down)
    registry.register("client.stop", lifecycle_marker, disruptive=True)
    registry.register("client.start", lifecycle_marker, disruptive=True)
    registry.register("client.restart", lifecycle_marker, disruptive=True)
    registry.register("client.wait_mounted", lifecycle_marker)
    registry.register("metrics.snapshot", metrics_snapshot)
    registry.register("metrics.diff", metrics_diff)
    registry.register("consistency.cross_client_read", unsupported_remote_action)
    registry.register("consistency.multi_reader", unsupported_remote_action)
    registry.register("concurrency.parallel_write_read", unsupported_remote_action)
    registry.register("env.check_mount", unsupported_remote_action)
    registry.register("env.check_process", unsupported_remote_action)
    registry.register("env.collect_logs", unsupported_remote_action)
    return registry
