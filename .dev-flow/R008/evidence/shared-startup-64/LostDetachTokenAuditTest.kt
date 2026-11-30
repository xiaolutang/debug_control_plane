package com.pantas.debug.controlplane.flutter
import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class LostDetachTokenAuditTest {
    @Test fun `host recovers retry token if pending detach reply is lost`() = runBlocking {
        val entered=CountDownLatch(1);val resume=CountDownLatch(1);val stopped=CompletableDeferred<Unit>();val calls=AtomicInteger()
        val host=SharedStartup.HostAuthority()
        val owner=SharedStartup({entered.countDown();check(resume.await(3,TimeUnit.SECONDS));object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome {calls.incrementAndGet();stopped.complete(Unit);return SharedStartup.CloseOutcome.RETRYABLE}
        }},host)
        val engine=owner.attach()
        val attempt=async(Dispatchers.Default) { try { owner.start(engine,"cfg","op",1000);null } catch(e:IllegalStateException) { e } }
        try {
            assertTrue(withContext(Dispatchers.IO) { entered.await(1,TimeUnit.SECONDS) })
            assertNotNull(owner.detachPending(engine)) // Simulate losing this response/token.
            resume.countDown()
            assertNotNull(withTimeout(1000) { attempt.await() })
            withTimeout(1000) { stopped.await() }
            val recovered=owner.resolveForHost(host,engine,"op")
            assertNotNull("host must be able to recover the cleanup token after a lost detach response",recovered)
        } finally { resume.countDown() }
    }
}
