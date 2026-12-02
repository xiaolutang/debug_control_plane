"""Real loopback HTTP coverage for explicitly selected legacy hosts."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from debug_control_plane.device_discovery import LanScan, ManualRegistry, UsbCandidate
from debug_control_plane.device_discovery.device_pool import DevicePool, DeviceRecord
from debug_control_plane.mcp_plane.bridge_client import BridgeClient, DeviceHttpError, DeviceStale
from debug_control_plane.mcp_plane.capability_mirror import (
    CapabilityMirror,
    CapabilitySchema,
    ToolSpec,
)

# ★ BF008-010 (Contract §0.4 方案 X): 平面 stub provider + handler — 测注入
# 机制 + dynamic mirror aggregate,零业务依赖。
# 原业务 e2e 用例已分类:A 类(动态 mirror / aggregate / 409 透传)改 stub
# 留 control_plane;B 类(业务帧)迁业务侧测试。
_STUB_CAP_ID = "stub_cap"
_STUB_LEGACY_TAG = "virtual_input"  # E 方案 sentinel(平面通用,非业务常量)
_STUB_TOOL_NAME = "stub_tool"


class _StubProvider:
    """平面 stub provider — 测 dynamic mirror aggregate(AC8),零业务依赖。"""

    def matches(
        self,
        schema: CapabilitySchema,
        *,
        legacy_capabilities: frozenset[str] | None = None,
    ) -> bool:
        del legacy_capabilities  # E 方案下平面不传(dead 参数)
        return schema.capability_id in (_STUB_CAP_ID, _STUB_LEGACY_TAG)

    def build_tools(self, schema: CapabilitySchema) -> list[ToolSpec]:
        del schema
        return [
            ToolSpec(
                name=_STUB_TOOL_NAME,
                description="stub tool for dynamic-mirror injection test",
                input_schema={"type": "object", "properties": {}},
            )
        ]


# ---------------------------------------------------------------------------
# Mock phone HTTP server — speaks the R019 protocol on a real localhost port
# ---------------------------------------------------------------------------


@dataclass
class PhoneCall:
    """One recorded phone-side HTTP call (for byte-level assertions)."""

    method: str
    path: str
    body: Any = None
    headers: dict = field(default_factory=dict)


@dataclass
class MockPhoneConfig:
    """Per-test configuration of the mock phone's responses.

    All fields are mutable so a test can flip a switch mid-flight (e.g. flip
    ``offline`` to True after the first /hello to simulate the phone dropping).
    """

    #: /hello response body. Mutated by the legacy / new-schema tests.
    hello_body: dict[str, Any] = field(default_factory=dict)
    #: /state response body.
    state_body: dict[str, Any] = field(default_factory=dict)
    #: /virtual/connect response body on success.
    connect_body: dict[str, Any] = field(default_factory=lambda: {"ok": True})
    #: Status to return for /virtual/connect (409 = real_controller_active).
    connect_status: int = 200
    #: Per-path status overrides (path → status). Empty = use defaults.
    status_overrides: dict[str, int] = field(default_factory=dict)
    #: When True, every endpoint returns 503 (phone "offline" but reachable).
    offline: bool = False
    #: SSE events to emit on /events. Each entry is a dict that will be JSON-
    #: dumped into a ``data:`` line. The handler flushes one per request and
    #: then closes the stream (bounded — matches BF009's bounded drain).
    sse_events: list[dict[str, Any]] = field(default_factory=list)
    #: Recorded calls (populated by the handler; tests assert against this).
    calls: list[PhoneCall] = field(default_factory=list)
    #: Per-profile-id body for /profiles/{id}.
    profiles: dict[str, dict[str, Any]] = field(default_factory=dict)


class _MockPhoneHandler(BaseHTTPRequestHandler):
    """HTTP handler speaking R019 protocol, reading a shared MockPhoneConfig.

    The config is shoved onto the handler instance by ``ThreadingHTTPServer``
    (via the ``config`` attribute set on the server, reached through
    ``self.server``). Every response is byte-for-byte the R019 contract —
    JSON bodies, SSE ``data:`` framing — so the BridgeClient runs its real
    parsing code.
    """

    # Silence default logging (it would otherwise spew request lines).
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: ANN401
        return

    @property
    def cfg(self) -> MockPhoneConfig:
        return self.server.config  # type: ignore[attr-defined]

    def _record(self, method: str, path: str, body: Any = None) -> None:
        self.cfg.calls.append(PhoneCall(method, path, body, dict(self.headers)))

    def _read_body(self) -> Any:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return None
        raw = self.rfile.read(length)
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            return raw

    def _send_json(self, status: int, body: Any) -> None:
        payload = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _status_for(self, path: str, default: int = 200) -> int:
        if self.cfg.offline:
            return 503
        return self.cfg.status_overrides.get(path, default)

    def do_GET(self) -> None:  # noqa: N802 — BaseHTTPRequestHandler convention
        self._record("GET", self.path)
        if self.path == "/hello":
            self._send_json(self._status_for("/hello"), self.cfg.hello_body)
            return
        if self.path == "/state":
            self._send_json(self._status_for("/state"), self.cfg.state_body)
            return
        if self.path == "/events":
            self._handle_sse()
            return
        if self.path.startswith("/profiles/"):
            pid = self.path.rsplit("/", 1)[-1]
            body = self.cfg.profiles.get(pid, {})
            self._send_json(self._status_for(self.path), body)
            return
        if self.path == "/profiles":
            self._send_json(
                self._status_for("/profiles"), list(self.cfg.profiles.values())
            )
            return
        # Unknown GET — 404 (the BridgeClient maps to DeviceHttpError).
        self._send_json(404, {"error": "not_found", "path": self.path})

    def do_POST(self) -> None:  # noqa: N802 — BaseHTTPRequestHandler convention
        body = self._read_body()
        self._record("POST", self.path, body)
        if self.path == "/virtual/connect":
            status = self.cfg.connect_status if not self.cfg.offline else 503
            self._send_json(status, self.cfg.connect_body)
            return
        if self.path == "/virtual/disconnect":
            self._send_json(self._status_for("/virtual/disconnect"), {"ok": True})
            return
        if self.path == "/input":
            self._send_json(self._status_for("/input"), {"ok": True})
            return
        self._send_json(404, {"error": "not_found", "path": self.path})

    def _handle_sse(self) -> None:
        """Emit configured SSE events then close the stream (bounded)."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        for evt in self.cfg.sse_events:
            line = f"data: {json.dumps(evt)}\n\n"
            self.wfile.write(line.encode("utf-8"))
            self.wfile.flush()
        # Stream closes when do_GET returns — matches BF009 bounded drain.


class MockPhoneServer:
    """Context-managed mock phone HTTP server bound to 127.0.0.1:<free>."""

    def __init__(self, config: MockPhoneConfig) -> None:
        self.config = config
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def __enter__(self) -> MockPhoneServer:
        # Bind to port 0 → OS picks a free port (test isolation, no flake).
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _MockPhoneHandler)
        self._server.config = self.config  # type: ignore[attr-defined]
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True
        )
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)

    @property
    def host(self) -> str:
        return "127.0.0.1"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

#: A canonical new-schema /hello payload (FF002 registeredCapabilities[gamepad]).
_NEW_HELLO: dict[str, Any] = {
    "deviceId": "mock-phone-001",
    "deviceName": "Mock iPhone",
    "platform": "ios",
    "protocolVersion": 1,
    "capabilities": ["gamepad"],
    "activeSource": "none",
    "virtualConnected": False,
    "profileId": None,
    "realControllerActive": False,
    "lastError": None,
    "profileRevision": 0,
    "hardwareName": "Mock iPhone",
    "machineId": "iPhone10,3",
    "registeredCapabilities": [
        {
            "id": "gamepad",
            "description": "virtual gamepad controller",
            "resources": [
                {"method": "GET", "path": ["profiles"], "description": "list"},
            ],
            "commands": [
                {"method": "POST", "path": ["virtual", "connect"]},
                {"method": "POST", "path": ["input"]},
            ],
        }
    ],
}

#: A canonical old-schema /hello payload (pre-FF002 — no bridge fields).
_LEGACY_HELLO: dict[str, Any] = {
    "deviceId": "mock-legacy-001",
    "deviceName": "Legacy Phone",
    "platform": "ios",
    "protocolVersion": 1,
    "capabilities": ["virtual_input"],
    "activeSource": "none",
    "virtualConnected": False,
    "profileId": None,
    "realControllerActive": False,
    "lastError": None,
    "profileRevision": 0,
}

#: ★ BF008-010 stub /hello payload — new-schema shape but capability_id =
#: _STUB_CAP_ID(平面 stub provider matches 此 id 触发 stub_tool)。用于
#: dynamic mirror new-app 用例(原 _NEW_HELLO 的 gamepad capability 已迁业务)。
_STUB_HELLO: dict[str, Any] = {
    "deviceId": "mock-stub-001",
    "deviceName": "Stub Phone",
    "platform": "ios",
    "protocolVersion": 1,
    "capabilities": [_STUB_CAP_ID],
    "activeSource": "none",
    "virtualConnected": False,
    "profileId": None,
    "realControllerActive": False,
    "lastError": None,
    "profileRevision": 0,
    "hardwareName": "Stub Phone",
    "machineId": "iPhone10,3",
    "registeredCapabilities": [
        {
            "id": _STUB_CAP_ID,
            "description": "stub capability for dynamic-mirror test",
            "resources": [
                {"method": "GET", "path": ["profiles"], "description": "list"},
            ],
            "commands": [
                {"method": "POST", "path": ["virtual", "connect"]},
                {"method": "POST", "path": ["input"]},
            ],
        }
    ],
}


@pytest.fixture
def tmp_pool(tmp_path: Path) -> DevicePool:
    return DevicePool(persist_path=tmp_path / "devices.json")


def _seed_manual_device(
    pool: DevicePool, host: str, device_id: str = "manual-mock",
    *, last_seen: float | None = None,
) -> str:
    """Insert a fresh manual DeviceRecord pointing at the mock phone host."""
    pool.upsert(DeviceRecord(
        device_id=device_id,
        label="Mock Phone",
        source="manual",
        last_known_host=host,
        last_seen=last_seen if last_seen is not None else time.time(),
        platform="ios",
    ))
    return device_id


class LoopbackNetwork:
    def lan_cidr(self):
        return ["127.0.0.1/32"]


def test_explicit_http_command_state_selector_and_events(tmp_pool):
    cfg = MockPhoneConfig(hello_body=_NEW_HELLO, state_body={"source": "phone"},
                          sse_events=[{"type": "input", "sequence": 7}])
    with MockPhoneServer(cfg) as phone, BridgeClient(tmp_pool, port=phone.port) as client:
        device = _seed_manual_device(tmp_pool, phone.host)
        assert client.hello(device).device_id == "mock-phone-001"
        assert client.read(device, ["state"]) == cfg.state_body
        result = client.invoke(device, "POST", ["virtual", "connect"], {"profileId": "xyz"},
                               capability_id="debug", scope="page", page_id="p", scope_revision=7)
        assert result == {"ok": True}
        assert [event.sequence for event in client.events(device, ["input"])] == [7]
    assert [(call.method, call.path) for call in cfg.calls] == [
        ("GET", "/hello"), ("GET", "/state"), ("POST", "/virtual/connect"), ("GET", "/events")
    ]
    assert all("Authorization" not in call.headers for call in cfg.calls)
    assert cfg.calls[2].body == {"profileId": "xyz"}
    # HTTP/1.1 header names are case-insensitive; the wire recorder keeps the
    # client's original casing (httpx normalizes to TitleCase), so match lowercased.
    lowered = {name.lower(): value for name, value in cfg.calls[2].headers.items()}
    assert lowered["x-dcp-page-id"] == "p"
    assert lowered["x-dcp-scope-revision"] == "7"


@pytest.mark.parametrize("hello", [_STUB_HELLO, _LEGACY_HELLO])
def test_dynamic_mirror_on_new_and_legacy_hello(tmp_pool, hello):
    cfg = MockPhoneConfig(hello_body=hello)
    with MockPhoneServer(cfg) as phone, BridgeClient(tmp_pool, port=phone.port) as client:
        device = _seed_manual_device(tmp_pool, phone.host)
        mirror = CapabilityMirror(client, providers=[_StubProvider()])
        assert _STUB_TOOL_NAME not in {t.name for t in mirror.build_tools(device)}
        assert mirror.refresh(device)
        assert _STUB_TOOL_NAME in {t.name for t in mirror.build_tools(device)}


def test_ttl_failure_then_explicit_rediscovery_resumes(tmp_pool):
    cfg = MockPhoneConfig(hello_body=_NEW_HELLO, state_body={"source": "phone"})
    with MockPhoneServer(cfg) as phone, BridgeClient(tmp_pool, port=phone.port) as client:
        device = _seed_manual_device(tmp_pool, phone.host, last_seen=time.time() - 3600)
        with pytest.raises(DeviceStale):
            client.read(device, ["state"])
        assert not cfg.calls
        _seed_manual_device(tmp_pool, phone.host, device)
        assert client.read(device, ["state"]) == cfg.state_body


def test_offline_and_conflict_preserve_original_status(tmp_pool):
    cfg = MockPhoneConfig(hello_body=_STUB_HELLO, connect_status=409,
                          connect_body={"errorCode": "real_controller_active"})
    with MockPhoneServer(cfg) as phone, BridgeClient(tmp_pool, port=phone.port) as client:
        device = _seed_manual_device(tmp_pool, phone.host)
        with pytest.raises(DeviceHttpError) as conflict:
            client.invoke(device, "POST", ["virtual", "connect"], {})
        assert conflict.value.status_code == 409 and conflict.value.body == cfg.connect_body
        cfg.offline = True
        with pytest.raises(DeviceHttpError) as offline:
            client.read(device, ["state"])
        assert offline.value.status_code == 503


@pytest.mark.parametrize("paired", [True, False])
def test_discovery_uses_vpn_selected_network_and_records_fresh_identity(tmp_pool, paired):
    cfg = MockPhoneConfig(hello_body=_NEW_HELLO, state_body={"source": "phone"})
    with MockPhoneServer(cfg) as phone, BridgeClient(tmp_pool, port=phone.port) as client:
        candidates = LanScan(LoopbackNetwork(), port=phone.port).scan()
        assert len(candidates) == 1 and candidates[0].host == phone.host
        usb = [UsbCandidate(device_id="usbmuxd-abc", model="iPhone", platform="ios")] if paired else []
        records = client.update_discovered_devices(usb, candidates)
        identity = "usbmuxd-abc" if paired else "mock-phone-001"
        assert [r.device_id for r in records] == [identity]
        assert [r.device_id for r in tmp_pool.list_all()] == [identity]
        assert records[0].last_seen is not None
        assert client.read(identity, ["state"]) == cfg.state_body


def test_registered_phone_operable_and_failed_probe_does_not_add_record(tmp_pool):
    cfg = MockPhoneConfig(hello_body=_NEW_HELLO, offline=True, state_body={"ok": True})
    with MockPhoneServer(cfg) as phone, BridgeClient(tmp_pool, port=phone.port) as client:
        registry = ManualRegistry(tmp_pool, LanScan(LoopbackNetwork()), port=phone.port)
        assert not registry.register(phone.host).ok and tmp_pool.list_all() == []
        cfg.offline = False
        result = registry.register(phone.host, label="Manual Phone", note=f"port={phone.port}")
        assert result.ok and result.record.source == "manual"
        assert result.record.label == "Manual Phone"
        assert result.record.hardware_name == "Mock iPhone" and result.record.machine_id == "iPhone10,3"
        assert result.record.note == f"port={phone.port}"
        assert client.read(result.record.device_id, ["state"]) == cfg.state_body


def test_multi_device_ambiguity_marked():
    """§4.4 multi-device ambiguity: CrossIdentify marks devices it can't
    disambiguate with [ambiguous] and refuses to bind a LAN host (D7 core:
    don't guess). Verified at the CrossIdentify layer (no phone server
    needed — pure function over USB+LAN candidate lists).
    """
    from debug_control_plane.device_discovery.discovery.cross_identify import (
        CrossIdentify,
        MatchReason,
    )
    from debug_control_plane.device_discovery.discovery.lan_scan import LanCandidate
    from debug_control_plane.device_discovery.discovery.usb_identity import UsbCandidate
    from debug_control_plane.device_discovery.protocol import NetworkTarget

    # Two iOS devices, identical model + same hardwareName → ambiguous.
    nt1 = NetworkTarget(
        device_id="lan-1", device_name="iPhone", platform="ios",
        host="10.0.0.1", port=18080, protocol_version=1,
        capabilities=frozenset({"debug"}), active_source="none",
        virtual_connected=False, profile_id=None,
        real_controller_active=False, last_error=None, profile_revision=0,
        hardware_name="iPhone", machine_id="iPhone10,3",
    )
    nt2 = NetworkTarget(
        device_id="lan-2", device_name="iPhone", platform="ios",
        host="10.0.0.2", port=18080, protocol_version=1,
        capabilities=frozenset({"debug"}), active_source="none",
        virtual_connected=False, profile_id=None,
        real_controller_active=False, last_error=None, profile_revision=0,
        hardware_name="iPhone", machine_id="iPhone10,3",
    )
    usb = [
        UsbCandidate(device_id="usb-1", model="iPhone", platform="ios"),
        UsbCandidate(device_id="usb-2", model="iPhone", platform="ios"),
    ]
    lan = [
        LanCandidate(host="10.0.0.1", port=18080, network_target=nt1),
        LanCandidate(host="10.0.0.2", port=18080, network_target=nt2),
    ]
    records = CrossIdentify().identify_with_reason(usb, lan)
    reasons = {r.device_id: reason for r, reason in records}
    # At least one of the two is ambiguous (D7 layer 5).
    amb = [did for did, reason in reasons.items() if reason == MatchReason.AMBIGUOUS]
    assert amb, f"expected at least one ambiguous device, got: {reasons}"


@pytest.mark.skip(reason="device_required: Android real device USB+LAN")
def test_e2e_android_real_device():
    """MANUAL ACCEPTANCE — Android USB+LAN real device.

    Procedure (run by hand on a developer machine with a USB-attached Android
    phone running the app in debug mode):

      1. ``adb devices -l`` shows the phone; ``adb shell ip route get 1.1.1.1``
         returns the phone's LAN IP.
      2. Start the server: ``/usr/local/bin/python3.13 -m debug_control_plane.mcp_plane.server``
         and connect via an MCP client (or the smoke harness above).
      3. tools/call ``discover_devices`` → returns one record with
         ``device_id`` = adb serial; ``last_known_host`` matches the adb IP.
      4. tools/call ``list_capabilities`` → registeredCapabilities[gamepad].
      5. tools/call ``dpad`` direction=up → phone's virtual controller
         receives the input (verify in the app's debug overlay).

    Deferred because CI has no Android device. Re-enable when a device farm
    is available.
    """
    pytest.skip("device_required — see docstring for manual procedure")


@pytest.mark.skip(reason="device_required: iOS real device USB+LAN")
def test_e2e_ios_real_device():
    """MANUAL ACCEPTANCE — iOS (iPhone X iOS 16) USB+LAN real device.

    Procedure (memory ios16-device-devicectl-pitfall: NEVER call xcrun
    devicectl — iPhone X iOS 16 is always unavailable):

      1. ``flutter devices --machine`` lists the iPhone (usbmuxd id + model).
      2. ``flutter run`` (NOT install — re-running install wipes data and
         re-runs onboarding, per memory ios-deploy-run-not-install).
      3. Start the server, connect via MCP client.
      4. tools/call ``discover_devices`` → returns one record with
         ``device_id`` = usbmuxd id; LAN host matches 192.168.1.x.
      5. tools/call ``connect_virtual_controller`` → ``dpad`` → ``get_state``
         → full chain on the real phone.

    Deferred: iPhone X is the developer's only iOS device; not in CI.
    """
    pytest.skip("device_required — see docstring for manual procedure")
