package com.pantas.debug.controlplane.flutter

import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test

class SharedHubOwnerV2Test {
    private val testEngines = java.util.IdentityHashMap<SharedHubOwnerV2, MutableMap<String, SharedHubOwnerV2.Engine>>()
    private suspend fun SharedHubOwnerV2.testEngine(name: String): SharedHubOwnerV2.Engine {
        val mapping = testEngines.getOrPut(this) { mutableMapOf() }
        return mapping[name] ?: attachEngine().also { mapping[name] = it }
    }
    private suspend fun SharedHubOwnerV2.start(name: String, config: String): SharedHubOwnerV2.Lease =
        startOperation(testEngine(name), config, java.util.UUID.randomUUID().toString())
    private suspend fun SharedHubOwnerV2.startOperation(name: String, config: String, operation: String): SharedHubOwnerV2.Lease =
        startOperation(testEngine(name), config, operation)
    private suspend fun SharedHubOwnerV2.resolveOrAbort(name: String, operation: String): SharedHubOwnerV2.Resolution =
        resolveOrAbort(testEngine(name), operation)

    private class R : SharedHubOwnerV2.Resource {
        override val safeRetryAfterFailure: Boolean = true
        var stops = 0
        var entered: CompletableDeferred<Unit>? = null
        var finish: CompletableDeferred<Unit>? = null
        var fail = false
        override fun start() {}
        override suspend fun stop() {
            stops++
            entered?.complete(Unit)
            finish?.await()
            if (fail) error("stop failure")
        }
    }
    @Test fun `stale lease cannot stop newer engine operation`() = runBlocking {
        val resources = mutableListOf<R>()
        val owner = SharedHubOwnerV2 { R().also { resources.add(it) } }
        val old = owner.start("engine", "config")
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.stop(old))
        val current = owner.start("engine", "config")
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.stop(old))
        assertEquals(0, resources.last().stops)
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.stop(current))
    }
    @Test fun `cancelled caller cannot cancel final cleanup`() = runBlocking {
        val resource = R().apply { entered = CompletableDeferred(); finish = CompletableDeferred() }
        val owner = SharedHubOwnerV2 { resource }
        val lease = owner.start("engine", "config")
        val caller = launch { owner.stop(lease) }
        resource.entered!!.await()
        caller.cancelAndJoin()
        val repeat = async { owner.stop(lease) }
        yield()
        assertFalse(repeat.isCompleted)
        resource.finish!!.complete(Unit)
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, repeat.await())
        assertEquals(1, resource.stops)
        val next = owner.start("engine", "config")
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.stop(next))
    }
    @Test fun `failed close is observable and can be retried`() = runBlocking {
        val resource = R().apply { fail = true }
        val owner = SharedHubOwnerV2 { resource }
        val lease = owner.start("engine", "config")
        assertEquals(SharedHubOwnerV2.StopResult.PENDING, owner.stop(lease))
        try { owner.start("other", "config"); fail("should reject during failed cleanup") } catch (_: IllegalStateException) {}
        resource.fail = false
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.stop(lease))
        assertEquals(2, resource.stops)
    }
    @Test fun `failed start closes created resource`() = runBlocking {
        var cleaned = 0
        val owner = SharedHubOwnerV2 { object : SharedHubOwnerV2.Resource {
            override fun start() { error("injected") }
            override suspend fun stop() { cleaned++ }
        } }
        try { owner.start("a", "config"); fail("expected failure") } catch (_: IllegalStateException) {}
        assertEquals("failed resource is cleaned", 1, cleaned)
    }
    @Test fun `two engines share resource and first stop does not close it`() = runBlocking {
        val resource = R()
        var creates = 0
        val owner = SharedHubOwnerV2 { creates++; resource }
        val a = owner.start("a", "config")
        val b = owner.start("b", "config")
        assertEquals(1, creates)
        assertEquals(SharedHubOwnerV2.StopResult.STILL_IN_USE, owner.stop(a))
        assertEquals(0, resource.stops)
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.stop(b))
        assertEquals(1, resource.stops)
    }

    @Test fun `repeated stop returns same completed outcome`() = runBlocking {
        val resource = R()
        val owner = SharedHubOwnerV2 { resource }
        val lease = owner.start("a", "config")
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.stop(lease))
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.stop(lease))
        assertEquals(1, resource.stops)
    }
    @Test fun `hung close returns pending without freeing resource`() = runBlocking {
        val resource = R().apply { entered = CompletableDeferred(); finish = CompletableDeferred() }
        val owner = SharedHubOwnerV2 { resource }
        val lease = owner.start("a", "config")
        assertEquals(SharedHubOwnerV2.StopResult.PENDING, owner.stop(lease, 50))
        try { owner.start("b", "config"); fail("must retain closing resource") } catch (_: IllegalStateException) {}
        resource.finish!!.complete(Unit)
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.stop(lease))
    }
    @Test fun `failed startup cleanup can be retried`() = runBlocking {
        var failCleanup = true
        val owner = SharedHubOwnerV2 { object : SharedHubOwnerV2.Resource {
            override fun start() { error("start failed") }
            override val safeRetryAfterFailure: Boolean = true
            override suspend fun stop() { if (failCleanup) error("cleanup failed") }
        } }
        val failure = try { owner.start("a", "config"); throw AssertionError("start must fail") } catch (e: SharedHubOwnerV2.StartFailure) { e }
        failCleanup = false
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.retryCleanup(failure.token))
    }

    @Test fun `stale cleanup token cannot stop a later connection`() = runBlocking {
        var n = 0
        var failCleanup = true
        val second = R().apply { entered = CompletableDeferred(); finish = CompletableDeferred() }
        val owner = SharedHubOwnerV2 {
            if (n++ == 0) object : SharedHubOwnerV2.Resource {
                override fun start() { error("start failed") }
                override val safeRetryAfterFailure: Boolean = true
            override suspend fun stop() { if (failCleanup) error("cleanup failed") }
            } else second
        }
        val failure = try { owner.start("a", "config"); throw AssertionError("expected failure") } catch (e: SharedHubOwnerV2.StartFailure) { e }
        failCleanup = false
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.retryCleanup(failure.token))
        val current = owner.start("b", "config")
        val pending = async { owner.stop(current) }
        second.entered!!.await()
        assertEquals(SharedHubOwnerV2.StopResult.STALE, owner.retryCleanup(failure.token))
        assertEquals(1, second.stops)
        second.finish!!.complete(Unit)
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, pending.await())
    }

    @Test fun `lost start reply is resolved and retry does not add a lease`() = runBlocking {
        val resource = R()
        var creates = 0
        val owner = SharedHubOwnerV2 { creates++; resource }
        val original = owner.startOperation("a", "config", "op-1")
        val recovered = owner.startOperation("a", "config", "op-1")
        assertSame(original, recovered)
        assertSame(original, (owner.resolveOrAbort("a", "op-1") as SharedHubOwnerV2.Resolution.Active).lease)
        assertEquals(1, creates)
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.stop(recovered))
        assertEquals(1, resource.stops)
    }
    @Test fun `abort before late start prevents resource creation`() = runBlocking {
        var creates = 0
        val owner = SharedHubOwnerV2 { creates++; R() }
        assertEquals(SharedHubOwnerV2.Resolution.Aborted, owner.resolveOrAbort("a", "op-1"))
        try { owner.startOperation("a", "config", "op-1"); fail("aborted operation must not start") } catch (_: IllegalStateException) {}
        assertEquals(0, creates)
    }
    @Test fun `unknown stop failure must not be blindly retried`() = runBlocking {
        var calls = 0
        val owner = SharedHubOwnerV2 { object : SharedHubOwnerV2.Resource {
            override fun start() {}
            override suspend fun stop() { calls++; error("unknown outcome") }
        } }
        val lease = owner.start("a", "config")
        assertEquals(SharedHubOwnerV2.StopResult.PENDING, owner.stop(lease))
        assertEquals(SharedHubOwnerV2.StopResult.PENDING, owner.stop(lease))
        assertEquals(1, calls)
    }

    @Test fun `operation reports closing then stopped instead of active`() = runBlocking {
        val resource = R().apply { entered = CompletableDeferred(); finish = CompletableDeferred() }
        val owner = SharedHubOwnerV2 { resource }
        val lease = owner.startOperation("a", "config", "op")
        val closing = async { owner.stop(lease) }
        resource.entered!!.await()
        assertEquals(SharedHubOwnerV2.Resolution.Closing, owner.resolveOrAbort("a", "op"))
        resource.finish!!.complete(Unit)
        closing.await()
        assertEquals(SharedHubOwnerV2.Resolution.Stopped, owner.resolveOrAbort("a", "op"))
    }
    @Test fun `lost failed start exposes cleanup state and token`() = runBlocking {
        val entered = CompletableDeferred<Unit>()
        val finish = CompletableDeferred<Unit>()
        val owner = SharedHubOwnerV2 { object : SharedHubOwnerV2.Resource {
            override fun start() { error("injected") }
            override suspend fun stop() { entered.complete(Unit); finish.await() }
        } }
        val failed = async { try { owner.startOperation("a", "config", "op"); null } catch (e: SharedHubOwnerV2.StartFailure) { e } }
        entered.await()
        val pending = owner.resolveOrAbort("a", "op")
        assertTrue(pending is SharedHubOwnerV2.Resolution.Cleaning)
        finish.complete(Unit)
        assertNotNull(failed.await())
        assertEquals(SharedHubOwnerV2.Resolution.Failed, owner.resolveOrAbort("a", "op"))
    }

    @Test fun `repeated start while same operation closes cannot return stale lease`() = runBlocking {
        val resource = R().apply { entered = CompletableDeferred(); finish = CompletableDeferred() }
        val owner = SharedHubOwnerV2 { resource }
        val lease = owner.startOperation("a", "config", "op")
        val closing = async { owner.stop(lease) }
        resource.entered!!.await()
        try { owner.startOperation("a", "config", "op"); fail("closing operation cannot return lease") }
        catch (e: IllegalStateException) { assertEquals("operation_closing", e.message) }
        resource.finish!!.complete(Unit)
        closing.await()
        Unit
    }
    @Test fun `failed operation retry keeps cleanup and config distinctions`() = runBlocking {
        val entered = CompletableDeferred<Unit>()
        val finish = CompletableDeferred<Unit>()
        val owner = SharedHubOwnerV2 { object : SharedHubOwnerV2.Resource {
            override fun start() { error("injected") }
            override suspend fun stop() { entered.complete(Unit); finish.await() }
        } }
        val attempt = async { try { owner.startOperation("a", "config", "op"); null } catch (e: SharedHubOwnerV2.StartFailure) { e } }
        entered.await()
        try { owner.startOperation("a", "config", "op"); fail("should be cleaning") }
        catch (e: IllegalStateException) { assertEquals("operation_cleaning", e.message) }
        try { owner.startOperation("a", "other", "op"); fail("config mismatch") }
        catch (e: IllegalArgumentException) { assertEquals("operation_config_conflict", e.message) }
        finish.complete(Unit)
        assertNotNull(attempt.await())
        try { owner.startOperation("a", "config", "op"); fail("must remain failed") }
        catch (e: IllegalStateException) { assertEquals("operation_failed", e.message) }
    }

    @Test fun `retired engine cannot act or leak tombstones into its replacement`() = runBlocking {
        val owner = SharedHubOwnerV2 { R() }
        val old = owner.attachEngine()
        assertEquals(SharedHubOwnerV2.Resolution.Aborted, owner.resolveOrAbort(old, "op"))
        assertTrue(owner.retireEngine(old))
        val fresh = owner.attachEngine()
        val lease = owner.startOperation(fresh, "config", "op")
        try { owner.resolveOrAbort(old, "late"); fail("retired engine must be rejected") } catch (_: IllegalStateException) {}
        assertFalse(owner.retireEngine(fresh))
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.stop(lease))
        assertTrue(owner.retireEngine(fresh))
    }
    @Test fun `retiring engines reclaims operation capacity without reusing identity`() = runBlocking {
        val owner = SharedHubOwnerV2 { R() }
        repeat(1100) {
            val engine = owner.attachEngine()
            assertEquals(SharedHubOwnerV2.Resolution.Aborted, owner.resolveOrAbort(engine, "op"))
            assertTrue(owner.retireEngine(engine))
        }
        val engine = owner.attachEngine()
        val lease = owner.startOperation(engine, "config", "op")
        assertEquals(SharedHubOwnerV2.StopResult.STOPPED, owner.stop(lease))
    }

    @Test fun `one engine exhausting its operation capacity does not block another`() = runBlocking {
        val owner = SharedHubOwnerV2 { R() }
        val first = owner.attachEngine()
        val second = owner.attachEngine()
        repeat(1024) { owner.resolveOrAbort(first, "op-$it") }
        try { owner.resolveOrAbort(first, "overflow"); fail("first engine capacity must be bounded") } catch (_: IllegalStateException) {}
        assertEquals(SharedHubOwnerV2.Resolution.Aborted, owner.resolveOrAbort(second, "other"))
    }

    @Test fun `engine epochs remain unique after owner reconstruction`() = runBlocking {
        val firstOwner = SharedHubOwnerV2 { R() }
        val first = firstOwner.attachEngine()
        val secondOwner = SharedHubOwnerV2 { R() }
        val second = secondOwner.attachEngine()
        assertNotEquals("owner reconstruction must not reuse epoch", first.id, second.id)
    }
    @Test fun `untrusted raw engine strings cannot bypass token validation`() {
        val forbidden = SharedHubOwnerV2::class.java.declaredMethods.filter {
            it.name in listOf("start", "startOperation", "resolveOrAbort") && it.parameterTypes.firstOrNull() == String::class.java
        }
        assertTrue("public raw-string engine entrypoints bypass ownership", forbidden.isEmpty())
    }

    @Test fun `blocking factory cannot prevent other engine resolving`() = runBlocking {
        val entered = java.util.concurrent.CountDownLatch(1)
        val release = java.util.concurrent.CountDownLatch(1)
        val owner = SharedHubOwnerV2 {
            entered.countDown()
            check(release.await(5, java.util.concurrent.TimeUnit.SECONDS))
            R()
        }
        val first = owner.attachEngine()
        val second = owner.attachEngine()
        val starting = async(Dispatchers.Default) { owner.startOperation(first, "config", "start") }
        try {
            assertTrue(withContext(Dispatchers.IO) { entered.await(2, java.util.concurrent.TimeUnit.SECONDS) })
            assertEquals(SharedHubOwnerV2.Resolution.Aborted, withTimeout(200) { owner.resolveOrAbort(second, "unrelated") })
        } finally {
            release.countDown()
            owner.stop(starting.await())
        }
    }

}
