import ast
import asyncio
import json
import os
import sys
import unittest
from pathlib import Path

import anyio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.lowlevel import Server
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCMessage, Tool
from websockets.asyncio.server import serve


async def wait_for_exit_without_draining(proc, timeout):
    # asyncio's Process.wait() may wait for paused stdout pipes to reach EOF,
    # even after the child has exited. Observe the child status independently
    # so the backpressure test does not drain stdout before checking exit.
    async def wait_for_status():
        while proc.returncode is None:
            await asyncio.sleep(0.01)
        return proc.returncode

    return await asyncio.wait_for(wait_for_status(), timeout)


class BridgeTest(unittest.IsolatedAsyncioTestCase):
    async def test_two_real_stdio_clients_independent(self):
        connections = []
        closed = []

        async def handler(ws):
            token = len(connections) + 1
            connections.append(token)
            sdk = Server("debug-control-plane-hub")

            @sdk.list_tools()
            async def list_tools():
                return [
                    Tool(
                        name="session_" + str(token),
                        description="fixture",
                        inputSchema={"type": "object", "properties": {}},
                    )
                ]

            incoming, reader = anyio.create_memory_object_stream(0)
            writer, outgoing = anyio.create_memory_object_stream(0)

            async def read():
                try:
                    async for raw in ws:
                        await incoming.send(SessionMessage(JSONRPCMessage.model_validate_json(raw)))
                finally:
                    await incoming.aclose()

            async def write():
                async for msg in outgoing:
                    await ws.send(msg.message.model_dump_json(by_alias=True, exclude_none=True))

            try:
                async with anyio.create_task_group() as group:
                    group.start_soon(read)
                    group.start_soon(write)
                    try:
                        await sdk.run(reader, writer, sdk.create_initialization_options())
                    finally:
                        group.cancel_scope.cancel()
            finally:
                await reader.aclose()
                await outgoing.aclose()
                await writer.aclose()
                await incoming.aclose()
                closed.append(token)

        async with await serve(handler, "127.0.0.1", 0) as server:
            uri = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1]) + "/mcp"
            params = StdioServerParameters(
                env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1])),
                command=sys.executable,
                args=["-m", "debug_control_plane.hub.stdio_bridge", "--hub-uri", uri],
            )
            async with stdio_client(params) as (r1, w1), stdio_client(params) as (r2, w2):
                async with ClientSession(r1, w1) as c1, ClientSession(r2, w2) as c2:
                    await c1.initialize()
                    await c2.initialize()
                    one = (await c1.list_tools()).tools[0].name
                    two = (await c2.list_tools()).tools[0].name
                    self.assertEqual({one, two}, {"session_1", "session_2"})
            for _ in range(100):
                if len(closed) == 2:
                    break
                await asyncio.sleep(0.01)
            self.assertEqual(sorted(closed), [1, 2])

    async def test_server_notification_reaches_real_client(self):
        initialized = asyncio.Event()
        notified = asyncio.Event()

        async def handler(ws):
            async for raw in ws:
                data = json.loads(raw)
                if data.get("method") == "initialize":
                    await ws.send(
                        json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "id": data["id"],
                                "result": {
                                    "protocolVersion": "2025-11-25",
                                    "capabilities": {},
                                    "serverInfo": {"name": "debug-control-plane-hub", "version": "1"},
                                },
                            }
                        )
                    )
                elif data.get("method") == "notifications/initialized":
                    initialized.set()
                    await ws.send(
                        json.dumps({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
                    )

        async def on_message(message):
            if "ToolListChangedNotification" in type(
                getattr(message, "root", message)
            ).__name__ or "ToolListChangedNotification" in str(message):
                notified.set()

        async with await serve(handler, "127.0.0.1", 0) as server:
            uri = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1]) + "/mcp"
            params = StdioServerParameters(
                env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1])),
                command=sys.executable,
                args=["-m", "debug_control_plane.hub.stdio_bridge", "--hub-uri", uri],
            )
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer, message_handler=on_message) as client:
                    await client.initialize()
                    await asyncio.wait_for(initialized.wait(), 3)
                    await asyncio.wait_for(notified.wait(), 3)

    async def test_abrupt_disconnect_has_clean_stdout(self):
        connected = asyncio.Event()

        async def handler(ws):
            connected.set()
            await asyncio.sleep(0.05)
            ws.transport.abort()

        async with await serve(handler, "127.0.0.1", 0) as server:
            uri = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1]) + "/mcp"
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "debug_control_plane.hub.stdio_bridge",
                "--hub-uri",
                uri,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await asyncio.wait_for(connected.wait(), 3)
            self.assertNotEqual(await asyncio.wait_for(proc.wait(), 3), 0)
            out = await proc.stdout.read()
            err = await proc.stderr.read()
            self.assertEqual(out, b"")
            self.assertIn(b"hub bridge unavailable", err)
            proc.stdin.close()
            await proc.stdin.wait_closed()

    async def test_eof_closes_websocket_and_process(self):
        connected = asyncio.Event()
        closed = asyncio.Event()

        async def handler(ws):
            connected.set()
            try:
                await ws.wait_closed()
            finally:
                closed.set()

        async with await serve(handler, "127.0.0.1", 0) as server:
            uri = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1]) + "/mcp"
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "debug_control_plane.hub.stdio_bridge",
                "--hub-uri",
                uri,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await asyncio.wait_for(connected.wait(), 3)
            proc.stdin.close()
            await proc.stdin.wait_closed()
            await asyncio.wait_for(closed.wait(), 3)
            self.assertEqual(await asyncio.wait_for(proc.wait(), 3), 0)
            self.assertEqual(await proc.stdout.read(), b"")

    async def test_stdout_backpressure_does_not_block_disconnect(self):
        async def handler(ws):
            msg = json.dumps(
                {
                    "jsonrpc": "2.0",
                    "method": "notifications/message",
                    "params": {"level": "info", "data": "x" * 60000},
                }
            )
            for _ in range(20):
                await ws.send(msg)
            await asyncio.sleep(0.1)
            ws.transport.abort()

        async with await serve(handler, "127.0.0.1", 0) as server:
            uri = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1]) + "/mcp"
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "debug_control_plane.hub.stdio_bridge",
                "--hub-uri",
                uri,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=1024,
            )
            try:
                code = await wait_for_exit_without_draining(proc, 3)
                self.assertNotEqual(code, 0)
                err = await proc.stderr.read()
                self.assertIn(b"hub bridge unavailable", err)
                await proc.stdout.read()  # Drain only after exit to close the test pipe.
                await asyncio.wait_for(proc.wait(), 3)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.stdout.read()
                    await proc.wait()
                proc.stdin.close()
                await proc.stdin.wait_closed()

    async def test_eof_flushes_already_received_output(self):
        sent = asyncio.Event()

        async def handler(ws):
            await ws.send(
                json.dumps({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
            )
            sent.set()
            await ws.wait_closed()

        async with await serve(handler, "127.0.0.1", 0) as server:
            uri = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1]) + "/mcp"
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "debug_control_plane.hub.stdio_bridge",
                "--hub-uri",
                uri,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await asyncio.wait_for(sent.wait(), 3)
            await asyncio.sleep(0.05)
            proc.stdin.close()
            await proc.stdin.wait_closed()
            out = await asyncio.wait_for(proc.stdout.read(), 3)
            self.assertEqual(await asyncio.wait_for(proc.wait(), 3), 0)
            self.assertEqual(json.loads(out)["method"], "notifications/tools/list_changed")

    async def test_normal_close_with_blocked_stdout_reports_failure(self):
        async def handler(ws):
            msg = json.dumps(
                {
                    "jsonrpc": "2.0",
                    "method": "notifications/message",
                    "params": {"level": "info", "data": "x" * 60000},
                }
            )
            for _ in range(20):
                await ws.send(msg)
            await ws.close(code=1000)

        async with await serve(handler, "127.0.0.1", 0) as server:
            uri = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1]) + "/mcp"
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "debug_control_plane.hub.stdio_bridge",
                "--hub-uri",
                uri,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=1024,
            )
            try:
                self.assertNotEqual(await wait_for_exit_without_draining(proc, 5), 0)
                self.assertIn(b"hub bridge unavailable", await proc.stderr.read())
                await proc.stdout.read()
                await asyncio.wait_for(proc.wait(), 3)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.stdout.read()
                    await proc.wait()
                proc.stdin.close()
                await proc.stdin.wait_closed()

    async def test_eof_with_outstanding_request_is_not_success(self):
        received = asyncio.Event()

        async def handler(ws):
            await ws.recv()
            received.set()
            await ws.wait_closed()

        async with await serve(handler, "127.0.0.1", 0) as server:
            uri = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1]) + "/mcp"
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "debug_control_plane.hub.stdio_bridge",
                "--hub-uri",
                uri,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            proc.stdin.write(b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n')
            await proc.stdin.drain()
            await asyncio.wait_for(received.wait(), 3)
            proc.stdin.close()
            await proc.stdin.wait_closed()
            self.assertNotEqual(await asyncio.wait_for(proc.wait(), 3), 0)
            self.assertIn(b"outstanding requests", await proc.stderr.read())
            self.assertEqual(await proc.stdout.read(), b"")

    async def test_output_initialization_failure_closes_input_transport(self):
        from unittest.mock import AsyncMock, MagicMock, patch

        from debug_control_plane.hub import stdio_bridge

        class Connection:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

        transport = MagicMock()
        loop = asyncio.get_running_loop()
        with (
            patch.object(stdio_bridge, "_local_connection", return_value=Connection()),
            patch.object(loop, "connect_read_pipe", new=AsyncMock(return_value=(transport, None))),
            patch.object(stdio_bridge.os, "set_blocking", side_effect=OSError("fixture")),
        ):
            with self.assertRaises(OSError):
                await stdio_bridge.run_stdio_bridge("ws://127.0.0.1:1234/mcp")
        transport.close.assert_called_once()

    async def test_no_server_nonzero_and_stdout_clean(self):
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "debug_control_plane.hub.stdio_bridge",
            "--hub-uri",
            "ws://127.0.0.1:1/mcp", "--no-auto-start",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(proc.communicate(), 3)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(out, b"")
        self.assertIn(b"hub bridge unavailable", err)

    async def test_rejects_remote_host_and_non_mcp_path(self):
        for uri in (
            "ws://10.0.0.1:1/mcp",
            "ws://127.0.0.1:1/other",
            "wss://127.0.0.1:1/mcp",
            "ws://user:pass@127.0.0.1:1/mcp",
        ):
            with self.subTest(uri=uri):
                proc = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-m",
                    "debug_control_plane.hub.stdio_bridge",
                    "--hub-uri",
                    uri,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                out, err = await asyncio.wait_for(proc.communicate(), 3)
                self.assertNotEqual(proc.returncode, 0)
                self.assertEqual(out, b"")
                self.assertIn(b"hub bridge unavailable", err)

    async def test_binary_frame_fails_with_clean_stdout(self):
        sent = asyncio.Event()

        async def handler(ws):
            await ws.send(b"\x00\x01\x02binary-frame")
            sent.set()
            await ws.wait_closed()

        async with await serve(handler, "127.0.0.1", 0) as server:
            uri = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1]) + "/mcp"
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "debug_control_plane.hub.stdio_bridge",
                "--hub-uri",
                uri,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await asyncio.wait_for(sent.wait(), 3)
            self.assertNotEqual(await asyncio.wait_for(proc.wait(), 3), 0)
            self.assertEqual(await proc.stdout.read(), b"")
            self.assertIn(b"hub bridge unavailable", await proc.stderr.read())
            proc.stdin.close()
            await proc.stdin.wait_closed()

    async def test_bridge_loads_no_product_code(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "debug_control_plane"
            / "hub"
            / "stdio_bridge.py"
        )
        roots = set()
        for node in ast.walk(ast.parse(source.read_text())):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                roots.add(node.module.split(".")[0])
        self.assertNotIn("debug_control_plane", roots)
        self.assertLessEqual(
            roots, {"argparse", "asyncio", "contextlib", "os", "socket", "sys", "urllib", "anyio", "mcp", "websockets"}
        )

        probe = (
            "import importlib.util, json, sys\n"
            "spec = importlib.util.spec_from_file_location('bridge_under_test', sys.argv[1])\n"
            "module = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(module)\n"
            "print(json.dumps({\n"
            " 'product_modules': sorted(m for m in sys.modules"
            " if m == 'debug_control_plane' or m.startswith('debug_control_plane.')),\n"
            " 'has_relay_socket': hasattr(module, 'relay_socket'),\n"
            " 'docstring': (module.__doc__ or '').strip(),\n"
            "}))\n"
        )
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            probe,
            str(source),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(proc.communicate(), 10)
        self.assertEqual(proc.returncode, 0, err.decode())
        report = json.loads(out)
        self.assertEqual(report["product_modules"], [])
        self.assertFalse(report["has_relay_socket"])
        self.assertNotIn("not wired to production", report["docstring"])
