"""Published MCP entry points and the control-side transport boundary."""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from debug_control_plane.hub.server import HubServer
from debug_control_plane.mcp_plane.server import McpServer, create_hub_session


def installed_cli(name):
    executable = Path(sys.executable).with_name("debug-control-plane-" + name)
    assert executable.is_file(), f"install the Python distribution in {sys.prefix}"
    return str(executable)


def test_installed_stdio_entry_does_not_load_adapter_or_device_discovery():
    probe = """
import runpy, sys
cli = sys.argv[1]
sys.argv = [cli, "--help"]
try:
    runpy.run_path(cli, run_name="__main__")
except SystemExit as result:
    assert result.code == 0
assert "debug_control_plane.hub.stdio_bridge" in sys.modules
assert "debug_control_plane.mcp_plane" not in sys.modules
assert "debug_control_plane.device_discovery" not in sys.modules
"""
    subprocess.run([sys.executable, "-c", probe, installed_cli("server")], check=True, timeout=10)


def test_incompatible_adapter_rejected_before_using_any_dependency():
    class Untouched:
        def __getattr__(self, key):
            pytest.fail(f"legacy construction accessed {key}")

    with pytest.raises(RuntimeError, match="incompatible.*create_hub"):
        McpServer(pool=Untouched(), client=Untouched(), mirror=Untouched())


def test_factory_returns_separate_sessions_for_the_same_router():
    hub = HubServer()
    left, right = (create_hub_session(hub, [], {}) for _ in range(2))
    assert left.hub is right.hub is hub
    assert left is not right and left.sdk is not right.sdk


@pytest.mark.asyncio
@pytest.mark.parametrize(("peer", "headers", "allowed"), [
    (("127.0.0.1", 321), {}, True),
    (("::1", 321, 0, 0), {}, True),
    (("192.0.2.1", 321), {"X-Forwarded-For": "127.0.0.1"}, False),
    (None, {}, False),
    (("invalid", 321), {}, False),
    (("127.0.0.1", 321), {"Origin": "null"}, False),
    (("::1", 321, 0, 0), {"Origin": "https://example.invalid"}, False),
])
async def test_mcp_admission_precedes_session_creation(peer, headers, allowed):
    hub = HubServer()
    hub.mcp_handler = AsyncMock()
    socket = SimpleNamespace(request=SimpleNamespace(path="/mcp", headers=headers),
                             remote_address=peer, close=AsyncMock())
    await hub.handle(socket)
    if allowed:
        hub.mcp_handler.assert_awaited_once_with(socket)
        socket.close.assert_not_awaited()
    else:
        hub.mcp_handler.assert_not_awaited()
        assert socket.close.await_args.kwargs["code"] == 1008


@pytest.mark.asyncio
@pytest.mark.parametrize(("bind", "hostname"), [
    ("127.0.0.1", "localhost"), ("::1", "localhost"), ("::1", "[::1]")
])
async def test_local_bridge_connects_directly_with_proxy_configured(bind, hostname, monkeypatch):
    from websockets.asyncio.server import serve

    from debug_control_plane.hub.stdio_bridge import _local_connection

    for variable in ("http_proxy", "https_proxy", "ws_proxy", "all_proxy"):
        monkeypatch.setenv(variable, "http://127.0.0.1:1")
        monkeypatch.setenv(variable.upper(), "http://127.0.0.1:1")
    monkeypatch.setenv("no_proxy", "")
    monkeypatch.setenv("NO_PROXY", "")

    async def reply(ws):
        await ws.send("local")

    async with serve(reply, bind, 0) as server:
        port = server.sockets[0].getsockname()[1]
        async with _local_connection(f"ws://{hostname}:{port}/mcp") as ws:
            assert ws.remote_address[0] == bind
            assert await ws.recv() == "local"


@pytest.mark.asyncio
async def test_installed_hub_and_stdio_handshake_and_shutdown(tmp_path):
    env = dict(os.environ, HOME=str(tmp_path))
    hub = await asyncio.create_subprocess_exec(
        installed_cli("hub"), "--host", "127.0.0.1", "--port", "0",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env,
    )
    client = None
    try:
        ready = (await asyncio.wait_for(hub.stderr.readline(), 10)).decode().split()
        assert ready[:2] == ["HUB_READY", "127.0.0.1"]
        uri = f"ws://127.0.0.1:{int(ready[2])}/mcp"
        client = await asyncio.create_subprocess_exec(
            installed_cli("server"), "--hub-uri", uri, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env,
        )

        async def send(message):
            client.stdin.write((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode())
            await client.stdin.drain()

        async def receive():
            return json.loads(await asyncio.wait_for(client.stdout.readline(), 10))

        await send({"id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-11-25", "capabilities": {},
            "clientInfo": {"name": "smoke", "version": "1"}}})
        assert (await receive())["result"]["serverInfo"]["name"] == "debug-control-plane-hub"
        await send({"method": "notifications/initialized"})
        await send({"id": 2, "method": "tools/list", "params": {}})
        tools = (await receive())["result"]["tools"]
        assert {tool["name"] for tool in tools} == {
            "list_instances", "select_instance", "list_capabilities"
        }
        client.stdin.close()
        assert await asyncio.wait_for(client.wait(), 10) == 0
        assert await client.stdout.read() == b""
    finally:
        if client and client.returncode is None:
            client.kill()
            await client.wait()
        if hub.returncode is None:
            hub.terminate()
        await asyncio.wait_for(hub.wait(), 10)

    for unavailable in (uri, "ws://192.0.2.1:1234/mcp"):
        proc = await asyncio.create_subprocess_exec(
            installed_cli("server"), "--no-auto-start", "--hub-uri", unavailable, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), 10)
        assert proc.returncode != 0 and stdout == b"" and b"hub bridge unavailable" in stderr
