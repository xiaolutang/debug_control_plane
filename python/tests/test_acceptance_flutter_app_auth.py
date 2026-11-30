"""Compatibility checks against the explicitly supplied, protected Flutter example.

The CI runner consumes --endpoint or ACCEPTANCE_ENDPOINT and reports an
unavailable host as setup_required. The old host owns its refusal policy.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any

import pytest

# ---------------------------------------------------------------------------
# endpoint 参数化 (option + env 双通道, contract Q2; addoption 在 conftest.py)
# ---------------------------------------------------------------------------

_ENDPOINT_ENV = "ACCEPTANCE_ENDPOINT"
_REQUEST_TIMEOUT = 5.0  # 单请求超时 (秒)


def _get_pytest_endpoint(request: pytest.FixtureRequest) -> str | None:
    """--endpoint option 优先, 其次 ACCEPTANCE_ENDPOINT, 皆缺返回 None。"""
    option_value = request.config.getoption("--endpoint")
    return option_value or os.environ.get(_ENDPOINT_ENV) or None


# ---------------------------------------------------------------------------
# HTTP helper (标准库 urllib, 零第三方依赖)
# ---------------------------------------------------------------------------


class EndpointUnreachable(Exception):
    """健康探测不可达 → 全部 skip(setup_required)。"""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ConnectionLost(Exception):
    """用例运行中断连 → 该用例 FAIL (稳定单行原因)。"""


class HttpResponse:
    def __init__(self, status: int, body: dict[str, Any]) -> None:
        self.status = status
        self.body = body

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"HttpResponse(status={self.status}, body={self.body!r})"


def http_call(
    endpoint: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    bearer: str | None = None,
    timeout: float = _REQUEST_TIMEOUT,
) -> HttpResponse:
    """Single HTTP call; connection errors raise ConnectionLost (stable msg)."""
    url = endpoint.rstrip("/") + path
    data = json.dumps(body or {}).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    if bearer is not None:
        request.add_header("Authorization", f"Bearer {bearer}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            payload = json.loads(raw) if raw else {}
            return HttpResponse(response.status, payload)
    except urllib.error.HTTPError as error:
        raw = error.read()
        payload: dict[str, Any] = {}
        try:
            payload = json.loads(raw) if raw else {}
        except (ValueError, UnicodeDecodeError):
            payload = {}
        return HttpResponse(error.code, payload)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise ConnectionLost(f"{url}: {type(error).__name__}: {reason}") from None


# ---------------------------------------------------------------------------
# fixtures: session 健康探测 + endpoint 解析
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def endpoint(request: pytest.FixtureRequest) -> Iterator[str]:
    """Resolve + health-probe the endpoint; unreachable → all skip."""
    value = _get_pytest_endpoint(request)
    if not value:
        pytest.skip("setup_required: no endpoint (use --endpoint or "
                    f"{_ENDPOINT_ENV})")
    try:
        hello = http_call(value, "GET", "/hello", timeout=_REQUEST_TIMEOUT)
    except ConnectionLost as error:
        pytest.skip(f"setup_required: endpoint unreachable ({error})")
    if hello.status != 200:
        pytest.skip(
            f"setup_required: endpoint unhealthy (GET /hello → {hello.status})")
    yield value


# ---------------------------------------------------------------------------

def test_protected_action_requires_credentials(endpoint):
    response = http_call(endpoint, "POST", "/debug/secure-action", {"via": "migration"})
    assert response.status == 401
    assert response.body.get("code") == "authorization_required"


def test_forged_token_rejected_401(endpoint):
    response = http_call(endpoint, "POST", "/debug/secure-action", bearer="invalid-canary")
    assert response.status == 401
    assert response.body.get("code") == "invalid_token"
