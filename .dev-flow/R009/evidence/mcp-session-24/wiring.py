"""Exploratory bridge to a copied HubMcpSession; not production transport wiring."""
import asyncio
import contextvars
from debug_control_plane.hub.mcp_session import HubMcpSession, SessionError
from debug_control_plane.hub.registry import RegistryError

class Router:
    def __init__(self, *, window=.2, timeout=2, limit=16):
        self.window, self.timeout, self.limit = window, timeout, limit
        self.sessions, self.sends = set(), set()
        self.requests = set()
        self.request_timeout = .06

    def changed(self, instance, event=None):
        for session in tuple(self.sessions):
            if not session.closed and session.instance == instance:
                try:
                    generation = session.hub.registry.live(instance).generation
                except (KeyError, RegistryError):
                    session.notification_dirty = True
                    session.pending = None
                    session.view = None
                    continue
                session.mark_changed((instance, session.epoch, generation))

    async def send(self, callback):
        if len(self.sends) >= self.limit: return False
        task=asyncio.create_task(callback()); self.sends.add(task)
        def done(t):
            self.sends.discard(t)
            if not t.cancelled(): t.exception()
        task.add_done_callback(done)
        try:
            done_tasks, _ = await asyncio.wait({task}, timeout=self.timeout)
            if not done_tasks:
                task.cancel(); return False
            return not task.cancelled() and task.exception() is None
        except asyncio.CancelledError:
            task.cancel(); raise

class SdkNotificationEndpoint:
    """Owner must close this before ending the captured SDK session lifetime."""
    def __init__(self, session):
        self.session = session
        self.closed = False
        self.active = 0

    async def send(self):
        if self.closed:
            raise RuntimeError('sdk_session_closed')
        self.active += 1
        try:
            await self.session.send_tool_list_changed()
        finally:
            self.active -= 1

    def close(self):
        self.closed = True
        return "UNKNOWN" if self.active else "CLOSED"


class IntegratedSession(HubMcpSession):
    def __init__(self, hub, router, notify):
        super().__init__(hub, notify)
        self.router=router; self.pending=None; self.worker=None
        self.notification_dirty=False
        self.view_token=None
        self.view_revision=None
        self._selector_token=contextvars.ContextVar("selector_token", default=None)
        router.sessions.add(self)

    def fail(self):
        self.closed=True; self.notification_dirty=True; self.pending=None
        self.router.sessions.discard(self)
        self.hub.close_session(self)

    async def select_instance(self, instance):
        async with self.lock:
            if self.closed: raise SessionError('session_closed')
            self.hub.registry.live(instance)
            self.instance=instance; self.epoch+=1; self.view=None; self.view_token=None
            self.pending=None; self.notification_dirty=False
            epoch=self.epoch
            try:
                ok=await self.router.send(self.notify)
            except asyncio.CancelledError:
                self.fail(); raise
            if not ok:
                self.fail(); raise SessionError('session_closed')
            return epoch

    async def snapshot(self, expected_epoch=None):
        async with self.lock:
            if self.closed: raise SessionError('session_closed')
            if self.instance is None: raise SessionError('target_not_selected')
            if expected_epoch is not None and (type(expected_epoch) is not int or expected_epoch != self.epoch):
                raise SessionError('binding_changed')
            instance, epoch = self.instance, self.epoch
            generation = self.hub.registry.live(instance).generation
            self.snapshot_sequence += 1
            sequence = self.snapshot_sequence
        revision, capabilities = await self.router.bridge.query(instance, generation)
        result = {'registryRevision': revision, 'capabilities': capabilities,
                  'generation': generation, 'instanceId': instance}
        async with self.lock:
            if self.closed or (self.instance, self.epoch) != (instance, epoch):
                raise SessionError('binding_changed')
            if sequence != self.snapshot_sequence: raise SessionError('snapshot_superseded')
            if (self.hub.registry.live(instance).generation != generation or
                    result.get('generation') != generation or result.get('instanceId') != instance):
                raise SessionError('binding_changed')
            current_revision, _ = self.router.bridge.current(instance)
            if current_revision != revision:
                raise SessionError('snapshot_superseded')
            capabilities=result.get('capabilities')
            if not isinstance(capabilities,list): raise SessionError('invalid_snapshot')
            changed=self.view is not None and self.view != capabilities
            self.view=capabilities
            self.view_token=(instance, epoch, generation)
            self.view_revision=revision
            if changed: self.mark_changed((instance, epoch, generation))
        return result

    def _check_view(self):
        try:
            token=(self.instance,self.epoch,self.hub.registry.live(self.instance).generation)
        except (KeyError,RegistryError):
            raise SessionError('capability_snapshot_required')
        try:
            revision, _ = self.router.bridge.current(self.instance)
        except Exception:
            revision = None
        if self.view is None or self.view_token != token or revision != self.view_revision:
            self.view=None
            self.view_token=None
            raise SessionError('capability_snapshot_required')
        self._selector_token.set(token)

    def _meta_selector(self, name, args):
        self._check_view()
        return super()._meta_selector(name,args)

    def _provider_bindings(self, capabilities, epoch):
        self._check_view()
        return super()._provider_bindings(capabilities,epoch)

    async def _fixed_request(self, instance, generation, fields):
        headers=fields.get('headers', {})
        if not any(k.lower() == 'x-dcp-capability-id' for k in headers):
            return await super()._fixed_request(instance,generation,fields)
        token=self._selector_token.get()
        async with self.lock:
            try:
                current=(self.instance,self.epoch,self.hub.registry.live(instance).generation)
                revision,_=self.router.bridge.current(instance)
            except Exception: raise SessionError('binding_changed')
            if (self.closed or token != current or token != self.view_token or
                    revision != self.view_revision or (instance,generation) != (token[0],token[2])):
                raise SessionError('binding_changed')
            if len(self.router.requests) >= self.router.limit:
                raise SessionError('request_capacity_exhausted')
            registered=self.hub.register_fixed(instance,generation,fields)
            task=registered.task
            self.router.requests.add(task)
            def completed(t):
                self.router.requests.discard(t)
                if not t.cancelled(): t.exception()
            task.add_done_callback(completed)
        try:
            done,_=await asyncio.wait({task},timeout=self.router.request_timeout)
            if not done:
                outcome=registered.cancel()
                if outcome == 'NOT_STARTED': raise SessionError('request_not_started')
                error=SessionError('outcome_unknown')
                error.outcome_unknown=True
                raise error
            return task.result()
        except asyncio.CancelledError:
            registered.cancel()
            raise

    def mark_changed(self, token):
        self.notification_dirty=True; self.pending=token
        if self.worker is None or self.worker.done():
            self.worker=asyncio.create_task(self.run_notifications())

    async def run_notifications(self):
        while self.pending is not None and not self.closed:
            token=self.pending
            await asyncio.sleep(self.router.window)
            async with self.lock:
                if self.closed: return
                if self.pending != token: continue
                instance, epoch, generation=token
                try: current=self.hub.registry.live(instance).generation
                except Exception: current=None
                if (self.instance,self.epoch,current) != token:
                    self.pending=None
                    continue
                self.pending=None
                try: ok=await self.router.send(self.notify)
                except asyncio.CancelledError:
                    self.fail(); raise
                if not ok:
                    self.fail(); return
                self.notification_dirty=self.pending is not None

    async def close(self):
        worker=self.worker
        if worker and not worker.done():
            worker.cancel(); await asyncio.gather(worker,return_exceptions=True)
        await super().close()
        self.router.sessions.discard(self)
