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
from debug_control_plane.mcp_plane import create_hub
from debug_control_plane.mcp_plane.capability_mirror import ToolSpec


class Provider:
    def matches(self, schema, **kwargs):
        return schema.capability_id in ("device-a", "device-b")

    def build_tools(self, schema):
        return [
            ToolSpec(
                "write_device", f"Call {schema.capability_id}", {
                    "type": "object",
                    "properties": {"value": {"type": "string"}},
                    "required": ["value"],
                }
            )
        ]


async def handler(ctx, args):
    return (await ctx.request("POST", ["device", "callback"], {}, args))["body"]


class Integration(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_to_two_sessions_and_apps(self):
        hub = create_hub(providers=[Provider()], tool_handlers={"write_device": handler})
        received = {"a": [], "b": []}
        async with await hub.start("127.0.0.1", 0) as server:
            base = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1])
            tasks = []

            async def start_app(ident):
                ws = await connect(base + "/app")
                await ws.send(
                    json.dumps(
                        {
                            "type": "hello",
                            "hubProtocol": 2,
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
                    # v2 App answer loop: the branch below answers BOTH the
                    # BF012 post-welcome self-started snapshot request AND the
                    # MCP-plane snapshot queries with the same real semantics
                    # (snapshotResult carrying declared capabilities).
                    async for raw in ws:
                        request = json.loads(raw)
                        common = {
                            "hubProtocol": 2,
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
                                        "id": "device-" + ident,
                                        "scope": "app",
                                        "scopeRevision": 1,
                                        "resources": [{"method": "GET", "path": ["state"]}],
                                        "commands": [{"method": "POST", "path": ["device", "callback"]}],
                                    },
                                    {
                                        "id": "page-form", "scope": "page", "pageId": "edit",
                                        "scopeRevision": 7, "resources": [],
                                        "commands": [{"method": "POST", "path": ["submit"]}],
                                    },
                                ],
                            )
                        else:
                            received[ident].append((request["method"], request["segments"],
                                                    request["headers"], request["body"]))
                            status, body = 200, {"target": ident}
                            if request["body"] == {"value": "conflict"}:
                                status, body = 409, {"code": "real_controller_active"}
                            elif request["body"] == {"value": "failure"}:
                                status, body = 500, "upstream failure"
                            response = dict(common, type="response", status=status, body=body)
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
                command=str(Path(sys.executable).with_name("debug-control-plane-server")),
                args=["--hub-uri", base + "/mcp"],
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
                        async def exercise(client, ident):
                            chosen = await client.call_tool(
                                "select_instance", {"instance_id": ident * 32}
                            )
                            self.assertFalse(chosen.isError)
                            tools = await client.list_tools()
                            tool = next(t for t in tools.tools if t.name == "write_device")
                            self.assertEqual(tool.description, f"Call device-{ident}")
                            state = await client.call_tool("get_state", {"device_id": ident, "binding_epoch": 1})
                            self.assertFalse(state.isError)
                            expected = {"instance_id": ident * 32, "binding_epoch": 1, "result": {"target": ident}}
                            self.assertEqual(json.loads(state.content[0].text), expected)
                            result = await client.call_tool("write_device", {"binding_epoch": 1, "value": ident})
                            self.assertFalse(result.isError)
                            self.assertEqual(json.loads(result.content[0].text), expected)

                        await asyncio.gather(exercise(c1, "a"), exercise(c2, "b"))
                        chosen = await c1.call_tool("select_instance", {"instance_id": "b" * 32})
                        self.assertEqual(json.loads(chosen.content[0].text)["binding_epoch"], 2)
                        await c1.list_tools()
                        rejected = await c1.call_tool("write_device", {"binding_epoch": 1, "value": "stale"})
                        self.assertTrue(rejected.isError)
                        self.assertRegex(rejected.content[0].text, "binding_changed|2 was expected")
                        for ident, requests in received.items():
                            self.assertEqual(requests, [
                                ("GET", ["state"], {}, None),
                                ("POST", ["device", "callback"], {
                                    "X-DCP-Capability-Id": f"device-{ident}", "X-DCP-Capability-Scope": "app",
                                    "X-DCP-Scope-Revision": "1"}, {"value": ident})
                            ])
                        await self.check_page_selectors_and_app_errors(c1, received)
                        await asyncio.wait_for(asyncio.gather(*(e.wait() for e in got)), 2)
            finally:
                await a.close()
                await b.close()
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    async def check_page_selectors_and_app_errors(self, client, received):
        # This session has just switched from A to B. A must receive no further calls.
        original_counts = {ident: len(requests) for ident, requests in received.items()}
        command = {
            "binding_epoch": 2, "device_id": "b", "capability_id": "device-b",
            "command_path": ["device", "callback"], "args": {"value": "unexpected"},
        }
        for selector in ({"scope": "app", "page_id": "edit"}, {"page_id": "edit"}):
            rejected = await client.call_tool("invoke_command", {**command, **selector})
            self.assertTrue(rejected.isError)
            self.assertEqual({key: len(rows) for key, rows in received.items()}, original_counts)

        # Even an exact page id and revision require explicit page scope.
        page_command = dict(command, capability_id="page-form", command_path=["submit"],
                            page_id="edit", scope_revision=7, args={"value": "confirmed"})
        for selector in ({}, {"scope": "page", "page_id": "other"},
                         {"scope": "page", "scope_revision": 6}):
            rejected = await client.call_tool("invoke_command", {**page_command, **selector})
            self.assertTrue(rejected.isError)
            if "scope" not in selector:
                self.assertEqual(json.loads(rejected.content[0].text)["error"], "selector_conflict")
            self.assertEqual({key: len(rows) for key, rows in received.items()}, original_counts)
        accepted = await client.call_tool("invoke_command", dict(page_command, scope="page"))
        self.assertFalse(accepted.isError)
        self.assertEqual(received["b"][-1], (
            "POST", ["submit"], {
                "X-DCP-Capability-Id": "page-form", "X-DCP-Capability-Scope": "page",
                "X-DCP-Page-Id": "edit", "X-DCP-Scope-Revision": "7",
            }, {"value": "confirmed"},
        ))

        for tool in ("invoke_command", "write_device"):
            for value, status, body in (
                ("conflict", 409, {"code": "real_controller_active"}),
                ("failure", 500, "upstream failure"),
            ):
                args = (dict(command, args={"value": value}) if tool == "invoke_command"
                        else {"binding_epoch": 2, "value": value})
                result = await client.call_tool(tool, args)
                self.assertTrue(result.isError)
                error = json.loads(result.content[0].text)
                self.assertEqual(error["error"], "real_controller_active" if status == 409 else "app_error")
                self.assertEqual(error["detail"], {
                    "instance_id": "b" * 32, "binding_epoch": 2, "status": status, "body": body,
                })
        self.assertEqual(len(received["a"]), original_counts["a"])
        self.assertEqual(len(received["b"]), original_counts["b"] + 5)

    async def test_instance_names_reconnect_and_offline(self):
        hub = HubServer(ping_interval=1, pong_timeout=5)
        install(hub)
        async with await hub.start("127.0.0.1", 0) as server:
            base = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1])
            instance = "c" * 32
            answer_tasks = []

            async def attach(device_name, app_name):
                ws = await connect(base + "/app")
                await ws.send(
                    json.dumps(
                        {
                            "type": "hello",
                            "hubProtocol": 2,
                            "deviceId": "device",
                            "deviceName": device_name,
                            "appId": "app",
                            "appName": app_name,
                            "instanceId": instance,
                        }
                    )
                )
                generation = json.loads(await ws.recv())["generation"]

                async def answer_snapshots():
                    # v2 App duty: answer the hub's self-started snapshot
                    # requests (BF012) so the connection stays synchronized.
                    try:
                        async for raw in ws:
                            request = json.loads(raw)
                            if request["type"] != "snapshot":
                                continue
                            await ws.send(
                                json.dumps(
                                    dict(
                                        type="snapshotResult",
                                        hubProtocol=2,
                                        instanceId=instance,
                                        generation=request["generation"],
                                        requestId=request["requestId"],
                                        registryRevision=0,
                                        capabilities=[],
                                    )
                                )
                            )
                    except Exception:
                        pass

                answer_tasks.append(asyncio.create_task(answer_snapshots()))
                return ws, generation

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
                    await asyncio.gather(*answer_tasks, return_exceptions=True)
