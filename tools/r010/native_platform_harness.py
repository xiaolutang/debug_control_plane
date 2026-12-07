"""Own direct children of a native-platform acceptance run."""

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Sequence
from contextlib import AsyncExitStack, ExitStack
from functools import partial


class NativePlatformHarness:
    def __init__(self, launch=subprocess.Popen):
        self._launch = launch
        self._cleanup = None

    def __enter__(self):
        if self._cleanup is not None:
            raise RuntimeError("harness is already active")
        self._cleanup = ExitStack()
        return self

    def __exit__(self, *exc):
        try:
            self._cleanup.close()
        finally:
            self._cleanup = None

    def start(self, command: Sequence[str], **options) -> subprocess.Popen:
        """Start a host process and register the returned child for cleanup."""
        if self._cleanup is None:
            raise RuntimeError("start requires an active harness")
        child = self._launch(command, **options)
        self._cleanup.callback(
            self._stop, child, options.get("start_new_session", False)
        )
        return child

    @staticmethod
    def _stop(child: subprocess.Popen, group=False):
        if group:
            # Flutter delegates to Xcode, the test runner and the application.
            try:
                os.killpg(child.pid, signal.SIGTERM)
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    child.poll()
                    os.killpg(child.pid, 0)
                    time.sleep(0.05)
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                # Once the group disappears its PGID can be reused.
                pass
            child.wait(timeout=5)
            print(f"owned group {child.pid} exit={child.returncode}", flush=True)
            return
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()

    def start_android(
        self,
        command: Sequence[str],
        is_idle: Callable[[], bool | None],
        *,
        wait: Callable[[], None] = partial(time.sleep, 1),
        attempts: int = 30,
    ) -> subprocess.Popen:
        """Launch after the caller's device-specific probe confirms idle.

        False means occupied, None means unknown. Both require a fresh probe.
        """
        for attempt in range(attempts):
            try:
                idle = is_idle()
            except (OSError, subprocess.SubprocessError):
                idle = None
            if idle is True:
                return self.start(command)
            if attempt + 1 < attempts:
                wait()
        raise TimeoutError("Android device idle state could not be confirmed")


class PageProvider:
    def matches(self, schema, **kwargs):
        return (schema.capability_id, schema.scope, schema.page_id) == (
            "r010.echo",
            "page",
            "fixture",
        )

    def build_tools(self, schema):
        from debug_control_plane.mcp_plane.capability_mirror import ToolSpec

        return [
            ToolSpec(
                "r010_echo",
                "Read the fixture page echo.",
                {
                    "type": "object",
                    "properties": {"ticket": {"type": "string"}},
                    "required": ["ticket"],
                },
            )
        ]


async def fixture_echo(context, args):
    response = await context.request("GET", ["echo", args["ticket"]], {}, None)
    return response["body"]


async def page_sessions(
    hub_port, socket, *, device_id="r010-macos", app_id="r010.host", verify_stale=None
):
    import anyio
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    from mcp.types import ToolListChangedNotification

    class RecordingClient(ClientSession):
        async def _received_notification(self, notification):
            if isinstance(notification.root, ToolListChangedNotification):
                self.changed.set()
            await super()._received_notification(notification)

    async def stage(expected):
        actual = await socket.recv()
        if actual != expected:
            raise RuntimeError(f"expected host stage {expected}, received {actual}")

    async def call(client, name, args):
        response = await client.call_tool(name, args)
        if response.isError:
            raise RuntimeError(f"{name}: {response.content}")
        return json.loads(response.content[0].text)

    async def tool_map(client):
        return {tool.name: tool for tool in (await client.list_tools()).tools}

    async def page_caps(client, epoch):
        snapshot = await call(client, "list_capabilities", {"binding_epoch": epoch})
        return [c for c in snapshot["capabilities"] if c["id"] == "r010.echo"]

    concurrent_calls = asyncio.Barrier(2) if verify_stale else None
    counts = []
    selectors = []
    await stage("ready")
    async with AsyncExitStack() as sessions:
        clients = []
        for label in ("A", "B"):
            params = StdioServerParameters(
                command=sys.executable,
                args=[
                    "-m",
                    "debug_control_plane.hub.stdio_bridge",
                    "--hub-uri",
                    f"ws://127.0.0.1:{hub_port}/mcp",
                ],
            )
            streams = await sessions.enter_async_context(stdio_client(params))
            client = await sessions.enter_async_context(RecordingClient(*streams))
            client.changed = asyncio.Event()
            await client.initialize()
            while True:
                rows = await call(client, "list_instances", {})
                matches = [
                    r
                    for r in rows
                    if r["device_id"] == device_id
                    and r["app_id"] == app_id
                    and r["online"]
                ]
                if matches:
                    break
                await asyncio.sleep(0.1)
            if len(matches) != 1:
                raise RuntimeError(f"ambiguous fixture instance: {matches}")
            instance = matches[0]["instance_id"]
            epoch = (await call(client, "select_instance", {"instance_id": instance}))[
                "binding_epoch"
            ]
            if "r010_echo" in await tool_map(client):
                raise RuntimeError("page exposed before entry")
            if verify_stale and await page_caps(client, epoch):
                raise RuntimeError("page in capability snapshot before entry")
            print(f"session={label} selected={instance} epoch={epoch}", flush=True)
            clients.append((label, client, instance, epoch))

        if clients[0][2] != clients[1][2]:
            raise RuntimeError("sessions selected different instances")
        for _, client, _, _ in clients:
            client.changed.clear()
        if verify_stale:
            await socket.send("count")
            baseline = int(await socket.recv())
        await socket.send("open")
        await stage("entered")

        async def check_echo(label, client, instance, epoch):
            await asyncio.wait_for(client.changed.wait(), 3)
            tool = (await tool_map(client))["r010_echo"]
            if verify_stale:
                (cap,) = await page_caps(client, epoch)
                assert cap["pageId"] == "fixture" and cap["scope"] == "page", cap
                selectors.append(cap)
                print(
                    f"session={label} entered notification tool={tool.name} snapshot={cap}",
                    flush=True,
                )
            revision = tool.inputSchema["properties"]["capability_revision"]["const"]
            ticket = f"{label}-{uuid.uuid4().hex}"
            if concurrent_calls:
                await concurrent_calls.wait()
            result = await call(
                client,
                tool.name,
                {
                    "binding_epoch": epoch,
                    "capability_revision": revision,
                    "ticket": ticket,
                },
            )
            expected = {
                "instance_id": instance,
                "binding_epoch": epoch,
                "result": {"ticket": ticket, "page": "fixture"},
            }
            if verify_stale:
                counts.append(result["result"].pop("count"))
            if result != expected:
                raise RuntimeError(
                    f"session {label} expected {expected}, received {result}"
                )
            print(
                f"session={label} revision={revision} request={ticket} response={result}",
                flush=True,
            )
            client.changed.clear()

        async with anyio.create_task_group() as calls:
            for client_info in clients:
                calls.start_soon(check_echo, *client_info)
        if verify_stale:
            await socket.send("count")
            assert sorted(counts) == [baseline + 1, baseline + 2]
            assert int(await socket.recv()) == baseline + 2
        await socket.send("close")
        await stage("exited")
        for label, client, _, epoch in clients:
            await asyncio.wait_for(client.changed.wait(), 3)
            tools = await tool_map(client)
            caps = (await call(client, "list_capabilities", {"binding_epoch": epoch}))[
                "capabilities"
            ]
            if "r010_echo" in tools or any(cap["id"] == "r010.echo" for cap in caps):
                raise RuntimeError(f"session {label} retained the closed page")
            print(
                f"session={label} exit notification; tools={list(tools)} capabilities={caps}",
                flush=True,
            )
        if verify_stale:
            assert selectors[0] == selectors[1]
            await socket.send("count")
            before = int(await socket.recv())
            await verify_stale(instance, selectors[0])
            await socket.send("count")
            after = int(await socket.recv())
            assert before == after == baseline + 2
            print(
                f"page counts before={baseline} replies={sorted(counts)} stale={before}->{after}",
                flush=True,
            )
    print("both MCP sessions released", flush=True)
    await socket.send("finish")
