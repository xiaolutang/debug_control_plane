import asyncio
import json
import os
import sys
import unittest
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from websockets.asyncio.client import connect

from debug_control_plane.hub.mcp_transport import install
from debug_control_plane.hub.server import HubServer
from debug_control_plane.mcp_plane.capability_mirror import ToolSpec


class Provider:
    def matches(self, schema, **kwargs):
        return schema.capability_id == "device"

    def build_tools(self, schema):
        return [
            ToolSpec(
                "read_device", "Read device", {"type": "object", "properties": {}, "required": []}
            )
        ]


async def handler(ctx, args):
    return await ctx.request("GET", ["state"], {}, None)


class Integration(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_to_two_sessions_and_apps(self):
        hub = HubServer(ping_interval=1, pong_timeout=5)
        install(hub, providers=[Provider()], tool_handlers={"read_device": handler})
        async with await hub.start("127.0.0.1", 0) as server:
            base = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1])
            tasks = []

            async def start_app(ident):
                ws = await connect(base + "/app")
                await ws.send(
                    json.dumps(
                        {
                            "type": "hello",
                            "hubProtocol": 1,
                            "deviceId": ident,
                            "deviceName": ident,
                            "appId": "app",
                            "appName": "App",
                            "instanceId": ident * 32,
                        }
                    )
                )
                gen = json.loads(await ws.recv())["generation"]

                async def loop():
                    async for raw in ws:
                        request = json.loads(raw)
                        common = {
                            "hubProtocol": 1,
                            "instanceId": ident * 32,
                            "generation": gen,
                            "requestId": request["requestId"],
                        }
                        if request["type"] == "snapshot":
                            response = dict(
                                common,
                                type="snapshotResult",
                                registryRevision=1,
                                capabilities=[
                                    {
                                        "id": "device",
                                        "scope": "app",
                                        "scopeRevision": 1,
                                        "resources": [{"method": "GET", "path": ["state"]}],
                                        "commands": [],
                                    }
                                ],
                            )
                        else:
                            response = dict(
                                common, type="response", status=200, body={"target": ident}
                            )
                        await ws.send(json.dumps(response))

                tasks.append(asyncio.create_task(loop()))
                return ws

            a = await start_app("a")
            b = await start_app("b")
            got = [asyncio.Event(), asyncio.Event()]

            def callback(i):
                async def receive(message):
                    if "ToolListChangedNotification" in str(message):
                        got[i].set()

                return receive

            params = StdioServerParameters(
                env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1])),
                command=sys.executable,
                args=["-m", "debug_control_plane.hub.stdio_bridge", "--hub-uri", base + "/mcp"],
            )
            try:
                async with stdio_client(params) as (r1, w1), stdio_client(params) as (r2, w2):
                    async with (
                        ClientSession(r1, w1, message_handler=callback(0)) as c1,
                        ClientSession(r2, w2, message_handler=callback(1)) as c2,
                    ):
                        init1 = await c1.initialize()
                        init2 = await c2.initialize()
                        self.assertTrue(init1.capabilities.tools.listChanged)
                        self.assertTrue(init2.capabilities.tools.listChanged)
                        for client, ident in ((c1, "a"), (c2, "b")):
                            chosen = await client.call_tool(
                                "select_instance", {"instance_id": ident * 32}
                            )
                            self.assertFalse(chosen.isError)
                            tools = await client.list_tools()
                            self.assertIn("read_device", [t.name for t in tools.tools])
                            result = await client.call_tool("read_device", {"binding_epoch": 1})
                            self.assertFalse(result.isError)
                            self.assertEqual(
                                json.loads(result.content[0].text)["result"]["body"]["target"],
                                ident,
                            )
                        await asyncio.wait_for(asyncio.gather(*(e.wait() for e in got)), 2)
            finally:
                await a.close()
                await b.close()
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    async def test_instance_names_reconnect_and_offline(self):
        hub = HubServer(ping_interval=1, pong_timeout=5)
        install(hub)
        async with await hub.start("127.0.0.1", 0) as server:
            base = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1])
            instance = "c" * 32

            async def attach(device_name, app_name):
                ws = await connect(base + "/app")
                await ws.send(
                    json.dumps(
                        {
                            "type": "hello",
                            "hubProtocol": 1,
                            "deviceId": "device",
                            "deviceName": device_name,
                            "appId": "app",
                            "appName": app_name,
                            "instanceId": instance,
                        }
                    )
                )
                return ws, json.loads(await ws.recv())["generation"]

            first, generation = await attach("Device One", "App One")
            params = StdioServerParameters(
                env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1])),
                command=sys.executable,
                args=["-m", "debug_control_plane.hub.stdio_bridge", "--hub-uri", base + "/mcp"],
            )
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as client:
                    await client.initialize()

                    async def listing():
                        result = await client.call_tool("list_instances", {})
                        self.assertFalse(result.isError)
                        return json.loads(result.content[0].text)[0]

                    item = await listing()
                    self.assertEqual(
                        (
                            item["device_id"],
                            item["device_name"],
                            item["app_id"],
                            item["app_name"],
                            item["online"],
                        ),
                        ("device", "Device One", "app", "App One", True),
                    )
                    second, new_generation = await attach("Device Two", "App Two")
                    self.assertGreater(new_generation, generation)
                    await first.close()
                    item = await listing()
                    self.assertEqual(
                        (item["device_name"], item["app_name"], item["online"]),
                        ("Device Two", "App Two", True),
                    )
                    await second.close()
                    for _ in range(100):
                        item = await listing()
                        if not item["online"]:
                            break
                        await asyncio.sleep(0.01)
                    self.assertEqual(
                        (item["device_name"], item["app_name"], item["online"]),
                        ("Device Two", "App Two", False),
                    )
