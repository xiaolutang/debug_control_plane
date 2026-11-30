"""Experimental instance revision sync; not connected to product I/O."""
import asyncio

class Unavailable(Exception):
    pass

class CapabilitySync:
    def __init__(self, instance, fetch, on_change):
        self.instance = instance
        self._fetch = fetch
        self._on_change = on_change
        self._lock = asyncio.Lock()
        self._generation = None
        self._epoch = 0
        self._task = None
        self._tasks = set()
        self._observed = -1
        self._event_watermark = -1
        self._committed = -1
        self._view = None
        self._valid = False
        self._closed = False

    async def connect(self, generation):
        async with self._lock:
            if self._closed: raise Unavailable('closed')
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
            self._task = None
            self._valid = False

    def _start_locked(self):
        if self._task is None or self._task.done():
            task = asyncio.create_task(self._run(self._epoch, self._generation))
            self._task = task
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        return self._task

    async def observe(self, instance, generation, revision):
        async with self._lock:
            if self._closed or instance != self.instance or generation != self._generation or generation is None:
                return
            if revision <= self._event_watermark:
                if not self._valid: self._start_locked()
                return
            self._event_watermark = revision
            self._observed = max(self._observed, revision)
            self._valid = False
            self._on_change(revision)
            self._start_locked()

    async def _run(self, epoch, generation):
        while True:
            try:
                revision, view = await self._fetch(self.instance, generation)
            except asyncio.CancelledError:
                raise
            except Exception:
                async with self._lock:
                    if self._epoch == epoch: self._valid = False
                return
            async with self._lock:
                if self._epoch != epoch or self._generation != generation or self._closed: return
                if revision < max(self._observed, self._committed):
                    self._valid = False
                    continue
                self._committed = revision
                self._view = view
                self._valid = True
                return

    async def refresh(self):
        async with self._lock:
            if self._closed or self._generation is None: raise Unavailable('offline')
            epoch = self._epoch
            task = self._start_locked()
        await asyncio.shield(task)
        async with self._lock:
            if self._epoch != epoch or not self._valid: raise Unavailable('not synchronized')
            return self._committed, self._view

    def current(self):
        if not self._valid or self._generation is None or self._closed: raise Unavailable('not synchronized')
        return self._committed, self._view

    async def wait_idle(self):
        task = self._task
        if task: await asyncio.shield(task)

    async def close(self):
        async with self._lock:
            self._closed = True
            self._epoch += 1
            self._generation = None
            self._valid = False
            tasks = list(self._tasks)
        for task in tasks: task.cancel()
        if tasks: await asyncio.gather(*tasks, return_exceptions=True)
