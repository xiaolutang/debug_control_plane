package com.pantas.debug.controlplane.flutter
import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.atomic.AtomicInteger

class PlaneRegistrationTest {
    private fun owner()=SharedStartup { object:SharedStartup.Resource {
        override fun start() {}
        override suspend fun stop()=SharedStartup.CloseOutcome.SUCCESS
    } }
    @Test fun `page handler is registered and invoked without hub connection`() = runBlocking {
        val owner=owner();val engine=owner.attach();val registration=owner.register(engine,"page")
        val invocation=owner.beginHandler(registration)
        assertEquals(SharedStartup.StopResult.PENDING,owner.closeRegistration(registration,40))
        try {owner.beginHandler(registration);fail("closing registration accepted handler")}catch(_:IllegalStateException){}
        assertTrue(owner.confirmHandlerCompleted(invocation))
        assertEquals(SharedStartup.StopResult.STOPPED,owner.closeRegistration(registration,500))
        assertTrue(owner.detach(engine))
    }
    @Test fun `handler started before hub is tracked across final hub release`() = runBlocking {
        val stops=AtomicInteger();val owner=SharedStartup { object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop():SharedStartup.CloseOutcome {stops.incrementAndGet();return SharedStartup.CloseOutcome.SUCCESS}
        } }
        val engine=owner.attach();val registration=owner.register(engine,"page");val invocation=owner.beginHandler(registration)
        val hub=owner.start(engine,"config","op")
        try {
            assertEquals(SharedStartup.StopResult.PENDING,owner.release(hub,40));assertEquals(0,stops.get())
            assertTrue(owner.confirmHandlerCompleted(invocation))
            assertEquals(SharedStartup.StopResult.STOPPED,owner.release(hub,500));assertEquals(1,stops.get())
            val later=owner.beginHandler(registration)
            assertTrue(owner.confirmHandlerCompleted(later))
            assertEquals(SharedStartup.StopResult.STOPPED,owner.closeRegistration(registration,500))
        } finally {owner.confirmHandlerCompleted(invocation)}
    }
    @Test fun `closing page generation cannot confirm replacement generation`() = runBlocking {
        val owner=owner();val engine=owner.attach();val first=owner.register(engine,"page");val old=owner.beginHandler(first)
        assertEquals(SharedStartup.StopResult.PENDING,owner.closeRegistration(first,40))
        try {owner.register(engine,"page");fail("duplicate pending page")}catch(_:IllegalStateException){}
        assertTrue(owner.confirmHandlerCompleted(old));assertEquals(SharedStartup.StopResult.STOPPED,owner.closeRegistration(first,500))
        val fresh=owner.register(engine,"page");val current=owner.beginHandler(fresh)
        assertFalse(owner.confirmHandlerCompleted(old));assertEquals(SharedStartup.StopResult.PENDING,owner.closeRegistration(fresh,40))
        assertTrue(owner.confirmHandlerCompleted(current));assertEquals(SharedStartup.StopResult.STOPPED,owner.closeRegistration(fresh,500))
    }
}
