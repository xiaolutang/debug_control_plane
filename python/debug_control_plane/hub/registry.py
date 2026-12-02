"""Experimental R008 registry; single asyncio event loop, not a transport.

Instance catalog keyed by instance_id: global generation assignment with
stale-generation isolation, pong-driven liveness on an injectable clock, and
bounded in-flight request bookkeeping. RegistryError codes are the closed set
{identity_conflict, target_offline, connection_lost, request_timeout, busy};
only connection_lost and request_timeout set outcome_unknown (the request may
have reached the app, so callers must not replay blindly).

R009 adds the per-instance capability synchronizer: CapabilitySync carries the
design §4 six-tuple (generation, committedRevision, observedRevision, view,
valid) per instance per generation, with an independent event watermark that
only event signals advance. Snapshots commit under the >= observed and >=
committed barrier with a generation+connection recheck; too-low results are
dropped and re-fetched, failed refreshes mark the view explicitly unavailable,
and a new generation rebuilds from zero (appendix I.2/H.2 semantics).
"""

import asyncio
import itertools
import time
from dataclasses import dataclass, field

from .protocol import MAX_SAFE_INTEGER


class RegistryError(Exception):
    def __init__(self, code):
        self.code = code
        self.outcome_unknown = code in ("connection_lost", "request_timeout")
        super().__init__(code)


class SyncError(Exception):
    """Capability-sync failure; closed codes {unavailable, stale_generation,
    binding_changed, inconsistent_snapshot} — additive to RegistryError so the
    R008 consumer surface stays untouched."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _check_revision(value):
    # Defensive only: the BF002 codec already guarantees the appendix I.2 range
    # at decode time. Strict ``type`` check keeps bool out (house discipline).
    if type(value) is not int or not 0 <= value <= MAX_SAFE_INTEGER:
        raise ValueError("invalid registryRevision")
    return value


@dataclass
class CapabilitySync:
    """Per-instance, per-generation capability sync state (design §4 six-tuple).

    ``observed_revision`` and ``event_watermark`` advance only from event
    signals (the watermark starts at -1 so a first revision-0 signal still
    counts); ``committed_revision`` advances only through snapshot commits.
    The two tracks stay independently monotonic: a commit never advances or
    clears the event watermark or the pending notification signal, and events
    never roll a committed snapshot back.
    """

    generation: int
    observed_revision: int = 0
    event_watermark: int = -1
    committed_revision: int = 0
    view: object = None
    valid: bool = False
    notification_pending: bool = False
    refresh_inflight: bool = False
    refresh_requested: bool = False
    refresh_ticket: int = 0
    on_refresh: object = None

    def __post_init__(self):
        # A new generation always starts one full re-fetch by itself.
        self._demand_refresh()

    def apply_event(self, revision):
        """Absorb a capabilitiesChanged invalidation signal (appendix I.2)."""
        _check_revision(revision)
        if revision <= self.event_watermark:
            return "duplicate"
        self.event_watermark = revision
        if revision > self.observed_revision:
            self.observed_revision = revision
        self.notification_pending = True
        self._demand_refresh()
        return "applied"

    def _demand_refresh(self):
        if self.refresh_inflight:
            self.refresh_requested = True
            return False
        self.refresh_inflight = True
        self.refresh_requested = False
        self.refresh_ticket += 1
        if self.on_refresh is not None:
            self.on_refresh()
        return True

    def apply_snapshot(self, revision, capabilities):
        """Barrier-commit a snapshotResult: >= observed and >= committed, else
        drop the result and re-arm a single-flight re-fetch."""
        _check_revision(revision)
        self.refresh_inflight = False
        requested = self.refresh_requested
        self.refresh_requested = False
        if revision < self.observed_revision or revision < self.committed_revision:
            self._demand_refresh()
            return "dropped"
        self.committed_revision = revision
        self.view = capabilities
        self.valid = True
        if requested:
            self._demand_refresh()
        return "committed"

    def fail(self):
        """Mark the refresh failed: explicitly unavailable, no automatic retry."""
        self.valid = False
        self.refresh_inflight = False
        self.refresh_requested = False

    def clear_notification(self):
        """BF008 consumption point: only the notification queue clears this."""
        self.notification_pending = False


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
    sync: object = None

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
        generation = next(self._generations)
        entry = Entry(
            identity,
            connection,
            generation,
            self.clock(),
            device_name=device_name,
            app_name=app_name,
            ready=ready,
            sync=CapabilitySync(generation=generation),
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

    # R009 capability sync surface: routed through the same single-loop
    # critical sections as the R008 bookkeeping above (no await between the
    # generation/connection recheck and the state transition; wire sends stay
    # outside and belong to the BF012 routing layer).

    def sync_state(self, instance_id):
        """The current generation's CapabilitySync, or None once detached."""
        entry = self.entries.get(instance_id)
        return entry.sync if entry and entry.connected else None

    def sync_event(self, instance_id, generation, connection, revision):
        """Route a capabilitiesChanged signal; closed outcomes
        {applied, duplicate, stale} — stale signals never write into a
        newer generation."""
        entry = self._current(instance_id, generation, connection)
        if not entry:
            return "stale"
        return entry.sync.apply_event(revision)

    def sync_snapshot(self, instance_id, generation, connection, revision, capabilities):
        """Commit a snapshotResult through the barrier; closed outcomes
        {committed, dropped, stale} — a drop always re-arms a re-fetch."""
        entry = self._current(instance_id, generation, connection)
        if not entry:
            return "stale"
        return entry.sync.apply_snapshot(revision, capabilities)

    def sync_fail(self, instance_id, generation, connection):
        """Report a failed refresh: the view becomes explicitly unavailable."""
        entry = self._current(instance_id, generation, connection)
        if not entry:
            return False
        entry.sync.fail()
        return True

    def sync_read(self, instance_id, *, epoch_check=None):
        """Read the verified committed view; fails explicitly rather than
        serving a stale cache (appendix H.2)."""
        entry = self.entries.get(instance_id)
        if not entry or not entry.connected:
            raise RegistryError("target_offline")
        if not entry.sync.valid:
            raise SyncError("unavailable")
        if epoch_check is not None and not epoch_check():
            raise SyncError("binding_changed")
        return entry.sync.committed_revision, entry.sync.view

    def sync_query_commit(
        self, instance_id, generation, connection, revision, capabilities, *, epoch_check=None
    ):
        """Active-query commit: recheck generation and the injected binding
        epoch guard before the barrier, and only then return the verified
        view — a rejected query never returns an older one."""
        entry = self._current(instance_id, generation, connection)
        if not entry:
            raise SyncError("stale_generation")
        if epoch_check is not None and not epoch_check():
            raise SyncError("binding_changed")
        if entry.sync.apply_snapshot(revision, capabilities) != "committed":
            raise SyncError("inconsistent_snapshot")
        return entry.sync.committed_revision, entry.sync.view
