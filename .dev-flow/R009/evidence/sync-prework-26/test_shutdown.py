import asyncio
import unittest
from sync import CapabilitySync, CloseStatus, Unavailable

class ShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_close_returns_pending_when_fetch_suppresses_cancellation(self):
        entered=asyncio.Event(); release=asyncio.Event(); cancellations=[]
        async def fetch(*_):
            entered.set()
            try: await release.wait()
            except asyncio.CancelledError:
                cancellations.append(1)
                await release.wait()
            return (1,['stale'])
        sync=CapabilitySync('A',fetch,lambda _:None)
        try:
            await sync.connect(1); await sync.observe('A',1,1); await entered.wait()
            self.assertEqual(CloseStatus.PENDING,await asyncio.wait_for(sync.close(timeout=.03),.3))
            self.assertEqual(CloseStatus.PENDING,await asyncio.wait_for(sync.close(timeout=.03),.3))
            self.assertEqual(1,len(cancellations))
            with self.assertRaises(Unavailable): sync.current()
            release.set()
            self.assertEqual(CloseStatus.CLOSED,await asyncio.wait_for(sync.close(timeout=.3),.5))
            with self.assertRaises(Unavailable): sync.current()
        finally:
            release.set(); await sync.close(timeout=.3)

    async def test_reconnect_stops_creating_tasks_at_limit_and_recovers(self):
        started=asyncio.Queue(); finished=asyncio.Queue(); release=asyncio.Event(); count=0
        async def fetch(_,generation):
            nonlocal count
            count+=1
            await started.put(generation)
            try: await release.wait()
            except asyncio.CancelledError: await release.wait()
            await finished.put(generation)
            return generation,[generation]
        notifications=[]
        sync=CapabilitySync('A',fetch,notifications.append)
        try:
            await sync.connect(1); await sync.observe('A',1,1); self.assertEqual(1,await started.get())
            await sync.connect(2); await sync.observe('A',2,2); self.assertEqual(2,await started.get())
            await sync.connect(3)
            with self.assertRaises(Unavailable): await sync.observe('A',3,3)
            self.assertEqual([1,2,3],notifications)
            self.assertEqual(2,count)
            release.set()
            self.assertEqual({1,2},{await asyncio.wait_for(finished.get(),.2),await asyncio.wait_for(finished.get(),.2)})
            await asyncio.sleep(0)
            await sync.observe('A',3,3)
            await sync.wait_idle()
            self.assertEqual((3,[3]),sync.current())
        finally:
            release.set(); await sync.close(timeout=.3)

    async def test_resistant_old_result_never_invalidates_new_generation(self):
        old_started=asyncio.Event(); release=asyncio.Event()
        async def fetch(_,generation):
            if generation==1:
                old_started.set()
                try: await release.wait()
                except asyncio.CancelledError: await release.wait()
                return (99,['old'])
            return (1,['new'])
        sync=CapabilitySync('A',fetch,lambda _:None)
        try:
            await sync.connect(1); await sync.observe('A',1,1); await old_started.wait()
            await sync.connect(2)
            self.assertEqual((1,['new']),await sync.refresh())
            release.set(); await asyncio.sleep(.01)
            self.assertEqual((1,['new']),sync.current())
        finally:
            release.set(); await sync.close(timeout=.3)
