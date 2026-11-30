"""The retired authorization coordinator cannot be accidentally installed."""

from importlib.util import find_spec

import pytest

from debug_control_plane.mcp_plane import BridgeClient


def test_old_authorization_api_is_gone():
    assert find_spec("debug_control_plane.mcp_plane.authorization") is None
    for method in ("auth_request", "auth_status", "auth_claim", "install_token_provider_if_absent"):
        assert not hasattr(BridgeClient, method)
    with pytest.raises(TypeError, match="token_provider"):
        BridgeClient(pool=None, token_provider=object())
