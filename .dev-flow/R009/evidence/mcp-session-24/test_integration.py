import asyncio
import types
import unittest
import anyio
from mcp.server.session import ServerSession
from mcp.server.lowlevel import Server
from bridge import HubSyncBridge
from wiring import Router, IntegratedSession

class Registry:
    def __init__(self):
        self.entries = {i: types.SimpleNamespace(generation=1, connection=object(), identity=('dev', 'app')) for i in ('a', 'b')}
    def live(self, instance): return self.entries[instance]

class Hub:
    def __init__(self): self.registry = Registry()
    async def request_fixed(self, instance, generation, fields):
        return {'registryRevision': 1, 'capabilities': [], 'generation': generation, 'instanceId': instance}
    def register_fixed(self, instance, generation, fields):
        if self.registry.live(instance).generation != generation: raise RuntimeError("generation_changed")
        class Registration:
            def __init__(self, coroutine): self.task=asyncio.create_task(coroutine)
            def cancel(self): self.task.cancel(); return 'UNKNOWN'
        return Registration(self.request_fixed(instance,generation,fields))
    def close_session(self, session): pass

class Integration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hub = Hub(); self.router = Router(window=.01, timeout=.04)
        self.bridge = HubSyncBridge(self.hub, self.router.changed)
        self.router.bridge = self.bridge
        await self.bridge.bind('a', 1); await self.bridge.bind('b', 1)
        self.sessions=[]; self.received=[]
    async def asyncTearDown(self):
        await asyncio.gather(*(s.close() for s in self.sessions))
        await self.bridge.close()
    def session(self, name, notify=None):
        async def send(): self.received.append(name)
        session = IntegratedSession(self.hub, self.router, notify or send)
        self.sessions.append(session); return session
    async def test_bridge_fanout_and_instance_isolation(self):
        a,b,c=self.session('a'),self.session('b'),self.session('c')
        await a.select_instance('a'); await b.select_instance('a'); await c.select_instance('b')
        self.received.clear()
        await self.bridge.change('a',1,2)
        await asyncio.sleep(.03)
        self.assertCountEqual(self.received,['a','b'])
    async def test_old_epoch_discarded_after_aba(self):
        a=self.session('a'); e=await a.select_instance('a'); self.received.clear()
        await self.bridge.change('a',1,2)
        await a.select_instance('b'); await a.select_instance('a'); self.received.clear()
        await asyncio.sleep(.03)
        self.assertEqual([],self.received)
        with self.assertRaisesRegex(Exception,'binding_changed'): await a.check_epoch(e)
    async def test_failed_notification_closes_session(self):
        a=self.session('a'); b=self.session('b')
        await a.select_instance('a'); await b.select_instance('a'); self.received.clear()
        async def fail(): raise OSError('failure')
        a.notify=fail
        await self.bridge.change('a',1,2); await asyncio.sleep(.03)
        self.assertTrue(a.closed); self.assertTrue(a.notification_dirty)
        self.assertFalse(b.closed); self.assertEqual(['b'],self.received)
    async def test_sdk_notification_entry_writes_real_protocol_message(self):
        incoming,read=anyio.create_memory_object_stream(1)
        write,outgoing=anyio.create_memory_object_stream(1)
        sdk=ServerSession(read,write,Server('test').create_initialization_options())
        async with sdk:
            a=self.session('a'); await a.select_instance('a'); self.received.clear()
            a.notify=sdk.send_tool_list_changed
            await self.bridge.change('a',1,2)
            msg=await asyncio.wait_for(outgoing.receive(),.5)
            self.assertEqual('notifications/tools/list_changed',msg.message.root.method)
            await incoming.aclose(); await read.aclose(); await write.aclose(); await outgoing.aclose()
    async def test_generation_replacement_drops_queued_old_event(self):
        a=self.session('a'); await a.select_instance('a'); self.received.clear()
        await self.bridge.change('a',1,2)
        self.hub.registry.entries['a'].generation=2
        await asyncio.sleep(.03)
        self.assertEqual([],self.received)
    async def test_sdk_request_context_absent_for_background_event(self):
        sdk=Server('test')
        with self.assertRaises(LookupError):
            _=sdk.request_context.session
    async def test_snapshot_notification_serializes_with_binding_switch(self):
        a=self.session('a'); await a.select_instance('a'); await a.snapshot()
        started, release = asyncio.Event(), asyncio.Event()
        observed=[]
        async def blocked_notify():
            started.set(); await release.wait(); observed.append(a.instance)
        async def changed_snapshot(instance,generation,fields):
            return {'registryRevision':2,'capabilities':[{'id':'new'}], 'generation':generation,'instanceId':instance}
        self.hub.request_fixed=changed_snapshot
        a.notify=blocked_notify
        snapshot=asyncio.create_task(a.snapshot())
        await asyncio.wait_for(started.wait(), .2)
        a.notify=lambda: asyncio.sleep(0)
        switch=asyncio.create_task(a.select_instance('b'))
        await asyncio.sleep(.01)
        self.assertFalse(switch.done(), 'binding switch overtook old snapshot notification')
        release.set(); await asyncio.gather(snapshot,switch)
        self.assertEqual(['a'],observed)
    async def test_sdk_session_lifetime_gates_background_notifications(self):
        from wiring import SdkNotificationEndpoint
        incoming,read=anyio.create_memory_object_stream(1)
        write,outgoing=anyio.create_memory_object_stream(4)
        sdk=ServerSession(read,write,Server('test').create_initialization_options())
        async with sdk:
            endpoint=SdkNotificationEndpoint(sdk)
            a=self.session('a'); await a.select_instance('a'); self.received.clear()
            a.notify=endpoint.send
            await self.bridge.change('a',1,2)
            msg=await asyncio.wait_for(outgoing.receive(), .5)
            self.assertEqual('notifications/tools/list_changed', msg.message.root.method)
            endpoint.close()
            with self.assertRaisesRegex(RuntimeError,'sdk_session_closed'):
                await endpoint.send()
            await incoming.aclose(); await read.aclose(); await write.aclose(); await outgoing.aclose()
    async def test_snapshot_never_returns_below_bridge_observed_revision(self):
        from sync import Unavailable
        started,release=asyncio.Event(),asyncio.Event()
        calls=0
        async def snapshot(instance,generation,fields):
            nonlocal calls
            calls+=1
            if calls==1:
                started.set(); await release.wait(); rev=1
            else: rev=2
            return {'registryRevision':rev,'capabilities':[{'id':str(rev)}], 'generation':generation,'instanceId':instance}
        self.hub.request_fixed=snapshot
        a=self.session('a'); await a.select_instance('a')
        task=asyncio.create_task(a.snapshot()); await started.wait()
        await self.bridge.change('a',1,2)
        release.set()
        result=await asyncio.wait_for(task,.5)
        self.assertEqual(2,result['registryRevision'])
        self.assertEqual('2',a.view[0]['id'])
    async def test_endpoint_close_marks_inflight_outcome_unknown(self):
        from wiring import SdkNotificationEndpoint
        started,release=asyncio.Event(),asyncio.Event()
        class Fake:
            async def send_tool_list_changed(self): started.set(); await release.wait()
        endpoint=SdkNotificationEndpoint(Fake())
        task=asyncio.create_task(endpoint.send()); await started.wait()
        self.assertEqual('UNKNOWN',endpoint.close())
        release.set(); await task
        self.assertEqual('CLOSED',endpoint.close())
    async def test_offline_change_keeps_binding_and_session(self):
        a=self.session('a'); b=self.session('b')
        await a.select_instance('a'); await b.select_instance('b')
        del self.hub.registry.entries['a']
        self.router.changed('a',2)
        self.assertFalse(a.closed); self.assertTrue(a.notification_dirty)
        self.assertEqual('a', a.instance)
        self.assertFalse(b.closed)
    async def test_snapshot_fails_if_binding_changes_while_fetching(self):
        started,release=asyncio.Event(),asyncio.Event()
        async def snapshot(instance,generation,fields):
            started.set(); await release.wait()
            return {'registryRevision':1,'capabilities':[], 'generation':generation,'instanceId':instance}
        self.hub.request_fixed=snapshot
        a=self.session('a'); await a.select_instance('a')
        query=asyncio.create_task(a.snapshot()); await started.wait()
        await a.select_instance('b'); release.set()
        with self.assertRaisesRegex(Exception,'binding_changed'): await query
    async def test_snapshot_fails_if_generation_changes_while_fetching(self):
        started,release=asyncio.Event(),asyncio.Event()
        async def snapshot(instance,generation,fields):
            started.set(); await release.wait()
            return {'registryRevision':1,'capabilities':[], 'generation':generation,'instanceId':instance}
        self.hub.request_fixed=snapshot
        a=self.session('a'); await a.select_instance('a')
        query=asyncio.create_task(a.snapshot()); await started.wait()
        self.hub.registry.entries['a'].generation=2; release.set()
        with self.assertRaises(Exception): await query

    async def test_disconnect_reconnect_keeps_binding_and_renotifies(self):
        from debug_control_plane.hub.registry import RegistryError
        a=self.session('a'); epoch=await a.select_instance('a'); self.received.clear()
        entry=self.hub.registry.entries.pop('a')
        self.router.changed('a',2)
        self.assertFalse(a.closed)
        self.assertEqual('a',a.instance)
        with self.assertRaises(Exception): await a.snapshot()
        entry.generation=2
        entry.connection=object()
        self.hub.registry.entries['a']=entry
        await self.bridge.bind('a',2)
        await asyncio.sleep(.03)
        self.assertEqual(['a'],self.received)
        result=await a.snapshot()
        self.assertEqual(2,result['generation'])
        self.assertEqual('a',a.instance)
        self.assertEqual(epoch,a.epoch)
    async def test_reconnect_rejects_old_view_until_fresh_snapshot(self):
        async def old(instance,generation,fields):
            return {'registryRevision':1,'capabilities':[{'id':'old','resources':[{'method':'GET','path':['old']}]}], 'generation':generation,'instanceId':instance}
        self.hub.request_fixed=old
        a=self.session('a'); await a.select_instance('a'); await a.snapshot()
        entry=self.hub.registry.entries['a']; entry.generation=2; entry.connection=object()
        await self.bridge.bind('a',2)
        calls=[]
        async def send(instance,generation,fields): calls.append((instance,generation)); return {'status':200,'body':{}}
        self.hub.request_fixed=send
        args={'binding_epoch':a.epoch,'device_id':'dev','capability_id':'old','resource_path':['old']}
        with self.assertRaisesRegex(Exception,'capability_snapshot_required'):
            await a.invoke_meta('read_resource',args)
        self.assertEqual([],calls)
    async def test_reconnect_invalidates_one_instance_without_affecting_other(self):
        async def snapshot(instance,generation,fields):
            return {'registryRevision':1,'capabilities':[{'id':instance,'resources':[{'method':'GET','path':['item']}]}], 'generation':generation,'instanceId':instance}
        self.hub.request_fixed=snapshot
        a,b=self.session('a'),self.session('b')
        await a.select_instance('a'); await b.select_instance('b'); await a.snapshot(); await b.snapshot()
        entry=self.hub.registry.entries['a']; entry.generation=2; entry.connection=object()
        async def request(instance,generation,fields): return {'status':200,'body':instance}
        self.hub.request_fixed=request
        with self.assertRaisesRegex(Exception,'capability_snapshot_required'):
            await a.invoke_meta('read_resource',{'binding_epoch':a.epoch,'device_id':'dev','capability_id':'a','resource_path':['item']})
        result=await b.invoke_meta('read_resource',{'binding_epoch':b.epoch,'device_id':'dev','capability_id':'b','resource_path':['item']})
        self.assertEqual('b',result['result'])
    async def test_inflight_old_call_serializes_before_binding_switch(self):
        async def snapshot(instance,generation,fields):
            return {'registryRevision':1,'capabilities':[{'id':'old','resources':[{'method':'GET','path':['item']}]}], 'generation':generation,'instanceId':instance}
        self.hub.request_fixed=snapshot
        a=self.session('a'); old_epoch=await a.select_instance('a'); await a.snapshot()
        entered,release=asyncio.Event(),asyncio.Event()
        async def send(instance,generation,fields):
            entered.set(); await release.wait(); return {'status':200,'body':instance}
        self.hub.request_fixed=send
        args={'binding_epoch':old_epoch,'device_id':'dev','capability_id':'old','resource_path':['item']}
        call=asyncio.create_task(a.invoke_meta('read_resource',args)); await entered.wait()
        switch=asyncio.create_task(a.select_instance('b')); await asyncio.sleep(0)
        await asyncio.wait_for(switch,.03)
        release.set(); result=await call
        self.assertEqual('a',result['result'])
        with self.assertRaisesRegex(Exception,'binding_changed'): await a.invoke_meta('read_resource',args)
    async def test_aba_rejects_old_epoch_and_old_view(self):
        async def snapshot(instance,generation,fields):
            return {'registryRevision':1,'capabilities':[{'id':'old','resources':[{'method':'GET','path':['item']}]}], 'generation':generation,'instanceId':instance}
        self.hub.request_fixed=snapshot
        a=self.session('a'); epoch=await a.select_instance('a'); await a.snapshot()
        await a.select_instance('b'); await a.select_instance('a')
        args={'binding_epoch':epoch,'device_id':'dev','capability_id':'old','resource_path':['item']}
        with self.assertRaisesRegex(Exception,'binding_changed'): await a.invoke_meta('read_resource',args)
        args['binding_epoch']=a.epoch
        with self.assertRaisesRegex(Exception,'capability_snapshot_required'): await a.invoke_meta('read_resource',args)
    async def test_sync_failure_rejects_old_view_before_sending(self):
        async def snap(instance,generation,fields):
            return {'registryRevision':1,'capabilities':[{'id':'old','resources':[{'method':'GET','path':['old']}]}], 'generation':generation,'instanceId':instance}
        self.hub.request_fixed=snap
        a=self.session('a'); await a.select_instance('a'); await a.snapshot()
        sent=[]
        async def fail(instance,generation,fields):
            if fields['type']=='snapshot': raise OSError('refresh failed')
            sent.append(fields); return {'status':200,'body':{}}
        self.hub.request_fixed=fail
        await self.bridge.change('a',1,2); await self.bridge.wait_idle('a')
        args={'binding_epoch':a.epoch,'device_id':'dev','capability_id':'old','resource_path':['old']}
        with self.assertRaisesRegex(Exception,'capability_snapshot_required'): await a.invoke_meta('read_resource',args)
        self.assertEqual([],sent)
    async def test_hung_call_does_not_block_switch_and_is_unknown(self):
        async def snap(instance,generation,fields):
            return {'registryRevision':1,'capabilities':[{'id':'old','resources':[{'method':'GET','path':['old']}]}], 'generation':generation,'instanceId':instance}
        self.hub.request_fixed=snap
        a=self.session('a'); await a.select_instance('a'); await a.snapshot()
        entered,release=asyncio.Event(),asyncio.Event()
        async def hung(instance,generation,fields):
            entered.set(); await release.wait(); return {'status':200,'body':{}}
        self.hub.request_fixed=hung
        args={'binding_epoch':a.epoch,'device_id':'dev','capability_id':'old','resource_path':['old']}
        call=asyncio.create_task(a.invoke_meta('read_resource',args)); await entered.wait()
        try:
            await asyncio.wait_for(a.select_instance('b'), .03)
            with self.assertRaisesRegex(Exception,'outcome_unknown'): await asyncio.wait_for(call,.2)
        finally:
            release.set(); await asyncio.gather(call,return_exceptions=True)

    async def test_close_does_not_wait_for_hung_request(self):
        async def snap(instance,generation,fields):
            return {'registryRevision':1,'capabilities':[{'id':'old','resources':[{'method':'GET','path':['old']}]}], 'generation':generation,'instanceId':instance}
        self.hub.request_fixed=snap
        a=self.session('a'); await a.select_instance('a'); await a.snapshot()
        started,release=asyncio.Event(),asyncio.Event()
        async def hung(instance,generation,fields):
            started.set()
            try: await release.wait()
            except asyncio.CancelledError: await release.wait()
            return {'status':200,'body':{}}
        self.hub.request_fixed=hung
        args={'binding_epoch':a.epoch,'device_id':'dev','capability_id':'old','resource_path':['old']}
        call=asyncio.create_task(a.invoke_meta('read_resource',args)); await started.wait()
        try:
            await asyncio.wait_for(a.close(),.03)
            with self.assertRaisesRegex(Exception,'outcome_unknown'): await call
            self.assertEqual(1,len(self.router.requests))
        finally:
            release.set(); await asyncio.sleep(0)

class RealHubRegistration(unittest.IsolatedAsyncioTestCase):
    async def test_registration_occurs_before_waiting_for_response(self):
        from debug_control_plane.hub.server import HubServer
        from test_hub_fixture import InProcessApp, INSTANCE_A
        hub=HubServer(ping_interval=3600,pong_timeout=7200)
        app=InProcessApp(); await app.hello(INSTANCE_A)
        handler=asyncio.create_task(hub.handle(app))
        welcome=await app.next_sent(); generation=welcome['generation']
        registered=hub.register_fixed(INSTANCE_A,generation,{'type':'snapshot'})
        self.assertEqual(1,len(hub.registry.entries[INSTANCE_A].pending))
        response=registered.task
        request=await app.next_sent(); await app.reply(request,1,['ok'])
        result=await response
        self.assertEqual('ok',result['capabilities'][0]['id'])
        self.assertEqual(0,len(hub.registry.entries[INSTANCE_A].pending))
        await app.close(); await handler

class RegistrationCancellation(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_before_start_synchronously_clears_registry(self):
        from debug_control_plane.hub.server import HubServer
        from test_hub_fixture import InProcessApp, INSTANCE_A
        hub=HubServer(ping_interval=3600,pong_timeout=7200)
        app=InProcessApp(); await app.hello(INSTANCE_A)
        handler=asyncio.create_task(hub.handle(app))
        welcome=await app.next_sent()
        registration=hub.register_fixed(INSTANCE_A,welcome['generation'],{'type':'snapshot'})
        self.assertEqual(1,len(hub.registry.entries[INSTANCE_A].pending))
        self.assertEqual('NOT_STARTED',registration.cancel())
        self.assertEqual(0,len(hub.registry.entries[INSTANCE_A].pending))
        await asyncio.gather(registration.task,return_exceptions=True)
        self.assertTrue(app.from_hub.empty())
        await app.close(); await handler
    async def test_cancel_after_send_is_unknown_and_never_replays(self):
        from debug_control_plane.hub.server import HubServer
        from test_hub_fixture import InProcessApp, INSTANCE_A
        hub=HubServer(ping_interval=3600,pong_timeout=7200)
        app=InProcessApp(); await app.hello(INSTANCE_A)
        handler=asyncio.create_task(hub.handle(app))
        welcome=await app.next_sent()
        registration=hub.register_fixed(INSTANCE_A,welcome['generation'],{'type':'snapshot'})
        request=await app.next_sent()
        self.assertEqual('snapshot',request['type'])
        self.assertEqual('UNKNOWN',registration.cancel())
        await asyncio.gather(registration.task,return_exceptions=True)
        self.assertEqual(0,len(hub.registry.entries[INSTANCE_A].pending))
        self.assertTrue(app.from_hub.empty())
        await app.close(); await handler
