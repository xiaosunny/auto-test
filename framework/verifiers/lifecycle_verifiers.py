def client_stopped(ctx, params):
    return bool(params.get("stopped", True))


def client_mounted(ctx, params):
    return bool(params.get("mounted", True))


def cache_node_down(ctx, params):
    return bool(params.get("down", True))


def cache_node_ready(ctx, params):
    return bool(params.get("ready", True))
