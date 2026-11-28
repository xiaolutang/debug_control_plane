import asyncio
import gc
import time
import unittest

from debug_control_plane.hub.registry import InstanceRegistry, RegistryError


class RegistryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 0
        self.registry = InstanceRegistry(clock=lambda: self.now, timeout=0.01, max_inflight=1)
        self.a = object()
        self.b = object()

    def test_identity_and_old_close(self):
        r = self.registry
        g = r.attach("i", ("d", "a"), self.a)
        h = r.attach("i", ("d", "a"), self.b)
        self.assertGreater(h, g)
        self.assertFalse(r.detach("i", g, self.a))
        self.assertFalse(r.detach("i", h, self.a))
        with self.assertRaisesRegex(RegistryError, "identity_conflict") as conflict:
            r.attach("i", ("other", "a"), object())
        self.assertFalse(conflict.exception.outcome_unknown)
        self.assertEqual(r.entries["i"].generation, h)
        self.assertIs(r.entries["i"].connection, self.b)
        r.attach("j", ("d", "a"), object())
        self.assertEqual(len(r.entries), 2)

    def test_constructor_rejects_invalid_limits(self):
        cases = (
            {"max_inflight": 0},
            {"max_inflight": -1},
            {"max_inflight": 1.5},
            {"max_inflight": True},
            {"timeout": 0},
            {"timeout": -0.5},
            {"offline_after": 0},
            {"offline_after": -30},
        )
        for kwargs in cases:
            with self.subTest(**kwargs):
                with self.assertRaises(ValueError):
                    InstanceRegistry(**kwargs)

    def test_defaults_match_protocol_and_keyword_only(self):
        r = InstanceRegistry()
        self.assertEqual((r.max_inflight, r.timeout, r.offline_after), (64, 10, 30))
        self.assertIs(r.clock, time.monotonic)
        with self.assertRaises(TypeError):
            InstanceRegistry(time.monotonic)

    def test_outcome_unknown_flag_mapping(self):
        for code in ("identity_conflict", "target_offline", "busy"):
            with self.subTest(code=code):
                self.assertFalse(RegistryError(code).outcome_unknown)
        for code in ("connection_lost", "request_timeout"):
            with self.subTest(code=code):
                self.assertTrue(RegistryError(code).outcome_unknown)

    async def test_same_identity_instances_coexist_and_survive_each_other(self):
        r = self.registry
        g1 = r.attach("i1", ("d", "a"), self.a, device_name="phone", app_name="demo")
        g2 = r.attach("i2", ("d", "a"), self.b)
        self.assertEqual(g2, g1 + 1)
        self.assertEqual(set(r.entries), {"i1", "i2"})
        rid1, _, _, f1 = r.begin("i1")
        rid2, _, _, f2 = r.begin("i2")
        self.assertIsInstance(rid1, str)
        self.assertNotEqual(rid1, rid2)
        self.assertTrue(r.resolve("i1", g1, self.a, rid1, "one"))
        self.assertTrue(r.resolve("i2", g2, self.b, rid2, "two"))
        self.assertEqual(await r.wait("i1", g1, self.a, rid1, f1), "one")
        self.assertEqual(await r.wait("i2", g2, self.b, rid2, f2), "two")
        self.assertTrue(r.detach("i1", g1, self.a))
        self.assertFalse(r.entries["i1"].online)
        self.assertTrue(r.entries["i2"].online)
        rid3, _, _, f3 = r.begin("i2")
        self.assertTrue(r.resolve("i2", g2, self.b, rid3, "three"))
        self.assertEqual(await r.wait("i2", g2, self.b, rid3, f3), "three")
        with self.assertRaises(RegistryError) as offline:
            r.live("i1")
        self.assertEqual(offline.exception.code, "target_offline")

    async def test_expired_instance_does_not_affect_refreshed_sibling(self):
        r = self.registry
        r.attach("i1", ("d", "a"), self.a)
        g2 = r.attach("i2", ("d", "a"), self.b)
        self.now = 15
        self.assertTrue(r.pong("i2", g2, self.b))
        self.now = 30
        self.assertEqual(r.expire(), ["i1"])
        self.assertFalse(r.entries["i1"].online)
        rid, _, _, future = r.begin("i2")
        self.assertTrue(r.resolve("i2", g2, self.b, rid, "ok"))
        self.assertEqual(await r.wait("i2", g2, self.b, rid, future), "ok")

    async def test_two_phase_activate_handshake(self):
        r = self.registry
        g = r.attach("i", ("d", "a"), self.a, device_name="phone", app_name="demo", ready=False)
        entry = r.entries["i"]
        self.assertFalse(entry.online)
        with self.assertRaises(RegistryError) as offline:
            r.live("i")
        self.assertEqual(offline.exception.code, "target_offline")
        self.assertFalse(r.activate("i", g + 1, self.a))
        self.assertFalse(r.activate("i", g, object()))
        self.assertFalse(entry.ready)
        self.assertTrue(r.activate("i", g, self.a))
        live = r.live("i")
        self.assertIs(live, entry)
        self.assertEqual(
            (live.identity, live.generation, live.device_name, live.app_name),
            (("d", "a"), g, "phone", "demo"),
        )
        rid, gen, conn, future = r.begin("i")
        self.assertEqual((gen, conn), (g, self.a))
        self.assertTrue(r.resolve("i", g, self.a, rid, "ok"))
        self.assertEqual(await r.wait("i", g, self.a, rid, future), "ok")

    async def test_three_generation_interleave_isolated(self):
        r = self.registry
        c = object()
        g1 = r.attach("i", ("d", "a"), self.a)
        rid1, _, _, future1 = r.begin("i")
        g2 = r.attach("i", ("d", "a"), self.b)
        with self.assertRaisesRegex(RegistryError, "connection_lost"):
            await r.wait("i", g1, self.a, rid1, future1)
        g3 = r.attach("i", ("d", "a"), c)
        self.assertEqual(r.entries["i"].generation, g3)
        self.now = 5
        current = r.entries["i"]
        before = (current.generation, current.last_pong, current.connected, current.ready)
        self.assertFalse(r.detach("i", g1, self.a))
        self.assertFalse(r.detach("i", g2, self.b))
        self.assertFalse(r.pong("i", g1, self.a))
        self.assertFalse(r.pong("i", g2, self.b))
        self.assertFalse(r.pong("i", g3, object()))
        self.assertFalse(r.resolve("i", g1, self.a, rid1, "late"))
        self.assertFalse(r.activate("i", g2, self.b))
        self.assertEqual(
            (current.generation, current.last_pong, current.connected, current.ready), before
        )
        self.assertIs(r.entries["i"], current)
        rid3, gen3, conn3, future3 = r.begin("i")
        self.assertEqual((gen3, conn3), (g3, c))
        self.assertTrue(r.resolve("i", g3, c, rid3, "ok"))
        self.assertEqual(await r.wait("i", g3, c, rid3, future3), "ok")

    async def test_disconnect_and_replacement_fail_inflight(self):
        r = self.registry
        g = r.attach("i", ("d", "a"), self.a)
        rid, _, _, future = r.begin("i")
        h = r.attach("i", ("d", "a"), self.b)
        with self.assertRaisesRegex(RegistryError, "connection_lost"):
            await r.wait("i", g, self.a, rid, future)
        self.assertFalse(r.resolve("i", g, self.a, rid, "late"))
        self.assertEqual(r.entries["i"].generation, h)
        rid, _, _, future = r.begin("i")
        self.assertTrue(r.detach("i", h, self.b))
        with self.assertRaisesRegex(RegistryError, "connection_lost"):
            await r.wait("i", h, self.b, rid, future)

    async def test_limit_timeout_and_late_response(self):
        r = self.registry
        g = r.attach("i", ("d", "a"), self.a)
        rid, _, _, future = r.begin("i")
        with self.assertRaisesRegex(RegistryError, "busy") as full:
            r.begin("i")
        self.assertFalse(full.exception.outcome_unknown)
        self.now = 0.02
        with self.assertRaisesRegex(RegistryError, "request_timeout"):
            await r.wait("i", g, self.a, rid, future)
        self.assertFalse(r.resolve("i", g, self.a, rid, "late"))
        rid2, _, _, f = r.begin("i")
        self.assertTrue(r.resolve("i", g, self.a, rid2, "ok"))
        self.assertEqual(await r.wait("i", g, self.a, rid2, f), "ok")

    async def test_pong_expiry_and_stale_pong(self):
        r = self.registry
        g = r.attach("i", ("d", "a"), self.a)
        rid, _, _, future = r.begin("i")
        self.now = 29
        self.assertEqual(r.expire(), [])
        self.now = 30
        self.assertEqual(r.expire(), ["i"])
        with self.assertRaisesRegex(RegistryError, "connection_lost"):
            await r.wait("i", g, self.a, rid, future)
        self.assertFalse(r.pong("i", g, self.a))

    async def test_expired_response_and_pong_cannot_revive(self):
        r = self.registry
        g = r.attach("i", ("d", "a"), self.a)
        rid, _, _, future = r.begin("i")
        self.now = 30
        self.assertFalse(r.resolve("i", g, self.a, rid, "late"))
        self.assertFalse(r.entries["i"].online)
        with self.assertRaises(RegistryError) as failure:
            await r.wait("i", g, self.a, rid, future)
        self.assertTrue(failure.exception.outcome_unknown)
        self.assertFalse(r.pong("i", g, self.a))
        h = r.attach("i", ("d", "a"), self.b)
        self.now = 60
        self.assertFalse(r.pong("i", h, self.b))
        self.assertFalse(r.entries["i"].online)
        with self.assertRaises(RegistryError) as offline:
            r.begin("i")
        self.assertFalse(offline.exception.outcome_unknown)

    async def test_response_after_deadline_before_wait(self):
        r = self.registry
        g = r.attach("i", ("d", "a"), self.a)
        rid, _, _, future = r.begin("i")
        self.now = 0.02
        self.assertFalse(r.resolve("i", g, self.a, rid, "late"))
        with self.assertRaises(RegistryError) as failure:
            await r.wait("i", g, self.a, rid, future)
        self.assertEqual(failure.exception.code, "request_timeout")
        self.assertTrue(failure.exception.outcome_unknown)
        self.assertFalse(r.entries["i"].pending)

    async def test_abandoned_request_expires_and_releases_capacity(self):
        r = self.registry
        g = r.attach("i", ("d", "a"), self.a)
        rid, _, _, future = r.begin("i")
        self.now = 0.02
        await asyncio.sleep(0.03)
        self.assertEqual(r.entries["i"].pending, {})
        self.assertTrue(future.done())
        self.assertEqual(future.exception().code, "request_timeout")
        new, _, _, second = r.begin("i")
        self.assertTrue(r.resolve("i", g, self.a, new, "ok"))
        self.assertEqual(await r.wait("i", g, self.a, new, second), "ok")

    async def test_unobserved_failures_consumed(self):
        loop = asyncio.get_running_loop()
        errors = []
        prior = loop.get_exception_handler()
        loop.set_exception_handler(lambda loop, ctx: errors.append(ctx))
        try:
            r = self.registry
            g = r.attach("i", ("d", "a"), self.a)
            rid, _, _, future = r.begin("i")
            self.now = 0.02
            self.assertFalse(r.resolve("i", g, self.a, rid, "late"))
            del future
            rid, _, _, future = r.begin("i")
            r.detach("i", g, self.a)
            del future
            await asyncio.sleep(0)
            gc.collect()
            await asyncio.sleep(0)
            self.assertEqual(errors, [])
        finally:
            loop.set_exception_handler(prior)

    async def test_timer_does_not_expire_before_injected_clock(self):
        r = self.registry
        g = r.attach("i", ("d", "a"), self.a)
        rid, _, _, future = r.begin("i")
        waiter = asyncio.create_task(r.wait("i", g, self.a, rid, future))
        await asyncio.sleep(0.02)
        self.assertFalse(future.done())
        self.assertFalse(waiter.done())
        self.assertIn(rid, r.entries["i"].pending)
        self.now = 0.02
        await asyncio.sleep(0.02)
        self.assertEqual((await self._capture(waiter)).code, "request_timeout")

    async def _capture(self, future):
        try:
            await future
        except RegistryError as exc:
            return exc
        self.fail("expected error")

    async def test_cancel_wait_cleans_capacity(self):
        r = self.registry
        g = r.attach("i", ("d", "a"), self.a)
        rid, _, _, future = r.begin("i")
        task = asyncio.create_task(r.wait("i", g, self.a, rid, future))
        await asyncio.sleep(0)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(r.entries["i"].pending)
        rid2, _, _, f = r.begin("i")
        self.assertTrue(r.resolve("i", g, self.a, rid2, "ok"))
        self.assertEqual(await r.wait("i", g, self.a, rid2, f), "ok")


if __name__ == "__main__":
    unittest.main()
