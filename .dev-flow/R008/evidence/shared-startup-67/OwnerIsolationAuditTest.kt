package com.pantas.debug.controlplane.flutter
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.async
import org.junit.Assert.*
import org.junit.Test
class OwnerIsolationAuditTest {
    private fun owner() = SharedStartup { object : SharedStartup.Resource {
        override fun start() {}
        override suspend fun stop() = SharedStartup.CloseOutcome.SUCCESS
    } }
    @Test fun `foreign lease must not be accepted as a completed local release`() = runBlocking {
        val a = owner(); val b = owner()
        val engine = a.attach(); val lease = a.start(engine, "config", "op")
        assertEquals(SharedStartup.StopResult.STOPPED, a.releaseAs(lease.engine,lease))
        assertEquals("foreign lease must be rejected", SharedStartup.StopResult.STALE, b.releaseAs(lease.engine,lease))
    }
    @Test fun `foreign cleanup token must not claim local completion`() = kotlinx.coroutines.runBlocking {
        val entered = java.util.concurrent.CountDownLatch(1)
        val resume = java.util.concurrent.CountDownLatch(1)
        val host=SharedStartup.HostAuthority()
        val a = SharedStartup({
            entered.countDown()
            check(resume.await(3, java.util.concurrent.TimeUnit.SECONDS))
            object : SharedStartup.Resource {
                override fun start() {}
                override suspend fun stop() = SharedStartup.CloseOutcome.SUCCESS
            }
        },host)
        val b = owner()
        val engine = a.attach()
        val start = kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.Default).async {
            try { a.start(engine, "config", "op"); null } catch (e: IllegalStateException) { e }
        }
        try {
            assertTrue(kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) { entered.await(1, java.util.concurrent.TimeUnit.SECONDS) })
            val token = checkNotNull(a.detachPending(engine))
            resume.countDown()
            assertNotNull(kotlinx.coroutines.withTimeout(1000) { start.await() })
            val completed=kotlinx.coroutines.withTimeout(1000) { while (true) { val result=a.retryCleanupFromHost(host,token,50); if(result==SharedStartup.StopResult.STOPPED) return@withTimeout result; kotlinx.coroutines.delay(5) }; error("unreachable") }
            assertEquals(SharedStartup.StopResult.STOPPED,completed)
            val foreign=b.attach()
            assertEquals("foreign cleanup token must be rejected", SharedStartup.StopResult.STALE, b.retryCleanupAs(foreign,token, 1000))
        } finally { resume.countDown() }
    }

    @Test fun `foreign owner cannot confirm or close another owner's registration`() = runBlocking {
        val a=owner();val b=owner();val engine=a.attach();val registration=a.register(engine,"page");val invocation=a.beginHandler(registration,SharedStartup.HandlerPath.LEGACY_HTTP)
        assertEquals(SharedStartup.StopResult.STALE,b.closeRegistration(registration,50))
        assertFalse(b.confirmHandlerCompleted(invocation))
        assertEquals(SharedStartup.StopResult.PENDING,a.closeRegistration(registration,30))
        assertTrue(a.confirmHandlerCompleted(invocation))
        assertEquals(SharedStartup.StopResult.STOPPED,a.closeRegistration(registration,500))
        assertEquals(SharedStartup.StopResult.STALE,b.closeRegistration(registration,50))
    }

}
