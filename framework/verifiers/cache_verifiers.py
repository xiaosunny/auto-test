def metric_increased_by_name(before: dict, after: dict, metric: str) -> bool:
    return int(after.get(metric, 0)) > int(before.get(metric, 0))


def local_cache_hit_increased(ctx, params):
    return metric_increased_by_name(
        params.get("before", {}), params.get("after", {}), "local_cache_hit"
    )


def remote_cache_hit_increased(ctx, params):
    return metric_increased_by_name(
        params.get("before", {}), params.get("after", {}), "remote_cache_hit"
    )


def cache_files_created(ctx, params):
    return int(params.get("after_count", 0)) > int(params.get("before_count", 0))
