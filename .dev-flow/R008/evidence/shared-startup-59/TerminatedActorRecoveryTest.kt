package com.pantas.debug.controlplane.flutter

import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.atomic.AtomicInteger

class TerminatedActorRecoveryTest {
    @Test fun `terminated actor is rejected but trusted host can recover by token`() = runBlocking {
        val proof=Any();val host=SharedStartup.HostAuthority();val calls=AtomicInteger();val first=CompletableDeferred<Unit>()
        val owner=SharedStartup({ object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome {first.complete(Unit);return if(calls.incrementAndGet()==1) SharedStartup.CloseOutcome.RETRYABLE else SharedStartup.CloseOutcome.SUCCESS}
        } },{_,candidate -> candidate===proof},host)
        val a=owner.attach();val b=owner.attach();val page=owner.register(a,"page");val bpage=owner.register(b,"b-page");val lease=owner.start(a,"cfg","op")
        owner.beginHandler(page,SharedStartup.HandlerPath.LEGACY_HTTP);assertEquals(SharedStartup.StopResult.PENDING,owner.closeRegistration(page,20))
        assertTrue(owner.confirmEnvironmentTerminated(page,proof));withTimeout(500){first.await()}
        val token=withTimeout(1000){while(true){val state=owner.resolveForHost(host,a,"op");if(state is SharedStartup.Resolution.PendingCleanup)return@withTimeout state.token;delay(5)};error("unreachable")}
        assertNull(owner.resolveForHost(SharedStartup.HostAuthority(),a,"op"))
        try { owner.resolveOrAbort(a,"op"); fail("terminated channel queried cleanup") } catch (_:IllegalStateException) {}
        val bCall=owner.beginHandler(bpage,SharedStartup.HandlerPath.LEGACY_HTTP);assertTrue(owner.confirmHandlerCompleted(bCall))
        assertEquals(SharedStartup.StopResult.STALE,owner.releaseAs(a,lease,50))
        assertEquals(SharedStartup.StopResult.STALE,owner.releaseAs(b,lease,50))
        assertEquals(SharedStartup.StopResult.STALE,owner.retryCloseAs(a,lease,50))
        assertEquals(SharedStartup.StopResult.STALE,owner.retryCleanupAs(a,token,50))
        assertEquals(SharedStartup.StopResult.STALE,owner.retryCleanupAs(b,token,50))
        assertEquals(SharedStartup.StopResult.STALE,owner.retryCleanupFromHost(SharedStartup.HostAuthority(),token,50))
        val recovered=withTimeout(1000){while(true){val r=owner.retryCleanupFromHost(host,token,100);if(r==SharedStartup.StopResult.STOPPED)return@withTimeout r;delay(5)};error("unreachable")}
        assertEquals(SharedStartup.StopResult.STOPPED,recovered);assertEquals(2,calls.get())
    }
    @Test fun `termination during engine close wait invalidates its late response without interrupting cleanup`() = runBlocking {
        val proof=Any();val entered=CompletableDeferred<Unit>();val finish=CompletableDeferred<Unit>();val calls=AtomicInteger()
        val owner=SharedStartup({object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome {calls.incrementAndGet();entered.complete(Unit);finish.await();return SharedStartup.CloseOutcome.SUCCESS}
        }},{_,candidate -> candidate===proof})
        val a=owner.attach();val page=owner.register(a,"page");val lease=owner.start(a,"cfg","op")
        owner.beginHandler(page,SharedStartup.HandlerPath.LEGACY_HTTP)
        val waiting=async {owner.releaseAs(a,lease,1000)}
        try {
            withTimeout(500){entered.await()}
            assertEquals(SharedStartup.StopResult.PENDING,owner.closeRegistration(page,20))
            assertTrue(owner.confirmEnvironmentTerminated(page,proof))
            assertEquals(SharedStartup.StopResult.STALE,owner.retryCloseAs(a,lease,50))
            finish.complete(Unit)
            assertEquals(SharedStartup.StopResult.STALE,withTimeout(500){waiting.await()});assertEquals(1,calls.get())
        } finally {finish.complete(Unit)}
    }
}
