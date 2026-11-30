package com.pantas.debug.controlplane.flutter
import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.atomic.AtomicInteger
class TerminatedActorAuditTest {
    @Test fun `terminated actor cannot retry pending close over old channel`() = runBlocking {
        val proof=Any();val calls=AtomicInteger();val first=CompletableDeferred<Unit>()
        val owner=SharedStartup({ object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome {
                val call=calls.incrementAndGet();first.complete(Unit)
                return if(call==1) SharedStartup.CloseOutcome.RETRYABLE else SharedStartup.CloseOutcome.SUCCESS
            }
        } }, { _,candidate -> candidate===proof })
        val engine=owner.attach();val reg=owner.register(engine,"page");val lease=owner.start(engine,"cfg","op")
        owner.beginHandler(reg,SharedStartup.HandlerPath.LEGACY_HTTP)
        assertEquals(SharedStartup.StopResult.PENDING,owner.closeRegistration(reg,20))
        assertTrue(owner.confirmEnvironmentTerminated(reg,proof))
        withTimeout(500) { first.await() }
        // A synchronization loop lets the background close publish RETRYABLE.
        delay(50)
        assertEquals("a terminated caller must be rejected",SharedStartup.StopResult.STALE,owner.retryCloseAs(engine,lease,500))
        assertEquals("stale actor must not trigger another stop",1,calls.get())
    }
}
