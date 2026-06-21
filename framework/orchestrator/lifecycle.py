DISRUPTIVE_ACTIONS = {
    "client.stop",
    "client.start",
    "client.restart",
    "cache.stop_node",
    "cache.start_node",
    "cache.restart_node",
    "cache.clear_local",
    "cache.clear_remote",
}


def contains_disruptive_action(action_names: list[str]) -> bool:
    return any(name in DISRUPTIVE_ACTIONS for name in action_names)
