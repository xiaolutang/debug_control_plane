"""R008 BF004 experimental App endpoint only, not production hub."""

import asyncio
import itertools

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from .protocol import MAX_FRAME_BYTES, FrameError, decode_frame, encode_frame
from .registry import InstanceRegistry, RegistryError


class RegisteredRequest:
    """Own one registry slot until completion, including cancellation before start."""
    def __init__(self, hub, instance, fields, registered):
        self.hub, self.instance, self.registered = hub, instance, registered
        self.started = False
        self.cleaned = False
        self.task = asyncio.create_task(self._run(fields))
        self.task.add_done_callback(lambda _: self._cleanup())

    def _cleanup(self):
        if self.cleaned: return
        self.cleaned = True
        request_id, generation, socket, future = self.registered
        self.hub.expected.pop((self.instance, generation, request_id), None)
        entry = self.hub.registry._current(self.instance, generation, socket)
        if entry and entry.pending.get(request_id, (None,))[0] is future:
            del entry.pending[request_id]
        if not future.done(): future.cancel()

    async def _run(self, fields):
        self.started = True
        try:
            return await self.hub._request_registered(self.instance, fields, self.registered, cleanup=False)
        finally:
            self._cleanup()

    def cancel(self):
        if self.task.done(): return 'CLOSED'
        if not self.started:
            self._cleanup()
            self.task.cancel()
            return 'NOT_STARTED'
        self.task.cancel()
        return 'UNKNOWN'


class HubServer:
    def __init__(
        self,
        *,
        registry=None,
        max_frame_bytes=MAX_FRAME_BYTES,
        hello_timeout=5,
        ping_interval=10,
        pong_timeout=30,
    ):
        if (
            min(hello_timeout, ping_interval, pong_timeout) <= 0
            or type(max_frame_bytes) is not int
            or max_frame_bytes < 1
        ):
            raise ValueError("invalid limits")
        self.registry = registry or InstanceRegistry(offline_after=pong_timeout)
        self.subscriptions = {}
        self.expected = {}
        self._subscription_ids = itertools.count(1)
        self.mcp_handler = None
        self.max_inflight_sends = 8
        self._send_tasks = set()
        self.max_frame_bytes = max_frame_bytes
        self.hello_timeout = hello_timeout
        self.ping_interval = ping_interval
        self.pong_timeout = pong_timeout

    async def start(self, host="0.0.0.0", port=18080):
        return await serve(
            self.handle, host, port, max_size=self.max_frame_bytes, ping_interval=None
        )

    async def handle(self, socket):
        if socket.request.path == "/mcp":
            if self.mcp_handler is None:
                await socket.close(code=1013, reason="session unavailable")
            else:
                await self.mcp_handler(socket)
            return
        if socket.request.path != "/app":
            await socket.close(code=1008, reason="unsupported endpoint")
            return
        identity = None
        generation = None
        try:
            raw = await asyncio.wait_for(socket.recv(), self.hello_timeout)
            frame = decode_frame(raw, max_frame_bytes=self.max_frame_bytes)
            if frame["type"] != "hello":
                raise FrameError("invalid_frame")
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
            await socket.send(
                encode_frame(
                    {
                        "type": "welcome",
                        "hubProtocol": 1,
                        "instanceId": identity,
                        "generation": generation,
                    },
                    max_frame_bytes=self.max_frame_bytes,
                )
            )
            if not self.registry.activate(identity, generation, socket):
                await socket.close(code=1001, reason="replaced")
                return
            heartbeat = asyncio.create_task(self._heartbeat(socket, identity, generation))
            try:
                async for raw in socket:
                    frame = decode_frame(raw, max_frame_bytes=self.max_frame_bytes)
                    if frame.get("instanceId") != identity or frame.get("generation") != generation:
                        raise FrameError("invalid_frame")
                    if frame["type"] in ("response", "snapshotResult"):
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
            await socket.close(code=1008, reason=exc.code)
        except RegistryError as exc:
            await socket.close(code=1008, reason=exc.code)
        except ConnectionClosed:
            pass
        finally:
            if identity is not None and generation is not None:
                self.registry.detach(identity, generation, socket)
                for state in list(self.subscriptions.values()):
                    if (
                        state["instance"] == identity
                        and state["generation"] == generation
                        and state["socket"] is socket
                    ):
                        state["closed"].set()

    async def request(self, instance, fields):
        return await self._request_registered(instance, fields, self.registry.begin(instance))

    async def request_fixed(self, instance, generation, fields):
        registration = self.register_fixed(instance, generation, fields)
        try:
            return await registration.task
        except asyncio.CancelledError:
            registration.cancel()
            raise

    def register_fixed(self, instance, generation, fields):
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
        try:
            return RegisteredRequest(self, instance, fields, registered)
        except BaseException:
            current = self.registry._current(instance, actual, socket)
            if current and current.pending.get(request_id, (None,))[0] is future:
                del current.pending[request_id]
            if not future.done(): future.cancel()
            raise

    async def _request_registered(self, instance, fields, registered, *, cleanup=True):
        request_id, generation, socket, future = registered
        key = (instance, generation, request_id)
        try:
            frame = dict(
                fields,
                requestId=request_id,
                instanceId=instance,
                generation=generation,
                hubProtocol=1,
            )
            expected = {"request": "response", "snapshot": "snapshotResult"}.get(frame.get("type"))
            if expected is None:
                raise ValueError("unsupported request type")
            raw = encode_frame(frame, max_frame_bytes=self.max_frame_bytes)
            self.expected[key] = expected
            if len(self._send_tasks) >= self.max_inflight_sends:
                raise RegistryError("send_capacity_exhausted")
            send = asyncio.create_task(socket.send(raw))
            self._send_tasks.add(send)
            def finished(task):
                self._send_tasks.discard(task)
                if not task.cancelled(): task.exception()
            send.add_done_callback(finished)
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
                    # A transport that ignores cancellation stays accounted for.
                    # Quarantine this generation; it must not accept new work.
                    self.registry.detach(instance, generation, socket)
        finally:
            if cleanup:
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
                    hubProtocol=1,
                    instanceId=instance,
                    generation=generation,
                    subscriptionId=key,
                    **kw,
                ),
                max_frame_bytes=self.max_frame_bytes,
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


async def serve_hub(host="0.0.0.0", port=18080):
    hub = HubServer()
    from .mcp_transport import install

    install(hub)
    async with await hub.start(host, port) as server:
        if port == 0:
            import sys

            address = server.sockets[0].getsockname()
            print("HUB_READY", address[0], address[1], file=sys.stderr, flush=True)
        await asyncio.Future()


def main():
    import argparse
    import sys

    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=18080)
    args = parser.parse_args()
    try:
        asyncio.run(serve_hub(args.host, args.port))
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        print("hub listen failed:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
