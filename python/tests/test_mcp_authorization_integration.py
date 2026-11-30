"""Explicit legacy HTTP must respect a protected target's terminal response."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from debug_control_plane.device_discovery.device_pool import ResolveResult
from debug_control_plane.mcp_plane import BridgeClient, CapabilityMirror, DeviceHttpError


class Pool:
    def resolve_ip(self, device):
        assert device == "chosen"
        return ResolveResult(host="127.0.0.1", is_stale=False, found=True)


@pytest.mark.parametrize("status", [401, 403])
def test_refused_legacy_target_is_terminal_and_redacted(status):
    requests = []
    effects = []

    class ProtectedDevice(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.do_POST()

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            requests.append((self.command, self.path, self.headers.get("Authorization")))
            if self.headers.get("Authorization"):
                effects.append(self.path)
            self.send_response(status)
            body = b'{"secret": "do-not-log"}'
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), ProtectedDevice) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            with BridgeClient(Pool(), port=server.server_port) as client:
                for operation in (lambda: client.invoke("chosen", "POST", ["action"], {}),
                                  lambda: client.read("chosen", ["state"]),
                                  lambda: list(client.events("chosen")),
                                  lambda: CapabilityMirror(client).refresh("chosen")):
                    with pytest.raises(DeviceHttpError) as error:
                        operation()
                    assert error.value.status_code == status
                    assert "do-not-log" not in str(error.value) and error.value.body is None
        finally:
            server.shutdown()
            thread.join()
    assert requests == [("POST", "/action", None), ("GET", "/state", None),
                        ("GET", "/events", None), ("GET", "/hello", None)]
    assert effects == []
