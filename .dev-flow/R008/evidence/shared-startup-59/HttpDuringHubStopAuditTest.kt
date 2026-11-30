package com.pantas.debug.controlplane.flutter
import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test

class HttpDuringHubStopAuditTest {
    @Test fun `hub stop does not block independent legacy registration on another engine`() = runBlocking {
        val stopEntered=CompletableDeferred<Unit>()
        val finishStop=CompletableDeferred<Unit>()
        val owner=SharedStartup { object: SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop(): SharedStartup.CloseOutcome {
                stopEntered.complete(Unit); finishStop.await(); return SharedStartup.CloseOutcome.SUCCESS
            }
        } }
        val a=owner.attach(); val b=owner.attach()
        val legacy=owner.register(b,"legacy")
        val hub=owner.start(a,"config","hub")
        val stop=async { owner.releaseAs(hub.engine,hub,1000) }
        try {
            withTimeout(1000) { stopEntered.await() }
            val invocation=owner.beginHandler(legacy,SharedStartup.HandlerPath.LEGACY_HTTP)
            assertTrue(owner.confirmHandlerCompleted(invocation))
        } finally {
            finishStop.complete(Unit)
            stop.await()
            owner.closeRegistration(legacy)
        }
    }
    @Test fun `hub stop does not block independent new legacy registration`() = runBlocking {
        val entered=CompletableDeferred<Unit>();val finish=CompletableDeferred<Unit>()
        val owner=SharedStartup { object: SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop(): SharedStartup.CloseOutcome { entered.complete(Unit);finish.await();return SharedStartup.CloseOutcome.SUCCESS }
        } }
        val a=owner.attach();val b=owner.attach();val hub=owner.start(a,"config","hub")
        val stop=async { owner.releaseAs(hub.engine,hub,1000) }
        try { withTimeout(1000) { entered.await() }; val registration=owner.register(b,"new-page");owner.closeRegistration(registration) }
        finally { finish.complete(Unit);stop.await() }
        Unit
    }

}
