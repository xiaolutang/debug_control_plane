"""Protected legacy Dart capabilities continue to reject an uncredentialed client.

Python token persistence is retired. The historic store regression lives in
test_token_provider.py and runs without an attached device.
"""

from __future__ import annotations

import pytest

from .test_acceptance_flutter_app_auth import endpoint as endpoint
from .test_acceptance_flutter_app_auth import http_call


@pytest.mark.parametrize(("method", "path"), [("POST", "/debug/echo"), ("GET", "/debug/device-info")])
def test_protected_dart_capabilities_preserve_refusal(endpoint, method, path):
    response = http_call(endpoint, method, path)
    assert response.status == 401
    assert response.body.get("code") == "authorization_required"
