import asyncio
import gc
import time
import unittest

from debug_control_plane.hub.protocol import MAX_SAFE_INTEGER
from debug_control_plane.hub.registry import (
    CapabilitySync,
    InstanceRegistry,
    RegistryError,
    SyncError,
)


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


class CapabilitySyncTests(unittest.IsolatedAsyncioTestCase):
    """R009-BF007 per-instance capability synchronizer scenarios (tasks.md)."""

    def setUp(self):
        self.now = 0
        self.registry = InstanceRegistry(clock=lambda: self.now)
        self.a = object()
        self.b = object()
        self.g = self.registry.attach("i", ("d", "a"), self.a)

    def sync(self):
        return self.registry.entries["i"].sync

    def test_sync_anchor_shape_and_mounting(self):
        fresh = CapabilitySync(generation=99)
        self.assertEqual(
            (
                fresh.generation,
                fresh.observed_revision,
                fresh.event_watermark,
                fresh.committed_revision,
                fresh.view,
                fresh.valid,
            ),
            (99, 0, -1, 0, None, False),
        )
        self.assertTrue(fresh.refresh_inflight)  # a new generation starts a full fetch
        self.assertIs(self.registry.sync_state("i"), self.sync())
        self.assertIsNone(self.registry.sync_state("missing"))

    def test_scenario1_active_snapshot_before_same_revision_event(self):
        r, s = self.registry, self.sync()
        revision, view = r.sync_query_commit("i", self.g, self.a, 4, ["caps@4"])
        self.assertEqual((revision, view), (4, ["caps@4"]))
        self.assertEqual(
            (s.committed_revision, s.event_watermark, s.notification_pending),
            (4, -1, False),
        )
        # The same-revision event after the proactive snapshot must still fire
        # the notification: the snapshot commit did not advance event_watermark.
        self.assertEqual(r.sync_event("i", self.g, self.a, 4), "applied")
        self.assertEqual((s.event_watermark, s.observed_revision), (4, 4))
        self.assertTrue(s.notification_pending)
        self.assertTrue(s.refresh_inflight)
        # Neither a background nor an active snapshot commit may clear the
        # pending signal or move the event watermark (test matrix: 快照不得清待发信号).
        self.assertEqual(r.sync_snapshot("i", self.g, self.a, 4, ["caps@4"]), "committed")
        r.sync_query_commit("i", self.g, self.a, 4, ["caps@4"])
        self.assertEqual(s.event_watermark, 4)
        self.assertTrue(s.notification_pending)

    def test_scenario2_snapshot_keeps_lagging_then_converges(self):
        r, s = self.registry, self.sync()
        base = s.refresh_ticket
        for revision in range(1, 6):
            with self.subTest(revision=revision):
                self.assertEqual(r.sync_event("i", self.g, self.a, revision), "applied")
                self.assertEqual(s.event_watermark, revision)  # events never starved
                self.assertEqual(
                    r.sync_snapshot("i", self.g, self.a, revision - 1, [f"caps@{revision - 1}"]),
                    "dropped",
                )
                self.assertEqual(s.committed_revision, 0)
                self.assertTrue(s.refresh_inflight)  # re-fetch re-armed, never deadlocked
                self.assertEqual(s.refresh_ticket, base + revision)
        # Events stop; the snapshot catches up and the tracks converge.
        self.assertEqual(r.sync_snapshot("i", self.g, self.a, 5, ["caps@5"]), "committed")
        self.assertEqual(
            (s.committed_revision, s.observed_revision, s.event_watermark, s.valid),
            (5, 5, 5, True),
        )

    def test_scenario3_duplicate_gap_reconnect_silent_loss(self):
        r = self.registry
        # Revision gap 3 -> 7: no waiting for the missing 4-6, one full fetch.
        s = self.sync()
        self.assertEqual(r.sync_event("i", self.g, self.a, 3), "applied")
        self.assertEqual(r.sync_snapshot("i", self.g, self.a, 3, ["caps@3"]), "committed")
        self.assertEqual(r.sync_event("i", self.g, self.a, 7), "applied")
        self.assertEqual(r.sync_snapshot("i", self.g, self.a, 7, ["caps@7"]), "committed")
        self.assertEqual((s.observed_revision, s.committed_revision), (7, 7))
        # Duplicate and late (<= watermark) signals are idempotent.
        before = (s.event_watermark, s.refresh_ticket, s.notification_pending, s.refresh_inflight)
        for revision in (7, 4):
            with self.subTest(duplicate=revision):
                self.assertEqual(r.sync_event("i", self.g, self.a, revision), "duplicate")
        self.assertEqual(
            (s.event_watermark, s.refresh_ticket, s.notification_pending, s.refresh_inflight),
            before,
        )
        # Reconnect: the new generation rebuilds from zero; late old-generation
        # results and signals must not write into it.
        g2 = r.attach("i", ("d", "a"), self.b)
        new_sync = r.sync_state("i")
        self.assertIsNot(new_sync, s)
        self.assertEqual(
            (
                new_sync.observed_revision,
                new_sync.event_watermark,
                new_sync.committed_revision,
                new_sync.valid,
            ),
            (0, -1, 0, False),
        )
        self.assertTrue(new_sync.refresh_inflight)  # full re-fetch on the new generation
        with self.subTest(late="snapshot"):
            self.assertEqual(r.sync_snapshot("i", self.g, self.a, 7, ["late"]), "stale")
        with self.subTest(late="event"):
            self.assertEqual(r.sync_event("i", self.g, self.a, 9), "stale")
        self.assertEqual(
            (new_sync.observed_revision, new_sync.event_watermark, new_sync.committed_revision),
            (0, -1, 0),
        )
        # The new generation converges on its own signals and snapshot.
        self.assertEqual(r.sync_event("i", g2, self.b, 2), "applied")
        self.assertEqual(r.sync_snapshot("i", g2, self.b, 2, ["caps@2"]), "committed")
        self.assertEqual(new_sync.committed_revision, 2)
        # Silent loss of the last event: no signal, no action (the state layer
        # schedules no timers of its own) — reads keep serving the last
        # verified view unchanged; only an active query recovers.
        self.assertEqual(r.sync_read("i"), (2, ["caps@2"]))
        revision, view = r.sync_query_commit("i", g2, self.b, 9, ["caps@9"])
        self.assertEqual((revision, view), (9, ["caps@9"]))
        self.assertEqual(new_sync.committed_revision, 9)

    def test_scenario4_barrier_anchor_5_7_6(self):
        r, s = self.registry, self.sync()
        self.assertEqual(r.sync_event("i", self.g, self.a, 5), "applied")
        self.assertEqual(r.sync_snapshot("i", self.g, self.a, 5, ["caps@5"]), "committed")
        self.assertEqual(r.sync_event("i", self.g, self.a, 7), "applied")
        ticket = s.refresh_ticket
        # snapshot 6 >= committed 5 but < observed 7: drop + re-fetch.
        self.assertEqual(r.sync_snapshot("i", self.g, self.a, 6, ["caps@6"]), "dropped")
        self.assertEqual((s.committed_revision, s.view), (5, ["caps@5"]))
        self.assertTrue(s.refresh_inflight)
        self.assertEqual(s.refresh_ticket, ticket + 1)  # re-fetch scheduled
        self.assertEqual(r.sync_snapshot("i", self.g, self.a, 7, ["caps@7"]), "committed")
        # Dual: an active snapshot committed a higher revision; a late result
        # below committed_revision must not overwrite it.
        r.sync_query_commit("i", self.g, self.a, 9, ["caps@9"])
        self.assertEqual(r.sync_snapshot("i", self.g, self.a, 8, ["late@8"]), "dropped")
        self.assertEqual((s.committed_revision, s.view), (9, ["caps@9"]))
        # Boundary: exactly equal to observed/committed must commit (>=, not >).
        self.assertEqual(r.sync_event("i", self.g, self.a, 9), "applied")
        self.assertEqual(r.sync_snapshot("i", self.g, self.a, 9, ["caps@9"]), "committed")

    def test_scenario5_query_rechecks_generation_and_epoch(self):
        r = self.registry
        s = self.sync()
        binding = {"epoch": 11, "held": 11}

        def epoch_check():
            return binding["epoch"] == binding["held"]

        revision, view = r.sync_query_commit(
            "i", self.g, self.a, 3, ["caps@3"], epoch_check=epoch_check
        )
        self.assertEqual((revision, view), (3, ["caps@3"]))
        # The binding epoch flips before the query returns: reject, no commit.
        binding["epoch"] = 12
        with self.assertRaises(SyncError) as failure:
            r.sync_query_commit("i", self.g, self.a, 4, ["caps@4"], epoch_check=epoch_check)
        self.assertEqual(failure.exception.code, "binding_changed")
        self.assertEqual((s.committed_revision, s.view), (3, ["caps@3"]))
        # The read path rechecks the epoch before returning the verified view.
        binding["epoch"] = 11
        self.assertEqual(r.sync_read("i", epoch_check=epoch_check), (3, ["caps@3"]))
        binding["epoch"] = 12
        with self.assertRaises(SyncError) as failure:
            r.sync_read("i", epoch_check=epoch_check)
        self.assertEqual(failure.exception.code, "binding_changed")
        binding["epoch"] = 11
        # The connection is replaced mid-query: the old generation is rejected
        # and the new generation's sync stays untouched.
        g2 = r.attach("i", ("d", "a"), self.b)
        with self.assertRaises(SyncError) as failure:
            r.sync_query_commit("i", self.g, self.a, 5, ["caps@5"], epoch_check=epoch_check)
        self.assertEqual(failure.exception.code, "stale_generation")
        self.assertEqual(r.entries["i"].sync.committed_revision, 0)
        # Offline targets fail through the established registry code.
        r.detach("i", g2, self.b)
        with self.assertRaises(RegistryError) as offline:
            r.sync_read("i")
        self.assertEqual(offline.exception.code, "target_offline")
        self.assertIsNone(r.sync_state("i"))

    def test_refresh_failure_explicit_unavailable_and_bounded_recovery(self):
        r, s = self.registry, self.sync()
        with self.assertRaises(SyncError) as failure:
            r.sync_read("i")
        self.assertEqual(failure.exception.code, "unavailable")
        self.assertEqual(r.sync_event("i", self.g, self.a, 3), "applied")
        ticket = s.refresh_ticket
        self.assertTrue(r.sync_fail("i", self.g, self.a))
        self.assertFalse(s.valid)
        self.assertFalse(s.refresh_inflight)
        self.assertFalse(s.refresh_requested)
        # No auto-retry: a duplicate signal does not recover either.
        self.assertEqual(r.sync_event("i", self.g, self.a, 3), "duplicate")
        self.assertEqual(s.refresh_ticket, ticket)
        with self.assertRaises(SyncError) as failure:
            r.sync_read("i")
        self.assertEqual(failure.exception.code, "unavailable")
        # Recovery trigger 1: the next (new) signal re-arms a full refresh.
        self.assertEqual(r.sync_event("i", self.g, self.a, 4), "applied")
        self.assertEqual(s.refresh_ticket, ticket + 1)
        self.assertEqual(r.sync_snapshot("i", self.g, self.a, 4, ["caps@4"]), "committed")
        self.assertEqual(r.sync_read("i"), (4, ["caps@4"]))
        # Recovery trigger 2 (reconnect) is covered by scenario 3.
        # Recovery trigger 3: an active query re-verifies the view.
        r.sync_fail("i", self.g, self.a)
        self.assertFalse(s.valid)
        r.sync_query_commit("i", self.g, self.a, 6, ["caps@6"])
        self.assertEqual(r.sync_read("i"), (6, ["caps@6"]))
        # A stale failure report must not poison a newer generation.
        g2 = r.attach("i", ("d", "a"), self.b)
        self.assertEqual(r.sync_snapshot("i", g2, self.b, 2, ["caps@2"]), "committed")
        self.assertTrue(r.entries["i"].sync.valid)
        self.assertFalse(r.sync_fail("i", self.g, self.a))
        self.assertTrue(r.entries["i"].sync.valid)

    def test_revision_boundaries_and_defensive_checks(self):
        r, s = self.registry, self.sync()
        # revision 0 is a legal first signal: the -1 watermark sentinel lets it fire.
        self.assertEqual(r.sync_event("i", self.g, self.a, 0), "applied")
        self.assertEqual((s.event_watermark, s.observed_revision), (0, 0))
        self.assertTrue(s.notification_pending)
        self.assertEqual(r.sync_snapshot("i", self.g, self.a, 0, []), "committed")
        # Upper bound next to the safe integer limit.
        self.assertEqual(r.sync_event("i", self.g, self.a, MAX_SAFE_INTEGER), "applied")
        self.assertEqual(s.event_watermark, MAX_SAFE_INTEGER)
        self.assertEqual(
            r.sync_snapshot("i", self.g, self.a, MAX_SAFE_INTEGER, ["caps@max"]), "committed"
        )
        for bad in (True, 1.5, "3", -1, MAX_SAFE_INTEGER + 1):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    r.sync_event("i", self.g, self.a, bad)
                with self.assertRaises(ValueError):
                    r.sync_snapshot("i", self.g, self.a, bad, [])

    async def test_interleaved_event_beats_returning_snapshot(self):
        r, s = self.registry, self.sync()
        r.sync_event("i", self.g, self.a, 2)
        returned = asyncio.Event()

        async def in_flight_snapshot():
            await returned.wait()
            return r.sync_snapshot("i", self.g, self.a, 2, ["caps@2"])

        task = asyncio.create_task(in_flight_snapshot())
        await asyncio.sleep(0)  # the snapshot is in flight, parked at the gate
        ticket = s.refresh_ticket
        self.assertTrue(s.refresh_inflight or s.refresh_requested)
        # An event lands while the snapshot is in flight.
        self.assertEqual(r.sync_event("i", self.g, self.a, 5), "applied")
        returned.set()
        self.assertEqual(await task, "dropped")  # revision 2 < observed 5
        self.assertTrue(s.refresh_inflight)
        self.assertEqual(s.refresh_ticket, ticket + 1)  # exactly one re-fetch
        self.assertEqual(r.sync_snapshot("i", self.g, self.a, 5, ["caps@5"]), "committed")
        self.assertEqual(
            (s.committed_revision, s.observed_revision, s.event_watermark), (5, 5, 5)
        )

    async def test_interleaved_generation_switch_beats_returning_snapshot(self):
        r = self.registry
        r.sync_event("i", self.g, self.a, 4)
        returned = asyncio.Event()

        async def in_flight_snapshot():
            await returned.wait()
            return r.sync_snapshot("i", self.g, self.a, 4, ["caps@4"])

        task = asyncio.create_task(in_flight_snapshot())
        await asyncio.sleep(0)
        g2 = r.attach("i", ("d", "a"), self.b)  # reconnect while the snapshot is out
        new_sync = r.sync_state("i")
        returned.set()
        self.assertEqual(await task, "stale")  # old-generation result purely dropped
        self.assertEqual((new_sync.observed_revision, new_sync.committed_revision), (0, 0))
        self.assertTrue(new_sync.refresh_inflight)
        self.assertEqual(r.sync_snapshot("i", g2, self.b, 1, ["caps@1"]), "committed")


if __name__ == "__main__":
    unittest.main()
