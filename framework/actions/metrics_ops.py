def metrics_snapshot(ctx, params):
    return {"scope": params.get("scope", "all"), "values": {}}


def metrics_diff(ctx, params):
    before = params.get("before", {}).get("values", {})
    after = params.get("after", {}).get("values", {})
    return {"before": before, "after": after}
