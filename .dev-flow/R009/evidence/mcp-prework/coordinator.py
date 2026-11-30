"""Isolated in-process model, not an MCP SDK integration."""
import asyncio


class SessionError(Exception):
    pass


class Router:
    def __init__(self):
        self.sessions = set()
        self.views = {}
        self.send_limit = 16
        self._sends = set()

    @property
    def outstanding_count(self):
        return len(self._sends)

    def start_send(self, send):
        if len(self._sends) >= self.send_limit:
            return None
        task = asyncio.create_task(send())
        self._sends.add(task)

        def done(t):
            self._sends.discard(t)
            if not t.cancelled():
                t.exception()
        task.add_done_callback(done)
        return task

    def changed(self, instance, event=None):
        # Matches the bridge on_change(instance, event) callback shape.
        for session in tuple(self.sessions):
            if not session.closed and session.instance == instance:
                session.mark_changed(instance, session.epoch)


class Session:
    def __init__(self, router, send, *, window=.2, timeout=2):
        self.router, self.send = router, send
        self.window, self.timeout = window, timeout
        self.lock = asyncio.Lock()
        self.instance = None
        self.epoch = 0
        self.closed = False
        self.dirty = False
        self.pending = None
        self.worker = None
        router.sessions.add(self)

    @property
    def pending_count(self):
        return int(self.pending is not None)

    async def bind(self, instance):
        async with self.lock:
            if self.closed:
                raise SessionError('session_closed')
            self.instance = instance
            self.epoch += 1
            self.pending = None
            self.dirty = False
            return self.epoch

    def mark_changed(self, instance, epoch):
        self.dirty = True
        self.pending = (instance, epoch)
        if self.worker is None or self.worker.done():
            self.worker = asyncio.create_task(self._work())

    async def _work(self):
        while self.pending is not None and not self.closed:
            token = self.pending
            await asyncio.sleep(self.window)
            async with self.lock:
                if self.pending != token or token != (self.instance, self.epoch):
                    continue
                self.pending = None
                task = self.router.start_send(self.send)
                if task is None:
                    self._fail()
                    return
                try:
                    done, _ = await asyncio.wait({task}, timeout=self.timeout)
                    if not done:
                        task.cancel()
                        self._fail()
                        return
                    if task.cancelled() or task.exception() is not None:
                        self._fail()
                        return
                except asyncio.CancelledError:
                    task.cancel()
                    self._fail()
                    raise
                self.dirty = self.pending is not None

    def _fail(self):
        self.dirty = True
        self.closed = True
        self.pending = None
        self.router.sessions.discard(self)

    async def list_tools(self):
        async with self.lock:
            if self.closed:
                raise SessionError('session_closed')
            if self.instance is None:
                raise SessionError('target_not_selected')
            return dict(self.router.views.get(self.instance, {}))

    async def invoke(self, name, revision, epoch):
        async with self.lock:
            if self.closed:
                raise SessionError('session_closed')
            if self.instance is None:
                raise SessionError('target_not_selected')
            if epoch != self.epoch:
                raise SessionError('binding_changed')
            if self.router.views.get(self.instance, {}).get(name) != revision:
                raise SessionError('page_capability_gone')
            return 'ok'

    async def close(self):
        self.closed = True
        self.router.sessions.discard(self)
        if self.worker and not self.worker.done():
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
