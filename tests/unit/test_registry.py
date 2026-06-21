import pytest

from framework.case.registry import ActionRegistry, VerifierRegistry
from framework.config.errors import ConfigError


def test_action_registry_tracks_disruptive_actions():
    registry = ActionRegistry()

    def stop_action(ctx, params):
        return {"stopped": params["client"]}

    registry.register("client.stop", stop_action, disruptive=True)
    assert registry.get("client.stop").handler({}, {"client": "client-a"}) == {
        "stopped": "client-a"
    }
    assert registry.get("client.stop").disruptive is True
    assert registry.disruptive_actions() == {"client.stop"}


def test_registry_rejects_unknown_action():
    registry = ActionRegistry()
    with pytest.raises(ConfigError, match="unknown action"):
        registry.get("missing.action")


def test_verifier_registry_runs_registered_verifier():
    registry = VerifierRegistry()
    registry.register("success", lambda ctx, params: True)
    assert registry.get("success").handler({}, {}) is True


def test_registry_rejects_unknown_verifier():
    registry = VerifierRegistry()
    with pytest.raises(ConfigError, match="unknown verifier"):
        registry.get("missing.verifier")
