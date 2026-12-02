import asyncio
import json
import unittest
from types import SimpleNamespace

from debug_control_plane.hub.mcp_session import HubMcpSession, SessionError


class Hub:
    def __init__(self):
        self.registry = self
        self.generations = {"a": 1, "b": 2}
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.calls = []
        self.block = False

    def live(self, instance):
        if instance not in self.generations:
            raise SessionError("target_offline")
        return SimpleNamespace(generation=self.generations[instance])

    async def request_fixed(self, instance, generation, fields):
        if self.generations[instance] != generation:
            raise SessionError("binding_changed")
        self.calls.append(instance)
        generation = self.generations[instance]
        self.started.set()
        if self.block:
            await self.release.wait()
        return {
            "type": "snapshotResult" if fields["type"] == "snapshot" else "response",
            "instanceId": instance,
            "generation": generation,
            "registryRevision": 1,
            "capabilities": [],
            "status": 200,
        }


class Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hub = Hub()
        self.notifications = []

        async def notify():
            self.notifications.append("changed")

        self.notify = notify
        self.a = HubMcpSession(self.hub, notify)
        self.b = HubMcpSession(self.hub, notify)

    async def test_list_instances_settles_expiry_and_pending(self):
        from debug_control_plane.hub.registry import InstanceRegistry, RegistryError

        now = [0.0]
        registry = InstanceRegistry(clock=lambda: now[0], timeout=60, offline_after=30)
        connection = object()
        generation = registry.attach(
            "i", ("device", "app"), connection, device_name="Device", app_name="App"
        )
        request_id, _, _, future = registry.begin("i")
        session = HubMcpSession(SimpleNamespace(registry=registry), self.a.notify)
        now[0] = 29.99
        self.assertTrue((await session.list_instances())[0]["online"])
        now[0] = 30.0
        item = (await session.list_instances())[0]
        self.assertFalse(item["online"])
        self.assertEqual((item["device_name"], item["app_name"]), ("Device", "App"))
        self.assertFalse(registry.entries["i"].pending)
        with self.assertRaises(RegistryError) as failure:
            await registry.wait("i", generation, connection, request_id, future)
        self.assertEqual(failure.exception.code, "connection_lost")
        self.assertTrue(failure.exception.outcome_unknown)

    async def test_notify_none_is_tolerated_without_failure_flag(self):
        silent = HubMcpSession(self.hub, None)
        self.assertIs(silent.notification_failed, False)
        self.assertEqual(await silent.select_instance("a"), 1)
        self.assertIs(silent.notification_failed, False)
        self.assertEqual((silent.instance, silent.epoch), ("a", 1))

    async def test_isolation_and_repeat_snapshot(self):
        self.assertEqual(len(await self.a.list_tools()), 3)
        await self.a.select_instance("a")
        await self.b.select_instance("b")
        await self.a.list_tools()
        await self.a.list_tools()
        await self.b.list_tools()
        self.assertEqual(self.hub.calls, ["a", "a", "b"])
        self.assertEqual((await self.b.check_epoch(1))[0], "b")
        self.assertIsNot(self.a.sdk, self.b.sdk)

    async def test_meta_page_selector_requires_original_revision(self):
        self.hub.live = lambda instance: SimpleNamespace(generation=1, identity=("device", "app"))
        sent = []

        async def fixed(instance, generation, fields):
            sent.append(fields)
            return {"status": 200, "body": {}}

        self.hub.request_fixed = fixed
        await self.a.select_instance("a")
        self.a.view = [
            {
                "id": "edit",
                "scope": "page",
                "pageId": "p",
                "scopeRevision": 2,
                "resources": [],
                "commands": [{"method": "POST", "path": ["edit", "{id}"]}],
            }
        ]
        base = {
            "binding_epoch": 1,
            "device_id": "device",
            "capability_id": "edit",
            "command_path": ["edit", "42"],
        }
        with self.assertRaises(SessionError):
            await self.a.invoke_meta("invoke_command", base)
        with self.assertRaises(SessionError):
            await self.a.invoke_meta(
                "invoke_command", dict(base, scope="page", page_id="p", scope_revision=1)
            )
        self.assertEqual(sent, [])
        await self.a.invoke_meta(
            "invoke_command", dict(base, scope="page", page_id="p", scope_revision=2)
        )
        self.assertEqual(
            sent[0]["headers"],
            {
                "X-DCP-Capability-Id": "edit",
                "X-DCP-Capability-Scope": "page",
                "X-DCP-Page-Id": "p",
                "X-DCP-Scope-Revision": "2",
            },
        )

    async def test_meta_app_selector_requires_unambiguous_snapshot(self):
        self.hub.live = lambda instance: SimpleNamespace(generation=1, identity=("device", "app"))
        sent = []

        async def fixed(instance, generation, fields):
            sent.append(fields)
            return {"status": 200, "body": {}}

        self.hub.request_fixed = fixed
        await self.a.select_instance("a")
        app = {
            "id": "edit",
            "scope": "app",
            "resources": [{"method": "GET", "path": ["edit"]}],
            "commands": [],
        }
        self.a.view = [app]
        args = {
            "binding_epoch": 1,
            "device_id": "device",
            "capability_id": "edit",
            "resource_path": ["edit"],
        }
        await self.a.invoke_meta("read_resource", args)
        self.assertEqual(
            sent[-1]["headers"], {"X-DCP-Capability-Id": "edit", "X-DCP-Capability-Scope": "app"}
        )
        self.a.view = [app, dict(app, scope="page", pageId="p", scopeRevision=1)]
        with self.assertRaises(SessionError):
            await self.a.invoke_meta("read_resource", args)
        self.assertEqual(len(sent), 1)

    async def test_delayed_snapshot_and_old_epoch_rejected(self):
        await self.a.select_instance("a")
        self.hub.block = True
        old = asyncio.create_task(self.a.snapshot())
        await self.hub.started.wait()
        await self.a.select_instance("b")
        self.hub.release.set()
        with self.assertRaisesRegex(SessionError, "binding_changed"):
            await old
        with self.assertRaisesRegex(SessionError, "binding_changed"):
            await self.a.check_epoch(1)

    async def test_generation_change_and_failed_select_preserve_binding(self):
        await self.a.select_instance("a")
        self.hub.block = True
        pending = asyncio.create_task(self.a.snapshot())
        await self.hub.started.wait()
        with self.assertRaisesRegex(SessionError, "target_offline"):
            await self.a.select_instance("missing")
        self.hub.generations["a"] = 3
        self.hub.release.set()
        with self.assertRaisesRegex(SessionError, "binding_changed"):
            await pending
        self.assertEqual((self.a.instance, self.a.epoch), ("a", 1))

    async def test_failed_notify_keeps_committed_epoch(self):
        async def fail():
            raise RuntimeError("transport")

        self.a.notify = fail
        self.assertEqual(await self.a.select_instance("a"), 1)
        self.assertEqual((self.a.instance, self.a.epoch), ("a", 1))

    async def test_dynamic_schema_and_fixed_call(self):
        await self.a.select_instance("a")
        tools = await self.a.list_tools()
        self.assertEqual(len(tools), 7)
        result = await self.a.invoke(
            {
                "binding_epoch": 1,
                "method": "GET",
                "segments": ["state"],
                "headers": {},
                "body": None,
            }
        )
        self.assertEqual((result["instance_id"], result["binding_epoch"]), ("a", 1))

    async def test_real_sdk_message_flow(self):
        import anyio
        from mcp.client.session import ClientSession

        send_to_server, read_server = anyio.create_memory_object_stream(0)
        send_to_client, read_client = anyio.create_memory_object_stream(0)
        async with anyio.create_task_group() as group:
            group.start_soon(
                self.a.sdk.run,
                read_server,
                send_to_client,
                self.a.sdk.create_initialization_options(),
            )
            async with ClientSession(read_client, send_to_server) as client:
                await client.initialize()
                tools = await client.list_tools()
                self.assertEqual(
                    [x.name for x in tools.tools],
                    ["list_instances", "select_instance", "list_capabilities"],
                )
                selected = await client.call_tool("select_instance", {"instance_id": "a"})
                self.assertIn("binding_epoch", selected.content[0].text)
                tools = await client.list_tools()
                self.assertEqual(len(tools.tools), 7)
            group.cancel_scope.cancel()

    async def test_snapshot_failure_is_error_not_list_over_real_sdk(self):
        import anyio
        from mcp.client.session import ClientSession

        from debug_control_plane.hub.registry import RegistryError

        for code in ("target_offline", "connection_lost", "request_timeout"):
            with self.subTest(code=code):

                async def fixed(instance, generation, fields, code=code):
                    raise RegistryError(code)

                self.hub.request_fixed = fixed
                session = HubMcpSession(self.hub, self.notify)
                send_to_server, read_server = anyio.create_memory_object_stream(0)
                send_to_client, read_client = anyio.create_memory_object_stream(0)
                async with anyio.create_task_group() as group:
                    group.start_soon(
                        session.sdk.run,
                        read_server,
                        send_to_client,
                        session.sdk.create_initialization_options(),
                    )
                    async with ClientSession(read_client, send_to_server) as client:
                        await client.initialize()
                        unbound = await client.list_tools()
                        self.assertEqual(len(unbound.tools), 3)
                        await client.call_tool("select_instance", {"instance_id": "a"})
                        failed = await client.call_tool("list_capabilities", {"binding_epoch": 1})
                        self.assertTrue(failed.isError)
                        payload = json.loads(failed.content[0].text)
                        self.assertEqual(payload["error"], code)
                        self.assertEqual(
                            payload["outcome_unknown"],
                            code in ("connection_lost", "request_timeout"),
                        )
                        # Q4: failure never masquerades as a tool list.
                        with self.assertRaisesRegex(Exception, code):
                            await client.list_tools()
                    group.cancel_scope.cancel()

    async def test_list_changed_notification_arrives_over_real_sdk(self):
        import anyio
        from mcp.client.session import ClientSession
        from mcp.server.lowlevel.server import NotificationOptions
        from mcp.types import ToolListChangedNotification

        class RecordingClient(ClientSession):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.notifications = []
                self.tool_list_changed = asyncio.Event()

            async def _received_notification(self, notification):
                self.notifications.append(notification.root)
                if isinstance(notification.root, ToolListChangedNotification):
                    self.tool_list_changed.set()

        async def notify():
            await self.a.sdk.request_context.session.send_tool_list_changed()

        self.a.notify = notify
        send_to_server, read_server = anyio.create_memory_object_stream(0)
        send_to_client, read_client = anyio.create_memory_object_stream(0)
        async with anyio.create_task_group() as group:
            group.start_soon(
                self.a.sdk.run,
                read_server,
                send_to_client,
                self.a.sdk.create_initialization_options(
                    notification_options=NotificationOptions(tools_changed=True)
                ),
            )
            async with RecordingClient(read_client, send_to_server) as client:
                await client.initialize()
                selected = await client.call_tool("select_instance", {"instance_id": "a"})
                self.assertIn("binding_epoch", selected.content[0].text)
                await asyncio.wait_for(client.tool_list_changed.wait(), 2)
                self.assertTrue(
                    any(isinstance(n, ToolListChangedNotification) for n in client.notifications)
                )
            group.cancel_scope.cancel()

    async def test_old_page_revision_tool_is_not_retargeted(self):
        from tests.test_hub_mirror_adapter import Provider

        async def handler(context, args):
            return {"instance": context.instance_id}

        self.a.providers = [Provider()]
        self.a.tool_handlers = {"drive_demo": handler}
        await self.a.select_instance("a")
        self.a.view = [{"id": "demo", "scope": "page", "pageId": "p", "scopeRevision": 2}]
        with self.assertRaisesRegex(SessionError, "page_capability_gone"):
            await self.a.invoke_provider(
                "drive_demo", {"binding_epoch": 1, "capability_revision": 1, "speed": 3}
            )
        result = await self.a.invoke_provider(
            "drive_demo", {"binding_epoch": 1, "capability_revision": 2, "speed": 3}
        )
        self.assertEqual(result["instance_id"], "a")

    async def test_inflight_provider_call_stays_pinned_across_reselect(self):
        from tests.test_hub_mirror_adapter import Provider

        started = asyncio.Event()
        release = asyncio.Event()
        captured = []

        async def handler(context, args):
            captured.append((context.instance_id, context.binding_epoch, context.generation))
            started.set()
            await release.wait()
            return {"echo": args["speed"]}

        self.a.providers = [Provider()]
        self.a.tool_handlers = {"drive_demo": handler}
        await self.a.select_instance("a")
        self.a.view = [{"id": "demo", "scope": "page", "pageId": "p", "scopeRevision": 2}]
        inflight = asyncio.create_task(
            self.a.invoke_provider(
                "drive_demo", {"binding_epoch": 1, "capability_revision": 2, "speed": 3}
            )
        )
        await started.wait()
        self.assertEqual(await self.a.select_instance("a"), 2)
        release.set()
        result = await inflight
        self.assertEqual((result["instance_id"], result["binding_epoch"]), ("a", 1))
        self.assertEqual(result["result"], {"echo": 3})
        self.assertEqual(captured, [("a", 1, 1)])
        with self.assertRaisesRegex(SessionError, "binding_changed"):
            await self.a.invoke_provider(
                "drive_demo", {"binding_epoch": 1, "capability_revision": 2, "speed": 3}
            )

    async def test_inflight_meta_call_stays_pinned_across_reselect(self):
        self.hub.live = lambda instance: SimpleNamespace(generation=1, identity=("device", "app"))
        started = asyncio.Event()
        release = asyncio.Event()
        sent = []

        async def fixed(instance, generation, fields):
            sent.append((instance, fields["method"]))
            started.set()
            await release.wait()
            return {"status": 200, "body": {"ok": True}}

        self.hub.request_fixed = fixed
        await self.a.select_instance("a")
        inflight = asyncio.create_task(
            self.a.invoke_meta("get_state", {"binding_epoch": 1, "device_id": "device"})
        )
        await started.wait()
        self.assertEqual(await self.a.select_instance("b"), 2)
        release.set()
        result = await inflight
        self.assertEqual((result["instance_id"], result["binding_epoch"]), ("a", 1))
        self.assertEqual(result["result"], {"ok": True})
        self.assertEqual(sent, [("a", "GET")])
        with self.assertRaisesRegex(SessionError, "binding_changed"):
            await self.a.check_epoch(1)

    async def test_subscribe_events_routing_and_close_release(self):
        self.hub.live = lambda instance: SimpleNamespace(generation=1, identity=("device", "app"))
        routed = []
        released = []

        async def subscribe_fixed(instance, generation, types, *, session, **kwargs):
            routed.append((instance, generation, list(types), session))
            return [{"kind": "one"}, {"kind": "two"}]

        self.hub.subscribe_fixed = subscribe_fixed
        self.hub.close_session = lambda session: released.append(session)
        await self.a.select_instance("a")
        with self.assertRaisesRegex(SessionError, "binding_changed"):
            await self.a.invoke_meta(
                "subscribe_events",
                {"binding_epoch": 0, "device_id": "device", "event_types": ["x"]},
            )
        self.assertEqual(routed, [])
        result = await self.a.invoke_meta(
            "subscribe_events",
            {"binding_epoch": 1, "device_id": "device", "event_types": ["x"]},
        )
        self.assertEqual(result["result"], [{"kind": "one"}, {"kind": "two"}])
        self.assertEqual(routed, [("a", 1, ["x"], self.a)])
        await self.a.close()
        await self.a.close()
        self.assertEqual(released, [self.a])
        with self.assertRaisesRegex(SessionError, "session_closed"):
            await self.a.check_epoch(1)

    async def test_older_snapshot_cannot_override_newer(self):
        await self.a.select_instance("a")
        seen = asyncio.Event()
        release = asyncio.Event()
        counter = 0

        async def fixed(instance, generation, fields):
            nonlocal counter
            counter += 1
            n = counter
            if n == 1:
                seen.set()
                await release.wait()
            return {
                "instanceId": instance,
                "generation": generation,
                "capabilities": [{"id": str(n)}],
            }

        self.hub.request_fixed = fixed
        old = asyncio.create_task(self.a.snapshot())
        await seen.wait()
        await self.a.snapshot()
        release.set()
        with self.assertRaisesRegex(SessionError, "snapshot_superseded"):
            await old
        self.assertEqual(self.a.view, [{"id": "2"}])

    async def test_static_provider_name_conflict_rejected(self):
        from debug_control_plane.mcp_plane.capability_mirror import ToolSpec

        class Collision:
            def matches(self, schema, **kw):
                return True

            def build_tools(self, schema):
                return [ToolSpec("select_instance", "conflict", {"type": "object"})]

        self.a.providers = [Collision()]
        self.a.view = [{"id": "demo"}]
        self.a.instance = "a"
        self.a.epoch = 1
        with self.assertRaisesRegex(SessionError, "provider_tool_name_conflict"):
            self.a._provider_bindings(self.a.view, 1)

    async def test_meta_provider_names_are_reserved(self):
        from debug_control_plane.mcp_plane.capability_mirror import ToolSpec

        for name in ("read_resource", "invoke_command", "get_state", "subscribe_events"):

            class Collision:
                def matches(self, schema, **kw):
                    return True

                def build_tools(self, schema, tool_name=name):
                    return [ToolSpec(tool_name, "conflict", {"type": "object"})]

            self.a.providers = [Collision()]
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(SessionError, "provider_tool_name_conflict"),
            ):
                self.a._provider_bindings([{"id": "demo"}], 1)

    async def test_invoke_provider_conflict_rejected_over_real_sdk(self):
        import anyio
        from mcp.client.session import ClientSession

        from debug_control_plane.mcp_plane.capability_mirror import ToolSpec

        class Collision:
            def matches(self, schema, **kw):
                return True

            def build_tools(self, schema):
                return [ToolSpec("invoke", "conflict", {"type": "object"})]

        self.a.providers = [Collision()]

        async def fixed(instance, generation, fields):
            return {"instanceId": instance, "generation": generation, "capabilities": [{"id": "x"}]}

        self.hub.request_fixed = fixed
        await self.a.select_instance("a")
        to_server, server_in = anyio.create_memory_object_stream(0)
        to_client, client_in = anyio.create_memory_object_stream(0)
        async with anyio.create_task_group() as group:
            group.start_soon(
                self.a.sdk.run, server_in, to_client, self.a.sdk.create_initialization_options()
            )
            async with ClientSession(client_in, to_server) as client:
                await client.initialize()
                with self.assertRaisesRegex(Exception, "provider_tool_name_conflict"):
                    await client.list_tools()
            group.cancel_scope.cancel()

    async def test_install_serves_independent_sessions_over_websockets(self):
        from mcp.types import LATEST_PROTOCOL_VERSION
        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosed

        from debug_control_plane.hub.mcp_transport import install
        from debug_control_plane.hub.server import HubServer

        hub = HubServer()
        install(hub)
        closed_sessions = []
        watchers = []
        original_close = hub.close_session

        def spy(session):
            closed_sessions.append(session)
            if watchers:
                watchers.pop(0).set()
            original_close(session)

        hub.close_session = spy
        server = await hub.start("127.0.0.1", 0)
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/mcp"

        async def rpc(ws, payload):
            await ws.send(json.dumps(payload))
            while True:
                raw = await asyncio.wait_for(ws.recv(), 2)
                self.assertIsInstance(raw, str)
                message = json.loads(raw)
                if message.get("id") == payload["id"]:
                    return message

        def request(id, method, params):
            return {"jsonrpc": "2.0", "id": id, "method": method, "params": params}

        async def handshake(ws, id):
            initialized = await rpc(
                ws,
                request(
                    id,
                    "initialize",
                    {
                        "protocolVersion": LATEST_PROTOCOL_VERSION,
                        "capabilities": {},
                        "clientInfo": {"name": "loopback", "version": "0"},
                    },
                ),
            )
            self.assertEqual(initialized.get("jsonrpc"), "2.0")
            await ws.send(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))

        ws1 = ws2 = ws3 = None
        try:
            ws1 = await connect(url)
            ws2 = await connect(url)
            for ws, base in ((ws1, 1), (ws2, 10)):
                await handshake(ws, base)
                listing = await rpc(ws, request(base + 1, "tools/list", {}))
                self.assertEqual(
                    sorted(tool["name"] for tool in listing["result"]["tools"]),
                    ["list_capabilities", "list_instances", "select_instance"],
                )
            failure = await rpc(
                ws1,
                request(
                    2,
                    "tools/call",
                    {"name": "select_instance", "arguments": {"instance_id": "missing"}},
                ),
            )
            self.assertTrue(failure["result"]["isError"])
            self.assertEqual(
                json.loads(failure["result"]["content"][0]["text"])["error"], "target_offline"
            )
            listing = await rpc(ws2, request(11, "tools/list", {}))
            self.assertEqual(len(listing["result"]["tools"]), 3)

            watch_binary = asyncio.Event()
            watchers.append(watch_binary)
            ws3 = await connect(url)
            await ws3.send(b"\x00")
            with self.assertRaises(ConnectionClosed):
                await asyncio.wait_for(ws3.recv(), 2)
            await asyncio.wait_for(watch_binary.wait(), 2)
            ws3 = None
            self.assertEqual(len(closed_sessions), 1)

            watch1 = asyncio.Event()
            watchers.append(watch1)
            await ws1.close()
            ws1 = None
            await asyncio.wait_for(watch1.wait(), 2)
            self.assertEqual(len(closed_sessions), 2)
            listing = await rpc(ws2, request(12, "tools/list", {}))
            self.assertEqual(len(listing["result"]["tools"]), 3)

            watch2 = asyncio.Event()
            watchers.append(watch2)
            await ws2.close()
            ws2 = None
            await asyncio.wait_for(watch2.wait(), 2)
            self.assertEqual(len(closed_sessions), 3)
            self.assertEqual(len({id(session) for session in closed_sessions}), 3)
        finally:
            for ws in (ws1, ws2, ws3):
                if ws is not None:
                    await ws.close()
            server.close()
            await server.wait_closed()


class FakeClock:
    """Virtual clock for controlled merge-window timing: a monotonic face plus
    a cancellation-aware sleep whose waiters advance() fires in deadline order."""

    def __init__(self):
        self.now = 0.0
        self._waiters = []

    def monotonic(self):
        return self.now

    async def sleep(self, delay):
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        entry = (self.now + max(0.0, delay), future)
        self._waiters.append(entry)
        try:
            await future
        finally:
            if entry in self._waiters:
                self._waiters.remove(entry)

    async def advance(self, amount):
        target = self.now + amount
        # Let scheduled-but-unstarted tasks (a freshly bound observer) run and
        # register their waiters before scanning.
        for _ in range(8):
            await asyncio.sleep(0)
        while True:
            due = [w for w in self._waiters if w[0] <= target]
            if not due:
                break
            entry = min(due, key=lambda w: w[0])
            self._waiters.remove(entry)
            self.now = max(self.now, entry[0])
            entry[1].set_result(None)
            for _ in range(4):
                await asyncio.sleep(0)
        self.now = target
        for _ in range(4):
            await asyncio.sleep(0)


class _Recorder:
    """Notify-channel recorder: captures (instance, epoch) at send time and can
    block inside the send for controlled interleavings."""

    def __init__(self):
        self.sent = []
        self.session = None
        self.gate = None

    async def __call__(self):
        self.sent.append((self.session.instance, self.session.epoch))
        if self.gate is not None:
            await self.gate.wait()


class SyncStubHub:
    """Hub stub over a real InstanceRegistry: per-test request_fixed plus
    close_session bookkeeping (the R008 fake Hub carries no sync surface)."""

    def __init__(self, registry):
        self.registry = registry
        self.request_fixed = None
        self.closed_sessions = []

    def close_session(self, session):
        self.closed_sessions.append(session)


class DynamicToolsChangedTests(unittest.IsolatedAsyncioTestCase):
    """R009-BF008: per-session epoch-serial tools/list_changed notifications
    over the real InstanceRegistry sync surface, the sync_query_commit active
    query path, and their inert degraded forms."""

    def _attach(self, registry, instance):
        registry.attach(instance, ("device", "app"), object())
        entry = registry.entries[instance]
        return entry.generation, entry.connection

    def _snapshot_frame(self, instance, generation, revision, capabilities):
        return {
            "type": "snapshotResult",
            "instanceId": instance,
            "generation": generation,
            "registryRevision": revision,
            "capabilities": capabilities,
            "status": 200,
        }

    async def asyncSetUp(self):
        from debug_control_plane.hub.registry import InstanceRegistry

        self.clock = FakeClock()
        self.registry = InstanceRegistry()
        self.hub = SyncStubHub(self.registry)
        self.sessions = []

    async def asyncTearDown(self):
        for session in self.sessions:
            await session.close()

    def _bind(self):
        recorder = _Recorder()
        session = HubMcpSession(
            self.hub, recorder, monotonic=self.clock.monotonic, sleep=self.clock.sleep
        )
        recorder.session = session
        self.sessions.append(session)
        return session, recorder

    def _event(self, instance, revision):
        entry = self.registry.entries[instance]
        self.registry.sync_event(instance, entry.generation, entry.connection, revision)

    async def test_scenario1_two_sessions_same_instance_and_third_other(self):
        self._attach(self.registry, "a")
        self._attach(self.registry, "b")
        session_a, rec_a = self._bind()
        session_b, rec_b = self._bind()
        session_c, rec_c = self._bind()
        await session_a.select_instance("a")
        await session_b.select_instance("a")
        await session_c.select_instance("b")
        # The select-time R008 best-effort hint is not the dynamic path under
        # test — baseline it away before injecting events.
        for recorder in (rec_a, rec_b, rec_c):
            recorder.sent.clear()
        # Three signals inside one window merge into a single notification.
        for revision in (3, 4, 5):
            self._event("a", revision)
        await self.clock.advance(0.3)
        for recorder in (rec_a, rec_b):
            with self.subTest(recorder=recorder):
                self.assertEqual(recorder.sent, [("a", 1)])
        # The shared notification_pending flag was cleared by whichever session
        # sent first; the other still fires on its own watermark (no miss).
        self.assertFalse(self.registry.sync_state("a").notification_pending)
        # A third session bound to another instance receives nothing for "a".
        self.assertEqual(rec_c.sent, [])
        self._event("b", 1)
        await self.clock.advance(0.3)
        self.assertEqual(rec_c.sent, [("b", 1)])
        self.assertEqual(rec_a.sent, [("a", 1)])
        self.assertEqual(rec_b.sent, [("a", 1)])

    async def test_scenario2_switch_race_drops_old_epoch_notification(self):
        self._attach(self.registry, "a")
        self._attach(self.registry, "b")
        session, recorder = self._bind()
        await session.select_instance("a")
        recorder.sent.clear()
        self._event("a", 2)
        await self.clock.advance(0.1)
        self.assertEqual(await session.select_instance("b"), 2)
        await self.clock.advance(1.0)
        # Only the select("b") best-effort hint is present — the armed (a, 1)
        # dynamic item was dropped after the switch, never sent.
        self.assertEqual([item for item in recorder.sent if item[0] == "a"], [])
        self._event("b", 1)
        await self.clock.advance(0.3)
        self.assertEqual(recorder.sent, [("b", 2), ("b", 2)])

    async def test_scenario2_serial_face_held_across_send_blocks_switch(self):
        # No "check, release the queue, then send" window: while the armed send
        # is in flight the session serial face is held, so a concurrent
        # select_instance cannot complete until the send does. The already-sent
        # notification may precede the switch response (allowed; re-list hint).
        self._attach(self.registry, "a")
        self._attach(self.registry, "b")
        session, recorder = self._bind()
        await session.select_instance("a")
        recorder.sent.clear()
        recorder.gate = asyncio.Event()
        self._event("a", 1)
        await self.clock.advance(0.3)
        for _ in range(20):
            await asyncio.sleep(0)
        self.assertEqual(recorder.sent, [("a", 1)])
        switching = asyncio.create_task(session.select_instance("b"))
        for _ in range(20):
            await asyncio.sleep(0)
        self.assertFalse(switching.done())
        recorder.gate.set()
        self.assertEqual(await switching, 2)
        await self.clock.advance(0.3)
        self.assertEqual(recorder.sent, [("a", 1), ("b", 2)])

    async def test_scenario2_rebuild_signals_and_generation_change(self):
        self._attach(self.registry, "a")
        session, recorder = self._bind()
        await session.select_instance("a")
        recorder.sent.clear()
        # A→B→A and same-schema rebuilds: dirty arming is watermark-driven,
        # never a content diff — equal-content signals still notify.
        for revision, expected in ((1, 1), (2, 2), (3, 3)):
            self._event("a", revision)
            await self.clock.advance(0.3)
            self.assertEqual(len(recorder.sent), expected)
        # Instance reconnect (new generation) is itself a dirty trigger.
        self._attach(self.registry, "a")
        await self.clock.advance(0.3)
        self.assertEqual(len(recorder.sent), 4)
        # Watermarks never compare across generations: revision 0 on the new
        # generation still notifies (appendix I.2).
        self._event("a", 0)
        await self.clock.advance(0.3)
        self.assertEqual(len(recorder.sent), 5)

    async def test_scenario3_send_failure_closes_session_and_keeps_dirty(self):
        self._attach(self.registry, "a")
        attempts = []

        async def broken():
            attempts.append("attempt")
            raise RuntimeError("transport gone")

        session = HubMcpSession(
            self.hub, broken, monotonic=self.clock.monotonic, sleep=self.clock.sleep
        )
        self.sessions.append(session)
        await session.select_instance("a")
        attempts.clear()
        self._event("a", 1)
        await self.clock.advance(0.3)
        self.assertEqual(attempts, ["attempt"])
        self.assertTrue(session.closed)
        self.assertIsNone(session.instance)
        self.assertIsNone(session.view)
        self.assertEqual(self.hub.closed_sessions, [session])
        self.assertTrue(session._dirty)
        with self.assertRaisesRegex(SessionError, "session_closed"):
            await session.check_epoch(1)

    async def test_scenario3_no_channel_degrades_to_active_query(self):
        self._attach(self.registry, "a")
        session = HubMcpSession(
            self.hub, None, monotonic=self.clock.monotonic, sleep=self.clock.sleep
        )
        self.sessions.append(session)
        await session.select_instance("a")
        self._event("a", 7)
        await self.clock.advance(0.5)
        self.assertFalse(session.closed)
        self.assertEqual((session.instance, session.epoch), ("a", 1))
        self.assertIsNone(session._observer_task)
        self.assertIs(session.notification_failed, False)

        async def fixed(instance, generation, fields):
            return self._snapshot_frame(instance, generation, 7, [])

        self.hub.request_fixed = fixed
        self.assertEqual(len(await session.list_tools()), 7)

    async def test_scenario4_unbound_static_tools_and_error_isolation(self):
        from debug_control_plane.hub.registry import RegistryError

        unbound, _ = self._bind()
        names = sorted(tool.name for tool in await unbound.list_tools())
        self.assertEqual(names, ["list_capabilities", "list_instances", "select_instance"])
        with self.assertRaisesRegex(SessionError, "target_not_selected"):
            await unbound.snapshot(1)
        self._attach(self.registry, "a")
        bound, _ = self._bind()
        await bound.select_instance("a")

        async def offline(instance, generation, fields):
            raise RegistryError("target_offline")

        self.hub.request_fixed = offline
        with self.assertRaisesRegex(Exception, "target_offline"):
            await bound.list_tools()
        self.assertFalse(bound.closed)
        self.assertEqual((bound.instance, bound.epoch), ("a", 1))

        async def empty(instance, generation, fields):
            return self._snapshot_frame(instance, generation, 1, [])

        self.hub.request_fixed = empty
        self.assertEqual(len(await bound.list_tools()), 7)
        self.assertEqual(sorted(tool.name for tool in await unbound.list_tools()), names)

    async def test_merge_window_timing_and_three_second_bound(self):
        self._attach(self.registry, "a")
        session, recorder = self._bind()
        await session.select_instance("a")
        recorder.sent.clear()
        # Fixed 200ms first window: nothing is sent before it can expire.
        self._event("a", 1)
        await self.clock.advance(0.19)
        self.assertEqual(recorder.sent, [])
        # In-window events merge; the window is never pushed out by later ones.
        self._event("a", 2)
        self._event("a", 3)
        await self.clock.advance(0.06)
        self.assertEqual(recorder.sent, [("a", 1)])
        # A later event opens a new bounded window; sustained changes keep
        # notifying and the final state converges.
        self._event("a", 4)
        await self.clock.advance(0.3)
        self.assertEqual(recorder.sent, [("a", 1), ("a", 1)])
        # Boundary pair: events 0.1 apart merge; events past the window do not.
        self._event("a", 10)
        await self.clock.advance(0.1)
        self._event("a", 11)
        await self.clock.advance(0.2)
        self.assertEqual(len(recorder.sent), 3)
        self._event("a", 12)
        await self.clock.advance(0.3)
        self._event("a", 13)
        await self.clock.advance(0.3)
        self.assertEqual(len(recorder.sent), 5)
        # Three-second bound counted from the event injection point (the
        # observation delay is part of the budget).
        self._event("a", 20)
        await self.clock.advance(3.0)
        self.assertEqual(len(recorder.sent), 6)
        self.assertEqual(recorder.sent[-1], ("a", 1))

    async def test_active_query_commits_through_sync_query_commit(self):
        self._attach(self.registry, "a")
        session, _ = self._bind()
        await session.select_instance("a")
        caps = [{"id": "demo", "scope": "app", "resources": [], "commands": []}]

        async def fixed(instance, generation, fields):
            return self._snapshot_frame(instance, generation, 5, caps)

        self.hub.request_fixed = fixed
        self.assertEqual(len(await session.list_tools()), 7)
        sync = self.registry.sync_state("a")
        self.assertEqual((sync.committed_revision, sync.valid, sync.view), (5, True, caps))
        self.assertEqual(session.view, caps)

        # Real epoch predicate: a reselect during an in-flight list rejects the
        # commit before the barrier — no stale write, no stale serve.
        started = asyncio.Event()
        release = asyncio.Event()

        async def blocked(instance, generation, fields):
            started.set()
            await release.wait()
            return self._snapshot_frame(instance, generation, 6, caps)

        self.hub.request_fixed = blocked
        pending = asyncio.create_task(session.list_tools())
        await started.wait()
        self.assertEqual(await session.select_instance("a"), 2)
        release.set()
        with self.assertRaisesRegex(SessionError, "binding_changed"):
            await pending
        self.assertEqual(self.registry.sync_state("a").committed_revision, 5)

        # Barrier: a fetched snapshot behind the observed revision is dropped
        # and never served as if it were live.
        self._event("a", 7)

        async def behind(instance, generation, fields):
            return self._snapshot_frame(instance, generation, 4, [])

        self.hub.request_fixed = behind
        with self.assertRaisesRegex(SessionError, "inconsistent_snapshot"):
            await session.list_tools()
        self.assertEqual(self.registry.sync_state("a").committed_revision, 5)
        self.assertIsNone(session.view)

    async def test_degraded_hub_without_sync_surface_keeps_r008_semantics(self):
        hub = Hub()
        hub.close_session = lambda session: None
        session = HubMcpSession(hub, None)
        self.sessions.append(session)
        await session.select_instance("a")
        self.assertIsNone(session._observer_task)
        self.assertEqual(len(await session.list_tools()), 7)
        self.assertEqual(session.view, [])
        self.assertEqual(hub.calls, ["a"])

    async def test_real_sdk_dynamic_notification_closed_loop(self):
        import anyio
        from mcp.client.session import ClientSession
        from mcp.server.lowlevel.server import NotificationOptions
        from mcp.types import ToolListChangedNotification

        class RecordingClient(ClientSession):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.notifications = []
                self.tool_list_changed = asyncio.Event()

            async def _received_notification(self, notification):
                self.notifications.append(notification.root)
                if isinstance(notification.root, ToolListChangedNotification):
                    self.tool_list_changed.set()

        self._attach(self.registry, "a")

        async def fixed(instance, generation, fields):
            return self._snapshot_frame(instance, generation, 1, [])

        self.hub.request_fixed = fixed
        session = HubMcpSession(self.hub, None)
        self.sessions.append(session)
        send_to_server, read_server = anyio.create_memory_object_stream(0)
        send_to_client, read_client = anyio.create_memory_object_stream(0)

        async def notify():
            await session.sdk.request_context.session.send_tool_list_changed()

        session.notify = notify
        async with anyio.create_task_group() as group:
            group.start_soon(
                session.sdk.run,
                read_server,
                send_to_client,
                session.sdk.create_initialization_options(
                    notification_options=NotificationOptions(tools_changed=True)
                ),
            )
            async with RecordingClient(read_client, send_to_server) as client:
                await client.initialize()
                await client.call_tool("select_instance", {"instance_id": "a"})
                client.tool_list_changed.clear()
                self._event("a", 1)
                await asyncio.wait_for(client.tool_list_changed.wait(), 2)
                self.assertTrue(
                    any(isinstance(n, ToolListChangedNotification) for n in client.notifications)
                )
            group.cancel_scope.cancel()

    async def test_close_cancels_observer_deterministically(self):
        self._attach(self.registry, "a")
        session, recorder = self._bind()
        await session.select_instance("a")
        recorder.sent.clear()
        task = session._observer_task
        self.assertIsNotNone(task)
        await session.close()
        self.assertTrue(task.done())
        self.assertIsNone(session._observer_task)
        self.assertEqual(self.hub.closed_sessions, [session])
        self._event("a", 3)
        await self.clock.advance(0.3)
        self.assertEqual(recorder.sent, [])
        await session.close()
