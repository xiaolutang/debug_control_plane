"""Isolated bridge experiment: explicit binding hooks, not integrated into HubServer."""
import asyncio
from dataclasses import dataclass
from debug_control_plane.hub.registry import RegistryError
from sync import CapabilitySync, Unavailable, CloseStatus

@dataclass
class _Binding:
    generation: int
    connection: object
    sync: CapabilitySync

@dataclass(frozen=True)
class ReconnectHint:
    generation: int

@dataclass(frozen=True)
class NotificationStatus:
    status: str
    generation: int = None
    attempts: int = 0
    error: str = None

class HubSyncBridge:
    def __init__(self, hub, on_change):
        self.hub = hub
        self.on_change = on_change
        self.on_delivery_failure = lambda instance, generation, error: None
        self._notification_status = {}
        self._recovery_required = {}
        self._notification_retries = {}
        self._bindings = {}
        self._closing = set()
        self._instance_locks = {}
        self._warmups = {}
        self._pending_reconnect = {}
        self._pending_change = {}
        self._delivered_change = {}
        self._lock = asyncio.Lock()
        self._closed = False

    def _live(self, instance, generation, connection=None):
        if type(generation) is not int or generation < 1:
            raise Unavailable('invalid_generation')
        try:
            entry = self.hub.registry.live(instance)
        except RegistryError as error:
            raise Unavailable(error.code) from error
        if entry.generation != generation or (connection is not None and entry.connection is not connection):
            raise Unavailable('generation_changed')
        return entry

    async def _fetch(self, instance, generation):
        try:
            result = await self.hub.request_fixed(instance, generation, {'type': 'snapshot'})
        except (RegistryError, ValueError) as error:
            raise Unavailable('snapshot_failed') from error
        self._live(instance, generation)
        return result['registryRevision'], result['capabilities']

    def _notify(self, instance, revision):
        state = self._bindings.get(instance)
        if state is None: raise Unavailable('not_bound')
        self._live(instance, state.generation, state.connection)
        status=self.notification_status(instance)
        if self._recovery_required.get(instance) is state or (status.status == 'failed' and status.generation == state.generation):
            # CapabilitySync records the observed revision and schedules a
            # refresh, but must not mark this notification as delivered.
            raise Unavailable('notification_delivery_failed')
        delivered=self._delivered_change.get(instance)
        if delivered and delivered[0] is state and revision <= delivered[1]: return
        old=self._pending_change.get(instance)
        maximum=max(old[1],revision) if old and old[0] is state else revision
        self._pending_change[instance]=(state,maximum)
        retry=self._notification_retries.get(instance)
        if retry and not retry.done():
            return
        self._deliver_or_schedule(instance,state)

    def _drop_warmup(self, instance):
        task=self._warmups.pop(instance,None)
        if task and not task.done(): task.cancel()

    def _prewarm(self, instance, state):
        async def run():
            try:
                while self._bindings.get(instance) is state and not self._closed:
                    try:
                        await state.sync.refresh()
                        return
                    except Unavailable as error:
                        if str(error) != 'previous cleanup pending': return
                        await state.sync.wait_for_capacity()
            except (Unavailable, asyncio.CancelledError):
                pass
        task=asyncio.create_task(run())
        self._warmups[instance]=task
        def finished(done):
            if self._warmups.get(instance) is done: self._warmups.pop(instance,None)
            if not done.cancelled(): done.exception()
        task.add_done_callback(finished)

    def notification_status(self, instance):
        return self._notification_status.get(instance,NotificationStatus('none'))

    def _cancel_notification_retry(self, instance):
        task=self._notification_retries.pop(instance,None)
        if task and task is not asyncio.current_task() and not task.done(): task.cancel()

    def _has_pending(self, instance, state):
        change=self._pending_change.get(instance)
        return self._pending_reconnect.get(instance) is state or (change is not None and change[0] is state)

    def _send_next(self, instance, state):
        if self._bindings.get(instance) is not state: return None
        self._live(instance,state.generation,state.connection)
        if self._pending_reconnect.get(instance) is state:
            event=ReconnectHint(state.generation)
        else:
            pending=self._pending_change.get(instance)
            if not pending or pending[0] is not state: return None
            event=pending[1]
        previous=self.notification_status(instance)
        attempts=previous.attempts+1 if previous.generation==state.generation and previous.status=='pending' else 1
        try:
            self.on_change(instance,event)
        except Exception as error:
            self._notification_status[instance]=NotificationStatus('pending',state.generation,attempts,str(error))
            raise
        if isinstance(event,ReconnectHint):
            if self._recovery_required.get(instance) is state: self._recovery_required.pop(instance,None)
            if self._pending_reconnect.get(instance) is state: self._pending_reconnect.pop(instance,None)
        else:
            previous_delivery=self._delivered_change.get(instance)
            last=previous_delivery[1] if previous_delivery and previous_delivery[0] is state else -1
            self._delivered_change[instance]=(state,max(last,event))
            if self._pending_change.get(instance)==(state,event):
                self._pending_change.pop(instance,None)
        self._notification_status[instance]=NotificationStatus(
            'pending' if self._has_pending(instance,state) else 'delivered',state.generation,attempts)
        return event

    def _schedule_notification_retry(self, instance, state):
        previous=self._notification_retries.get(instance)
        if previous and not previous.done(): return
        async def run():
            try:
                for delay in (.01,.02,.04):
                    await asyncio.sleep(delay)
                    async with self._instance_locks[instance]:
                        if self._closed or self._bindings.get(instance) is not state or not self._has_pending(instance,state):
                            return
                        try:
                            self._live(instance,state.generation,state.connection)
                        except Unavailable:
                            self._pending_reconnect.pop(instance,None)
                            self._pending_change.pop(instance,None)
                            self._notification_status[instance]=NotificationStatus('offline',state.generation)
                            return
                        try:
                            while self._has_pending(instance,state):
                                event=self._send_next(instance,state)
                                if isinstance(event,int):
                                    await state.sync.acknowledge_notification(instance,state.generation,event)
                        except Exception:
                            continue
                        return
                async with self._instance_locks[instance]:
                    if self._closed or self._bindings.get(instance) is not state or not self._has_pending(instance,state):
                        return
                    status=self.notification_status(instance)
                    self._pending_reconnect.pop(instance,None)
                    self._pending_change.pop(instance,None)
                    self._notification_status[instance]=NotificationStatus('failed',state.generation,status.attempts,status.error)
                    self._recovery_required[instance]=state
                    try:
                        self.on_delivery_failure(instance,state.generation,RuntimeError(status.error))
                    except Exception:
                        # The failure remains visible and the instance stays unavailable.
                        pass
            except asyncio.CancelledError:
                pass
        task=asyncio.create_task(run())
        self._notification_retries[instance]=task
        def finished(done):
            if self._notification_retries.get(instance) is done: self._notification_retries.pop(instance,None)
            if not done.cancelled(): done.exception()
        task.add_done_callback(finished)

    def _deliver_or_schedule(self, instance, state):
        delivered=[]
        try:
            while self._has_pending(instance,state):
                event=self._send_next(instance,state)
                if type(event) is int: delivered.append(event)
        except Exception:
            self._schedule_notification_retry(instance,state)
            raise
        self._cancel_notification_retry(instance)
        return delivered

    async def bind(self, instance, generation):
        # Lock only this instance: a blocked old generation cannot stall other apps.
        instance_lock=self._instance_locks.setdefault(instance,asyncio.Lock())
        async with instance_lock:
            if self._closed: raise Unavailable('closed')
            entry=self._live(instance,generation)
            old=self._bindings.get(instance)
            if old and old.generation == generation and old.connection is entry.connection:
                if self.notification_status(instance).status == 'failed':
                    self._notification_status.pop(instance,None)
                    self._pending_reconnect[instance]=old
                delivered=self._deliver_or_schedule(instance,old)
                for revision in delivered:
                    await old.sync.acknowledge_notification(instance,generation,revision)
                if self._closed or self._bindings.get(instance) is not old: raise Unavailable('binding_changed')
                self._live(instance,generation,old.connection)
                return
            sync=old.sync if old else CapabilitySync(instance, self._fetch, lambda revision:self._notify(instance,revision))
            if old:
                self._drop_warmup(instance)
                self._cancel_notification_retry(instance)
            await sync.connect(generation)
            try:
                if self._closed: raise Unavailable('closed')
                self._live(instance,generation,entry.connection)
            except Unavailable:
                if old is None: await sync.close()
                raise
            state=_Binding(generation,entry.connection,sync)
            self._bindings[instance]=state
            self._pending_reconnect.pop(instance,None)
            self._pending_change.pop(instance,None)
            self._delivered_change.pop(instance,None)
            self._recovery_required.pop(instance,None)
            self._notification_status.pop(instance,None)
            if old:
                self._pending_reconnect[instance]=state
                self._prewarm(instance,state)
                self._deliver_or_schedule(instance,state)

    def _bound(self, instance, generation=None, *, allow_failed=False):
        if generation is not None and (type(generation) is not int or generation < 1):
            raise Unavailable('invalid_generation')
        state=self._bindings.get(instance)
        if self._closed or state is None or (generation is not None and state.generation != generation):
            raise Unavailable('not_bound')
        self._live(instance,state.generation,state.connection)
        status=self.notification_status(instance)
        if not allow_failed and (self._recovery_required.get(instance) is state or (status.status == 'failed' and status.generation == state.generation)):
            raise Unavailable('notification_delivery_failed')
        return state

    async def change(self, instance, generation, revision):
        try: state=self._bound(instance,generation,allow_failed=True)
        except Unavailable: return
        if type(revision) is not int or not 0 <= revision <= 9007199254740991:
            raise ValueError('invalid_revision')
        try:
            await state.sync.observe(instance,generation,revision)
        except Unavailable:
            # Stale changes are dropped. A failed notification retains observed
            # revision but is not delivered to the failed consumer.
            try: current=self._bound(instance,generation,allow_failed=True)
            except Unavailable: return
            if current is not state: return
            if self._recovery_required.get(instance) is state or self.notification_status(instance).status == 'failed': return
            raise

    async def query(self, instance, generation):
        state=self._bound(instance,generation)
        value=await state.sync.refresh()
        if self._bound(instance,generation) is not state: raise Unavailable('binding_changed')
        return value

    def current(self, instance):
        return self._bound(instance).sync.current()

    async def wait_idle(self, instance):
        await self._bound(instance).sync.wait_idle()

    async def close(self):
        async with self._lock:
            self._closed=True
            self._closing.update(state.sync for state in self._bindings.values())
            self._bindings.clear()
            self._pending_reconnect.clear()
            self._pending_change.clear()
            self._delivered_change.clear()
            self._recovery_required.clear()
            notifications=list(self._notification_retries.values())
            self._notification_retries.clear()
            for task in notifications: task.cancel()
            warmups=list(self._warmups.values())
            self._warmups.clear()
            for task in warmups: task.cancel()
            pending=list(self._closing)
        if notifications: await asyncio.gather(*notifications,return_exceptions=True)
        if warmups: await asyncio.gather(*warmups,return_exceptions=True)
        results=await asyncio.gather(*(sync.close() for sync in pending))
        async with self._lock:
            for sync,result in zip(pending,results):
                if result is CloseStatus.CLOSED: self._closing.discard(sync)
            return CloseStatus.PENDING if self._closing else CloseStatus.CLOSED
