import asyncio,json,sys
sys.path.insert(0,'/private/tmp/r009-hub-integration')
from test_hub_integration import Integration,INSTANCE_A
from sync import Unavailable
class HungSend(Integration):
    async def test_request_timeout_does_not_hang_on_cancel_resistant_socket_send(self):
        sock,g=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g)
        self.hub.registry.timeout=.05
        orig=sock.send; entered=asyncio.Event(); release=asyncio.Event()
        async def blocked(raw):
            if json.loads(raw).get('type')!='snapshot': return await orig(raw)
            entered.set()
            try: await release.wait()
            except asyncio.CancelledError: await release.wait()
        sock.send=blocked
        query=asyncio.create_task(self.bridge.query(INSTANCE_A,g))
        try:
            await asyncio.wait_for(entered.wait(),1)
            done,_=await asyncio.wait([query],timeout=.3)
            self.assertIn(query,done,'request deadline elapsed but cancellation-resistant socket.send kept query pending')
            with self.assertRaises(Unavailable): await query
        finally:
            release.set()
            await asyncio.gather(query,return_exceptions=True)

    async def test_pending_send_is_capped_and_old_generation_cannot_resolve_new_request(self):
        sock,g1=await self.app(INSTANCE_A); await self.bridge.bind(INSTANCE_A,g1)
        self.hub.registry.timeout=.03; self.hub.max_inflight_sends=1
        entered=asyncio.Event(); release=asyncio.Event()
        async def blocked(raw):
            entered.set()
            try: await release.wait()
            except asyncio.CancelledError: await release.wait()
        sock.send=blocked
        query=asyncio.create_task(self.bridge.query(INSTANCE_A,g1))
        await entered.wait()
        try:
            with self.assertRaises(Unavailable): await asyncio.wait_for(query,.3)
            self.assertEqual(1,len(self.hub._send_tasks))
            fresh,g2=await self.app(INSTANCE_A)
            await self.bridge.bind(INSTANCE_A,g2)
            with self.assertRaises(Unavailable): await asyncio.wait_for(self.bridge.query(INSTANCE_A,g2),.3)
            self.assertEqual(1,len(self.hub._send_tasks))
            release.set()
            for _ in range(100):
                if not self.hub._send_tasks: break
                await asyncio.sleep(.001)
            self.assertFalse(self.hub._send_tasks)
            q=asyncio.create_task(self.bridge.query(INSTANCE_A,g2))
            req=await fresh.next_sent(); await fresh.reply(req,1,['new'])
            self.assertEqual(1,(await q)[0])
        finally:
            release.set(); await asyncio.gather(query,return_exceptions=True)
