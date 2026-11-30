package com.pantas.debug.controlplane.flutter

import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.atomic.AtomicInteger

class TerminatedRecoveryTest {
    private suspend fun waitForToken(owner: SharedStartup, host:SharedStartup.HostAuthority, engine: SharedStartup.Engine, operation:String): SharedStartup.CleanupToken = withTimeout(1000) {
        while(true) {
            val state=owner.resolveForHost(host,engine,operation)
            if(state is SharedStartup.Resolution.PendingCleanup) return@withTimeout state.token
            delay(5)
        }
        error("unreachable")
    }
    @Test fun `lost lease reply followed by termination exposes retryable cleanup only to owning engine`() = runBlocking {
        val attempts=AtomicInteger();val firstStop=CompletableDeferred<Unit>();val proof=Any();val host=SharedStartup.HostAuthority()
        val owner=SharedStartup({ object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome {
                val n=attempts.incrementAndGet();firstStop.complete(Unit)
                return if(n==1) SharedStartup.CloseOutcome.RETRYABLE else SharedStartup.CloseOutcome.SUCCESS
            }
        } },{_,candidate->candidate===proof},host)
        val a=owner.attach();val b=owner.attach();val page=owner.register(a,"legacy")
        owner.start(a,"cfg","op") // simulates successful reply lost by caller
        owner.beginHandler(page,SharedStartup.HandlerPath.LEGACY_HTTP)
        assertEquals(SharedStartup.StopResult.PENDING,owner.closeRegistration(page,20))
        assertTrue(owner.confirmEnvironmentTerminated(page,proof));withTimeout(500){firstStop.await()}
        val token=waitForToken(owner,host,a,"op")
        assertEquals(SharedStartup.Resolution.Aborted,owner.resolveOrAbort(b,"op"))
        assertEquals(SharedStartup.StopResult.STALE,owner.retryCleanupAs(b,token,50))
        val completed=withTimeout(1000) {
            while (true) {
                val result=owner.retryCleanupFromHost(host,token,100)
                if (result==SharedStartup.StopResult.STOPPED) return@withTimeout result
                assertEquals(SharedStartup.StopResult.PENDING,result)
                delay(5)
            }
            error("unreachable")
        }
        assertEquals(SharedStartup.StopResult.STOPPED,completed)
        assertEquals(2,attempts.get())
        val other=owner.start(b,"cfg","other")
        assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(other.engine,other,500))
    }
    @Test fun `unknown close stays pending and is not retried even for owner`() = runBlocking {
        val attempts=AtomicInteger();val firstStop=CompletableDeferred<Unit>();val proof=Any();val host=SharedStartup.HostAuthority()
        val owner=SharedStartup({object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome {attempts.incrementAndGet();firstStop.complete(Unit);return SharedStartup.CloseOutcome.UNKNOWN}
        }},{_,candidate->candidate===proof},host)
        val a=owner.attach();val b=owner.attach();val page=owner.register(a,"legacy")
        owner.start(a,"cfg","op");owner.beginHandler(page,SharedStartup.HandlerPath.LEGACY_HTTP)
        assertEquals(SharedStartup.StopResult.PENDING,owner.closeRegistration(page,20));assertTrue(owner.confirmEnvironmentTerminated(page,proof))
        withTimeout(500){firstStop.await()};val token=waitForToken(owner,host,a,"op")
        assertEquals(SharedStartup.StopResult.STALE,owner.retryCleanupAs(b,token,50))
        assertEquals(SharedStartup.StopResult.PENDING,owner.retryCleanupFromHost(host,token,500))
        assertEquals(SharedStartup.StopResult.PENDING,owner.retryCleanupFromHost(host,token,500))
        assertEquals(1,attempts.get())
    }
}
