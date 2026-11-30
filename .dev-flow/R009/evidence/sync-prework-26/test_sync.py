import asyncio
import unittest
from sync import CapabilitySync, Unavailable

class ScriptedFetcher:
    def __init__(self): self.requests=asyncio.Queue()
    async def __call__(self, instance, generation):
        fut=asyncio.get_running_loop().create_future()
        await self.requests.put((instance,generation,fut))
        return await fut
    async def next(self): return await asyncio.wait_for(self.requests.get(),1)

class SyncTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fetch=ScriptedFetcher(); self.events=[]
        self.sync=CapabilitySync('A', self.fetch, self.events.append)
        await self.sync.connect(1)
    async def asyncTearDown(self): await self.sync.close()
    async def deliver(self, revision, view):
        _,_,fut=await self.fetch.next(); fut.set_result((revision,view)); await asyncio.sleep(0)
    async def test_barrier_rejects_6_when_5_committed_and_7_observed(self):
        first=asyncio.create_task(self.sync.refresh()); await self.deliver(5,['old']); await first
        await self.sync.observe('A',1,7)
        req=await self.fetch.next(); req[2].set_result((6,['stale']))
        req2=await self.fetch.next()
        with self.assertRaises(Unavailable): self.sync.current()
        req2[2].set_result((7,['new']))
        await self.sync.wait_idle()
        self.assertEqual((7,['new']),self.sync.current())
        self.assertEqual([7],self.events)
    async def test_single_flight_and_during_fetch_new_event(self):
        await self.sync.observe('A',1,1); _,_,first=await self.fetch.next()
        await self.sync.observe('A',1,2)
        with self.assertRaises(asyncio.TimeoutError): await asyncio.wait_for(self.fetch.requests.get(),.03)
        first.set_result((1,['old']))
        _,_,second=await self.fetch.next(); second.set_result((2,['fresh']))
        await self.sync.wait_idle(); self.assertEqual((2,['fresh']),self.sync.current())
        self.assertEqual([1,2],self.events)
    async def test_failure_invalidates_and_next_query_can_recover(self):
        first=asyncio.create_task(self.sync.refresh()); await self.deliver(1,['ok']); await first
        await self.sync.observe('A',1,2); _,_,fut=await self.fetch.next(); fut.set_exception(RuntimeError('down'))
        await self.sync.wait_idle()
        with self.assertRaises(Unavailable): self.sync.current()
        self.assertTrue(self.fetch.requests.empty())
        retry=asyncio.create_task(self.sync.refresh()); await self.deliver(2,['recovered']); await retry
        self.assertEqual((2,['recovered']),self.sync.current())
    async def test_old_generation_response_cannot_commit_or_override_new(self):
        await self.sync.observe('A',1,1); _,_,old=await self.fetch.next()
        await self.sync.connect(2)
        # Shielded peer can deliver after connection replacement.
        if not old.done(): old.set_result((99,['old-generation']))
        new=asyncio.create_task(self.sync.refresh()); await self.deliver(1,['new-generation']); await new
        self.assertEqual((1,['new-generation']),self.sync.current())
    async def test_wrong_instance_and_old_generation_do_not_notify(self):
        await self.sync.observe('B',1,9); await self.sync.observe('A',99,9)
        self.assertEqual([],self.events); self.assertTrue(self.fetch.requests.empty())
    async def test_snapshot_before_event_does_not_swallow_first_event(self):
        query=asyncio.create_task(self.sync.refresh()); await self.deliver(5,['a']); await query
        await self.sync.observe('A',1,5)
        self.assertEqual([5],self.events)
        await self.deliver(5,['a']); await self.sync.wait_idle()
        await self.sync.observe('A',1,5)
        self.assertEqual([5],self.events)
    async def test_disconnect_rejects_old_generation_and_drops_cached_view(self):
        query=asyncio.create_task(self.sync.refresh()); await self.deliver(1,['old']); await query
        await self.sync.disconnect(1)
        with self.assertRaises(Unavailable): self.sync.current()
        await self.sync.observe('A',1,2); self.assertEqual([],self.events)
    async def test_two_queries_share_one_snapshot_request(self):
        a=asyncio.create_task(self.sync.refresh()); b=asyncio.create_task(self.sync.refresh())
        _,_,fut=await self.fetch.next()
        with self.assertRaises(asyncio.TimeoutError): await asyncio.wait_for(self.fetch.requests.get(),.03)
        fut.set_result((3,['v']))
        self.assertEqual((3,['v']),await a); self.assertEqual((3,['v']),await b)
    async def test_late_failed_old_generation_does_not_invalidate_new(self):
        await self.sync.observe('A',1,4); _,_,old=await self.fetch.next()
        await self.sync.connect(2)
        new=asyncio.create_task(self.sync.refresh()); await self.deliver(1,['new']); await new
        if not old.done(): old.set_exception(RuntimeError('old socket failed'))
        await asyncio.sleep(0)
        self.assertEqual((1,['new']),self.sync.current())
    async def test_failed_background_refresh_is_not_retried_until_new_signal(self):
        await self.sync.observe('A',1,1); _,_,old=await self.fetch.next(); old.set_exception(RuntimeError('oops'))
        await self.sync.wait_idle(); self.assertTrue(self.fetch.requests.empty())
        await self.sync.observe('A',1,2); await self.deliver(2,['v'])
        await self.sync.wait_idle(); self.assertEqual((2,['v']),self.sync.current())
    async def test_duplicate_signal_can_retry_failed_snapshot_without_duplicate_notice(self):
        await self.sync.observe('A',1,7); _,_,f=await self.fetch.next(); f.set_exception(RuntimeError('failed'))
        await self.sync.wait_idle()
        await self.sync.observe('A',1,7)
        await self.deliver(7,['restored']); await self.sync.wait_idle()
        self.assertEqual((7,['restored']),self.sync.current())
        self.assertEqual([7],self.events)
    async def test_disconnect_during_stale_snapshot_backoff_reports_unavailable(self):
        seen=asyncio.Event()
        async def old(*_): seen.set(); return 1,['old']
        other=CapabilitySync('A',old,lambda _:None)
        try:
            await other.connect(1)
            await other.observe('A',1,7)
            await seen.wait()
            query=asyncio.create_task(other.refresh())
            await asyncio.sleep(0)
            await other.disconnect(1)
            with self.assertRaises(Unavailable): await query
        finally: await other.close()
    async def test_snapshot_is_defensively_copied_at_commit_and_on_reads(self):
        source={'tools':[{'name':'before','schema':{'required':['id']}}]}
        query=asyncio.create_task(self.sync.refresh()); await self.deliver(1,source)
        revision, returned=await query
        source['tools'][0]['name']='source-mutated'
        source['tools'][0]['schema']['required'].append('source-extra')
        returned['tools'][0]['name']='returned-mutated'
        returned['tools'][0]['schema']['required'].append('return-extra')
        rev, cached=self.sync.current()
        self.assertEqual(revision,rev)
        self.assertEqual({'tools':[{'name':'before','schema':{'required':['id']}}]},cached)
        cached['tools'].clear()
        self.assertEqual('before',self.sync.current()[1]['tools'][0]['name'])
    async def test_notification_callback_cannot_mutate_cached_snapshot_through_read(self):
        exported=[]
        owner=None
        def notify(revision):
            self.assertIs(type(revision),int)
            if exported:
                exported[0]['tools'][0]['name']='callback-mutated'
        owner=CapabilitySync('A',self.fetch,notify)
        try:
            await owner.connect(1)
            source={'tools':[{'name':'safe'}]}
            task=asyncio.create_task(owner.refresh())
            await self.deliver(1,source)
            exported.append((await task)[1])
            await owner.observe('A',1,1)
            await self.deliver(1,source)
            await owner.wait_idle()
            self.assertEqual((1,{'tools':[{'name':'safe'}]}),owner.current())
        finally: await owner.close()
    async def test_failed_defensive_copy_invalidates_view_and_can_recover(self):
        class CannotCopy:
            def __deepcopy__(self, memo): raise RuntimeError('copy failed')
        first=asyncio.create_task(self.sync.refresh()); await self.deliver(1,{'value':CannotCopy()})
        with self.assertRaises(Unavailable): await first
        with self.assertRaises(Unavailable): self.sync.current()
        retry=asyncio.create_task(self.sync.refresh()); await self.deliver(2,{'value':'recovered'})
        self.assertEqual((2,{'value':'recovered'}),await retry)
