package com.pantas.debug.controlplane.flutter

import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class SharedStartupTest {
    private class R : SharedStartup.Resource {
        var starts = 0
        var stops = 0
        var failStart = false
        var failStop = false
        override fun start() { starts++; if (failStart) error("failed start") }
        override suspend fun stop(): SharedStartup.CloseOutcome { stops++; return if (failStop) SharedStartup.CloseOutcome.UNKNOWN else SharedStartup.CloseOutcome.SUCCESS }
    }
    @Test fun `blocked factory does not lock unrelated resolve`() = runBlocking {
        val entered=CountDownLatch(1); val release=CountDownLatch(1)
        val owner=SharedStartup { entered.countDown(); check(release.await(3,TimeUnit.SECONDS)); R() }
        val a=owner.attach(); val b=owner.attach()
        val pending=async(Dispatchers.Default) { owner.start(a,"x","one") }
        try {
            assertTrue(withContext(Dispatchers.IO) { entered.await(1,TimeUnit.SECONDS) })
            assertEquals(SharedStartup.Resolution.Aborted,withTimeout(200) { owner.resolveOrAbort(b,"other") })
        } finally { release.countDown(); pending.await() }
    }
    @Test fun `concurrent same config creates and starts once`() = runBlocking {
        val calls=AtomicInteger(); val r=R(); val owner=SharedStartup { calls.incrementAndGet(); r }
        val engines=(1..20).map { owner.attach() }
        val results=engines.mapIndexed { i,e -> async(Dispatchers.Default) { owner.start(e,"x","op$i") } }.awaitAll()
        assertEquals(1,calls.get()); assertEquals(1,r.starts)
        assertEquals(20,results.distinct().size)
        for (result in results) owner.releaseAs(result.engine,result)
        assertEquals(1,r.stops)
    }
    @Test fun `different config is rejected during pending startup`() = runBlocking {
        val entered=CountDownLatch(1); val release=CountDownLatch(1)
        val owner=SharedStartup { entered.countDown(); check(release.await(3,TimeUnit.SECONDS)); R() }
        val a=owner.attach();val b=owner.attach()
        val pending=async(Dispatchers.Default) { owner.start(a,"x","one") }
        try {
            assertTrue(withContext(Dispatchers.IO) { entered.await(1,TimeUnit.SECONDS) })
            try { withTimeout(300) { owner.start(b,"other","two") }; fail("should reject mismatch") } catch (_: IllegalArgumentException) {}
        } finally { release.countDown(); pending.await().let { owner.releaseAs(it.engine,it) } }
    }
    @Test fun `cancelled caller can resolve committed operation`() = runBlocking {
        val entered=CountDownLatch(1);val release=CountDownLatch(1); val r=R()
        val owner=SharedStartup { entered.countDown(); check(release.await(3,TimeUnit.SECONDS)); r }
        val a=owner.attach();val job=async(Dispatchers.Default) { owner.start(a,"x","op") }
        try {
            assertTrue(withContext(Dispatchers.IO) { entered.await(1,TimeUnit.SECONDS) })
            job.cancelAndJoin()
            assertEquals(SharedStartup.Resolution.Starting,owner.resolveOrAbort(a,"op"))
            release.countDown()
            val outcome=withTimeout(1000) { while (true) { val result=owner.resolveOrAbort(a,"op"); if (result is SharedStartup.Resolution.Active) return@withTimeout result; delay(5) }; error("unreachable") }
            assertSame(outcome.lease,owner.start(a,"x","op"));owner.releaseAs(outcome.lease.engine,outcome.lease)
        } finally { release.countDown() }
        Unit
    }
    @Test fun `preemptive abort stops late request`() = runBlocking {
        var count=0;val owner=SharedStartup { count++; R() }; val a=owner.attach()
        assertEquals(SharedStartup.Resolution.Aborted,owner.resolveOrAbort(a,"op"))
        try { owner.start(a,"x","op");fail("aborted") } catch (_: IllegalStateException) {}
        assertEquals(0,count)
    }
    @Test fun `start failure waits for cleanup and exposes failed terminal result`() = runBlocking {
        val resource=R().apply { failStart=true };val owner=SharedStartup { resource };val a=owner.attach()
        try { owner.start(a,"x","op");fail("must fail") } catch (_: IllegalStateException) {}
        assertEquals(1,resource.stops)
        assertEquals(SharedStartup.Resolution.Failed,owner.resolveOrAbort(a,"op"))
    }
    @Test fun `failed cleanup stays observable and refuses new resources`() = runBlocking {
        val resource=R().apply { failStart=true;failStop=true };val owner=SharedStartup { resource };val a=owner.attach();val b=owner.attach()
        try { owner.start(a,"x","op");fail("must fail") } catch (_: IllegalStateException) {}
        assertTrue(owner.resolveOrAbort(a,"op") is SharedStartup.Resolution.PendingCleanup)
        try { owner.start(b,"x","other");fail("must remain closing") } catch (_: IllegalStateException) {}
        assertEquals(1,resource.stops)
    }
    @Test fun `blocked cleanup is visible and cannot freeze other resolve`() = runBlocking {
        val entered=CompletableDeferred<Unit>(); val finish=CompletableDeferred<Unit>()
        val owner=SharedStartup { object : SharedStartup.Resource {
            override fun start() { error("failed") }
            override suspend fun stop(): SharedStartup.CloseOutcome { entered.complete(Unit); finish.await(); return SharedStartup.CloseOutcome.SUCCESS }
        } }
        val a=owner.attach();val b=owner.attach()
        val attempt=async { try { owner.start(a,"x","op"); null } catch (e: Exception) { e } }
        try {
            entered.await()
            assertTrue(withTimeout(200) { owner.resolveOrAbort(a,"op") } is SharedStartup.Resolution.PendingCleanup)
            assertEquals(SharedStartup.Resolution.Aborted,withTimeout(200) { owner.resolveOrAbort(b,"other") })
        } finally { finish.complete(Unit); assertNotNull(attempt.await()) }
        assertEquals(SharedStartup.Resolution.Failed,owner.resolveOrAbort(a,"op"))
    }

    @Test fun `factory exception does not strand unrelated engines`() = runBlocking {
        var attempts=0
        val owner=SharedStartup { if (attempts++==0) throw SharedStartup.FactoryCleanFailure("factory failed with cleanup confirmed") else R() }
        val a=owner.attach(); val b=owner.attach()
        try { owner.start(a,"x","one"); fail("must fail") } catch (_: IllegalStateException) {}
        assertEquals(SharedStartup.Resolution.Failed,owner.resolveOrAbort(a,"one"))
        val lease=owner.start(b,"y","two")
        owner.releaseAs(lease.engine,lease)
        Unit
    }
    @Test fun `same operation retry with different config never creates second resource`() = runBlocking {
        val resource=R();var count=0;val owner=SharedStartup { count++;resource };val a=owner.attach()
        val lease=owner.start(a,"x","op")
        try { owner.start(a,"different","op");fail("config mismatch") } catch (_: IllegalArgumentException) {}
        assertEquals(1,count);owner.releaseAs(lease.engine,lease)
        Unit
    }

    @Test fun `pending last release remains closing and caller cancellation does not cancel close`() = runBlocking {
        val entered=CompletableDeferred<Unit>(); val finish=CompletableDeferred<Unit>(); val calls=AtomicInteger()
        val owner=SharedStartup { object : SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop(): SharedStartup.CloseOutcome { calls.incrementAndGet(); entered.complete(Unit); finish.await(); return SharedStartup.CloseOutcome.SUCCESS }
        } }
        val engine=owner.attach(); val lease=owner.start(engine,"x","op")
        val caller=async { owner.releaseAs(lease.engine,lease, 40) }
        try {
            entered.await()
            assertEquals(SharedStartup.StopResult.PENDING,withTimeout(300) { caller.await() })
            assertTrue(owner.resolveOrAbort(engine,"op") is SharedStartup.Resolution.PendingCleanup)
            finish.complete(Unit)
            assertEquals(SharedStartup.StopResult.STOPPED,withTimeout(1000) { owner.releaseAs(lease.engine,lease,500) })
            assertEquals(1,calls.get())
            assertEquals(SharedStartup.Resolution.Stopped,owner.resolveOrAbort(engine,"op"))
        } finally { finish.complete(Unit); caller.cancelAndJoin() }
    }
    @Test fun `cancelled release waiter leaves close running`() = runBlocking {
        val entered=CompletableDeferred<Unit>(); val finish=CompletableDeferred<Unit>(); val calls=AtomicInteger()
        val owner=SharedStartup { object : SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop(): SharedStartup.CloseOutcome { calls.incrementAndGet(); entered.complete(Unit); finish.await(); return SharedStartup.CloseOutcome.SUCCESS }
        } }
        val engine=owner.attach(); val lease=owner.start(engine,"x","op")
        val caller=async { owner.releaseAs(lease.engine,lease, 1000) }
        try { entered.await(); caller.cancel(); withTimeout(200) { caller.join() }; finish.complete(Unit)
            assertEquals(SharedStartup.StopResult.STOPPED,withTimeout(1000) { owner.releaseAs(lease.engine,lease,500) })
            assertEquals(1,calls.get())
        } finally { finish.complete(Unit); caller.cancelAndJoin() }
    }
    @Test fun `unknown close is never retried but retryable close can be retried`() = runBlocking {
        val calls=AtomicInteger(); var result=SharedStartup.CloseOutcome.UNKNOWN
        val owner=SharedStartup { object : SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop(): SharedStartup.CloseOutcome { calls.incrementAndGet(); return result }
        } }
        val engine=owner.attach();val lease=owner.start(engine,"x","op")
        assertEquals(SharedStartup.StopResult.PENDING,owner.releaseAs(lease.engine,lease,200))
        result=SharedStartup.CloseOutcome.SUCCESS
        assertEquals(SharedStartup.StopResult.PENDING,owner.retryCloseAs(lease.engine,lease,200))
        assertEquals(1,calls.get())
        val retryCalls=AtomicInteger()
        val retryOwner=SharedStartup { object : SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop(): SharedStartup.CloseOutcome = if (retryCalls.incrementAndGet()==1) SharedStartup.CloseOutcome.RETRYABLE else SharedStartup.CloseOutcome.SUCCESS
        } }
        val retryEngine=retryOwner.attach();val retryLease=retryOwner.start(retryEngine,"x","op")
        assertEquals(SharedStartup.StopResult.PENDING,retryOwner.releaseAs(retryLease.engine,retryLease,200))
        assertEquals(SharedStartup.StopResult.STOPPED,retryOwner.retryCloseAs(retryLease.engine,retryLease,200))
        assertEquals(2,retryCalls.get())
    }
    @Test fun `cancelling last pending start disposes late resource`() = runBlocking {
        val entered=CountDownLatch(1);val finish=CountDownLatch(1);val stopped=CompletableDeferred<Unit>();val starts=AtomicInteger()
        val owner=SharedStartup { entered.countDown(); check(finish.await(3,TimeUnit.SECONDS)); object : SharedStartup.Resource {
            override fun start() { starts.incrementAndGet() }
            override suspend fun stop(): SharedStartup.CloseOutcome { stopped.complete(Unit); return SharedStartup.CloseOutcome.SUCCESS }
        } }
        val engine=owner.attach(); val attempt=async(Dispatchers.Default) { try { owner.start(engine,"x","op"); null } catch (e: IllegalStateException) { e } }
        try { assertTrue(withContext(Dispatchers.IO) { entered.await(1,TimeUnit.SECONDS) })
            assertTrue(owner.cancelPending(engine,"op"))
            assertTrue(owner.resolveOrAbort(engine,"op") is SharedStartup.Resolution.Cancelled)
            finish.countDown()
            assertNotNull(withTimeout(1000) { attempt.await() })
            withTimeout(1000) { stopped.await() }
            assertTrue(owner.resolveOrAbort(engine,"op") is SharedStartup.Resolution.Cancelled)
            assertEquals("no startup with no remaining interest",0,starts.get())
        } finally { finish.countDown() }
    }
    @Test fun `engine detaching during factory cannot resurrect resource`() = runBlocking {
        val entered=CountDownLatch(1);val finish=CountDownLatch(1);val stopped=CompletableDeferred<Unit>()
        val owner=SharedStartup { entered.countDown(); check(finish.await(3,TimeUnit.SECONDS)); object : SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop(): SharedStartup.CloseOutcome { stopped.complete(Unit); return SharedStartup.CloseOutcome.SUCCESS }
        } }
        val engine=owner.attach();val attempt=async(Dispatchers.Default) { try { owner.start(engine,"x","op"); null } catch (e: IllegalStateException) { e } }
        try { assertTrue(withContext(Dispatchers.IO) { entered.await(1,TimeUnit.SECONDS) })
            assertNotNull(owner.detachPending(engine)); finish.countDown()
            assertNotNull(withTimeout(1000) { attempt.await() }); withTimeout(1000) { stopped.await() }
            try { owner.resolveOrAbort(engine,"op"); fail("detached engine accepted") } catch (_: IllegalStateException) {}
        } finally { finish.countDown() }
    }

    @Test fun `engine cannot detach while its failed startup cleanup is unconfirmed`() = runBlocking {
        val entered=CompletableDeferred<Unit>(); val finish=CompletableDeferred<Unit>()
        val owner=SharedStartup { object : SharedStartup.Resource {
            override fun start() { error("failed") }
            override suspend fun stop(): SharedStartup.CloseOutcome { entered.complete(Unit); finish.await(); return SharedStartup.CloseOutcome.SUCCESS }
        } }
        val engine=owner.attach(); val job=async { try { owner.start(engine,"x","op"); null } catch (e: Exception) { e } }
        try { entered.await(); assertFalse(owner.detach(engine)); finish.complete(Unit); assertNotNull(job.await()); assertTrue(owner.detach(engine)) }
        finally { finish.complete(Unit) }
    }

}
