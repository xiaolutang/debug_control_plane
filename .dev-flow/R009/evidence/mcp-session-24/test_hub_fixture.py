import asyncio
import json
import types
import unittest

from bridge import HubSyncBridge
from sync import Unavailable
from debug_control_plane.hub.server import HubServer

INSTANCE_A='a'*32
INSTANCE_B='b'*32
STOP=object()

class InProcessApp:
    def __init__(self):
        self.request=types.SimpleNamespace(path='/app')
        self.to_hub=asyncio.Queue()
        self.from_hub=asyncio.Queue()
        self.closed=False
    async def recv(self): return await self.to_hub.get()
    async def send(self, raw): await self.from_hub.put(json.loads(raw))
    def __aiter__(self): return self
    async def __anext__(self):
        raw=await self.to_hub.get()
        if raw is STOP: raise StopAsyncIteration
        return raw
    async def close(self, **_):
        if not self.closed:
            self.closed=True
            await self.to_hub.put(STOP)
    async def hello(self, instance):
        await self.to_hub.put(json.dumps({'type':'hello','hubProtocol':1,'instanceId':instance,'deviceId':'device','deviceName':'Device','appId':'app','appName':'App'}))
    async def next_sent(self): return await asyncio.wait_for(self.from_hub.get(),1)
    async def reply(self,request,revision,ids):
        frame={'type':'snapshotResult','hubProtocol':1,'instanceId':request['instanceId'],'generation':request['generation'],'requestId':request['requestId'],'registryRevision':revision,'capabilities':[{'id':x,'scope':'app','scopeRevision':1,'resources':[],'commands':[]} for x in ids]}
        await self.to_hub.put(json.dumps(frame))

class Integration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hub=HubServer(ping_interval=3600,pong_timeout=7200)
        self.events=[]
        self.bridge=HubSyncBridge(self.hub,lambda instance,revision:self.events.append((instance,revision)))
        self.tasks=[]; self.sockets=[]
    async def asyncTearDown(self):
        await self.bridge.close()
        for sock in self.sockets: await sock.close()
        await asyncio.gather(*self.tasks,return_exceptions=True)
    async def app(self, instance):
        sock=InProcessApp(); self.sockets.append(sock)
        await sock.hello(instance)
        task=asyncio.create_task(self.hub.handle(sock)); self.tasks.append(task)
        welcome=await sock.next_sent(); self.assertEqual('welcome',welcome['type'])
        await asyncio.sleep(0)
        return sock,welcome['generation']
    async def test_real_server_snapshot_path_through_handle_and_registry(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        query=asyncio.create_task(self.bridge.query(INSTANCE_A,g))
        req=await sock.next_sent(); self.assertEqual(('snapshot',g),(req['type'],req['generation']))
        await sock.reply(req,5,['one'])
        revision,caps=await query
        self.assertEqual((5,['one']),(revision,[c['id'] for c in caps]))
        self.assertEqual({},self.hub.registry.entries[INSTANCE_A].pending)
    async def test_change_7_discards_inflight_6_and_notifies_before_refresh(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        query=asyncio.create_task(self.bridge.query(INSTANCE_A,g)); req=await sock.next_sent(); await sock.reply(req,5,['old']); await query
        await self.bridge.change(INSTANCE_A,g,7)
        self.assertEqual([(INSTANCE_A,7)],self.events)
        low=await sock.next_sent(); await sock.reply(low,6,['stale'])
        newer=await sock.next_sent(); await sock.reply(newer,7,['fresh'])
        await self.bridge.wait_idle(INSTANCE_A)
        self.assertEqual((7,['fresh']),(self.bridge.current(INSTANCE_A)[0],[v['id'] for v in self.bridge.current(INSTANCE_A)[1]]))
    async def test_real_handle_disconnect_fails_pending_snapshot(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        query=asyncio.create_task(self.bridge.query(INSTANCE_A,g)); await sock.next_sent()
        await sock.close(); await asyncio.wait_for(self.tasks[-1],1)
        with self.assertRaises(Unavailable): await query
        with self.assertRaises(Unavailable): self.bridge.current(INSTANCE_A)
        self.assertFalse(self.hub.registry.entries[INSTANCE_A].online)
    async def test_replaced_connection_cannot_publish_old_view_or_event(self):
        first,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        old=asyncio.create_task(self.bridge.query(INSTANCE_A,g1)); req=await first.next_sent()
        second,g2=await self.app(INSTANCE_A)
        self.assertNotEqual(g1,g2)
        with self.assertRaises(Unavailable): self.bridge.current(INSTANCE_A)
        await self.bridge.bind(INSTANCE_A,g2)
        await first.reply(req,99,['old'])
        with self.assertRaises(Unavailable): await old
        await self.bridge.change(INSTANCE_A,g1,100)
        self.assertEqual(1,len(self.events))
        self.assertEqual(g2,self.events[0][1].generation)
        req2=await second.next_sent(); await second.reply(req2,1,['new'])
        await self.bridge.wait_idle(INSTANCE_A)
        new=asyncio.create_task(self.bridge.query(INSTANCE_A,g2))
        req3=await second.next_sent(); await second.reply(req3,1,['new'])
        self.assertEqual((1,['new']),(lambda x:(x[0],[c['id'] for c in x[1]]))(await new))
    async def test_two_real_registry_instances_are_isolated(self):
        a,ga=await self.app(INSTANCE_A); b,gb=await self.app(INSTANCE_B)
        await self.bridge.bind(INSTANCE_A,ga); await self.bridge.bind(INSTANCE_B,gb)
        qa=asyncio.create_task(self.bridge.query(INSTANCE_A,ga)); qb=asyncio.create_task(self.bridge.query(INSTANCE_B,gb))
        ra=await a.next_sent(); rb=await b.next_sent()
        await a.reply(ra,1,['a']); await b.reply(rb,2,['b']); await asyncio.gather(qa,qb)
        await self.bridge.change(INSTANCE_A,ga,3)
        self.assertEqual([(INSTANCE_A,3)],self.events)
        self.assertEqual('b',self.bridge.current(INSTANCE_B)[1][0]['id'])
        ra=await a.next_sent(); await a.reply(ra,3,['aa']); await self.bridge.wait_idle(INSTANCE_A)
        self.assertEqual('aa',self.bridge.current(INSTANCE_A)[1][0]['id'])
    async def test_replaced_connection_during_change_wait_never_notifies_old(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        old_sync=self.bridge._bindings[INSTANCE_A].sync
        await old_sync._lock.acquire()
        try:
            change=asyncio.create_task(self.bridge.change(INSTANCE_A,g1,7)); await asyncio.sleep(0)
            _,g2=await self.app(INSTANCE_A)
            self.assertNotEqual(g1,g2)
        finally:
            old_sync._lock.release()
        await change
        self.assertEqual([],self.events)
    async def test_close_retries_do_not_claim_done_while_fetch_resists_cancel(self):
        _,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        entered=asyncio.Event(); release=asyncio.Event()
        async def resistant(instance,generation,fields):
            entered.set()
            try: await release.wait()
            except asyncio.CancelledError: await release.wait()
            return {'registryRevision':1,'capabilities':[]}
        self.hub.request_fixed=resistant
        query=asyncio.create_task(self.bridge.query(INSTANCE_A,g))
        await entered.wait()
        try:
            from sync import CloseStatus
            self.assertEqual(CloseStatus.PENDING,await self.bridge.close())
            self.assertEqual(CloseStatus.PENDING,await self.bridge.close())
            release.set()
            with self.assertRaises(Unavailable): await query
            self.assertEqual(CloseStatus.CLOSED,await self.bridge.close())
        finally:
            release.set()
    async def test_invalid_generation_response_closes_connection_and_invalidates_view(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        query=asyncio.create_task(self.bridge.query(INSTANCE_A,g)); req=await sock.next_sent()
        req['generation']=g+1
        await sock.reply(req,1,['wrong'])
        await asyncio.wait_for(self.tasks[-1],1)
        with self.assertRaises(Unavailable): await query
        self.assertFalse(self.hub.registry.entries[INSTANCE_A].online)
        self.assertTrue(sock.closed)
        self.assertFalse(self.hub.expected)
    async def test_unknown_request_id_is_ignored_until_matching_snapshot(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        query=asyncio.create_task(self.bridge.query(INSTANCE_A,g)); req=await sock.next_sent()
        other=dict(req,requestId='unknown')
        await sock.reply(other,100,['wrong'])
        await asyncio.sleep(0)
        self.assertFalse(query.done())
        await sock.reply(req,1,['correct'])
        result=await query
        self.assertEqual((1,'correct'),(result[0],result[1][0]['id']))
    async def test_reconnect_prewarms_and_notifies_without_an_ai_query(self):
        old,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        initial=asyncio.create_task(self.bridge.query(INSTANCE_A,g1))
        request=await old.next_sent(); await old.reply(request,1,['old']); await initial
        fresh,g2=await self.app(INSTANCE_A)
        await self.bridge.bind(INSTANCE_A,g2)
        self.assertEqual(1,len(self.events))
        self.assertEqual(INSTANCE_A,self.events[0][0])
        self.assertEqual(g2,self.events[0][1].generation)
        request=await fresh.next_sent(); self.assertEqual(('snapshot',g2),(request['type'],request['generation']))
        await fresh.reply(request,2,['new'])
        await self.bridge.wait_idle(INSTANCE_A)
        self.assertEqual((2,'new'),(self.bridge.current(INSTANCE_A)[0],self.bridge.current(INSTANCE_A)[1][0]['id']))
    async def test_reconnect_only_invalidates_its_instance(self):
        old,g1=await self.app(INSTANCE_A); b,gb=await self.app(INSTANCE_B)
        await self.bridge.bind(INSTANCE_A,g1); await self.bridge.bind(INSTANCE_B,gb)
        qa=asyncio.create_task(self.bridge.query(INSTANCE_A,g1)); qb=asyncio.create_task(self.bridge.query(INSTANCE_B,gb))
        ra=await old.next_sent(); rb=await b.next_sent(); await old.reply(ra,1,['old']); await b.reply(rb,5,['other']); await asyncio.gather(qa,qb)
        fresh,g2=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g2)
        self.assertEqual([INSTANCE_A],[i for i,_ in self.events])
        self.assertEqual((5,'other'),(self.bridge.current(INSTANCE_B)[0],self.bridge.current(INSTANCE_B)[1][0]['id']))
        request=await fresh.next_sent(); await fresh.reply(request,2,['new']); await self.bridge.wait_idle(INSTANCE_A)
        self.assertTrue(b.from_hub.empty())
    async def test_reconnect_stale_inflight_reply_cannot_commit(self):
        old,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        first=asyncio.create_task(self.bridge.query(INSTANCE_A,g1)); stale=await old.next_sent()
        fresh,g2=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g2)
        await old.reply(stale,99,['old'])
        with self.assertRaises(Unavailable): await first
        request=await fresh.next_sent(); await fresh.reply(request,1,['new']); await self.bridge.wait_idle(INSTANCE_A)
        self.assertEqual('new',self.bridge.current(INSTANCE_A)[1][0]['id'])
    async def test_reconnect_duplicate_bind_does_not_repeat_notification_or_prewarm(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        fresh,g2=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g2)
        request=await fresh.next_sent()
        await self.bridge.bind(INSTANCE_A,g2)
        self.assertEqual(1,len(self.events))
        self.assertTrue(fresh.from_hub.empty())
        await fresh.reply(request,1,['new']); await self.bridge.wait_idle(INSTANCE_A)
    async def test_list_after_prewarm_started_must_use_new_snapshot(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        fresh,g2=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g2)
        before=await fresh.next_sent()
        query=asyncio.create_task(self.bridge.query(INSTANCE_A,g2)); await asyncio.sleep(0)
        await fresh.reply(before,1,['before-query'])
        after=await fresh.next_sent(); await fresh.reply(after,2,['after-query'])
        result=await query
        self.assertEqual((2,'after-query'),(result[0],result[1][0]['id']))
    async def test_blocked_bind_for_one_instance_does_not_block_another(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        sync=self.bridge._bindings[INSTANCE_A].sync
        await sync._lock.acquire()
        try:
            _,g2=await self.app(INSTANCE_A)
            pending=asyncio.create_task(self.bridge.bind(INSTANCE_A,g2)); await asyncio.sleep(0)
            _,gb=await self.app(INSTANCE_B)
            await asyncio.wait_for(self.bridge.bind(INSTANCE_B,gb),.1)
        finally:
            sync._lock.release()
        await pending
        with self.assertRaises(Unavailable): self.bridge.current(INSTANCE_B)
    async def test_failed_reconnect_notification_can_be_retried_without_reset(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        fresh,g2=await self.app(INSTANCE_A)
        observed=[]
        def notify(instance, event):
            observed.append((instance,event))
            if len(observed)==1: raise RuntimeError('sink failed')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.bind(INSTANCE_A,g2)
        request=await fresh.next_sent()
        await self.bridge.bind(INSTANCE_A,g2)
        self.assertEqual(2,len(observed))
        self.assertEqual(g2,observed[1][1].generation)
        await fresh.reply(request,1,['new']); await self.bridge.wait_idle(INSTANCE_A)
        self.assertTrue(fresh.from_hub.empty())
    async def test_reconnect_prewarm_resumes_after_old_fetch_capacity_recovers(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        release=asyncio.Event(); entered=asyncio.Queue(); blocked={g1}
        async def resistant(instance,generation,fields):
            await entered.put(generation)
            if generation in blocked:
                try: await release.wait()
                except asyncio.CancelledError: await release.wait()
            return {'registryRevision':generation,'capabilities':[]}
        self.hub.request_fixed=resistant
        first=asyncio.create_task(self.bridge.query(INSTANCE_A,g1))
        self.assertEqual(g1,await asyncio.wait_for(entered.get(),1))
        _,g2=await self.app(INSTANCE_A); blocked.add(g2); await self.bridge.bind(INSTANCE_A,g2)
        self.assertEqual(g2,await asyncio.wait_for(entered.get(),1))
        _,g3=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g3)
        try:
            with self.assertRaises(asyncio.TimeoutError): await asyncio.wait_for(entered.get(),.03)
            release.set()
            with self.assertRaises(Unavailable): await first
            self.assertEqual(g3,await asyncio.wait_for(entered.get(),1))
            await self.bridge.wait_idle(INSTANCE_A)
            self.assertEqual((g3,[]),self.bridge.current(INSTANCE_A))
        finally:
            release.set()
    async def test_reconnect_notification_failure_is_bounded_and_instance_scoped(self):
        _,g1=await self.app(INSTANCE_A); b,gb=await self.app(INSTANCE_B)
        await self.bridge.bind(INSTANCE_A,g1); await self.bridge.bind(INSTANCE_B,gb)
        query=asyncio.create_task(self.bridge.query(INSTANCE_B,gb)); request=await b.next_sent(); await b.reply(request,1,['other']); await query
        fresh,g2=await self.app(INSTANCE_A)
        attempts=[]; failed=[]; failure_seen=asyncio.Event()
        def notify(instance,event):
            attempts.append((instance,event))
            raise RuntimeError('unavailable sink')
        def on_failure(instance,generation,error):
            failed.append((instance,generation,str(error))); failure_seen.set()
        self.bridge.on_change=notify
        self.bridge.on_delivery_failure=on_failure
        with self.assertRaises(RuntimeError): await self.bridge.bind(INSTANCE_A,g2)
        request=await fresh.next_sent(); await fresh.reply(request,2,['a'])
        await asyncio.wait_for(failure_seen.wait(),1)
        self.assertEqual(4,len(attempts))
        self.assertEqual([(INSTANCE_A,g2,'unavailable sink')],failed)
        self.assertEqual('failed',self.bridge.notification_status(INSTANCE_A).status)
        with self.assertRaises(Unavailable): self.bridge.current(INSTANCE_A)
        self.assertEqual('other',self.bridge.current(INSTANCE_B)[1][0]['id'])
    async def test_close_cancels_pending_reconnect_notification_retry(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        _,g2=await self.app(INSTANCE_A)
        attempts=[]
        def notify(instance,event): attempts.append(event); raise RuntimeError('down')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.bind(INSTANCE_A,g2)
        await self.bridge.close()
        await asyncio.sleep(.1)
        self.assertEqual(1,len(attempts))
    async def test_replacement_cancels_previous_generation_notification_retry(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        _,g2=await self.app(INSTANCE_A)
        attempts=[]
        def notify(instance,event):
            attempts.append(event.generation)
            if event.generation==g2: raise RuntimeError('down')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.bind(INSTANCE_A,g2)
        fresh,g3=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g3)
        request=await fresh.next_sent(); await fresh.reply(request,3,['new'])
        await self.bridge.wait_idle(INSTANCE_A)
        await asyncio.sleep(.1)
        self.assertEqual([g2,g3],attempts)
    async def test_successful_manual_retry_cancels_scheduled_retry(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        fresh,g2=await self.app(INSTANCE_A); attempts=[]
        def notify(instance,event):
            attempts.append(event.generation)
            if len(attempts)==1: raise RuntimeError('down')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.bind(INSTANCE_A,g2)
        await self.bridge.bind(INSTANCE_A,g2)
        request=await fresh.next_sent(); await fresh.reply(request,1,['ok']); await self.bridge.wait_idle(INSTANCE_A)
        await asyncio.sleep(.1)
        self.assertEqual([g2,g2],attempts)
    async def test_failed_delivery_callback_keeps_failed_instance_unavailable(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        _,g2=await self.app(INSTANCE_A)
        seen=asyncio.Event()
        def notify(instance,event): raise RuntimeError('write failed')
        def on_failure(instance,generation,error):
            seen.set()
            raise RuntimeError('failure-handler failed')
        self.bridge.on_change=notify; self.bridge.on_delivery_failure=on_failure
        with self.assertRaises(RuntimeError): await self.bridge.bind(INSTANCE_A,g2)
        await asyncio.wait_for(seen.wait(),1)
        self.assertEqual('failed',self.bridge.notification_status(INSTANCE_A).status)
        with self.assertRaises(Unavailable): self.bridge.current(INSTANCE_A)
    async def test_one_instance_retry_does_not_block_another_instance_reconnect(self):
        _,ga=await self.app(INSTANCE_A); _,gb=await self.app(INSTANCE_B)
        await self.bridge.bind(INSTANCE_A,ga); await self.bridge.bind(INSTANCE_B,gb)
        _,ga2=await self.app(INSTANCE_A); b,gb2=await self.app(INSTANCE_B)
        attempts=[]
        def notify(instance,event):
            attempts.append((instance,event.generation))
            if instance==INSTANCE_A: raise RuntimeError('A down')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.bind(INSTANCE_A,ga2)
        await asyncio.wait_for(self.bridge.bind(INSTANCE_B,gb2),.1)
        request=await b.next_sent(); await b.reply(request,2,['B']); await self.bridge.wait_idle(INSTANCE_B)
        self.assertIn((INSTANCE_B,gb2),attempts)
        self.assertEqual('B',self.bridge.current(INSTANCE_B)[1][0]['id'])
    async def test_failed_delivery_records_revision_and_refetches_before_recovery(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        fresh,g2=await self.app(INSTANCE_A)
        self.bridge.on_change=lambda *_: (_ for _ in ()).throw(RuntimeError('sink down'))
        with self.assertRaises(RuntimeError): await self.bridge.bind(INSTANCE_A,g2)
        warm=await fresh.next_sent(); await fresh.reply(warm,1,['old']); await self.bridge.wait_idle(INSTANCE_A)
        for _ in range(100):
            if self.bridge.notification_status(INSTANCE_A).status=='failed': break
            await asyncio.sleep(.005)
        self.assertEqual('failed',self.bridge.notification_status(INSTANCE_A).status)
        await self.bridge.change(INSTANCE_A,g2,7)
        stale=await fresh.next_sent(); await fresh.reply(stale,6,['stale'])
        retry=await fresh.next_sent()
        notifications=[]; self.bridge.on_change=lambda instance,event:notifications.append((instance,event))
        await self.bridge.bind(INSTANCE_A,g2)
        self.assertEqual(1,len(notifications)); self.assertEqual(g2,notifications[0][1].generation)
        with self.assertRaises(Unavailable): self.bridge.current(INSTANCE_A)
        await fresh.reply(retry,7,['fresh']); await self.bridge.wait_idle(INSTANCE_A)
        self.assertEqual((7,'fresh'),(self.bridge.current(INSTANCE_A)[0],self.bridge.current(INSTANCE_A)[1][0]['id']))
    async def test_change_waiting_on_sync_lock_survives_notification_failure_transition(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        fresh,g2=await self.app(INSTANCE_A)
        self.bridge.on_change=lambda *_: (_ for _ in ()).throw(RuntimeError('sink down'))
        with self.assertRaises(RuntimeError): await self.bridge.bind(INSTANCE_A,g2)
        warm=await fresh.next_sent(); await fresh.reply(warm,1,['old']); await self.bridge.wait_idle(INSTANCE_A)
        sync=self.bridge._bindings[INSTANCE_A].sync
        await sync._lock.acquire()
        try:
            pending=asyncio.create_task(self.bridge.change(INSTANCE_A,g2,7)); await asyncio.sleep(0)
            for _ in range(100):
                if self.bridge.notification_status(INSTANCE_A).status=='failed': break
                await asyncio.sleep(.005)
            self.assertEqual('failed',self.bridge.notification_status(INSTANCE_A).status)
        finally:
            sync._lock.release()
        await pending
        req=await fresh.next_sent()
        self.bridge.on_change=lambda *_:None
        await self.bridge.bind(INSTANCE_A,g2)
        with self.assertRaises(Unavailable): self.bridge.current(INSTANCE_A)
        await fresh.reply(req,7,['fresh']); await self.bridge.wait_idle(INSTANCE_A)
        self.assertEqual((7,'fresh'),(self.bridge.current(INSTANCE_A)[0],self.bridge.current(INSTANCE_A)[1][0]['id']))
    async def test_failed_old_generation_event_cannot_dirty_replacement(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        _,g2=await self.app(INSTANCE_A)
        self.bridge.on_change=lambda *_: (_ for _ in ()).throw(RuntimeError('sink down'))
        with self.assertRaises(RuntimeError): await self.bridge.bind(INSTANCE_A,g2)
        for _ in range(100):
            if self.bridge.notification_status(INSTANCE_A).status=='failed': break
            await asyncio.sleep(.005)
        fresh,g3=await self.app(INSTANCE_A)
        self.bridge.on_change=lambda *_:None
        await self.bridge.bind(INSTANCE_A,g3)
        request=await fresh.next_sent(); await fresh.reply(request,1,['new']); await self.bridge.wait_idle(INSTANCE_A)
        await self.bridge.change(INSTANCE_A,g2,100)
        self.assertEqual((1,'new'),(self.bridge.current(INSTANCE_A)[0],self.bridge.current(INSTANCE_A)[1][0]['id']))
        self.assertTrue(fresh.from_hub.empty())
    async def test_regular_change_failure_retries_and_duplicate_revision_does_not_redeliver(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        attempts=[]
        def notify(instance,event):
            attempts.append(event)
            if len(attempts)==1: raise RuntimeError('once')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.change(INSTANCE_A,g,7)
        request=await sock.next_sent(); await sock.reply(request,7,['ok']); await self.bridge.wait_idle(INSTANCE_A)
        await asyncio.sleep(.05)
        self.assertEqual([7,7],attempts)
        await self.bridge.change(INSTANCE_A,g,7); await asyncio.sleep(.02)
        self.assertEqual([7,7],attempts)
        self.assertEqual('delivered',self.bridge.notification_status(INSTANCE_A).status)
    async def test_change_arriving_during_retry_is_coalesced_without_losing_revision(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        attempts=[]
        def notify(instance,event):
            attempts.append(event)
            if len(attempts)==1: raise RuntimeError('once')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.change(INSTANCE_A,g,7)
        req=await sock.next_sent()
        await self.bridge.change(INSTANCE_A,g,8)
        await sock.reply(req,7,['stale']); new=await sock.next_sent(); await sock.reply(new,8,['fresh'])
        await self.bridge.wait_idle(INSTANCE_A); await asyncio.sleep(.06)
        self.assertEqual([7,8],attempts)
        self.assertEqual((8,'fresh'),(self.bridge.current(INSTANCE_A)[0],self.bridge.current(INSTANCE_A)[1][0]['id']))
    async def test_replacement_cancels_pending_regular_change_retry(self):
        sock,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        attempts=[]
        def notify(instance,event):
            attempts.append(event)
            if isinstance(event,int): raise RuntimeError('down')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.change(INSTANCE_A,g1,7)
        fresh,g2=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g2)
        request=await fresh.next_sent(); await fresh.reply(request,1,['new']); await self.bridge.wait_idle(INSTANCE_A)
        await asyncio.sleep(.1)
        self.assertEqual(2,len(attempts)); self.assertEqual(7,attempts[0]); self.assertEqual(g2,attempts[1].generation)
    async def test_close_cancels_pending_regular_change_retry(self):
        _,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        attempts=[]
        def notify(instance,event): attempts.append(event); raise RuntimeError('down')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.change(INSTANCE_A,g,7)
        await self.bridge.close(); await asyncio.sleep(.1)
        self.assertEqual([7],attempts)
    async def test_failing_change_does_not_block_other_instance_notification(self):
        a,ga=await self.app(INSTANCE_A); b,gb=await self.app(INSTANCE_B)
        await self.bridge.bind(INSTANCE_A,ga); await self.bridge.bind(INSTANCE_B,gb)
        events=[]
        def notify(instance,event):
            events.append((instance,event))
            if instance==INSTANCE_A: raise RuntimeError('A down')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.change(INSTANCE_A,ga,7)
        await self.bridge.change(INSTANCE_B,gb,4)
        req=await b.next_sent(); await b.reply(req,4,['b']); await self.bridge.wait_idle(INSTANCE_B)
        self.assertIn((INSTANCE_B,4),events)
        self.assertEqual('b',self.bridge.current(INSTANCE_B)[1][0]['id'])
    async def test_reconnect_and_revision_pending_are_both_drained(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        fresh,g2=await self.app(INSTANCE_A); attempts=[]
        def notify(instance,event):
            attempts.append(event)
            if len(attempts)==1: raise RuntimeError('once')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.bind(INSTANCE_A,g2)
        request=await fresh.next_sent()
        await self.bridge.change(INSTANCE_A,g2,7)
        await fresh.reply(request,7,['fresh']); await self.bridge.wait_idle(INSTANCE_A)
        await asyncio.sleep(.05)
        self.assertEqual(3,len(attempts))
        self.assertEqual(g2,attempts[0].generation)
        self.assertEqual(g2,attempts[1].generation)
        self.assertEqual(7,attempts[2])
        self.assertEqual('delivered',self.bridge.notification_status(INSTANCE_A).status)
    async def test_duplicate_change_while_retry_pending_is_delivered_once_after_failure(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        attempts=[]
        def notify(instance,event):
            attempts.append(event)
            if len(attempts)==1: raise RuntimeError('once')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.change(INSTANCE_A,g,7)
        await self.bridge.change(INSTANCE_A,g,7)
        request=await sock.next_sent(); await sock.reply(request,7,['ok']); await self.bridge.wait_idle(INSTANCE_A)
        await asyncio.sleep(.05)
        self.assertEqual([7,7],attempts)
        self.assertEqual('delivered',self.bridge.notification_status(INSTANCE_A).status)
    async def test_new_failure_attempt_count_does_not_include_previous_deliveries(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        await self.bridge.change(INSTANCE_A,g,1)
        req=await sock.next_sent(); await sock.reply(req,1,['first']); await self.bridge.wait_idle(INSTANCE_A)
        def notify(instance,event): raise RuntimeError('down')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.change(INSTANCE_A,g,2)
        req=await sock.next_sent(); await sock.reply(req,2,['second']); await self.bridge.wait_idle(INSTANCE_A)
        for _ in range(100):
            if self.bridge.notification_status(INSTANCE_A).status=='failed': break
            await asyncio.sleep(.005)
        self.assertEqual('failed',self.bridge.notification_status(INSTANCE_A).status)
        self.assertEqual(4,self.bridge.notification_status(INSTANCE_A).attempts)
    async def test_direct_change_rejects_invalid_revision_and_boolean_generation(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        for invalid in (True,-1,1.5,2**53):
            with self.subTest(value=invalid):
                with self.assertRaises(ValueError): await self.bridge.change(INSTANCE_A,g,invalid)
        await self.bridge.change(INSTANCE_A,True,1)
        self.assertEqual([],self.events)
        self.assertTrue(sock.from_hub.empty())
        with self.assertRaises(Unavailable): await self.bridge.query(INSTANCE_A,True)
    async def test_manual_bind_draining_failed_change_acknowledges_revision(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        attempts=[]
        def notify(instance,event):
            attempts.append(event)
            if len(attempts)==1: raise RuntimeError('once')
        self.bridge.on_change=notify
        with self.assertRaises(RuntimeError): await self.bridge.change(INSTANCE_A,g,7)
        await self.bridge.bind(INSTANCE_A,g)
        req=await sock.next_sent(); await sock.reply(req,7,['ok']); await self.bridge.wait_idle(INSTANCE_A)
        await self.bridge.change(INSTANCE_A,g,7)
        await asyncio.sleep(.05)
        self.assertEqual([7,7],attempts)
    async def test_new_revision_during_manual_ack_is_not_lost_or_rolled_back(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        attempts=[]
        def notify(instance,event):
            attempts.append(event)
            if len(attempts)==1: raise RuntimeError('once')
        self.bridge.on_change=notify
        sync=self.bridge._bindings[INSTANCE_A].sync
        original=sync.acknowledge_notification; entered=asyncio.Event(); release=asyncio.Event()
        async def delayed(instance,generation,revision):
            if revision==7: entered.set(); await release.wait()
            await original(instance,generation,revision)
        sync.acknowledge_notification=delayed
        with self.assertRaises(RuntimeError): await self.bridge.change(INSTANCE_A,g,7)
        retry=asyncio.create_task(self.bridge.bind(INSTANCE_A,g))
        try:
            await asyncio.wait_for(entered.wait(),.5)
            await self.bridge.change(INSTANCE_A,g,8)
        finally: release.set()
        await retry
        req=await sock.next_sent(); await sock.reply(req,8,['fresh']); await self.bridge.wait_idle(INSTANCE_A)
        await self.bridge.change(INSTANCE_A,g,7); await asyncio.sleep(.03)
        self.assertEqual([7,7,8],attempts)
        self.assertEqual((8,'fresh'),(self.bridge.current(INSTANCE_A)[0],self.bridge.current(INSTANCE_A)[1][0]['id']))
    async def test_manual_bind_waits_for_inflight_retry_ack_and_no_duplicate(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        attempts=[]
        def notify(instance,event):
            attempts.append(event)
            if len(attempts)==1: raise RuntimeError('once')
        self.bridge.on_change=notify
        sync=self.bridge._bindings[INSTANCE_A].sync
        original=sync.acknowledge_notification; entered=asyncio.Event(); release=asyncio.Event()
        async def delayed(instance,generation,revision):
            entered.set(); await release.wait(); await original(instance,generation,revision)
        sync.acknowledge_notification=delayed
        with self.assertRaises(RuntimeError): await self.bridge.change(INSTANCE_A,g,7)
        await asyncio.wait_for(entered.wait(),.5)
        manual=asyncio.create_task(self.bridge.bind(INSTANCE_A,g)); await asyncio.sleep(0)
        try: self.assertFalse(manual.done())
        finally: release.set()
        await manual
        req=await sock.next_sent(); await sock.reply(req,7,['ok']); await self.bridge.wait_idle(INSTANCE_A)
        await self.bridge.change(INSTANCE_A,g,7); await asyncio.sleep(.03)
        self.assertEqual([7,7],attempts)
    async def test_generation_switch_during_manual_ack_rejects_old_binding(self):
        _,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        attempts=[]
        def notify(instance,event):
            attempts.append(event)
            if len(attempts)==1: raise RuntimeError('once')
        self.bridge.on_change=notify
        sync=self.bridge._bindings[INSTANCE_A].sync
        original=sync.acknowledge_notification; entered=asyncio.Event(); release=asyncio.Event()
        async def delayed(instance,generation,revision):
            if revision==7: entered.set(); await release.wait()
            await original(instance,generation,revision)
        sync.acknowledge_notification=delayed
        with self.assertRaises(RuntimeError): await self.bridge.change(INSTANCE_A,g1,7)
        old_bind=asyncio.create_task(self.bridge.bind(INSTANCE_A,g1))
        try:
            await asyncio.wait_for(entered.wait(),.5)
            fresh,g2=await self.app(INSTANCE_A)
            new_bind=asyncio.create_task(self.bridge.bind(INSTANCE_A,g2)); await asyncio.sleep(0)
        finally: release.set()
        with self.assertRaises(Unavailable): await old_bind
        await new_bind
        req=await fresh.next_sent(); await fresh.reply(req,1,['new']); await self.bridge.wait_idle(INSTANCE_A)
        await self.bridge.change(INSTANCE_A,g1,7)
        self.assertEqual([7,7],attempts[:2])
        self.assertEqual(g2,attempts[-1].generation)
        self.assertEqual('new',self.bridge.current(INSTANCE_A)[1][0]['id'])
