package com.pantas.debug.controlplane.flutter

import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.atomic.AtomicInteger

class SharedStartupHandlerTest {
    @Test fun `last release waits for actual handler confirmation not cancelled future`() = runBlocking {
        val stops=AtomicInteger()
        val owner=SharedStartup({ object: SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop(): SharedStartup.CloseOutcome {stops.incrementAndGet();return SharedStartup.CloseOutcome.SUCCESS}
        } })
        val engine=owner.attach();val registration=owner.register(engine,"page");val lease=owner.start(engine,"config","op");val invocation=owner.beginHandler(registration,SharedStartup.HandlerPath.HUB)
        val future=async { awaitCancellation() };future.cancelAndJoin()
        try {
            assertEquals(SharedStartup.StopResult.PENDING,owner.releaseAs(lease.engine,lease,40))
            assertEquals(0,stops.get());assertTrue(owner.resolveOrAbort(engine,"op") is SharedStartup.Resolution.PendingCleanup)
            try { owner.beginHandler(registration,SharedStartup.HandlerPath.HUB);fail("closed registration accepted new invocation") } catch (_:IllegalStateException) {}
            assertTrue(owner.confirmHandlerCompleted(invocation))
            assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(lease.engine,lease,500));assertEquals(1,stops.get())
            assertFalse(owner.confirmHandlerCompleted(invocation))
        } finally { owner.confirmHandlerCompleted(invocation) }
    }
    @Test fun `released engine handler blocks final stop but other engine remains usable`() = runBlocking {
        val stops=AtomicInteger()
        val owner=SharedStartup({ object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop(): SharedStartup.CloseOutcome {stops.incrementAndGet();return SharedStartup.CloseOutcome.SUCCESS}
        } })
        val a=owner.attach();val b=owner.attach();val ar=owner.register(a,"a");val br=owner.register(b,"b");val al=owner.start(a,"config","a");val bl=owner.start(b,"config","b")
        val aCall=owner.beginHandler(ar,SharedStartup.HandlerPath.HUB)
        try {
            assertEquals(SharedStartup.StopResult.PENDING,owner.releaseAs(al.engine,al,40));assertEquals(0,stops.get())
            val bCall=owner.beginHandler(br,SharedStartup.HandlerPath.HUB);assertTrue(owner.confirmHandlerCompleted(bCall))
            assertEquals(SharedStartup.StopResult.PENDING,owner.releaseAs(bl.engine,bl,40));assertEquals(0,stops.get())
            assertTrue(owner.confirmHandlerCompleted(aCall))
            assertEquals(SharedStartup.StopResult.STILL_IN_USE,owner.releaseAs(al.engine,al,500))
            assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(bl.engine,bl,500));assertEquals(1,stops.get())
        } finally {owner.confirmHandlerCompleted(aCall)}
    }
    @Test fun `only validated termination evidence can confirm unfinished handler`() = runBlocking {
        val stops=AtomicInteger();val proof=Any();val host=SharedStartup.HostAuthority()
        val owner=SharedStartup({ object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop(): SharedStartup.CloseOutcome {stops.incrementAndGet();return SharedStartup.CloseOutcome.SUCCESS}
        } }, { _, candidate -> candidate===proof },host)
        val engine=owner.attach();val registration=owner.register(engine,"page");val lease=owner.start(engine,"config","op");val invocation=owner.beginHandler(registration,SharedStartup.HandlerPath.HUB)
        try {
            assertEquals(SharedStartup.StopResult.PENDING,owner.releaseAs(lease.engine,lease,40))
            assertFalse(owner.confirmEnvironmentTerminated(registration,Any()));assertEquals(0,stops.get())
            assertTrue(owner.confirmEnvironmentTerminated(registration,proof))
            assertEquals(SharedStartup.StopResult.STALE,owner.releaseAs(lease.engine,lease,500))
            withTimeout(1000) { while(owner.resolveForHost(host,engine,"op")!=SharedStartup.Resolution.Stopped) delay(5) }
            assertEquals(1,stops.get())
            assertFalse(owner.confirmHandlerCompleted(invocation))
        } finally {owner.confirmHandlerCompleted(invocation)}
    }
    @Test fun `engine cannot start new operation while old handler is unconfirmed`() = runBlocking {
        val owner=SharedStartup({ object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop(): SharedStartup.CloseOutcome = SharedStartup.CloseOutcome.SUCCESS
        } })
        val a=owner.attach();val b=owner.attach();val registration=owner.register(a,"a");val al=owner.start(a,"config","a");val bl=owner.start(b,"config","b")
        val old=owner.beginHandler(registration,SharedStartup.HandlerPath.HUB)
        try {
            assertEquals(SharedStartup.StopResult.PENDING,owner.releaseAs(al.engine,al,40))
            try {owner.start(a,"config","new");fail("closing engine accepted new start")}catch(e:IllegalStateException){assertEquals("engine_closing",e.message)}
            assertTrue(owner.confirmHandlerCompleted(old))
            assertEquals(SharedStartup.StopResult.STILL_IN_USE,owner.releaseAs(al.engine,al,500))
            val fresh=owner.start(a,"config","new")
            assertEquals(SharedStartup.StopResult.STILL_IN_USE,owner.releaseAs(fresh.engine,fresh,500))
            assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(bl.engine,bl,500))
        } finally {owner.confirmHandlerCompleted(old)}
    }
}
