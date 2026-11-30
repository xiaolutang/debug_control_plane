import sys, asyncio, unittest
sys.path.insert(0,'/private/tmp/r009-sync-prework')
from sync import CapabilitySync, Unavailable

class Audit(unittest.IsolatedAsyncioTestCase):
    async def test_disconnect_cancels_generation_fetch(self):
        started=asyncio.Event(); cancelled=asyncio.Event()
        async def fetch(instance,generation):
            started.set()
            try: await asyncio.Event().wait()
            finally: cancelled.set()
        s=CapabilitySync('A',fetch,lambda _:None)
        try:
            await s.connect(1); await s.observe('A',1,1); await asyncio.wait_for(started.wait(),1)
            await s.disconnect(1)
            await asyncio.sleep(0)
            self.assertTrue(cancelled.is_set(),'disconnect must terminate old-generation snapshot work')
        finally: await s.close()

    async def test_callback_exception_must_not_lose_revision(self):
        calls=[]; changed=asyncio.Event(); fetch_started=asyncio.Event()
        async def fetch(*_): fetch_started.set(); return (1,['new'])
        def notify(revision):
            calls.append(revision)
            if len(calls)==1: raise RuntimeError('notification queue temporarily failed')
            changed.set()
        s=CapabilitySync('A',fetch,notify)
        try:
            await s.connect(1)
            with self.assertRaises(RuntimeError): await s.observe('A',1,1)
            await s.observe('A',1,1)
            await asyncio.sleep(0)
            self.assertTrue(changed.is_set(),'notification failure must not silently consume event')
        finally: await s.close()

    async def test_fetch_cancel_should_give_target_unavailable(self):
        async def fetch(*_): raise asyncio.CancelledError()
        s=CapabilitySync('A',fetch,lambda _: None)
        try:
            await s.connect(1)
            with self.assertRaises(Unavailable): await s.refresh()
        finally: await s.close()

    async def test_cancelled_consumer_does_not_cancel_shared_fetch(self):
        started=asyncio.Event(); proceed=asyncio.Event(); calls=[]
        async def fetch(*_): calls.append(1); started.set(); await proceed.wait(); return (1,['ok'])
        s=CapabilitySync('A',fetch,lambda _: None)
        try:
            await s.connect(1)
            first=asyncio.create_task(s.refresh()); second=asyncio.create_task(s.refresh())
            await started.wait(); first.cancel()
            with self.assertRaises(asyncio.CancelledError): await first
            proceed.set(); self.assertEqual((1,['ok']),await second); self.assertEqual(1,len(calls))
        finally: await s.close()

    async def test_active_query_does_not_join_preexisting_stale_snapshot(self):
        started=asyncio.Event(); proceed=asyncio.Event(); current=[5]; requests=[]
        async def fetch(*_):
            rev=current[0]; requests.append(rev)
            if len(requests)==1:
                started.set(); await proceed.wait()
            return (rev,[f"rev-{rev}"])
        s=CapabilitySync("A",fetch,lambda _:None)
        try:
            await s.connect(1); await s.observe("A",1,5); await started.wait()
            current[0]=6 # silently lost event, before the explicit list request
            query=asyncio.create_task(s.refresh()); await asyncio.sleep(0)
            proceed.set(); revision,view=await query
            self.assertEqual(6,revision,"active list must fetch after request even when earlier fetch is running")
        finally: await s.close()
