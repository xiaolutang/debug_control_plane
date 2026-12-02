import asyncio
import contextlib
import inspect
import io
import json
import os
import signal
import socket
import subprocess
import sys
import time
import unittest

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from debug_control_plane.hub.protocol import (
    MAX_FRAME_BYTES,
    MAX_SAFE_INTEGER,
    SUPPORTED_HUB_PROTOCOL,
)
from debug_control_plane.hub.registry import InstanceRegistry, RegistryError, SyncError
from debug_control_plane.hub.server import HubServer, serve_hub

# R009-BF013 flip: HELLO is the default v2 wire form (the central default
# accepted set is v2-only); HELLO_V1 remains for controlled version-injection
# legs (mixed-version matrix, per-connection pinning, v1-only contract).
HELLO = {
    "type": "hello",
    "hubProtocol": 2,
    "deviceId": "d",
    "deviceName": "Device",
    "appId": "app",
    "appName": "App",
    "instanceId": "a" * 32,
}

HELLO_V1 = dict(HELLO, hubProtocol=1)
HELLO_V2 = dict(HELLO, hubProtocol=2)


def _changed(generation, revision, *, version=2):
    return json.dumps(
        dict(
            type="capabilitiesChanged",
            hubProtocol=version,
            instanceId=HELLO["instanceId"],
            generation=generation,
            registryRevision=revision,
        )
    )


async def _answer_snapshot(ws, request, revision, capabilities):
    await ws.send(
        json.dumps(
            dict(
                type="snapshotResult",
                hubProtocol=2,
                instanceId=request["instanceId"],
                generation=request["generation"],
                requestId=request["requestId"],
                registryRevision=revision,
                capabilities=capabilities,
            )
        )
    )


async def _settle_self_start(ws, revision=0, capabilities=(), timeout=0.5):
    """Consume (and answer) the BF012 post-welcome self-started snapshot
    request so subsequent receives observe only the orchestrated frames."""
    request = json.loads(await asyncio.wait_for(ws.recv(), timeout))
    assert request["type"] == "snapshot"
    await _answer_snapshot(ws, request, revision, capabilities)
    return request


async def _poll(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.005)
    return predicate()


PYTHON_SOURCE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _launch_cli(*args):
    env = dict(os.environ)
    env["PYTHONPATH"] = PYTHON_SOURCE_ROOT + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.Popen(
        [sys.executable, "-m", "debug_control_plane.hub.server", *args],
        cwd=PYTHON_SOURCE_ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _wait_listening(port, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                return True
        except OSError:
            time.sleep(0.02)
    return False


class ServerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hub = HubServer(
            ping_interval=0.02, pong_timeout=0.2, hello_timeout=0.1, max_frame_bytes=1024
        )
        self.server = await self.hub.start("127.0.0.1", 0)
        self.url = "ws://127.0.0.1:" + str(self.server.sockets[0].getsockname()[1])

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()

    async def test_connect_replace_old_close_and_real_ping(self):
        async with connect(self.url + "/app") as old:
            await old.send(json.dumps(HELLO))
            a = json.loads(await old.recv())
            self.assertEqual(a["type"], "welcome")
            await _settle_self_start(old)
            async with connect(self.url + "/app") as new:
                await new.send(json.dumps(HELLO))
                b = json.loads(await new.recv())
                self.assertGreater(b["generation"], a["generation"])
                with self.assertRaises(ConnectionClosed):
                    await asyncio.wait_for(old.recv(), 0.15)
                self.assertEqual(old.close_reason, "replaced")
                await asyncio.sleep(0.06)
                self.assertTrue(self.hub.registry.entries[HELLO["instanceId"]].online)
                self.assertEqual(
                    self.hub.registry.entries[HELLO["instanceId"]].generation, b["generation"]
                )

    async def test_fixed_generation_reconnect_does_not_send_new_socket(self):
        async with connect(self.url + "/app") as old:
            await old.send(json.dumps(HELLO))
            old_generation = json.loads(await old.recv())["generation"]
            await _settle_self_start(old)
            async with connect(self.url + "/app") as new:
                await new.send(json.dumps(HELLO))
                new_generation = json.loads(await new.recv())["generation"]
                await _settle_self_start(new)
                with self.assertRaises(RegistryError) as failure:
                    await self.hub.request_fixed(
                        HELLO["instanceId"], old_generation, {"type": "snapshot"}
                    )
                self.assertEqual(failure.exception.code, "binding_changed")
                with self.assertRaises(asyncio.TimeoutError):
                    await asyncio.wait_for(new.recv(), 0.03)
                task = asyncio.create_task(
                    self.hub.request_fixed(
                        HELLO["instanceId"], new_generation, {"type": "snapshot"}
                    )
                )
                req = json.loads(await asyncio.wait_for(new.recv(), 0.1))
                await new.send(
                    json.dumps(
                        dict(
                            type="snapshotResult",
                            hubProtocol=2,
                            instanceId=HELLO["instanceId"],
                            generation=new_generation,
                            requestId=req["requestId"],
                            registryRevision=1,
                            capabilities=[],
                        )
                    )
                )
                result = await task
                self.assertEqual(result["generation"], new_generation)

    def test_default_bind_configuration(self):
        signature = inspect.signature(self.hub.start)
        self.assertEqual(signature.parameters["host"].default, "0.0.0.0")
        self.assertEqual(signature.parameters["port"].default, 18080)

    async def test_three_connections_replacement_does_not_send_stale_welcome(self):
        class Fake:
            def __init__(self):
                self.request = type("Request", (), {"path": "/app"})()
                self.sent = []
                self.closed = []
                self.finish = asyncio.Event()
                self.close_started = asyncio.Event()
                self.block_close = False

            async def recv(self):
                return json.dumps(HELLO)

            async def send(self, data):
                self.sent.append(json.loads(data))

            async def close(self, code, reason):
                self.closed.append(reason)
                self.close_started.set()
                if self.block_close:
                    await self.finish.wait()

            def __aiter__(self):
                return self

            async def __anext__(self):
                await self.finish.wait()
                raise StopAsyncIteration

        a, b, c = Fake(), Fake(), Fake()
        a.block_close = True
        ta = asyncio.create_task(self.hub.handle(a))
        await asyncio.sleep(0)
        tb = asyncio.create_task(self.hub.handle(b))
        await a.close_started.wait()
        self.assertFalse(self.hub.registry.entries[HELLO["instanceId"]].online)
        with self.assertRaisesRegex(Exception, "target_offline"):
            await self.hub.request(HELLO["instanceId"], {"type": "snapshot"})
        self.assertEqual(b.sent, [])
        tc = asyncio.create_task(self.hub.handle(c))
        await asyncio.sleep(0.01)
        # v2 pin: welcome first, then the self-started snapshot request (the
        # fake peer never answers it — the frame simply reaches the socket).
        self.assertTrue(
            await _poll(lambda: len(c.sent) >= 2 and c.sent[1]["type"] == "snapshot")
        )
        self.assertTrue(all(frame["type"] in ("welcome", "snapshot") for frame in c.sent))
        a.finish.set()
        await tb
        self.assertEqual(b.sent, [])
        self.assertIn("replaced", b.closed)
        self.assertEqual(c.sent[0]["generation"], 3)
        c.finish.set()
        await tc
        await ta

    async def test_real_request_and_subscription_cleanup(self):
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO))
            welcome = json.loads(await ws.recv())
            generation = welcome["generation"]

            async def app():
                # v2 peer loop: answers the self-started snapshot (BF012),
                # hub requests, and subscription frames; returns the first
                # frame it does not answer (the closing unsubscribe).
                while True:
                    request = json.loads(await ws.recv())
                    if request["type"] == "snapshot":
                        await ws.send(
                            json.dumps(
                                dict(
                                    type="snapshotResult",
                                    hubProtocol=2,
                                    instanceId=HELLO["instanceId"],
                                    generation=generation,
                                    requestId=request["requestId"],
                                    registryRevision=1,
                                    capabilities=[],
                                )
                            )
                        )
                        continue
                    if request["type"] == "request":
                        await ws.send(
                            json.dumps(
                                dict(
                                    type="response",
                                    hubProtocol=2,
                                    instanceId=HELLO["instanceId"],
                                    generation=generation,
                                    requestId=request["requestId"],
                                    status=200,
                                    body={"ok": True},
                                )
                            )
                        )
                        continue
                    if request["type"] == "subscribe":
                        await ws.send(
                            json.dumps(
                                dict(
                                    type="subscribed",
                                    hubProtocol=2,
                                    instanceId=HELLO["instanceId"],
                                    generation=generation,
                                    subscriptionId=request["subscriptionId"],
                                )
                            )
                        )
                        await ws.send(
                            json.dumps(
                                dict(
                                    type="event",
                                    hubProtocol=2,
                                    instanceId=HELLO["instanceId"],
                                    generation=generation,
                                    subscriptionId=request["subscriptionId"],
                                    payload={"n": 1},
                                )
                            )
                        )
                        continue
                    return request

            actor = asyncio.create_task(app())
            result = await self.hub.request(
                HELLO["instanceId"],
                dict(type="request", method="GET", segments=["state"], headers={}, body=None),
            )
            self.assertEqual(result["body"], {"ok": True})
            events = await self.hub.subscribe(
                HELLO["instanceId"], ["log"], session=self, window=0.03
            )
            self.assertEqual(events, [{"n": 1}])
            self.assertEqual((await actor)["type"], "unsubscribe")
            self.assertFalse(self.hub.subscriptions)

    async def test_subscription_ack_timeout_cleans_up(self):
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO))
            await ws.recv()
            await _settle_self_start(ws)
            task = asyncio.create_task(
                self.hub.subscribe(HELLO["instanceId"], ["log"], session=self, ack_timeout=0.03)
            )
            self.assertEqual(json.loads(await ws.recv())["type"], "subscribe")
            with self.assertRaisesRegex(Exception, "subscription_timeout"):
                await task
            self.assertEqual(json.loads(await ws.recv())["type"], "unsubscribe")
            self.assertFalse(self.hub.subscriptions)

    async def test_port_collision_and_subscription_disconnect(self):
        port = self.server.sockets[0].getsockname()[1]
        with self.assertRaises(OSError):
            await self.hub.start("127.0.0.1", port)
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO))
            await ws.recv()
            await _settle_self_start(ws)
            task = asyncio.create_task(
                self.hub.subscribe(HELLO["instanceId"], ["log"], session=self, ack_timeout=0.5)
            )
            await ws.recv()
            await ws.close()
            with self.assertRaisesRegex(Exception, "connection_lost"):
                await asyncio.wait_for(task, 0.2)
            self.assertFalse(self.hub.subscriptions)

    async def test_snapshot_rejects_wrong_response_type(self):
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO))
            generation = json.loads(await ws.recv())["generation"]
            await _settle_self_start(ws)
            task = asyncio.create_task(self.hub.request(HELLO["instanceId"], {"type": "snapshot"}))
            req = json.loads(await ws.recv())
            base = dict(
                hubProtocol=2,
                instanceId=HELLO["instanceId"],
                generation=generation,
                requestId=req["requestId"],
            )
            await ws.send(json.dumps(dict(base, type="response", status=200, body={})))
            await asyncio.sleep(0.02)
            self.assertFalse(task.done())
            await ws.send(
                json.dumps(dict(base, type="snapshotResult", registryRevision=1, capabilities=[]))
            )
            self.assertEqual((await asyncio.wait_for(task, 0.2))["type"], "snapshotResult")

    async def test_pre_ack_event_dropped_and_session_close_wakes(self):
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO))
            generation = json.loads(await ws.recv())["generation"]
            await _settle_self_start(ws)
            owner = object()
            task = asyncio.create_task(
                self.hub.subscribe(HELLO["instanceId"], ["log"], session=owner, window=0.5)
            )
            sub = json.loads(await ws.recv())
            base = dict(
                hubProtocol=2,
                instanceId=HELLO["instanceId"],
                generation=generation,
                subscriptionId=sub["subscriptionId"],
            )
            await ws.send(json.dumps(dict(base, type="event", payload={"pre": True})))
            await ws.send(json.dumps(dict(base, type="subscribed")))
            await ws.send(json.dumps(dict(base, type="event", payload={"post": True})))
            await asyncio.sleep(0.02)
            self.hub.close_session(owner)
            with self.assertRaisesRegex(Exception, "connection_lost"):
                await asyncio.wait_for(task, 0.2)
            self.assertFalse(self.hub.subscriptions)

    async def test_pre_ack_event_not_in_result(self):
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO))
            generation = json.loads(await ws.recv())["generation"]
            await _settle_self_start(ws)
            task = asyncio.create_task(
                self.hub.subscribe(HELLO["instanceId"], ["log"], session=self, window=0.03)
            )
            sub = json.loads(await ws.recv())
            base = dict(
                hubProtocol=2,
                instanceId=HELLO["instanceId"],
                generation=generation,
                subscriptionId=sub["subscriptionId"],
            )
            await ws.send(json.dumps(dict(base, type="event", payload={"pre": True})))
            await ws.send(json.dumps(dict(base, type="subscribed")))
            await ws.send(json.dumps(dict(base, type="event", payload={"post": True})))
            self.assertEqual(await task, [{"post": True}])
            self.assertFalse(self.hub.subscriptions)

    async def test_quiet_window_returns_empty_list(self):
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO))
            welcome = json.loads(await ws.recv())
            await _settle_self_start(ws)
            task = asyncio.create_task(
                self.hub.subscribe(HELLO["instanceId"], ["log"], session=self, window=0.03)
            )
            sub = json.loads(await ws.recv())
            # Ack, then stay silent: the collector must let the quiet window
            # expire and return an empty list (not an error, not a hang).
            await ws.send(
                json.dumps(
                    dict(
                        type="subscribed",
                        hubProtocol=2,
                        instanceId=HELLO["instanceId"],
                        generation=welcome["generation"],
                        subscriptionId=sub["subscriptionId"],
                    )
                )
            )
            self.assertEqual(await asyncio.wait_for(task, 2), [])
            self.assertEqual(json.loads(await ws.recv())["type"], "unsubscribe")
            self.assertFalse(self.hub.subscriptions)

    async def test_subscription_end_terminates_collection(self):
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO))
            welcome = json.loads(await ws.recv())
            await _settle_self_start(ws)
            task = asyncio.create_task(
                self.hub.subscribe(HELLO["instanceId"], ["log"], session=self, window=1)
            )
            sub = json.loads(await ws.recv())
            base = dict(
                hubProtocol=2,
                instanceId=HELLO["instanceId"],
                generation=welcome["generation"],
                subscriptionId=sub["subscriptionId"],
            )
            # Burst ack + two events + subscriptionEnd (+ one trailing event):
            # the bounded queue is FIFO, so the collector observes the frames
            # in order and stops at subscriptionEnd — returning the events
            # gathered before it and never the trailing one.
            await ws.send(json.dumps(dict(base, type="subscribed")))
            await ws.send(json.dumps(dict(base, type="event", payload={"n": 1})))
            await ws.send(json.dumps(dict(base, type="event", payload={"n": 2})))
            await ws.send(json.dumps(dict(base, type="subscriptionEnd", reason="done")))
            await ws.send(json.dumps(dict(base, type="event", payload={"n": 3})))
            self.assertEqual(await asyncio.wait_for(task, 2), [{"n": 1}, {"n": 2}])
            self.assertEqual(json.loads(await ws.recv())["type"], "unsubscribe")
            self.assertFalse(self.hub.subscriptions)

    async def test_backpressure_cancellation_cleans_pending(self):
        class Blocked:
            def __init__(self):
                self.entered = asyncio.Event()
                self.release = asyncio.Event()

            async def send(self, raw):
                self.entered.set()
                await self.release.wait()

        sock = Blocked()
        self.hub.registry.attach("a" * 32, ("d", "app"), sock)
        task = asyncio.create_task(
            self.hub.request(
                "a" * 32, dict(type="request", method="GET", segments=[], headers={}, body=None)
            )
        )
        await sock.entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(self.hub.expected)
        self.assertFalse(self.hub.registry.entries["a" * 32].pending)
        self.assertTrue(self.hub.registry.entries["a" * 32].online)

    async def test_blocked_send_is_interrupted_by_deadline_and_disconnect(self):
        class Blocked:
            def __init__(self):
                self.started = asyncio.Event()
                self.cancelled = asyncio.Event()

            async def send(self, raw):
                self.started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    self.cancelled.set()

        for cause in ("timeout", "detach"):
            with self.subTest(cause=cause):
                registry = InstanceRegistry(timeout=0.05)
                hub = HubServer(registry=registry)
                sock = Blocked()
                generation = registry.attach("a" * 32, ("d", "app"), sock)
                task = asyncio.create_task(hub.request("a" * 32, {"type": "snapshot"}))
                await sock.started.wait()
                if cause == "detach":
                    registry.detach("a" * 32, generation, sock)
                with self.assertRaises(RegistryError) as raised:
                    await asyncio.wait_for(task, 0.5)
                self.assertEqual(raised.exception.code, "request_timeout" if cause == "timeout" else "connection_lost")
                self.assertTrue(raised.exception.outcome_unknown)
                self.assertTrue(sock.cancelled.is_set())
                self.assertFalse(registry.entries["a" * 32].pending)
                self.assertFalse(hub.expected)

    async def test_local_oversize_preserves_other_request(self):
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO))
            generation = json.loads(await ws.recv())["generation"]
            await _settle_self_start(ws)
            first = asyncio.create_task(
                self.hub.request(
                    HELLO["instanceId"],
                    dict(type="request", method="GET", segments=[], headers={}, body=None),
                )
            )
            req = json.loads(await ws.recv())
            with self.assertRaises(Exception) as exc:
                await self.hub.request(
                    HELLO["instanceId"],
                    dict(type="request", method="POST", segments=[], headers={}, body="x" * 2000),
                )
            self.assertEqual(getattr(exc.exception, "code", None), "invalid_frame")
            self.assertTrue(self.hub.registry.entries[HELLO["instanceId"]].online)
            await ws.send(
                json.dumps(
                    dict(
                        type="response",
                        hubProtocol=2,
                        instanceId=HELLO["instanceId"],
                        generation=generation,
                        requestId=req["requestId"],
                        status=200,
                        body={"ok": True},
                    )
                )
            )
            self.assertEqual((await first)["body"], {"ok": True})
            self.assertFalse(self.hub.expected)
            self.assertFalse(self.hub.registry.entries[HELLO["instanceId"]].pending)

    async def test_subscribe_refuses_expired_connection_before_send(self):
        class Socket:
            def __init__(self):
                self.sent = []

            async def send(self, raw):
                self.sent.append(raw)

        sock = Socket()
        clock = [0.0]
        self.hub.registry.clock = lambda: clock[0]
        self.hub.registry.attach("a" * 32, ("d", "app"), sock)
        clock[0] = self.hub.registry.offline_after
        with self.assertRaisesRegex(Exception, "target_offline"):
            await self.hub.subscribe("a" * 32, ["log"], session=self, ack_timeout=0.01)
        self.assertEqual(sock.sent, [])
        self.assertFalse(self.hub.registry.entries["a" * 32].online)
        self.assertFalse(self.hub.subscriptions)

    async def test_fixed_subscribe_refuses_old_generation(self):
        async with connect(self.url + "/app") as a:
            await a.send(json.dumps(HELLO))
            old = json.loads(await a.recv())["generation"]
            async with connect(self.url + "/app") as b:
                await b.send(json.dumps(HELLO))
                new = json.loads(await b.recv())["generation"]
                with self.assertRaisesRegex(Exception, "binding_changed"):
                    await self.hub.subscribe_fixed(
                        HELLO["instanceId"], old, ["log"], session=self, ack_timeout=0.02
                    )
                self.assertFalse(self.hub.subscriptions)
                self.assertGreater(new, old)

    async def test_wrong_version_path_and_oversize(self):
        # Terminal mixed-version matrix (R009-BF013 flip): the default central
        # accepted set is v2-only — BOTH out-of-set integer hellos (the legacy
        # v1 and the never-supported v3) are stable protocol_incompatible
        # rejections, and the v2 leg is the single positive handshake (welcome
        # echo + self-started snapshot request, answered).
        for version in (1, 3):
            with self.subTest(version=version):
                async with connect(self.url + "/app") as ws:
                    await ws.send(json.dumps(dict(HELLO, hubProtocol=version)))
                    with self.assertRaises(ConnectionClosed):
                        await ws.recv()
                    self.assertEqual(ws.close_reason, "protocol_incompatible")
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO))
            welcome = json.loads(await ws.recv())
            self.assertEqual(welcome["type"], "welcome")
            self.assertEqual(welcome["hubProtocol"], 2)
            request = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
            self.assertEqual(request["type"], "snapshot")
            self.assertEqual(request["hubProtocol"], 2)
            await _answer_snapshot(ws, request, 0, [])
        async with connect(self.url + "/unknown") as ws:
            with self.assertRaises(ConnectionClosed):
                await ws.recv()
            self.assertEqual(ws.close_code, 1008)
            self.assertEqual(ws.close_reason, "unsupported endpoint")
        async with connect(self.url + "/mcp") as ws:
            with self.assertRaises(ConnectionClosed):
                await ws.recv()
            self.assertEqual(ws.close_code, 1013)
            self.assertEqual(ws.close_reason, "session unavailable")
        async with connect(self.url + "/app") as ws:
            await ws.send("x" * 1025)
            with self.assertRaises(ConnectionClosed):
                await ws.recv()

    async def test_mcp_handler_seam_receives_connection(self):
        seen = {}

        async def handler(socket):
            seen["path"] = socket.request.path
            await socket.send(json.dumps({"ok": True}))
            await socket.close()

        self.hub.mcp_handler = handler
        async with connect(self.url + "/mcp") as ws:
            self.assertEqual(json.loads(await ws.recv()), {"ok": True})
        self.assertEqual(seen["path"], "/mcp")

    async def test_subscription_queue_overflow_terminates_explicitly(self):
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO))
            generation = json.loads(await ws.recv())["generation"]
            await _settle_self_start(ws)
            task = asyncio.create_task(
                self.hub.subscribe(
                    HELLO["instanceId"],
                    ["log"],
                    session=self,
                    ack_timeout=0.5,
                    window=0.5,
                    max_events=2,
                )
            )
            sub = json.loads(await ws.recv())
            base = dict(
                hubProtocol=2,
                instanceId=HELLO["instanceId"],
                generation=generation,
                subscriptionId=sub["subscriptionId"],
            )
            # Burst ack + 3 events: the receive loop fills the bounded queue
            # (capacity = max_events) before the collector drains it.
            await ws.send(json.dumps(dict(base, type="subscribed")))
            await ws.send(json.dumps(dict(base, type="event", payload={"n": 1})))
            await ws.send(json.dumps(dict(base, type="event", payload={"n": 2})))
            await ws.send(json.dumps(dict(base, type="event", payload={"n": 3})))
            with self.assertRaises(RegistryError) as raised:
                await asyncio.wait_for(task, 2)
            self.assertEqual(raised.exception.code, "subscription_overflow")
            self.assertFalse(raised.exception.outcome_unknown)
            self.assertEqual(json.loads(await ws.recv())["type"], "unsubscribe")
            self.assertFalse(self.hub.subscriptions)

    async def test_heartbeat_expiry_closes_detaches_and_releases_subscription(self):
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO))
            welcome = json.loads(await ws.recv())
            instance = HELLO["instanceId"]
            entry = self.hub.registry.entries[instance]

            async def silent_ping(data=None):
                return asyncio.get_running_loop().create_future()

            await _settle_self_start(ws)

            # Equivalent injection of a peer that never answers pings: the
            # server-side pong waiter never resolves, so the pong deadline
            # (last_pong + pong_timeout - clock) is what must fire.
            entry.connection.ping = silent_ping
            owner = object()
            task = asyncio.create_task(
                self.hub.subscribe(instance, ["log"], session=owner, window=1)
            )
            sub = json.loads(await ws.recv())
            await ws.send(
                json.dumps(
                    dict(
                        type="subscribed",
                        hubProtocol=2,
                        instanceId=instance,
                        generation=welcome["generation"],
                        subscriptionId=sub["subscriptionId"],
                    )
                )
            )
            with self.assertRaises(ConnectionClosed):
                await asyncio.wait_for(ws.recv(), 2)
            self.assertEqual(ws.close_code, 1001)
            self.assertEqual(ws.close_reason, "heartbeat expired")
            self.assertFalse(entry.connected)
            self.assertFalse(entry.online)
            with self.assertRaises(RegistryError) as raised:
                await asyncio.wait_for(task, 2)
            self.assertEqual(raised.exception.code, "connection_lost")
            self.assertFalse(self.hub.subscriptions)

    async def test_unsupported_version_rejected_stably_and_dual_handshake(self):
        instance = HELLO["instanceId"]
        # Rejection is stable: repeated attempts meet the same close and no
        # state accumulates anywhere (registry, pending, connection map).
        for attempt in (1, 2):
            with self.subTest(attempt=attempt):
                async with connect(self.url + "/app") as ws:
                    await ws.send(json.dumps(dict(HELLO, hubProtocol=3)))
                    with self.assertRaises(ConnectionClosed):
                        await ws.recv()
                    self.assertEqual(ws.close_code, 1008)
                    self.assertEqual(ws.close_reason, "protocol_incompatible")
        self.assertNotIn(instance, self.hub.registry.entries)
        self.assertFalse(self.hub.expected)
        self.assertTrue(await _poll(lambda: not self.hub._connections))
        # Appendix I.1 "记录" (BF013): the bounded rejection ledger observed the
        # two v3 rejections (count + last-seen shape).
        self.assertEqual(self.hub._rejections[3][0], 2)
        # Non-integer versions are illegal frames at the BF002 decode layer;
        # appendix H.2 maps both codes to the same "close the connection" row.
        # Ledger boundary: invalid_frame closes are NOT version rejections and
        # never touch the ledger (no overflow bucket growth).
        for bad in ("2", 1.5, True, None):
            with self.subTest(bad=bad):
                async with connect(self.url + "/app") as ws:
                    await ws.send(json.dumps(dict(HELLO, hubProtocol=bad)))
                    with self.assertRaises(ConnectionClosed):
                        await ws.recv()
                    self.assertEqual(ws.close_code, 1008)
                    self.assertEqual(ws.close_reason, "invalid_frame")
        self.assertNotIn(instance, self.hub.registry.entries)
        self.assertNotIn(None, self.hub._rejections)
        # BF013 terminal default: v1 is out of the default set (recorded as a
        # version rejection), v2 is the default positive handshake whose pin
        # self-starts the snapshot request.
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO_V1))
            with self.assertRaises(ConnectionClosed):
                await ws.recv()
            self.assertEqual(ws.close_code, 1008)
            self.assertEqual(ws.close_reason, "protocol_incompatible")
        self.assertEqual(self.hub._rejections[1][0], 1)
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO_V2))
            welcome = json.loads(await ws.recv())
            self.assertEqual(welcome["type"], "welcome")
            self.assertEqual(welcome["hubProtocol"], 2)
            request = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
            self.assertEqual(request["type"], "snapshot")
            await _answer_snapshot(ws, request, 0, [])
        # A controlled accepted set keeps the v1-only contract injectable.
        v1hub = HubServer(protocol_versions=(1,), hello_timeout=0.5)
        v1server = await v1hub.start("127.0.0.1", 0)
        try:
            port = v1server.sockets[0].getsockname()[1]
            async with connect(f"ws://127.0.0.1:{port}/app") as ws:
                await ws.send(json.dumps(HELLO_V2))
                with self.assertRaises(ConnectionClosed):
                    await ws.recv()
                self.assertEqual(ws.close_reason, "protocol_incompatible")
            async with connect(f"ws://127.0.0.1:{port}/app") as ws:
                await ws.send(json.dumps(HELLO_V1))
                welcome = json.loads(await ws.recv())
                self.assertEqual(welcome["hubProtocol"], 1)
                with self.assertRaises(asyncio.TimeoutError):
                    await asyncio.wait_for(ws.recv(), 0.03)
        finally:
            v1server.close()
            await v1server.wait_closed()
        for bad_set in ((), (3,), (1, 3), (True,)):
            with self.subTest(bad_set=bad_set):
                with self.assertRaises(ValueError):
                    HubServer(protocol_versions=bad_set)

    async def test_rejection_ledger_is_bounded_and_observable(self):
        # Appendix I.1 "记录" (BF013 ruling 1): a minimal in-memory, bounded
        # per-version ledger. Repeat rejections of one version increment the
        # count; a flood of distinct versions can never grow the ledger past
        # its cap (further versions roll into the None overflow bucket); the
        # total always accounts for every protocol_incompatible close.
        for _ in range(3):
            async with connect(self.url + "/app") as ws:
                await ws.send(json.dumps(dict(HELLO, hubProtocol=5)))
                with self.assertRaises(ConnectionClosed):
                    await ws.recv()
                self.assertEqual(ws.close_reason, "protocol_incompatible")
        self.assertEqual(self.hub._rejections[5][0], 3)
        distinct = 50
        for version in range(10, 10 + distinct):
            async with connect(self.url + "/app") as ws:
                await ws.send(json.dumps(dict(HELLO, hubProtocol=version)))
                with self.assertRaises(ConnectionClosed):
                    await ws.recv()
        self.assertLessEqual(
            len(self.hub._rejections), self.hub._REJECTION_LEDGER_MAX_VERSIONS + 1
        )
        self.assertIn(None, self.hub._rejections)
        self.assertGreater(self.hub._rejections[None][0], 0)
        total = sum(entry[0] for entry in self.hub._rejections.values())
        self.assertEqual(total, 3 + distinct)
        self.assertTrue(
            all(len(entry) == 2 and entry[0] >= 1 for entry in self.hub._rejections.values())
        )
        self.assertNotIn(HELLO["instanceId"], self.hub.registry.entries)

    async def test_refresh_tasks_are_strongly_referenced_and_settle_on_detach(self):
        # R009-BF013 residual: the post-welcome refresh flight keeps a strong
        # reference (task set + done-callback removal), so it cannot be
        # garbage-collected mid-flight; a connection detach settles its own
        # refresh tasks deterministically (bounded, observable empty set).
        registry = InstanceRegistry(timeout=0.25, offline_after=0.5)
        hub = HubServer(
            registry=registry, hello_timeout=0.5, ping_interval=0.05, pong_timeout=0.5
        )
        server = await hub.start("127.0.0.1", 0)
        try:
            url = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1])
            async with connect(url + "/app") as ws:
                await ws.send(json.dumps(HELLO_V2))
                json.loads(await ws.recv())  # welcome
                request = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
                self.assertEqual(request["type"], "snapshot")
                # In flight: the flight is strongly referenced and pending.
                self.assertEqual(len(hub._refresh_tasks), 1)
                task = next(iter(hub._refresh_tasks))
                self.assertFalse(task.done())
                # Answering commits the snapshot and settles the flight.
                await _answer_snapshot(ws, request, 0, [])
                self.assertTrue(await _poll(lambda: not hub._refresh_tasks))
            # Detach without answering: the silent-peer flight settles too
            # (cancelled or failed — never left dangling in the set).
            async with connect(url + "/app") as ws:
                await ws.send(json.dumps(HELLO_V2))
                json.loads(await ws.recv())
                request = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
                self.assertEqual(request["type"], "snapshot")
                self.assertEqual(len(hub._refresh_tasks), 1)
            self.assertTrue(await _poll(lambda: not hub._refresh_tasks))
        finally:
            server.close()
            await server.wait_closed()

    async def test_v2_change_frame_routes_to_current_synchronizer(self):
        instance = HELLO["instanceId"]
        caps = [{"id": "cap", "scope": "app", "resources": [], "commands": []}]
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO_V2))
            # First inbound frame is welcome: nothing is emitted before it.
            welcome = json.loads(await ws.recv())
            self.assertEqual(welcome["hubProtocol"], 2)
            generation = welcome["generation"]
            # New-generation self-start: exactly one snapshot request arrives
            # with no event at all, never before welcome (recv order above).
            first = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
            self.assertEqual(first["type"], "snapshot")
            self.assertEqual(first["hubProtocol"], 2)
            self.assertEqual(first["instanceId"], instance)
            self.assertEqual(first["generation"], generation)
            sync = self.hub.registry.sync_state(instance)
            self.assertEqual((sync.observed_revision, sync.event_watermark), (0, -1))
            self.assertTrue(sync.refresh_inflight)
            base_ticket = sync.refresh_ticket
            # Revision 0 is a legal first signal (the watermark starts at -1).
            await ws.send(_changed(generation, 0))
            await _answer_snapshot(ws, first, 0, caps)
            second = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
            self.assertEqual(second["type"], "snapshot")
            sync = self.hub.registry.sync_state(instance)
            self.assertEqual(sync.committed_revision, 0)
            self.assertEqual(sync.event_watermark, 0)
            self.assertTrue(sync.valid)
            self.assertTrue(sync.notification_pending)
            # A newer event invalidates the view; a lagging snapshot is
            # dropped and re-fetched (one wire request per armed flight).
            await ws.send(_changed(generation, 5))
            await _answer_snapshot(ws, second, 3, caps)
            third = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
            self.assertEqual(third["type"], "snapshot")
            sync = self.hub.registry.sync_state(instance)
            self.assertEqual(sync.observed_revision, 5)
            self.assertEqual(sync.event_watermark, 5)
            self.assertEqual(sync.committed_revision, 0)
            self.assertEqual(sync.refresh_ticket, base_ticket + 2)
            # Converging commit; the event watermark and pending signal stay.
            await _answer_snapshot(ws, third, 5, caps)
            self.assertTrue(
                await _poll(
                    lambda: self.hub.registry.sync_state(instance).committed_revision == 5
                )
            )
            sync = self.hub.registry.sync_state(instance)
            self.assertEqual((sync.observed_revision, sync.event_watermark), (5, 5))
            self.assertTrue(sync.valid)
            self.assertTrue(sync.notification_pending)
            self.assertEqual(self.hub.registry.sync_read(instance), (5, caps))
            # Safe-integer upper bound is a legal wiring-face signal.
            await ws.send(_changed(generation, MAX_SAFE_INTEGER))
            top = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
            await _answer_snapshot(ws, top, MAX_SAFE_INTEGER, caps)
            self.assertTrue(
                await _poll(
                    lambda: self.hub.registry.sync_state(instance).committed_revision
                    == MAX_SAFE_INTEGER
                )
            )
            # Duplicate/lagging signals are idempotent: no new wire request.
            ticket = self.hub.registry.sync_state(instance).refresh_ticket
            await ws.send(_changed(generation, 3))
            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(ws.recv(), 0.05)
            sync = self.hub.registry.sync_state(instance)
            self.assertEqual(sync.refresh_ticket, ticket)
            self.assertEqual(sync.event_watermark, MAX_SAFE_INTEGER)

    async def test_version_pinning_mismatch_and_v1_form_closing(self):
        # Per-connection pinning keeps its dual-version semantics through the
        # BF013 flip by controlled set injection: the v1-pinned legs run on an
        # explicit {1, 2} hub, the v2-pinned legs on the (now v2-only) default.
        dual = HubServer(
            protocol_versions=(1, 2),
            ping_interval=0.02,
            pong_timeout=0.2,
            hello_timeout=0.1,
            max_frame_bytes=1024,
        )
        dual_server = await dual.start("127.0.0.1", 0)
        dual_url = "ws://127.0.0.1:" + str(dual_server.sockets[0].getsockname()[1])
        try:
            async with connect(dual_url + "/app") as ws:
                await ws.send(json.dumps(HELLO_V1))
                welcome = json.loads(await ws.recv())
                base = dict(instanceId=HELLO["instanceId"], generation=welcome["generation"])
                # A v1-pinned connection cannot send v2-versioned frames.
                await ws.send(
                    json.dumps(
                        dict(base, type="response", hubProtocol=2, requestId="x", status=200, body={})
                    )
                )
                with self.assertRaises(ConnectionClosed):
                    await ws.recv()
                self.assertEqual(ws.close_code, 1008)
                self.assertEqual(ws.close_reason, "protocol_incompatible")
            async with connect(self.url + "/app") as ws:
                await ws.send(json.dumps(HELLO_V2))
                welcome = json.loads(await ws.recv())
                await asyncio.wait_for(ws.recv(), 0.5)  # drain the self-start request
                base = dict(instanceId=HELLO["instanceId"], generation=welcome["generation"])
                # ...and a v2-pinned connection cannot send v1-versioned frames.
                await ws.send(
                    json.dumps(
                        dict(base, type="response", hubProtocol=1, requestId="x", status=200, body={})
                    )
                )
                with self.assertRaises(ConnectionClosed):
                    await ws.recv()
                self.assertEqual(ws.close_reason, "protocol_incompatible")
            async with connect(dual_url + "/app") as ws:
                await ws.send(json.dumps(HELLO_V1))
                welcome = json.loads(await ws.recv())
                # capabilitiesChanged in v1 form does not exist in the v1 table.
                await ws.send(_changed(welcome["generation"], 1, version=1))
                with self.assertRaises(ConnectionClosed):
                    await ws.recv()
                self.assertEqual(ws.close_reason, "invalid_frame")
        finally:
            dual_server.close()
            await dual_server.wait_closed()
        async with connect(self.url + "/app") as ws:
            await ws.send(json.dumps(HELLO_V2))
            welcome = json.loads(await ws.recv())
            await asyncio.wait_for(ws.recv(), 0.5)
            # Exact five-field shape at the wiring face: an extra field closes.
            await ws.send(
                json.dumps(
                    dict(
                        type="capabilitiesChanged",
                        hubProtocol=2,
                        instanceId=HELLO["instanceId"],
                        generation=welcome["generation"],
                        registryRevision=1,
                        unexpected=1,
                    )
                )
            )
            with self.assertRaises(ConnectionClosed):
                await ws.recv()
            self.assertEqual(ws.close_reason, "invalid_frame")

    async def test_stale_socket_and_wrong_generation_do_not_write(self):
        instance = HELLO["instanceId"]
        async with connect(self.url + "/app") as old:
            await old.send(json.dumps(HELLO_V2))
            old_generation = json.loads(await old.recv())["generation"]
            await asyncio.wait_for(old.recv(), 0.5)  # old self-start request
            old_server_socket = self.hub.registry.entries[instance].connection
            async with connect(self.url + "/app") as new:
                await new.send(json.dumps(HELLO_V2))
                new_welcome = json.loads(await new.recv())
                new_generation = new_welcome["generation"]
                self.assertGreater(new_generation, old_generation)
                with self.assertRaises(ConnectionClosed):
                    await asyncio.wait_for(old.recv(), 0.5)
                self.assertEqual(old.close_reason, "replaced")
                # The replaced socket leaves the connection map with its
                # handle, and its late signals cannot write into the new
                # generation (registry current-entry recheck over the real
                # socket object returns stale).
                self.assertTrue(
                    await _poll(lambda: old_server_socket not in self.hub._connections)
                )
                self.assertEqual(
                    self.hub.registry.sync_event(instance, old_generation, old_server_socket, 9),
                    "stale",
                )
                sync = self.hub.registry.sync_state(instance)
                self.assertEqual(
                    (sync.observed_revision, sync.event_watermark, sync.committed_revision),
                    (0, -1, 0),
                )
                self.assertFalse(sync.valid)
                # The new generation self-started from zero on the new socket.
                self.assertTrue(sync.refresh_inflight)
                request = json.loads(await asyncio.wait_for(new.recv(), 0.5))
                self.assertEqual(request["type"], "snapshot")
                self.assertEqual(request["generation"], new_generation)
                # An active connection carrying the wrong generation hits the
                # frame-loop identity guard: invalid_frame, closed, detached.
                await new.send(_changed(old_generation, 4))
                with self.assertRaises(ConnectionClosed):
                    await new.recv()
                self.assertEqual(new.close_reason, "invalid_frame")
                self.assertTrue(await _poll(lambda: not self.hub._connections))

    async def test_refresh_busy_fails_explicitly_and_next_signal_recovers(self):
        registry = InstanceRegistry(max_inflight=1, timeout=5, offline_after=0.5)
        hub = HubServer(
            registry=registry, hello_timeout=0.5, ping_interval=0.05, pong_timeout=0.5
        )
        server = await hub.start("127.0.0.1", 0)
        try:
            url = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1])
            async with connect(url + "/app") as ws:
                await ws.send(json.dumps(HELLO_V2))
                generation = json.loads(await ws.recv())["generation"]
                instance = HELLO["instanceId"]
                first = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
                await _answer_snapshot(ws, first, 1, [])
                self.assertTrue(
                    await _poll(lambda: not hub.registry.sync_state(instance).refresh_inflight)
                )
                self.assertEqual(hub.registry.sync_read(instance), (1, []))
                # An unrelated live query parks the only in-flight slot.
                parked = asyncio.create_task(hub.request(instance, {"type": "snapshot"}))
                parked_req = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
                # The next signal arms a refresh whose send hits the bounded
                # in-flight limit: busy closes through the failure branch.
                await ws.send(_changed(generation, 5))
                self.assertTrue(
                    await _poll(
                        lambda: not hub.registry.sync_state(instance).refresh_inflight
                        and not hub.registry.sync_state(instance).valid
                    )
                )
                with self.assertRaises(SyncError) as raised:
                    hub.registry.sync_read(instance)
                self.assertEqual(raised.exception.code, "unavailable")
                # busy is a load condition, not a protocol fault: the
                # connection itself stays open and healthy.
                with self.assertRaises(asyncio.TimeoutError):
                    await asyncio.wait_for(ws.recv(), 0.05)
                # Freeing the slot plus the next signal recovers the view.
                await _answer_snapshot(ws, parked_req, 1, [])
                self.assertEqual(
                    (await asyncio.wait_for(parked, 0.5))["type"], "snapshotResult"
                )
                await ws.send(_changed(generation, 7))
                request = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
                self.assertEqual(request["type"], "snapshot")
                caps7 = [{"id": "cap7", "scope": "app", "resources": [], "commands": []}]
                await _answer_snapshot(ws, request, 7, caps7)
                self.assertTrue(await _poll(lambda: hub.registry.sync_state(instance).valid))
                self.assertEqual(hub.registry.sync_read(instance), (7, caps7))
        finally:
            server.close()
            await server.wait_closed()

    async def test_write_failure_closes_connection_and_reconnect_recovers(self):
        registry = InstanceRegistry(timeout=0.25, offline_after=0.5)
        hub = HubServer(
            registry=registry, hello_timeout=0.5, ping_interval=0.05, pong_timeout=0.5
        )
        server = await hub.start("127.0.0.1", 0)
        try:
            url = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1])
            # An unrelated instance stays healthy across both failure forms.
            other = "b" * 32
            caps_b = [{"id": "capB", "scope": "app", "resources": [], "commands": []}]
            async with connect(url + "/app") as b:
                await b.send(json.dumps(dict(HELLO_V2, instanceId=other)))
                json.loads(await b.recv())  # welcome
                b_first = json.loads(await asyncio.wait_for(b.recv(), 0.5))
                await _answer_snapshot(b, b_first, 2, caps_b)
                instance = HELLO["instanceId"]
                # Form 1: a silent peer lets the in-flight refresh time out —
                # the failure branch sync-fails and closes that connection.
                async with connect(url + "/app") as ws:
                    await ws.send(json.dumps(HELLO_V2))
                    welcome = json.loads(await ws.recv())
                    old_generation = welcome["generation"]
                    request = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
                    self.assertEqual(request["type"], "snapshot")
                    with self.assertRaises(ConnectionClosed):
                        await asyncio.wait_for(ws.recv(), 2)
                    self.assertEqual(ws.close_code, 1001)
                    self.assertEqual(ws.close_reason, "refresh failed")
                    self.assertTrue(
                        await _poll(lambda: hub.registry.sync_state(instance) is None)
                    )
                    self.assertFalse(hub.expected)
                # Form 2: abrupt peer death fails the outbound write; the
                # connection detaches without touching the other instance.
                third = "c" * 32
                async with connect(url + "/app") as ws:
                    await ws.send(json.dumps(dict(HELLO_V2, instanceId=third)))
                    json.loads(await ws.recv())  # welcome
                    ws.transport.abort()
                    self.assertTrue(
                        await _poll(
                            lambda: hub.registry.entries.get(third) is None
                            or not hub.registry.entries.get(third).connected
                        )
                    )
                    self.assertFalse(hub.expected)
                # Reconnect: a fresh generation self-starts and converges.
                async with connect(url + "/app") as ws:
                    await ws.send(json.dumps(HELLO_V2))
                    welcome = json.loads(await ws.recv())
                    self.assertGreater(welcome["generation"], old_generation)
                    request = json.loads(await asyncio.wait_for(ws.recv(), 0.5))
                    caps9 = [{"id": "cap9", "scope": "app", "resources": [], "commands": []}]
                    await _answer_snapshot(ws, request, 9, caps9)
                    self.assertTrue(
                        await _poll(lambda: hub.registry.sync_state(instance).valid)
                    )
                    self.assertEqual(hub.registry.sync_read(instance), (9, caps9))
                # Instance B was never affected by either failure form.
                self.assertEqual(hub.registry.sync_read(other), (2, caps_b))
        finally:
            server.close()
            await server.wait_closed()


class ServeHubInjectionTest(unittest.IsolatedAsyncioTestCase):
    async def test_serve_hub_injects_hub_and_signals_ready(self):
        hub = HubServer(
            ping_interval=0.05, pong_timeout=0.5, hello_timeout=0.1, max_frame_bytes=1024
        )
        captured = io.StringIO()
        with contextlib.redirect_stderr(captured):
            task = asyncio.create_task(serve_hub("127.0.0.1", 0, hub=hub))
            line = ""
            for _ in range(300):
                text = captured.getvalue()
                if text:
                    line = text.splitlines()[0]
                    break
                await asyncio.sleep(0.01)
            parts = line.split()
            self.assertEqual(parts[0], "HUB_READY")
            self.assertEqual(parts[1], "127.0.0.1")
            port = int(parts[2])
            async with connect(f"ws://127.0.0.1:{port}/app") as ws:
                await ws.send(json.dumps(HELLO))
                welcome = json.loads(await ws.recv())
                self.assertEqual(welcome["type"], "welcome")
            self.assertTrue(hub.registry.entries[HELLO["instanceId"]].online)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(captured.getvalue(), f"HUB_READY 127.0.0.1 {port}\n")


class ServeHubCLITest(unittest.IsolatedAsyncioTestCase):
    async def test_cli_port_zero_serves_app_and_sigint_exits_zero(self):
        proc = _launch_cli("--host", "127.0.0.1", "--port", "0")
        try:
            ready = proc.stderr.readline().strip()
            self.assertTrue(ready.startswith("HUB_READY "), ready)
            _, host, port_text = ready.split()
            self.assertEqual(host, "127.0.0.1")
            port = int(port_text)
            async with connect(f"ws://127.0.0.1:{port}/app") as ws:
                await ws.send(json.dumps(HELLO))
                welcome = json.loads(await ws.recv())
                self.assertEqual(welcome["type"], "welcome")
                self.assertGreaterEqual(welcome["generation"], 1)
            async with connect(f"ws://127.0.0.1:{port}/mcp") as mcp:
                await mcp.send(json.dumps({
                    "jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                               "clientInfo": {"name": "cli-test", "version": "1"}},
                }))
                reply = json.loads(await asyncio.wait_for(mcp.recv(), 5))
                self.assertEqual(reply["result"]["serverInfo"]["name"], "debug-control-plane-hub")
            proc.send_signal(signal.SIGINT)
            self.assertEqual(proc.wait(timeout=5), 0)
            self.assertEqual(proc.stdout.read(), "")
            self.assertEqual(proc.stderr.read(), "")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    async def test_cli_fixed_port_conflict_fails_visibly(self):
        port = _free_port()
        first = _launch_cli("--host", "127.0.0.1", "--port", str(port))
        second = None
        try:
            self.assertTrue(_wait_listening(port), "first CLI never started listening")
            second = _launch_cli("--host", "127.0.0.1", "--port", str(port))
            stdout, stderr = second.communicate(timeout=5)
            self.assertNotEqual(second.returncode, 0)
            self.assertIn("hub listen failed", stderr)
            self.assertEqual(stdout, "")
            first.send_signal(signal.SIGINT)
            self.assertEqual(first.wait(timeout=5), 0)
        finally:
            for proc in (first, second):
                if proc is not None and proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)


class ModuleContractTest(unittest.TestCase):
    def test_serve_hub_signature_defaults_and_injection_seam(self):
        parameters = inspect.signature(serve_hub).parameters
        self.assertEqual(parameters["host"].default, "0.0.0.0")
        self.assertEqual(parameters["port"].default, 18080)
        self.assertEqual(parameters["hub"].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertIsNone(parameters["hub"].default)

    def test_hub_server_defaults_and_rejects_invalid_limits(self):
        hub = HubServer()
        self.assertIsNone(hub.mcp_handler)
        self.assertEqual(hub.max_frame_bytes, MAX_FRAME_BYTES)
        self.assertEqual(hub.hello_timeout, 5)
        self.assertEqual(hub.ping_interval, 10)
        self.assertEqual(hub.pong_timeout, 30)
        self.assertEqual(hub.registry.offline_after, 30)
        # R009-BF013 atomical flip: the default central accepted set is
        # v2-only, derived from the SUPPORTED_HUB_PROTOCOL constant.
        self.assertEqual(hub.protocol_versions, frozenset({SUPPORTED_HUB_PROTOCOL}))
        for kwargs in (
            {"hello_timeout": 0},
            {"ping_interval": 0},
            {"pong_timeout": -1},
            {"max_frame_bytes": 0},
            {"max_frame_bytes": True},
            {"max_frame_bytes": 1.5},
        ):
            with self.subTest(**kwargs):
                with self.assertRaises(ValueError):
                    HubServer(**kwargs)
        with self.assertRaises(TypeError):
            HubServer(object())

    def test_module_import_face_excludes_mcp(self):
        from debug_control_plane.hub import server

        source = inspect.getsource(server)
        for banned in ("mcp_transport", "mcp_session", "import mcp", "from mcp"):
            self.assertNotIn(banned, source)
