import asyncio
import unittest
from coordinator import Router, Session, SessionError


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.router = Router()
        self.received = []
        self.sessions = []

    def session(self, name, send=None):
        async def record():
            self.received.append(name)
        session = Session(self.router, send or record, window=.01, timeout=.05)
        self.sessions.append(session)
        return session

    async def asyncTearDown(self):
        await asyncio.gather(*(s.close() for s in self.sessions))

    async def settle(self):
        await asyncio.sleep(.025)

    async def test_same_instance_fanout_other_isolation_and_coalescing(self):
        a, b, c = self.session('a'), self.session('b'), self.session('c')
        await a.bind('one'); await b.bind('one'); await c.bind('two')
        self.router.changed('one'); self.router.changed('one')
        await self.settle()
        self.assertCountEqual(self.received, ['a', 'b'])

    async def test_aba_switch_discards_queued_old_epoch(self):
        a = self.session('a')
        await a.bind('one'); self.router.changed('one')
        await a.bind('two'); await a.bind('one')
        await self.settle()
        self.assertEqual(self.received, [])
        self.router.changed('one'); await self.settle()
        self.assertEqual(self.received, ['a'])

    async def test_slow_session_does_not_block_others_and_closes_dirty(self):
        started = asyncio.Event()
        async def slow():
            started.set(); await asyncio.Event().wait()
        a, b = self.session('slow', slow), self.session('ok')
        await a.bind('one'); await b.bind('one')
        self.router.changed('one'); await started.wait()
        for _ in range(100): self.router.changed('one')
        await asyncio.sleep(.08)
        self.assertTrue(a.closed); self.assertTrue(a.dirty)
        self.assertIn('ok', self.received)
        self.assertLessEqual(a.pending_count, 1)

    async def test_failure_closes_only_affected_session(self):
        async def fail(): raise OSError('send failed')
        a, b = self.session('bad', fail), self.session('ok')
        await a.bind('one'); await b.bind('one')
        self.router.changed('one'); await self.settle()
        self.assertTrue(a.closed); self.assertTrue(a.dirty)
        self.assertFalse(b.closed); self.assertEqual(self.received, ['ok'])

    async def test_query_is_fresh_without_consuming_other_session_notice(self):
        a, b = self.session('a'), self.session('b')
        await a.bind('one'); await b.bind('one')
        self.router.views['one'] = {'tool': 1}
        self.router.changed('one')
        self.assertEqual(await a.list_tools(), {'tool': 1})
        await self.settle(); self.assertCountEqual(self.received, ['a', 'b'])

    async def test_stale_tool_and_unbound_errors(self):
        a = self.session('a')
        with self.assertRaisesRegex(SessionError, 'target_not_selected'):
            await a.list_tools()
        epoch = await a.bind('one')
        self.router.views['one'] = {'page': 2}
        with self.assertRaisesRegex(SessionError, 'page_capability_gone'):
            await a.invoke('page', 1, epoch)
        await a.bind('two')
        with self.assertRaisesRegex(SessionError, 'binding_changed'):
            await a.invoke('page', 2, epoch)

    async def test_switch_serializes_with_inflight_send(self):
        started, release = asyncio.Event(), asyncio.Event()
        async def send():
            started.set(); await release.wait(); self.received.append('sent')
        a = self.session('a', send)
        await a.bind('one'); self.router.changed('one'); await started.wait()
        switching = asyncio.create_task(a.bind('two'))
        await asyncio.sleep(0)
        self.assertFalse(switching.done())
        release.set(); await switching
        self.assertEqual(self.received, ['sent'])

    async def test_sender_cancelled_error_fails_session_closed(self):
        async def cancelled():
            raise asyncio.CancelledError()
        a = self.session('bad', cancelled)
        await a.bind('one'); self.router.changed('one')
        await self.settle()
        self.assertTrue(a.closed)
        self.assertTrue(a.dirty)
        with self.assertRaisesRegex(SessionError, 'session_closed'):
            await a.bind('two')

    async def test_resistant_send_timeout_closes_and_does_not_block_bind(self):
        release, started = asyncio.Event(), asyncio.Event()
        self.addAsyncCleanup(self._release, release)
        async def resistant():
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await release.wait()
        a = self.session('bad', resistant)
        await a.bind('one'); self.router.changed('one'); await started.wait()
        await asyncio.sleep(.07)
        self.assertTrue(a.closed)
        self.assertTrue(a.dirty)
        with self.assertRaisesRegex(SessionError, 'session_closed'):
            await asyncio.wait_for(a.bind('two'), .02)
        self.assertEqual(self.router.outstanding_count, 1)
        release.set()
        await asyncio.sleep(.01)
        self.assertEqual(self.router.outstanding_count, 0)

    async def test_resistant_sends_have_global_bounded_capacity(self):
        release = asyncio.Event()
        self.addAsyncCleanup(self._release, release)
        async def resistant():
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await release.wait()
        self.router.send_limit = 1
        a = self.session('a', resistant)
        await a.bind('one'); self.router.changed('one')
        await asyncio.sleep(.08)
        b = self.session('b', resistant)
        await b.bind('two'); self.router.changed('two')
        await self.settle()
        self.assertTrue(a.closed); self.assertTrue(b.closed)
        self.assertTrue(b.dirty)
        self.assertEqual(self.router.outstanding_count, 1)
        release.set(); await asyncio.sleep(.01)
        self.assertEqual(self.router.outstanding_count, 0)

    async def _release(self, event):
        event.set()

    async def test_late_delivery_does_not_reopen_or_bind_old_session(self):
        started, release, delivered = asyncio.Event(), asyncio.Event(), asyncio.Event()
        self.addAsyncCleanup(self._release, release)
        async def late():
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await release.wait()
                delivered.set()
        old = self.session('old', late)
        await old.bind('one'); self.router.changed('one'); await started.wait()
        await asyncio.sleep(.07)
        new = self.session('new')
        await new.bind('two')
        release.set(); await asyncio.wait_for(delivered.wait(), .1)
        self.assertTrue(old.closed); self.assertTrue(old.dirty)
        self.assertEqual(new.instance, 'two'); self.assertFalse(new.closed)
        with self.assertRaisesRegex(SessionError, 'session_closed'):
            await old.bind('two')
