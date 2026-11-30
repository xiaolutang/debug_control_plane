package com.pantas.debug.controlplane.flutter

import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.atomic.AtomicInteger

class SharedHubOwnerTest {
    private suspend inline fun <reified T : Throwable> expectFailure(crossinline block: suspend () -> Unit) {
        try { block(); fail("expected ${T::class.java.name}") } catch (e: Throwable) { if (e !is T) throw e }
    }
    private class Resource : SharedHubOwner.Resource {
        var starts = 0
        var stops = 0
        override fun start() { starts++ }
        override suspend fun stop() { stops++ }
    }
    @Test fun `same config shares one resource and final release stops it`() = runBlocking {
        val created = mutableListOf<Resource>()
        val owner = SharedHubOwner { Resource().also { created.add(it) } }
        val a = owner.start("a", "hub1")
        val b = owner.start("b", "hub1")
        assertSame(a, b)
        assertEquals(1, created.size)
        owner.stop("a")
        assertEquals(0, created.single().stops)
        owner.stop("b")
        assertEquals(1, created.single().stops)
    }
    @Test fun `conflicting config and duplicate engine do not change references`() = runBlocking {
        val resource = Resource()
        val owner = SharedHubOwner { resource }
        owner.start("a", "hub1")
        expectFailure<IllegalStateException> { owner.start("a", "hub1") }
        expectFailure<IllegalArgumentException> { owner.start("b", "hub2") }
        owner.stop("a")
        assertEquals(1, resource.stops)
    }
    @Test fun `concurrent engines create one resource`() = runBlocking {
        val count = AtomicInteger()
        val owner = SharedHubOwner { count.incrementAndGet(); Resource() }
        val handles = (0 until 20).map { async(Dispatchers.Default) { owner.start(it.toString(), "hub1") } }.awaitAll()
        assertEquals(1, count.get())
        assertTrue(handles.all { it === handles.first() })
        (0 until 20).forEach { owner.stop(it.toString()) }
    }
    @Test fun `failed start leaves owner reusable`() = runBlocking {
        var first = true
        val resource = Resource()
        val owner = SharedHubOwner { if (first) { first = false; error("injected") } else resource }
        expectFailure<IllegalStateException> { owner.start("a", "hub1") }
        assertSame(resource, owner.start("a", "hub1"))
        owner.stop("a")
        assertEquals(1, resource.stops)
    }
    @Test fun `acquire cannot cross a pending final stop`() = runBlocking {
        val entered = CompletableDeferred<Unit>()
        val finish = CompletableDeferred<Unit>()
        val owner = SharedHubOwner { object : SharedHubOwner.Resource {
            override fun start() {}
            override suspend fun stop() { entered.complete(Unit); finish.await() }
        } }
        owner.start("a", "hub1")
        val closing = async { owner.stop("a") }
        entered.await()
        expectFailure<IllegalStateException> { owner.start("b", "hub1") }
        finish.complete(Unit)
        closing.await()
        owner.start("b", "hub1")
        owner.stop("b")
    }
    @Test fun `failure after resource creation is cleaned before retry`() = runBlocking {
        var stopped = 0
        val owner = SharedHubOwner { object : SharedHubOwner.Resource {
            override fun start() { error("injected") }
            override suspend fun stop() { stopped++ }
        } }
        expectFailure<IllegalStateException> { owner.start("a", "hub1") }
        assertEquals("failed resource must be cleaned", 1, stopped)
    }

}
