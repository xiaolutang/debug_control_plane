package com.pantas.debug.controlplane.flutter
import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class TerminatedEngineAuditTest {
    @Test fun `verified terminated engine cannot gain late hub lease`() = runBlocking {
        val entered=CountDownLatch(1); val resume=CountDownLatch(1); val starts=AtomicInteger();val proof=Any()
        val owner=SharedStartup({ entered.countDown();check(resume.await(3,TimeUnit.SECONDS));object:SharedStartup.Resource {
            override fun start() { starts.incrementAndGet() }
            override suspend fun stop()=SharedStartup.CloseOutcome.SUCCESS
        } },{_,candidate -> candidate === proof})
        val engine=owner.attach();val registration=owner.register(engine,"legacy");owner.beginHandler(registration,SharedStartup.HandlerPath.LEGACY_HTTP)
        val attempt=async(Dispatchers.Default) { try { owner.start(engine,"hub","op",1000) } catch (_:IllegalStateException) { null } }
        try {
            assertTrue(withContext(Dispatchers.IO) { entered.await(1,TimeUnit.SECONDS) })
            assertEquals(SharedStartup.StopResult.PENDING,owner.closeRegistration(registration,20))
            assertTrue(owner.confirmEnvironmentTerminated(registration,proof))
            resume.countDown()
            val lease=withTimeout(1500) { attempt.await() }
            try { assertNull("terminated engine must not receive a lease",lease) }
            finally { if (lease!=null) owner.releaseAs(lease.engine,lease,1000) }
        } finally { resume.countDown() }
    }
    @Test fun `terminating one pending engine keeps the other engine connection`() = runBlocking {
        val entered=CountDownLatch(1);val resume=CountDownLatch(1);val starts=AtomicInteger();val proof=Any()
        val owner=SharedStartup({entered.countDown();check(resume.await(3,TimeUnit.SECONDS));object:SharedStartup.Resource {
            override fun start(){starts.incrementAndGet()}
            override suspend fun stop()=SharedStartup.CloseOutcome.SUCCESS
        }},{_,candidate->candidate===proof})
        val a=owner.attach();val b=owner.attach();val reg=owner.register(a,"legacy");owner.beginHandler(reg,SharedStartup.HandlerPath.LEGACY_HTTP)
        val first=async(Dispatchers.Default){try{owner.start(a,"hub","a",1000)}catch(_:IllegalStateException){null}}
        try {
            assertTrue(withContext(Dispatchers.IO){entered.await(1,TimeUnit.SECONDS)})
            val second=async(start=CoroutineStart.UNDISPATCHED){owner.start(b,"hub","b",1000)}
            assertEquals(SharedStartup.Resolution.Starting,owner.resolveOrAbort(b,"b"))
            assertEquals(SharedStartup.StopResult.PENDING,owner.closeRegistration(reg,20))
            assertTrue(owner.confirmEnvironmentTerminated(reg,proof))
            resume.countDown()
            assertNull(withTimeout(1500){first.await()})
            val bLease=withTimeout(1500){second.await()};assertEquals(1,starts.get())
            assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(bLease.engine,bLease,500))
        } finally {resume.countDown()}
    }
    @Test fun `dispatch must specify its route explicitly`() {
        val defaults=SharedStartup::class.java.declaredMethods.filter{it.name.startsWith("beginHandler") && it.name.endsWith("$"+"default")}
        assertTrue("a default legacy route could bypass the hub drain",defaults.isEmpty())
    }

    @Test fun `termination releases existing engine reference but preserves other engine`() = runBlocking {
        val proof=Any();val host=SharedStartup.HostAuthority();val owner=SharedStartup({ object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop()=SharedStartup.CloseOutcome.SUCCESS
        }},{_,candidate->candidate===proof},host)
        val a=owner.attach();val b=owner.attach();val ar=owner.register(a,"a-page");val br=owner.register(b,"b-page")
        owner.start(a,"hub","a");val bl=owner.start(b,"hub","b")
        owner.beginHandler(ar,SharedStartup.HandlerPath.LEGACY_HTTP)
        assertEquals(SharedStartup.StopResult.PENDING,owner.closeRegistration(ar,20))
        assertTrue(owner.confirmEnvironmentTerminated(ar,proof))
        withTimeout(1000){while(owner.resolveForHost(host,a,"a")!=SharedStartup.Resolution.Stopped)delay(5)}
        val bCall=owner.beginHandler(br,SharedStartup.HandlerPath.HUB);assertTrue(owner.confirmHandlerCompleted(bCall))
        assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(bl.engine,bl,500))
        assertEquals(SharedStartup.StopResult.STOPPED,owner.closeRegistration(br,500))
    }

}
