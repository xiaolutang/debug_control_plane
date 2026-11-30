"""Experimental instance revision sync; not connected to product I/O."""
import asyncio
import copy
from enum import Enum

class CloseStatus(Enum):
    CLOSED = "closed"
    PENDING = "pending"

class Unavailable(Exception):
    pass

class CapabilitySync:
    def __init__(self, instance, fetch, on_change, *, max_snapshot_attempts=5):
        if type(max_snapshot_attempts) is not int or max_snapshot_attempts < 1:
            raise ValueError('max_snapshot_attempts must be a positive integer')
        self._max_snapshot_attempts = max_snapshot_attempts
        self.instance = instance
        self._fetch = fetch
        self._on_change = on_change
        self._lock = asyncio.Lock()
        self._generation = None
        self._epoch = 0
        self._task = None
        self._tasks = set()
        self._cancel_requested = set()
        self._max_live_tasks = 2
        self._observed = -1
        self._event_watermark = -1
        self._committed = -1
        self._view = None
        self._valid = False
        self._closed = False
        self._fetch_seq = 0
        self._committed_fetch_seq = 0

    async def connect(self, generation):
        async with self._lock:
            if self._closed: raise Unavailable('closed')
            if self._task and not self._task.done(): self._cancel_once(self._task)
            self._epoch += 1
            self._generation = generation
            self._task = None
            self._observed = self._event_watermark = self._committed = -1
            self._view = None
            self._valid = False

    async def disconnect(self, generation):
        async with self._lock:
            if self._generation != generation: return
            self._epoch += 1
            self._generation = None
            if self._task and not self._task.done(): self._cancel_once(self._task)
            self._task = None
            self._valid = False

    def _cancel_once(self, task):
        if not task.done() and task not in self._cancel_requested:
            self._cancel_requested.add(task)
            task.cancel()

    def _forget_task(self, task):
        self._tasks.discard(task)
        self._cancel_requested.discard(task)

    def _start_locked(self):
        if self._task is None or self._task.done():
            if sum(not task.done() for task in self._tasks) >= self._max_live_tasks:
                raise Unavailable('previous cleanup pending')
            task = asyncio.create_task(self._run(self._epoch, self._generation))
            self._task = task
            self._tasks.add(task)
            task.add_done_callback(self._forget_task)
        return self._task

    async def observe(self, instance, generation, revision):
        async with self._lock:
            if self._closed or instance != self.instance or generation != self._generation or generation is None:
                return
            if revision <= self._event_watermark:
                if not self._valid: self._start_locked()
                return
            self._observed = max(self._observed, revision)
            self._valid = False
            # Notification must not wait for refresh capacity, and a failed sink
            # must not prevent attempting a snapshot or advance the watermark.
            notification_error = None
            try:
                self._on_change(revision)
            except Exception as error:
                notification_error = error
            else:
                self._event_watermark = revision
            try:
                self._start_locked()
            except Unavailable:
                if notification_error is not None: raise notification_error
                raise
            if notification_error is not None: raise notification_error

    async def _run(self, epoch, generation):
        for attempt in range(self._max_snapshot_attempts):
            async with self._lock:
                if self._epoch != epoch or self._generation != generation or self._closed: return False
                self._fetch_seq += 1
                fetch_seq = self._fetch_seq
            try:
                revision, view = await self._fetch(self.instance, generation)
            except (asyncio.CancelledError, Exception):
                async with self._lock:
                    if self._epoch == epoch: self._valid = False
                return False
            async with self._lock:
                if self._epoch != epoch or self._generation != generation or self._closed: return False
                if revision >= max(self._observed, self._committed):
                    try:
                        detached = copy.deepcopy(view)
                    except Exception:
                        self._valid = False
                        return False
                    self._committed = revision
                    self._committed_fetch_seq = fetch_seq
                    self._view = detached
                    self._valid = True
                    return True
                self._valid = False
            if attempt + 1 == self._max_snapshot_attempts: return False
            # Always yield and bound retry pressure even if the source returns synchronously.
            try:
                await asyncio.sleep(.01)
            except asyncio.CancelledError:
                return False

    async def refresh(self):
        async with self._lock:
            if self._closed or self._generation is None: raise Unavailable('offline')
            epoch = self._epoch
            minimum_fetch_seq = self._fetch_seq + 1
            task = self._start_locked()
        while True:
            ok = await asyncio.shield(task)
            async with self._lock:
                if self._epoch != epoch or not ok: raise Unavailable('not synchronized')
                if self._valid and self._committed_fetch_seq >= minimum_fetch_seq:
                    return self._committed, self._copy_out()
                task = self._start_locked()

    def _copy_out(self):
        try:
            return copy.deepcopy(self._view)
        except Exception as error:
            self._valid = False
            raise Unavailable('snapshot copy failed') from error

    def current(self):
        if not self._valid or self._generation is None or self._closed: raise Unavailable('not synchronized')
        return self._committed, self._copy_out()

    async def wait_idle(self):
        task = self._task
        if task: await asyncio.shield(task)

    async def acknowledge_notification(self, instance, generation, revision):
        async with self._lock:
            if not self._closed and instance == self.instance and generation == self._generation:
                self._event_watermark = max(self._event_watermark, revision)

    async def wait_for_capacity(self):
        while True:
            async with self._lock:
                if self._closed or self._generation is None:
                    raise Unavailable('offline')
                tasks = [task for task in self._tasks if not task.done()]
                if len(tasks) < self._max_live_tasks:
                    return
            # Do not cancel stale work merely because this waiter is cancelled.
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)

    async def close(self, timeout=.1):
        if timeout < 0: raise ValueError('timeout must be nonnegative')
        async with self._lock:
            if not self._closed:
                self._closed = True
                self._epoch += 1
                self._generation = None
                self._valid = False
            tasks = [task for task in self._tasks if not task.done()]
            for task in tasks: self._cancel_once(task)
        if not tasks: return CloseStatus.CLOSED
        _, pending = await asyncio.wait(tasks, timeout=timeout)
        return CloseStatus.PENDING if pending else CloseStatus.CLOSED
