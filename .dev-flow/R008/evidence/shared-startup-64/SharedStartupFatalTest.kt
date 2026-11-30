package com.pantas.debug.controlplane.flutter

import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class SharedStartupFatalTest {
    @Test fun `assertion from factory is visible as unknown and does not unblock other starts`() = runBlocking {
        val calls=AtomicInteger();val owner=SharedStartup { calls.incrementAndGet(); throw AssertionError("partial ownership unknown") }
        val engine=owner.attach();val other=owner.attach()
        val failure=try{owner.start(engine,"x","op",500);throw AssertionError("expected failure")}catch(e:SharedStartup.StartIndeterminate){e}
        assertSame(failure.token,(owner.resolveOrAbort(engine,"op") as SharedStartup.Resolution.Indeterminate).token)
        assertEquals(SharedStartup.StopResult.PENDING,owner.retryCleanupAs(engine,failure.token,50))
        try { owner.start(other,"x","other",50);fail("unknown factory allocation must block") } catch (e:IllegalStateException) { assertEquals("factory_ownership_unknown",e.message) }
        assertEquals(1,calls.get())
    }
    @Test fun `linkage error from factory preserves unknown ownership`() = runBlocking {
        val owner=SharedStartup { throw LinkageError("factory may have allocated") };val engine=owner.attach()
        val failure=try{owner.start(engine,"x","op",500);throw AssertionError("expected failure")}catch(e:SharedStartup.StartIndeterminate){e}
        assertTrue(owner.resolveOrAbort(engine,"op") is SharedStartup.Resolution.Indeterminate)
        assertEquals(SharedStartup.StopResult.PENDING,owner.retryCleanupAs(engine,failure.token,50))
    }
    @Test fun `cancelled factory throwing error preserves outstanding cleanup token`() = runBlocking {
        val entered=CountDownLatch(1);val finish=CountDownLatch(1)
        val owner=SharedStartup { entered.countDown();check(finish.await(3,TimeUnit.SECONDS));throw AssertionError("partial ownership unknown") }
        val engine=owner.attach();val attempt=async(Dispatchers.Default){try{owner.start(engine,"x","op");null}catch(e:IllegalStateException){e}}
        try {
            assertTrue(withContext(Dispatchers.IO){entered.await(1,TimeUnit.SECONDS)})
            val token=checkNotNull(owner.cancelPendingToken(engine,"op"));finish.countDown();assertNotNull(withTimeout(500){attempt.await()})
            delay(100)
            assertEquals(SharedStartup.StopResult.PENDING,owner.retryCleanupAs(engine,token,50))
            val other=owner.attach();try{owner.start(other,"x","op",50);fail("must block")}catch(e:IllegalStateException){assertEquals("factory_ownership_unknown",e.message)}
        } finally { finish.countDown() }
    }
    @Test fun `known returned resource with assertion failure is cleaned and not left starting`() = runBlocking {
        val stops=AtomicInteger();val owner=SharedStartup { object: SharedStartup.Resource {
            override fun start(){throw AssertionError("bad startup")}
            override suspend fun stop():SharedStartup.CloseOutcome {stops.incrementAndGet();return SharedStartup.CloseOutcome.SUCCESS}
        } }
        val engine=owner.attach()
        try{owner.start(engine,"x","op",500);fail("must fail")}catch(e:IllegalStateException){assertEquals("hub_start_failed",e.message)}
        assertEquals(1,stops.get());assertEquals(SharedStartup.Resolution.Failed,owner.resolveOrAbort(engine,"op"))
    }
    @Test fun `linkage error from close remains pending and is not blindly retried`() = runBlocking {
        val calls=AtomicInteger();val owner=SharedStartup { object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome {calls.incrementAndGet();throw LinkageError("unknown effect")}
        } }
        val engine=owner.attach();val lease=owner.start(engine,"x","op")
        assertEquals(SharedStartup.StopResult.PENDING,owner.releaseAs(lease.engine,lease,500))
        assertEquals(SharedStartup.StopResult.PENDING,owner.retryCloseAs(lease.engine,lease,500));assertEquals(1,calls.get())
    }
    @Test fun `ordinary factory exception is unknown unless clean failure was explicitly certified`() = runBlocking {
        val owner=SharedStartup { error("partial allocation may exist") };val engine=owner.attach()
        val failure=try{owner.start(engine,"x","op",500);throw AssertionError("expected failure")}catch(e:SharedStartup.StartIndeterminate){e}
        assertSame(failure.token,(owner.resolveOrAbort(engine,"op") as SharedStartup.Resolution.Indeterminate).token)
        assertEquals(SharedStartup.StopResult.PENDING,owner.retryCleanupAs(engine,failure.token,50))
    }
    @Test fun `joined engine operations receive same unknown ownership token`() = runBlocking {
        val entered=CountDownLatch(1);val finish=CountDownLatch(1)
        val owner=SharedStartup { entered.countDown();check(finish.await(3,TimeUnit.SECONDS));throw LinkageError("unknown") }
        val a=owner.attach();val b=owner.attach()
        val first=async(Dispatchers.Default){try{owner.start(a,"x","a",1000);null}catch(e:SharedStartup.StartIndeterminate){e}}
        val second=async(Dispatchers.Default){try{owner.start(b,"x","b",1000);null}catch(e:SharedStartup.StartIndeterminate){e}}
        try {
            assertTrue(withContext(Dispatchers.IO){entered.await(1,TimeUnit.SECONDS)})
            withTimeout(500){while(owner.resolveOrAbort(a,"a")!=SharedStartup.Resolution.Starting || owner.resolveOrAbort(b,"b")!=SharedStartup.Resolution.Starting) delay(5)}
            finish.countDown()
            val fa=checkNotNull(first.await());val fb=checkNotNull(second.await())
            assertSame(fa.token,fb.token)
            assertEquals(SharedStartup.StopResult.PENDING,owner.retryCleanupAs(a,fa.token,50))
        } finally {finish.countDown()}
    }

}
