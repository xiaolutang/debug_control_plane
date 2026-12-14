"""Process-level cold start, reuse, ownership and recovery against the installed CLI."""

import asyncio
import json
import os
import signal
import socket
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

SERVER = str(Path(sys.executable).with_name("debug-control-plane-server"))
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "project", "version": "1"},
    },
}


@pytest.fixture
def launches(tmp_path):
    ledger = tmp_path / "launches"
    # Record entry to each *new interpreter*, including losing or short-lived children.
    (tmp_path / "sitecustomize.py").write_text(
        "import os,sys,socket,time\n"
        "from pathlib import Path\n"
        "if 'TEST_BARRIER' in os.environ and sys.argv[0].endswith('debug-control-plane-server'):\n"
        "    bind = socket.create_server\n"
        "    def together(*args, **kw):\n"
        "        folder = Path(os.environ['TEST_STARTS']).parent\n"
        "        (folder / ('ready-' + str(os.getpid()))).touch()\n"
        "        deadline = time.monotonic() + 6\n"
        "        while len(list(folder.glob('ready-*'))) < int(os.environ['TEST_BARRIER']):\n"
        "            if time.monotonic() > deadline: raise RuntimeError('barrier timeout')\n"
        "            time.sleep(.005)\n"
        "        return bind(*args, **kw)\n"
        "    socket.create_server = together\n"
        "if 'debug_control_plane.hub.server' in sys.orig_argv:\n"
        "    with open(os.environ['TEST_STARTS'], 'a') as f: print(os.getpid(), file=f)\n"
        "    if 'TEST_HUB_EXIT' in os.environ: os._exit(42)\n"
    )
    env = dict(
        os.environ,
        TEST_STARTS=str(ledger),
        PYTHONPATH=os.pathsep.join([str(tmp_path), os.environ.get("PYTHONPATH", "")]),
    )

    def pids():
        return list(map(int, ledger.read_text().splitlines())) if ledger.exists() else []

    try:
        yield env, pids
    finally:
        for pid in pids():
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as sock:
        return sock.getsockname()[1]


@asynccontextmanager
async def clients(port, count, env, *args, hosts=("127.0.0.1", "localhost")):
    async def spawn(index):
        host = hosts[index % len(hosts)]
        return await asyncio.create_subprocess_exec(
            SERVER,
            "--hub-uri",
            f"ws://{host}:{port}/mcp",
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )

    procs = await asyncio.gather(*(spawn(i) for i in range(count)))
    try:
        yield procs
    finally:
        for proc in procs:
            if proc.returncode is None:
                proc.stdin.close()
        for proc in procs:
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()


async def request(proc, message):
    proc.stdin.write(json.dumps(message).encode() + b"\n")
    await proc.stdin.drain()
    raw = await asyncio.wait_for(proc.stdout.readline(), 15)
    assert raw, await proc.stderr.read()
    return json.loads(raw)["result"]


async def initialize(proc):
    assert (await request(proc, INIT))["serverInfo"]["name"] == "debug-control-plane-hub"
    proc.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
    await proc.stdin.drain()


async def instances(proc):
    reply = await request(
        proc,
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "list_instances", "arguments": {}},
        },
    )
    return json.loads(reply["content"][0]["text"])


@pytest.mark.asyncio
async def test_concurrent_cold_start_survives_client_exit_and_recovers(launches):
    env, pids = launches
    port = free_port()
    async with clients(port, 6, dict(env, TEST_BARRIER="6")) as group:
        await asyncio.gather(*(initialize(c) for c in group))
        assert await asyncio.gather(*(instances(c) for c in group)) == [[]] * 6
        assert len(list(Path(env["TEST_STARTS"]).parent.glob("ready-*"))) == 6
        assert len(pids()) == 1
        group[0].stdin.close()
        assert await asyncio.wait_for(group[0].wait(), 5) == 0
        assert await instances(group[1]) == []
    os.kill(pids()[0], 0)
    async with clients(port, 1, env, "--no-auto-start") as (client,):
        await initialize(client)
        assert await instances(client) == []
        assert len(pids()) == 1
        os.kill(pids()[0], signal.SIGKILL)
        assert await asyncio.wait_for(client.wait(), 5) != 0
    async with clients(port, 3, env) as group:
        await asyncio.gather(*(initialize(c) for c in group))
        assert len(set(pids())) == 2


@pytest.mark.asyncio
async def test_disabled_does_not_launch(launches):
    env, pids = launches
    async with clients(free_port(), 1, env, "--no-auto-start") as (client,):
        assert await asyncio.wait_for(client.wait(), 5) != 0
        assert b"disabled" in await client.stderr.read()
        assert not await client.stdout.read()
    assert not pids()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("identity", "version", "versions", "expected"),
    [
        ("another-service", "2025-11-25", [2], b"identity"),
        ("debug-control-plane-hub", "2099-01-01", [2], b"protocol"),
        ("debug-control-plane-hub", "2025-11-25", [1], b"App/Hub protocols"),
        ("debug-control-plane-hub", "2025-11-25", [2.0], b"App/Hub protocols"),
        (None, None, [], b"timed out"),
    ],
)
async def test_occupied_websocket_is_left_running(launches, identity, version, versions, expected):
    env, pids = launches

    async def foreign(ws):
        await ws.recv()
        if identity:
            await ws.send(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "result": {
                            "protocolVersion": version,
                            "serverInfo": {"name": identity, "version": "1"},
                            "capabilities": {
                                "experimental": {"debug-control-plane": {"hubProtocols": versions}}
                            },
                        },
                    }
                )
            )
        await ws.wait_closed()

    async with serve(foreign, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        async with clients(port, 1, env, "--startup-timeout", "1") as (client,):
            out, err = await asyncio.wait_for(_failed_handshake(client), 8)
            assert client.returncode != 0 and not out and expected in err
        assert server.is_serving()
    assert not pids()


async def _failed_handshake(client):
    client.stdin.write(json.dumps(INIT).encode() + b"\n")
    await client.stdin.drain()
    await client.wait()
    return await client.stdout.read(), await client.stderr.read()


@pytest.mark.asyncio
async def test_occupied_http_port_is_not_replaced(launches):
    env, pids = launches

    async def http(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    async with await asyncio.start_server(http, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        async with clients(port, 1, env) as (client,):
            assert await asyncio.wait_for(client.wait(), 8) != 0
            assert b"port occupied" in await client.stderr.read()
            assert not await client.stdout.read()
        assert server.is_serving()
    assert not pids()


@pytest.mark.asyncio
async def test_child_start_failure_is_reported_and_next_start_can_recover(launches):
    env, pids = launches
    port = free_port()
    async with clients(port, 1, dict(env, TEST_HUB_EXIT="1")) as (client,):
        assert await asyncio.wait_for(client.wait(), 8) != 0
        assert b"Hub startup failed (exit 42)" in await client.stderr.read()
        assert not await client.stdout.read()
    async with clients(port, 1, env) as (client,):
        await initialize(client)
        assert await instances(client) == []
    assert len(pids()) == 2


@pytest.mark.asyncio
async def test_loser_keeps_connecting_until_winner_listens(monkeypatch):
    from debug_control_plane.hub import autostart

    launches = []
    attempts = 0

    @asynccontextmanager
    async def connect_when_ready(uri):
        nonlocal attempts
        attempts += 1
        if attempts <= 4:
            raise ConnectionRefusedError()
        yield "ready"

    monkeypatch.setattr(autostart, "_launch", lambda port, ipv6: launches.append(port))
    async with autostart.managed_connection(
        "ws://127.0.0.1:18080/mcp",
        connect_when_ready,
        auto_start=True,
        timeout=1,
    ) as result:
        assert result == "ready"
    assert launches == [18080]


@pytest.mark.asyncio
@pytest.mark.skipif(not socket.has_dualstack_ipv6(), reason="dual-stack listener required")
async def test_ipv6_cold_start_shares_online_app_with_ipv4_after_client_exit(launches):
    env, pids = launches
    port = free_port()
    async with clients(port, 1, env, hosts=("[::1]",)) as (first,):
        await initialize(first)
        async with connect(f"ws://127.0.0.1:{port}/app") as app:
            ident = "a" * 32
            await app.send(
                json.dumps(
                    dict(
                        type="hello",
                        hubProtocol=2,
                        deviceId="phone",
                        deviceName="phone",
                        appId="app",
                        appName="app",
                        instanceId=ident,
                    )
                )
            )
            welcome = json.loads(await app.recv())
            snapshot = json.loads(await app.recv())
            await app.send(
                json.dumps(
                    dict(
                        type="snapshotResult",
                        hubProtocol=2,
                        instanceId=ident,
                        generation=welcome["generation"],
                        requestId=snapshot["requestId"],
                        registryRevision=1,
                        capabilities=[],
                    )
                )
            )
            async with clients(port, 1, env) as (second,):
                await initialize(second)
                first.stdin.close()
                assert await asyncio.wait_for(first.wait(), 5) == 0
                assert any(
                    row["instance_id"] == ident and row["online"] for row in await instances(second)
                )
                assert len(pids()) == 1


@pytest.mark.asyncio
async def test_initialize_error_is_relayed_with_original_id_and_reason(launches):
    env, pids = launches
    error = {"code": -32602, "message": "unsupported client version"}

    async def reject(ws):
        msg = json.loads(await ws.recv())
        await ws.send(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "error": error}))
        await ws.wait_closed()

    async with serve(reject, "127.0.0.1", 0) as server:
        async with clients(server.sockets[0].getsockname()[1], 1, env) as (proc,):
            proc.stdin.write(json.dumps(INIT).encode() + b"\n")
            await proc.stdin.drain()
            reply = json.loads(await asyncio.wait_for(proc.stdout.readline(), 5))
            assert reply["id"] == INIT["id"] and reply["error"] == error
            assert not pids()
