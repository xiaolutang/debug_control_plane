package com.pantas.debug.controlplane.flutter
import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.atomic.AtomicInteger

class HubLegacyIsolationTest {
    @Test fun `legacy handler and registration continue while hub drains existing invocation`() = runBlocking {
        val stops=AtomicInteger();val owner=SharedStartup { object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome {stops.incrementAndGet();return SharedStartup.CloseOutcome.SUCCESS}
        } }
        val a=owner.attach();val b=owner.attach();val hubPage=owner.register(a,"hub-page");val lease=owner.start(a,"cfg","hub")
        val hubCall=owner.beginHandler(hubPage,SharedStartup.HandlerPath.HUB)
        try {
            assertEquals(SharedStartup.StopResult.PENDING,owner.releaseAs(lease.engine,lease,40));assertEquals(0,stops.get())
            val httpPage=owner.register(b,"http-page")
            val httpCall=owner.beginHandler(httpPage,SharedStartup.HandlerPath.LEGACY_HTTP)
            assertTrue(owner.confirmHandlerCompleted(httpCall));assertEquals(SharedStartup.StopResult.STOPPED,owner.closeRegistration(httpPage,100))
            try {owner.beginHandler(hubPage,SharedStartup.HandlerPath.HUB);fail("closing hub accepted request")}catch(_:IllegalStateException){}
            assertEquals(0,stops.get());assertTrue(owner.confirmHandlerCompleted(hubCall))
            assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(lease.engine,lease,500));assertEquals(1,stops.get())
        } finally {owner.confirmHandlerCompleted(hubCall)}
    }
    @Test fun `legacy execution survives hub stop but its own registration still drains`() = runBlocking {
        val stops=AtomicInteger();val owner=SharedStartup { object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome {stops.incrementAndGet();return SharedStartup.CloseOutcome.SUCCESS}
        } }
        val engine=owner.attach();val page=owner.register(engine,"page");val legacy=owner.beginHandler(page,SharedStartup.HandlerPath.LEGACY_HTTP)
        val hub=owner.start(engine,"cfg","hub")
        try {
            assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(hub.engine,hub,500));assertEquals(1,stops.get())
            assertEquals(SharedStartup.StopResult.PENDING,owner.closeRegistration(page,40))
            assertTrue(owner.confirmHandlerCompleted(legacy));assertEquals(SharedStartup.StopResult.STOPPED,owner.closeRegistration(page,500))
        } finally {owner.confirmHandlerCompleted(legacy)}
    }
    @Test fun `new hub requests routed through surviving connection do not extend released engine reference`() = runBlocking {
        val owner=SharedStartup { object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome=SharedStartup.CloseOutcome.SUCCESS
        } }
        val a=owner.attach();val b=owner.attach();val page=owner.register(a,"page");val al=owner.start(a,"cfg","a");val bl=owner.start(b,"cfg","b")
        val old=owner.beginHandler(page,SharedStartup.HandlerPath.HUB)
        try {
            assertEquals(SharedStartup.StopResult.PENDING,owner.releaseAs(al.engine,al,40))
            val fresh=owner.beginHandler(page,SharedStartup.HandlerPath.HUB)
            try {
                assertTrue(owner.confirmHandlerCompleted(old))
                assertEquals(SharedStartup.StopResult.STILL_IN_USE,owner.releaseAs(al.engine,al,100))
                assertEquals(SharedStartup.StopResult.PENDING,owner.releaseAs(bl.engine,bl,40))
                assertTrue(owner.confirmHandlerCompleted(fresh))
                assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(bl.engine,bl,500))
            } finally {owner.confirmHandlerCompleted(fresh)}
        } finally {owner.confirmHandlerCompleted(old)}
    }

    @Test fun `terminated registration engine can drain hub request without owning hub lease`() = runBlocking {
        val proof=Any();val owner=SharedStartup({ object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome=SharedStartup.CloseOutcome.SUCCESS
        } }, { _, candidate -> candidate===proof })
        val a=owner.attach();val b=owner.attach();val page=owner.register(b,"page");val hub=owner.start(a,"cfg","hub")
        val call=owner.beginHandler(page,SharedStartup.HandlerPath.HUB)
        try {
            assertEquals(SharedStartup.StopResult.PENDING,owner.releaseAs(hub.engine,hub,40))
            assertTrue(owner.confirmEnvironmentTerminated(page,proof))
            assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(hub.engine,hub,500))
            try {owner.beginHandler(page,SharedStartup.HandlerPath.LEGACY_HTTP);fail("terminated engine accepted handler")}catch(_:IllegalStateException){}
            assertFalse(owner.confirmHandlerCompleted(call))
        } finally {owner.confirmHandlerCompleted(call)}
    }

}
