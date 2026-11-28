"""Experimental R008 registry; single asyncio event loop, not a transport.

Instance catalog keyed by instance_id: global generation assignment with
stale-generation isolation, pong-driven liveness on an injectable clock, and
bounded in-flight request bookkeeping. RegistryError codes are the closed set
{identity_conflict, target_offline, connection_lost, request_timeout, busy};
only connection_lost and request_timeout set outcome_unknown (the request may
have reached the app, so callers must not replay blindly).
"""

import asyncio
import itertools
import time
from dataclasses import dataclass, field


class RegistryError(Exception):
    def __init__(self, code):
        self.code = code
        self.outcome_unknown = code in ("connection_lost", "request_timeout")
        super().__init__(code)


@dataclass
class Entry:
    identity: tuple
    connection: object
    generation: int
    last_pong: float
    device_name: str = ""
    app_name: str = ""
    pending: dict = field(default_factory=dict)
    connected: bool = True
    ready: bool = True

    @property
    def online(self):
        return self.connected and self.ready


class InstanceRegistry:
    def __init__(self, *, clock=time.monotonic, max_inflight=64, timeout=10, offline_after=30):
        if type(max_inflight) is not int or max_inflight < 1 or timeout <= 0 or offline_after <= 0:
            raise ValueError("invalid limits")
        self.clock = clock
        self.max_inflight = max_inflight
        self.timeout = timeout
        self.offline_after = offline_after
        self.entries = {}
        self._generations = itertools.count(1)
        self._requests = itertools.count(1)

    def attach(self, instance_id, identity, connection, *, device_name="", app_name="", ready=True):
        old = self.entries.get(instance_id)
        if old and old.connected and old.identity != identity:
            raise RegistryError("identity_conflict")
        if old and old.connected:
            self._fail(old)
        entry = Entry(
            identity,
            connection,
            next(self._generations),
            self.clock(),
            device_name=device_name,
            app_name=app_name,
            ready=ready,
        )
        self.entries[instance_id] = entry
        return entry.generation

    def _current(self, instance_id, generation, connection):
        item = self.entries.get(instance_id)
        return (
            item
            if item
            and item.connected
            and item.generation == generation
            and item.connection is connection
            else None
        )

    def activate(self, instance_id, generation, connection):
        entry = self._current(instance_id, generation, connection)
        if not entry:
            return False
        entry.ready = True
        return True

    def _fail(self, entry):
        for future, _deadline in entry.pending.values():
            if not future.done():
                future.set_exception(RegistryError("connection_lost"))
        entry.pending.clear()

    def detach(self, instance_id, generation, connection):
        entry = self._current(instance_id, generation, connection)
        if not entry:
            return False
        entry.connected = False
        self._fail(entry)
        return True

    def pong(self, instance_id, generation, connection):
        entry = self._current(instance_id, generation, connection)
        if not entry:
            return False
        if self.clock() - entry.last_pong >= self.offline_after:
            self.detach(instance_id, generation, connection)
            return False
        entry.last_pong = self.clock()
        return True

    def expire(self):
        expired = []
        for name, entry in list(self.entries.items()):
            if entry.connected and self.clock() - entry.last_pong >= self.offline_after:
                self.detach(name, entry.generation, entry.connection)
                expired.append(name)
        return expired

    def _expire_requests(self, entry):
        for request_id, (future, deadline) in list(entry.pending.items()):
            if future.done() or self.clock() >= deadline:
                del entry.pending[request_id]
                if not future.done():
                    future.set_exception(RegistryError("request_timeout"))

    def live(self, instance_id):
        entry = self.entries.get(instance_id)
        if not entry or not entry.online:
            raise RegistryError("target_offline")
        if self.clock() - entry.last_pong >= self.offline_after:
            self.detach(instance_id, entry.generation, entry.connection)
            raise RegistryError("target_offline")
        return entry

    def begin(self, instance_id):
        entry = self.live(instance_id)
        self._expire_requests(entry)
        if len(entry.pending) >= self.max_inflight:
            raise RegistryError("busy")
        request_id = str(next(self._requests))
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        entry.pending[request_id] = (future, self.clock() + self.timeout)
        timer = None

        def expire_request():
            nonlocal timer
            pending = entry.pending.get(request_id)
            if pending and pending[0] is future:
                remaining = pending[1] - self.clock()
                if remaining > 0:
                    timer = loop.call_later(remaining, expire_request)
                    return
                del entry.pending[request_id]
                if not future.done():
                    future.set_exception(RegistryError("request_timeout"))

        timer = loop.call_later(self.timeout, expire_request)

        def cleanup(done):
            if timer:
                timer.cancel()
            if not done.cancelled():
                done.exception()
            pending = entry.pending.get(request_id)
            if pending and pending[0] is done:
                del entry.pending[request_id]

        future.add_done_callback(cleanup)
        return request_id, entry.generation, entry.connection, future

    def resolve(self, instance_id, generation, connection, request_id, value):
        entry = self._current(instance_id, generation, connection)
        if not entry:
            return False
        if self.clock() - entry.last_pong >= self.offline_after:
            self.detach(instance_id, generation, connection)
            return False
        pending = entry.pending.pop(request_id, None)
        if pending is None:
            return False
        future, deadline = pending
        if future.done():
            return False
        if self.clock() >= deadline:
            future.set_exception(RegistryError("request_timeout"))
            return False
        future.set_result(value)
        return True

    async def wait(self, instance_id, generation, connection, request_id, future):
        try:
            entry = self._current(instance_id, generation, connection)
            pending = entry.pending.get(request_id) if entry else None
            if pending and pending[0] is future:
                remaining = pending[1] - self.clock()
                if remaining <= 0:
                    if not future.done():
                        future.cancel()
                    raise RegistryError("request_timeout")
            return await future
        finally:
            entry = self._current(instance_id, generation, connection)
            if entry and entry.pending.get(request_id, (None,))[0] is future:
                del entry.pending[request_id]
