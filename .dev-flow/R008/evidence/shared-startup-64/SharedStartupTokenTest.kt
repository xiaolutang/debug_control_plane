package com.pantas.debug.controlplane.flutter

import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class SharedStartupTokenTest {
    @Test fun `startup failure cleanup token retries only confirmed retryable outcome`() = runBlocking {
        val calls=AtomicInteger();val owner=SharedStartup { object: SharedStartup.Resource {
            override fun start() { error("failed") }
            override suspend fun stop(): SharedStartup.CloseOutcome = if(calls.incrementAndGet()==1) SharedStartup.CloseOutcome.RETRYABLE else SharedStartup.CloseOutcome.SUCCESS
        } }
        val engine=owner.attach()
        try { owner.start(engine,"x","op"); fail("must fail") } catch (_:IllegalStateException) {}
        val status=owner.resolveOrAbort(engine,"op") as SharedStartup.Resolution.PendingCleanup
        assertEquals(SharedStartup.StopResult.STOPPED,owner.retryCleanupAs(engine,status.token,500))
        assertEquals(2,calls.get())
        assertEquals(SharedStartup.Resolution.Failed,owner.resolveOrAbort(engine,"op"))
    }
    @Test fun `pending engine detach exposes token for late resource cleanup`() = runBlocking {
        val entered=CountDownLatch(1);val finish=CountDownLatch(1);val firstStop=CompletableDeferred<Unit>();val calls=AtomicInteger()
        val host=SharedStartup.HostAuthority();val owner=SharedStartup({ entered.countDown();check(finish.await(3,TimeUnit.SECONDS));object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome { firstStop.complete(Unit);return if(calls.incrementAndGet()==1) SharedStartup.CloseOutcome.RETRYABLE else SharedStartup.CloseOutcome.SUCCESS }
        } },host)
        val engine=owner.attach();val attempt=async(Dispatchers.Default) { try { owner.start(engine,"x","op");null } catch(e:IllegalStateException){e} }
        try {
            assertTrue(withContext(Dispatchers.IO){entered.await(1,TimeUnit.SECONDS)})
            val token=checkNotNull(owner.detachPending(engine))
            assertEquals(SharedStartup.StopResult.PENDING,owner.retryCleanupFromHost(host,token,50))
            finish.countDown();assertNotNull(withTimeout(1000){attempt.await()});withTimeout(1000){firstStop.await()}
            assertEquals(SharedStartup.StopResult.STOPPED,owner.retryCleanupFromHost(host,token,500));assertEquals(2,calls.get())
        } finally { finish.countDown() }
    }
    @Test fun `uninterruptible startup cancellation preserves unknown until it finishes`() = runBlocking {
        val entered=CountDownLatch(1);val finish=CountDownLatch(1);val stopped=CompletableDeferred<Unit>();val stops=AtomicInteger()
        val owner=SharedStartup { object: SharedStartup.Resource {
            override fun start() { entered.countDown();check(finish.await(3,TimeUnit.SECONDS)) }
            override suspend fun stop():SharedStartup.CloseOutcome { stops.incrementAndGet();stopped.complete(Unit);return SharedStartup.CloseOutcome.SUCCESS }
        } }
        val engine=owner.attach();val attempt=async(Dispatchers.Default) { try{owner.start(engine,"x","op");null}catch(e:IllegalStateException){e} }
        try {
            assertTrue(withContext(Dispatchers.IO){entered.await(1,TimeUnit.SECONDS)})
            val token=checkNotNull(owner.cancelPendingToken(engine,"op"))
            assertEquals(SharedStartup.StopResult.PENDING,owner.retryCleanupAs(engine,token,50));assertEquals(0,stops.get())
            finish.countDown();assertNotNull(withTimeout(1000){attempt.await()});withTimeout(1000){stopped.await()}
            assertEquals(SharedStartup.StopResult.STOPPED,owner.retryCleanupAs(engine,token,500));assertEquals(1,stops.get())
        } finally { finish.countDown() }
    }
    @Test fun `startup failure waiting for cleanup has bounded wait and observable token`() = runBlocking {
        val stopEntered=CompletableDeferred<Unit>();val finish=CompletableDeferred<Unit>()
        val owner=SharedStartup { object:SharedStartup.Resource {
            override fun start() { error("bad") }
            override suspend fun stop():SharedStartup.CloseOutcome { stopEntered.complete(Unit);finish.await();return SharedStartup.CloseOutcome.SUCCESS }
        } }
        val engine=owner.attach()
        try {
            val pending=try{owner.start(engine,"x","op",50);throw AssertionError("expected pending")}catch(e:SharedStartup.StartPending){e}
            withTimeout(200){stopEntered.await()}
            val status=owner.resolveOrAbort(engine,"op") as SharedStartup.Resolution.PendingCleanup
            assertSame(pending.token,status.token)
            assertEquals(SharedStartup.StopResult.PENDING,owner.retryCleanupAs(engine,pending.token,50))
            finish.complete(Unit)
            assertEquals(SharedStartup.StopResult.STOPPED,withTimeout(1000){owner.retryCleanupAs(engine,pending.token,500)})
        } finally { finish.complete(Unit) }
    }
    @Test fun `detach after pending cancellation retains cleanup token`() = runBlocking {
        val entered=CountDownLatch(1);val finish=CountDownLatch(1);val stopped=CompletableDeferred<Unit>()
        val host=SharedStartup.HostAuthority();val owner=SharedStartup({ entered.countDown();check(finish.await(3,TimeUnit.SECONDS));object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome { stopped.complete(Unit);return SharedStartup.CloseOutcome.SUCCESS }
        } },host)
        val engine=owner.attach();val attempt=async(Dispatchers.Default){try{owner.start(engine,"x","op");null}catch(e:IllegalStateException){e}}
        try {
            assertTrue(withContext(Dispatchers.IO){entered.await(1,TimeUnit.SECONDS)})
            assertTrue(owner.cancelPending(engine,"op"))
            val token=(owner.resolveOrAbort(engine,"op") as SharedStartup.Resolution.Cancelled).token
            assertFalse(owner.detach(engine))
            assertSame(token,owner.detachPending(engine))
            finish.countDown();assertNotNull(attempt.await());withTimeout(1000){stopped.await()}
            assertEquals(SharedStartup.StopResult.STOPPED,owner.retryCleanupFromHost(host,token,500))
        } finally { finish.countDown() }
    }

    @Test fun `old cleanup token cannot act on later resource`() = runBlocking {
        val entered=CountDownLatch(1);val finish=CountDownLatch(1);val stopped=CompletableDeferred<Unit>();val count=AtomicInteger()
        val nextEntered=CompletableDeferred<Unit>();val nextFinish=CompletableDeferred<Unit>();val nextStops=AtomicInteger()
        val host=SharedStartup.HostAuthority();val owner=SharedStartup({
            if(count.incrementAndGet()==1) { entered.countDown();check(finish.await(3,TimeUnit.SECONDS)); object:SharedStartup.Resource {
                override fun start() {}
                override suspend fun stop():SharedStartup.CloseOutcome { stopped.complete(Unit);return SharedStartup.CloseOutcome.SUCCESS }
            } } else object:SharedStartup.Resource {
                override fun start() {}
                override suspend fun stop():SharedStartup.CloseOutcome { nextStops.incrementAndGet();nextEntered.complete(Unit);nextFinish.await();return SharedStartup.CloseOutcome.SUCCESS }
            }
        },host)
        val first=owner.attach();val attempt=async(Dispatchers.Default){try{owner.start(first,"x","op");null}catch(e:IllegalStateException){e}}
        try {
            assertTrue(withContext(Dispatchers.IO){entered.await(1,TimeUnit.SECONDS)})
            val token=checkNotNull(owner.detachPending(first));finish.countDown();assertNotNull(attempt.await());withTimeout(1000){stopped.await()}
            assertEquals(SharedStartup.StopResult.STOPPED,owner.retryCleanupFromHost(host,token,500))
            val second=owner.attach();val lease=owner.start(second,"x","new");val close=async{owner.releaseAs(lease.engine,lease,1000)}
            try {
                nextEntered.await();assertEquals(SharedStartup.StopResult.STOPPED,owner.retryCleanupFromHost(host,token,50));assertEquals(1,nextStops.get())
            } finally {nextFinish.complete(Unit);close.await()}
        } finally { finish.countDown();nextFinish.complete(Unit) }
    }

}
