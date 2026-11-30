package com.pantas.debug.controlplane.flutter
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test

class MandatoryHostTest {
    @Test fun `owner cannot be constructed without trusted recovery authority`() {
        val unsafe=SharedStartup::class.java.constructors.filter { ctor ->
            ctor.parameterTypes.none { it==SharedStartup.HostAuthority::class.java }
        }
        assertTrue("owner must have no authority-free constructor",unsafe.isEmpty())
    }
    @Test fun `different host cannot inspect or recover owner state`() = runBlocking {
        val host=SharedStartup.HostAuthority();val wrong=SharedStartup.HostAuthority()
        val owner=SharedStartup({object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop()=SharedStartup.CloseOutcome.SUCCESS
        }},host)
        val engine=owner.attach();val lease=owner.start(engine,"cfg","op")
        assertNull(owner.resolveForHost(wrong,engine,"op"))
        assertNotNull(owner.resolveForHost(host,engine,"op"))
        assertEquals(SharedStartup.StopResult.STOPPED,owner.releaseAs(engine,lease,500))
    }
    @Test fun `runtime cannot pass null host authority`() {
        val constructor=SharedStartup::class.java.constructors.single { it.parameterCount==2 }
        val factory: () -> SharedStartup.Resource = { object:SharedStartup.Resource {
            override fun start() {}
            override suspend fun stop()=SharedStartup.CloseOutcome.SUCCESS
        } }
        try { constructor.newInstance(factory,null);fail("null host must not construct owner") }
        catch(e:java.lang.reflect.InvocationTargetException) { assertTrue(e.cause is NullPointerException) }
    }

}
