"""WebSocket hub for App connections and local MCP sessions."""

import argparse
import asyncio
import ipaddress
import itertools
import json
import socket
import sys
import time

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from .protocol import (
    MAX_FRAME_BYTES,
    SUPPORTED_HUB_PROTOCOL,
    FrameError,
    _accepted_versions,
    decode_capabilities_changed,
    decode_frame,
    encode_frame,
)
from .registry import InstanceRegistry, RegistryError


def _peek_hub_protocol(raw):
    """Best-effort hubProtocol extraction for the rejection ledger.

    A frame whose decode failed with protocol_incompatible still carries an
    integer version worth counting; every other shape (unparsable, missing or
    non-integer version) lands in the ledger's overflow bucket.
    """
    try:
        frame = json.loads(raw)
    except (ValueError, TypeError):
        return None
    version = frame.get("hubProtocol") if isinstance(frame, dict) else None
    return version if type(version) is int else None


class HubServer:
    # Appendix I.1 "record" face (R009-BF013): at most this many distinct
    # integer versions get their own ledger entry; further distinct versions
    # roll into the None overflow bucket, hard-bounding the ledger.
    _REJECTION_LEDGER_MAX_VERSIONS = 16

    def __init__(
        self,
        *,
        registry=None,
        max_frame_bytes=MAX_FRAME_BYTES,
        hello_timeout=5,
        ping_interval=10,
        pong_timeout=30,
        protocol_versions=(SUPPORTED_HUB_PROTOCOL,),
    ):
        if (
            min(hello_timeout, ping_interval, pong_timeout) <= 0
            or type(max_frame_bytes) is not int
            or max_frame_bytes < 1
        ):
            raise ValueError("invalid limits")
        # Terminal v2-only default (appendix I, R009-BF013 atomical flip):
        # the central default accepted set derives from SUPPORTED_HUB_PROTOCOL.
        # Controlled sets — v1-only (1,) for the appendix H truth source and
        # version-injection tests, or dual {1, 2} — remain explicit opt-ins;
        # every connection still pins its hello version for its whole lifetime.
        self.protocol_versions = _accepted_versions(protocol_versions)
        self.registry = registry or InstanceRegistry(offline_after=pong_timeout)
        self.subscriptions = {}
        self.expected = {}
        self._subscription_ids = itertools.count(1)
        self.mcp_handler = None
        self.max_frame_bytes = max_frame_bytes
        self.hello_timeout = hello_timeout
        self.ping_interval = ping_interval
        self.pong_timeout = pong_timeout
        # connection -> (identity, generation, pinned protocol version)
        self._connections = {}
        # (identity, generation) -> refresh ticket already sent on the wire
        self._refresh_wired = {}
        # task -> (identity, generation) for in-flight refresh flights
        # (R009-BF013 residual: strong references, done-callback removal)
        self._refresh_tasks = {}
        # Bounded per-version rejection ledger: version-or-None ->
        # [count, last-seen monotonic]. Purely observational — it feeds no
        # limiting decision (the hello-timeout stay bound is the limiter) and
        # its key count is capped by _REJECTION_LEDGER_MAX_VERSIONS.
        self._rejections = {}

    async def start(self, host="0.0.0.0", port=18080, *, sock=None):
        if sock is not None:
            host = port = None
        return await serve(
            self.handle, host, port, sock=sock,
            max_size=self.max_frame_bytes, ping_interval=None
        )

    async def handle(self, socket):
        if socket.request.path == "/mcp":
            peer = socket.remote_address
            try:
                address = ipaddress.ip_address(peer[0]) if isinstance(peer, tuple) else None
                if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
                    address = address.ipv4_mapped
                local = address is not None and address.is_loopback
            except (ValueError, IndexError):
                local = False
            if not local or "Origin" in socket.request.headers:
                await socket.close(code=1008, reason="local MCP client required")
            elif self.mcp_handler is None:
                await socket.close(code=1013, reason="session unavailable")
            else:
                await self.mcp_handler(socket)
            return
        if socket.request.path != "/app":
            await socket.close(code=1008, reason="unsupported endpoint")
            return
        identity = None
        generation = None
        version = None
        try:
            raw = await asyncio.wait_for(socket.recv(), self.hello_timeout)
            frame = decode_frame(
                raw,
                max_frame_bytes=self.max_frame_bytes,
                protocol_versions=self.protocol_versions,
            )
            if frame["type"] != "hello":
                raise FrameError("invalid_frame")
            version = frame["hubProtocol"]
            identity = frame["instanceId"]
            device = (frame["deviceId"], frame["appId"])
            previous = self.registry.entries.get(identity)
            generation = self.registry.attach(
                identity,
                device,
                socket,
                device_name=frame["deviceName"],
                app_name=frame["appName"],
                ready=False,
            )
            if previous and previous.connected and previous.connection is not socket:
                await previous.connection.close(code=1001, reason="replaced")
            if not self.registry._current(identity, generation, socket):
                await socket.close(code=1001, reason="replaced")
                return
            # Per-connection version pin (appendix I.1, no silent downgrade):
            # every outbound frame on this socket carries `version`, and any
            # inbound frame carrying another version is a protocol error.
            self._connections[socket] = (identity, generation, version)
            if version == 2:
                sync = self.registry.sync_state(identity)
                if sync is not None:
                    def start_refresh():
                        self._start_refresh(identity, generation)

                    sync.on_refresh = start_refresh
            await socket.send(
                encode_frame(
                    {
                        "type": "welcome",
                        "hubProtocol": version,
                        "instanceId": identity,
                        "generation": generation,
                    },
                    max_frame_bytes=self.max_frame_bytes,
                    protocol_versions=self.protocol_versions,
                )
            )
            if not self.registry.activate(identity, generation, socket):
                await socket.close(code=1001, reason="replaced")
                return
            if version == 2:
                sync = self.registry.sync_state(identity)
                if sync is not None and sync.refresh_inflight:
                    # CapabilitySync.__post_init__ self-started a full refresh
                    # before the callback slot existed (BF007); wire it now —
                    # after welcome, so the first snapshot request never
                    # reaches the peer before welcome does.
                    self._start_refresh(identity, generation)
            heartbeat = asyncio.create_task(self._heartbeat(socket, identity, generation))
            try:
                async for raw in socket:
                    frame = decode_frame(
                        raw,
                        max_frame_bytes=self.max_frame_bytes,
                        protocol_versions=self.protocol_versions,
                    )
                    if frame.get("hubProtocol") != version:
                        raise FrameError("protocol_incompatible")
                    if frame.get("instanceId") != identity or frame.get("generation") != generation:
                        raise FrameError("invalid_frame")
                    if frame["type"] == "capabilitiesChanged":
                        await self.on_capabilities_changed(socket, frame)
                    elif frame["type"] in ("response", "snapshotResult"):
                        pending_key = (identity, generation, frame["requestId"])
                        if self.expected.get(pending_key) == frame["type"]:
                            self.registry.resolve(
                                identity, generation, socket, frame["requestId"], frame
                            )
                    elif frame["type"] in ("subscribed", "event", "subscriptionEnd"):
                        key = frame["subscriptionId"]
                        state = self.subscriptions.get(key)
                        if (
                            state
                            and state["instance"] == identity
                            and state["generation"] == generation
                            and state["socket"] is socket
                        ):
                            if frame["type"] == "subscribed":
                                state["ack"].set()
                            elif state["ack"].is_set():
                                try:
                                    state["queue"].put_nowait(frame)
                                except asyncio.QueueFull:
                                    state["overflow"].set()
                    else:
                        raise FrameError("invalid_frame")
            finally:
                heartbeat.cancel()
                try:
                    await heartbeat
                except asyncio.CancelledError:
                    pass
        except asyncio.TimeoutError:
            await socket.close(code=1008, reason="hello timeout")
        except FrameError as exc:
            if exc.code == "protocol_incompatible":
                self._record_rejection(raw)
            await socket.close(code=1008, reason=exc.code)
        except RegistryError as exc:
            await socket.close(code=1008, reason=exc.code)
        except ConnectionClosed:
            pass
        finally:
            self._connections.pop(socket, None)
            if identity is not None and generation is not None:
                self._refresh_wired.pop((identity, generation), None)
                self.registry.detach(identity, generation, socket)
                # R009-BF013 residual: settle this connection's refresh
                # flights deterministically — cancel still-pending flights
                # bound to the detached (identity, generation) and await them
                # (bounded: cancellation unwinds through the request cleanup).
                pending = [
                    task
                    for task, key in self._refresh_tasks.items()
                    if key == (identity, generation)
                ]
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                for state in list(self.subscriptions.values()):
                    if (
                        state["instance"] == identity
                        and state["generation"] == generation
                        and state["socket"] is socket
                    ):
                        state["closed"].set()

    def _pinned_version(self, socket):
        # Sockets registered outside handle() (tests attach fakes straight to
        # the registry) have no pin; they encode in the supported default form
        # (R009-BF013: v2). Real connections always carry their own pin.
        pinned = self._connections.get(socket)
        return pinned[2] if pinned is not None else SUPPORTED_HUB_PROTOCOL

    def _record_rejection(self, raw):
        """Count one protocol_incompatible rejection (appendix I.1 "记录").

        Minimal bounded in-memory ledger: per-version [count, last-seen].
        Distinct integer versions get their own entry while capacity lasts;
        beyond the cap (and for unparsable frames) rejections roll into the
        None bucket, so the ledger can never grow unboundedly.
        """
        version = _peek_hub_protocol(raw)
        if type(version) is int and (
            version in self._rejections
            or len(self._rejections) < self._REJECTION_LEDGER_MAX_VERSIONS
        ):
            key = version
        else:
            key = None
        entry = self._rejections.get(key)
        if entry is None:
            self._rejections[key] = [1, time.monotonic()]
        else:
            entry[0] += 1
            entry[1] = time.monotonic()

    def _start_refresh(self, identity, generation):
        """Wire one armed refresh flight: ticket-accounted, never duplicated.

        The flight keeps a strong reference (task -> key map with a
        done-callback removal) so the event loop cannot garbage-collect it
        mid-flight; handle()'s finally settles pending flights of a detached
        connection deterministically (R009-BF013 residual convergence).
        """
        sync = self.registry.sync_state(identity)
        if sync is None or sync.generation != generation:
            return
        key = (identity, generation)
        if self._refresh_wired.get(key) == sync.refresh_ticket:
            return
        self._refresh_wired[key] = sync.refresh_ticket
        task = asyncio.create_task(self._send_refresh(identity, generation))
        self._refresh_tasks[task] = key
        task.add_done_callback(self._refresh_tasks.pop)

    async def _send_refresh(self, identity, generation):
        """Fetch one full snapshot for the current generation and commit it
        through the synchronizer barrier; a failed send closes the failure
        branch (sync_fail, explicitly unavailable) and — for transport loss —
        the connection itself."""
        try:
            entry = self.registry.entries.get(identity)
            if entry is None or not entry.connected or entry.generation != generation:
                return
            result = await self.request(identity, {"type": "snapshot"})
            entry = self.registry.entries.get(identity)
            if entry is not None and entry.connected and entry.generation == generation:
                # No await between the recheck and the barrier commit.
                self.registry.sync_snapshot(
                    identity,
                    generation,
                    entry.connection,
                    result["registryRevision"],
                    result["capabilities"],
                )
        except RegistryError as exc:
            entry = self.registry.entries.get(identity)
            if entry is not None and entry.connected and entry.generation == generation:
                # Fail the current generation before any detach so reads are
                # explicitly unavailable instead of serving the last cache.
                self.registry.sync_fail(identity, generation, entry.connection)
                if exc.code in ("connection_lost", "request_timeout"):
                    try:
                        await entry.connection.close(code=1001, reason="refresh failed")
                    except ConnectionClosed:
                        pass

    async def on_capabilities_changed(self, connection, message):
        """Route one capabilitiesChanged invalidation signal (appendix I.2).

        Only a legal five-field v2 frame from the v2-pinned current connection
        reaches the per-instance synchronizer; decode_capabilities_changed
        enforces the exact shape and the safe-integer revision range, and the
        closed sync_event outcomes {applied, duplicate, stale} all stay on the
        connection (stale/duplicate never write, by BF007 semantics).
        """
        pinned = self._connections.get(connection)
        if pinned is None:
            return
        identity, generation, version = pinned
        if version != 2:
            raise FrameError("invalid_frame")
        frame = decode_capabilities_changed(message)
        self.registry.sync_event(identity, generation, connection, frame["registryRevision"])

    async def request(self, instance, fields):
        return await self._request_registered(instance, fields, self.registry.begin(instance))

    async def request_fixed(self, instance, generation, fields):
        # Registry is confined to this event loop: no await between the live
        # generation check and registration on that same connection.
        entry = self.registry.live(instance)
        if entry.generation != generation:
            raise RegistryError("binding_changed")
        registered = self.registry.begin(instance)
        request_id, actual, socket, future = registered
        if actual != generation or socket is not entry.connection:
            future.cancel()
            raise RegistryError("binding_changed")
        return await self._request_registered(instance, fields, registered)

    async def _request_registered(self, instance, fields, registered):
        request_id, generation, socket, future = registered
        key = (instance, generation, request_id)
        try:
            frame = dict(
                fields,
                requestId=request_id,
                instanceId=instance,
                generation=generation,
                hubProtocol=self._pinned_version(socket),
            )
            expected = {"request": "response", "snapshot": "snapshotResult"}.get(frame.get("type"))
            if expected is None:
                raise ValueError("unsupported request type")
            raw = encode_frame(
                frame,
                max_frame_bytes=self.max_frame_bytes,
                protocol_versions=self.protocol_versions,
            )
            self.expected[key] = expected
            send = asyncio.create_task(socket.send(raw))
            try:
                done, _ = await asyncio.wait((send, future), return_when=asyncio.FIRST_COMPLETED)
                if future in done:
                    # Deadline or disconnect can occur while the transport is blocked.
                    return await future
                try:
                    await send
                except Exception:
                    self.registry.detach(instance, generation, socket)
                    raise RegistryError("connection_lost") from None
                return await self.registry.wait(instance, generation, socket, request_id, future)
            finally:
                if not send.done():
                    send.cancel()
                await asyncio.gather(send, return_exceptions=True)
        finally:
            self.expected.pop(key, None)
            entry = self.registry._current(instance, generation, socket)
            if entry and entry.pending.get(request_id, (None,))[0] is future:
                del entry.pending[request_id]
            if not future.done():
                future.cancel()

    async def subscribe(
        self,
        instance,
        event_types,
        *,
        session,
        ack_timeout=3,
        window=1,
        max_events=16,
        expected_generation=None,
    ):
        entry = self.registry.live(instance)
        if expected_generation is not None and entry.generation != expected_generation:
            raise RegistryError("binding_changed")
        generation, socket = entry.generation, entry.connection
        key = str(next(self._subscription_ids))
        state = {
            "instance": instance,
            "generation": generation,
            "socket": socket,
            "session": session,
            "ack": asyncio.Event(),
            "queue": asyncio.Queue(maxsize=max_events),
            "overflow": asyncio.Event(),
            "closed": asyncio.Event(),
        }
        self.subscriptions[key] = state

        def frame(kind, **kw):
            return encode_frame(
                dict(
                    type=kind,
                    hubProtocol=self._pinned_version(socket),
                    instanceId=instance,
                    generation=generation,
                    subscriptionId=key,
                    **kw,
                ),
                max_frame_bytes=self.max_frame_bytes,
                protocol_versions=self.protocol_versions,
            )

        try:
            await socket.send(frame("subscribe", eventTypes=event_types))
            ack = asyncio.create_task(state["ack"].wait())
            closed = asyncio.create_task(state["closed"].wait())
            try:
                done, _ = await asyncio.wait(
                    (ack, closed), timeout=ack_timeout, return_when=asyncio.FIRST_COMPLETED
                )
                if closed in done:
                    raise RegistryError("connection_lost")
                if ack not in done:
                    raise RegistryError("subscription_timeout")
            finally:
                for task in (ack, closed):
                    task.cancel()
                await asyncio.gather(ack, closed, return_exceptions=True)
            events = []
            loop = asyncio.get_running_loop()
            deadline = loop.time() + window
            while len(events) < max_events:
                if state["closed"].is_set():
                    raise RegistryError("connection_lost")
                if state["overflow"].is_set():
                    raise RegistryError("subscription_overflow")
                remaining = deadline - loop.time()
                if remaining <= 0:
                    break
                get = asyncio.create_task(state["queue"].get())
                closed = asyncio.create_task(state["closed"].wait())
                overflow = asyncio.create_task(state["overflow"].wait())
                try:
                    done, _ = await asyncio.wait(
                        (get, closed, overflow),
                        timeout=remaining,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if closed in done:
                        raise RegistryError("connection_lost")
                    if overflow in done:
                        raise RegistryError("subscription_overflow")
                    if get not in done:
                        break
                    item = get.result()
                finally:
                    for task in (get, closed, overflow):
                        task.cancel()
                    await asyncio.gather(get, closed, overflow, return_exceptions=True)
                if item["type"] == "subscriptionEnd":
                    break
                events.append(item["payload"])
            if state["closed"].is_set():
                raise RegistryError("connection_lost")
            if state["overflow"].is_set():
                raise RegistryError("subscription_overflow")
            return events
        finally:
            self.subscriptions.pop(key, None)
            try:
                await socket.send(frame("unsubscribe"))
            except ConnectionClosed:
                pass

    async def subscribe_fixed(self, instance, generation, event_types, *, session, **kwargs):
        return await self.subscribe(
            instance, event_types, session=session, expected_generation=generation, **kwargs
        )

    def close_session(self, session):
        for state in list(self.subscriptions.values()):
            if state["session"] is session:
                state["closed"].set()

    async def _heartbeat(self, socket, identity, generation):
        try:
            while True:
                await asyncio.sleep(self.ping_interval)
                pong = await socket.ping()
                remaining = max(
                    0,
                    self.registry.entries[identity].last_pong
                    + self.pong_timeout
                    - self.registry.clock(),
                )
                await asyncio.wait_for(pong, remaining)
                if not self.registry.pong(identity, generation, socket):
                    await socket.close(code=1001, reason="heartbeat expired")
                    return
        except (asyncio.TimeoutError, ConnectionClosed):
            self.registry.detach(identity, generation, socket)
            await socket.close(code=1001, reason="heartbeat expired")


async def serve_hub(host="0.0.0.0", port=18080, *, hub=None, sock=None):
    """Serve an assembled hub, using the standard MCP tools by default."""
    if hub is None:
        from debug_control_plane.mcp_plane.server import create_hub

        hub = create_hub()
    server = await hub.start(host, port) if sock is None else await hub.start(sock=sock)
    async with server:
        if port == 0:
            address = server.sockets[0].getsockname()
            print("HUB_READY", address[0], address[1], file=sys.stderr, flush=True)
        await asyncio.Future()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--listen-fd", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.listen_fd is None:
            asyncio.run(serve_hub(args.host, args.port))
        else:
            with socket.socket(fileno=args.listen_fd) as listener:
                asyncio.run(serve_hub(sock=listener))
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        print("hub listen failed:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
