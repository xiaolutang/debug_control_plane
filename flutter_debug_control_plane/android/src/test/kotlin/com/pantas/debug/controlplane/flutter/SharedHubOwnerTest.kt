package com.pantas.debug.controlplane.flutter

import com.pantas.debug.controlplane.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.flow.toList
import io.flutter.plugin.common.MethodChannel
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.advanceTimeBy
import java.util.concurrent.Executor
import org.junit.Assert.*
import org.junit.Test
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class SharedHubOwnerTest {
    // Holding the socket open keeps the actual OkHttp connection in its initial handshake.
    private class Fixture : AutoCloseable {
        val server = ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"))
        val config = HubConfig("ws://127.0.0.1:${server.localPort}/app", "d", "device", "a", "app")
        val creations = AtomicInteger()
        val closes = AtomicInteger()
        val leases = mutableListOf<SharedHubLease>()
        val sockets = mutableListOf<Socket>()
        init { server.soTimeout = 4000 }

        fun transport(): Transport {
            creations.incrementAndGet()
            return object : Transport by FakeTransport() {
                override suspend fun close() { closes.incrementAndGet() }
            }
        }

        suspend fun acquire(engine: Long, config: HubConfig = this.config): SharedHubLease =
            PlaneCarrier.acquireHub(engine, config) { transport() }.also { synchronized(leases) { leases.add(it) } }

        fun accept() { sockets.add(server.accept()) }

        override fun close() {
            try {
                runBlocking {
                    val exits = leases.map { it.release() }
                    leases.forEach { it.confirmEnvironmentTerminated() }
                    withTimeout(5000) { exits.forEach { it.awaitCleanup() } }
                }
            } finally {
                sockets.forEach { it.close() }
                server.close()
            }
        }
    }

    private fun cap(id: String, run: suspend () -> Unit = {}) = BridgeCapability(
        id, CapabilityScope.page(id), listOf(Resource("GET", listOf(id))), emptyList(),
        emptyFlow(), { emptyMap() }, { _, _, _ -> run(); mapOf("id" to id) },
    )

    private suspend fun expectCode(code: String, block: suspend () -> Unit) {
        try { block(); fail("expected $code") }
        catch (e: IllegalStateException) { assertEquals(code, e.message) }
    }

    @Test fun concurrentOwnersAndStaleLease() = runBlocking {
        Fixture().use { f ->
            val start = CompletableDeferred<Unit>()
            val joins = listOf(1L, 1L, 2L).map { id -> async(Dispatchers.Default) {
                start.await()
                runCatching { f.acquire(id) }
            } }
            start.complete(Unit)
            val results = joins.awaitAll()
            val leases = results.mapNotNull { it.getOrNull() }
            val a = leases.single { it.engine == 1L }
            val b = leases.single { it.engine == 2L }
            assertEquals("hub_already_started", results.single { it.isFailure }.exceptionOrNull()?.message)
            f.accept()
            assertSame(a.plane, b.plane)
            assertSame(a.state, b.state)
            assertEquals(1, f.creations.get())
            expectCode("hub_already_started") { f.acquire(1) }
            val aDisposed = AtomicInteger()
            a.register(cap("a")) { aDisposed.incrementAndGet() }
            b.register(cap("b"))
            a.release().awaitCleanup()
            assertEquals(setOf("b"), b.plane.registeredIds)
            assertTrue(b.plane.dispatchHub(RouteRequest("GET", listOf("b"))) is RouteResult.Ok)
            assertEquals(1, aDisposed.get())
            val replacement = f.acquire(1)
            a.release().awaitCleanup()
            b.release().awaitCleanup()
            expectCode("hub_already_started") { f.acquire(1) }
            assertEquals(0, f.closes.get())
            val exits = List(2) { async(Dispatchers.Default) { replacement.release().awaitCleanup() } }
            exits.awaitAll()
            assertEquals(1, f.closes.get())
        }
    }

    @Test fun fullConfigConflict() = runBlocking {
        Fixture().use { f ->
            // Normal production factory, including the default plane transport.
            val a = PlaneCarrier.acquireHub(1, f.config).also { f.leases.add(it) }
            f.accept()
            for (other in listOf(f.config.copy(appName = "other"), f.config.copy(deviceName = "other"),
                f.config.copy(url = "ws://localhost:${f.server.localPort}/app"),
                f.config.copy(deviceId = "other"), f.config.copy(appId = "other"))) {
                expectCode("hub_config_conflict") { f.acquire(2, other) }
            }
            a.register(cap("original"))
            assertTrue(a.plane.dispatchHub(RouteRequest("GET", listOf("original"))) is RouteResult.Ok)
            a.release().awaitCleanup()
            assertEquals(HubConnectionPhase.STOPPED, a.state.value.phase)
        }
    }

    @Test fun failedStartRollsBack() = runBlocking {
        Fixture().use { f ->
            val entered = CountDownLatch(1)
            val resume = CountDownLatch(1)
            val first = async(Dispatchers.IO) {
                runCatching {
                    PlaneCarrier.acquireHub(1, f.config.copy(appId = "")) {
                        entered.countDown()
                        check(resume.await(4, TimeUnit.SECONDS))
                        f.transport()
                    }
                }.exceptionOrNull()
            }
            try {
                assertTrue(entered.await(4, TimeUnit.SECONDS))
                val submitted = CountDownLatch(1)
                val other = async(Dispatchers.IO) {
                    submitted.countDown()
                    runCatching { f.acquire(2) }
                }
                assertTrue(submitted.await(4, TimeUnit.SECONDS))
                resume.countDown()
                assertTrue(first.await() is IllegalArgumentException)
                val joined = other.await().getOrElse {
                    assertEquals("hub_closing", it.message)
                    f.acquire(2)
                }
                assertEquals(1, f.closes.get())
                f.acquire(1).release().awaitCleanup()
                joined.release().awaitCleanup()
                assertEquals(2, f.closes.get())
            } finally { resume.countDown() }
        }
    }

    @Test fun serviceOwnsItsMountedResources() = runBlocking {
        Fixture().use { f ->
            val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            val plane = PlaneCarrier.mount(f.transport(), scope)
            val client = HubClient(f.config, plane)
            try {
                expectCode("hub_service_ownership_required") { f.acquire(1) }
                client.start()
                f.accept()
                PlaneCarrier.mountServiceHub(plane, f.config, client)
                plane.register(cap("service"))
                val lease = f.acquire(1)
                assertSame(plane, lease.plane)
                assertSame(client.state, lease.state)
                lease.register(cap("plugin"))
                val subscription = lease.subscribe()
                lease.release().awaitCleanup()
                withTimeout(4000) { subscription.events.toList() }
                assertEquals(setOf("service"), plane.registeredIds)
                assertTrue(plane.dispatchHub(RouteRequest("GET", listOf("service"))) is RouteResult.Ok)
                assertNotEquals(HubConnectionPhase.STOPPED, client.state.value.phase)
                assertEquals(0, f.closes.get())
            } finally {
                f.leases.forEach { it.release().awaitCleanup() }
                PlaneCarrier.unmount()
                client.stop()
                plane.stop()
                scope.cancel()
            }
        }
    }

    @Test fun serviceRemovalAndReplacementPreserveTheNewRegistration() = runBlocking {
        Fixture().use { f ->
            val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            val plane = PlaneCarrier.mount(f.transport(), scope)
            val client = HubClient(f.config, plane)
            try {
                client.start()
                PlaneCarrier.mountServiceHub(plane, f.config, client)
                val plugin = f.acquire(1)
                val old = cap("shared")
                val releaseHandler = CompletableDeferred<Unit>()
                val entered = CompletableDeferred<Unit>()
                val registration = plugin.register(cap("shared") {
                    entered.complete(Unit)
                    releaseHandler.await()
                })
                val call = launch { plane.dispatchHub(RouteRequest("GET", listOf("shared"))) }
                try {
                    withTimeout(4000) { entered.await() }
                    val serviceClose = plane.closeBegin(old.scope, old.id)
                    plane.register(old) // Same key, different registration and owner.
                    val exit = plugin.release()
                    assertTrue(exit.pendingCleanup)
                    assertEquals(setOf("shared"), plane.registeredIds)
                    expectCode("hub_registration_closed") { registration.beginInvocation() }
                    releaseHandler.complete(Unit)
                    call.join()
                    exit.awaitCleanup()
                    assertTrue(plane.dispatchHub(RouteRequest("GET", listOf("shared"))) is RouteResult.Ok)
                    plane.closeAwait(serviceClose) // The service still owns its close handle.
                } finally { releaseHandler.complete(Unit); call.cancelAndJoin() }

                val removed = f.acquire(2)
                removed.register(cap("already-removed"))
                plane.closeAwait(plane.closeBegin(CapabilityScope.page("already-removed"), "already-removed"))
                removed.release().awaitCleanup()
                val next = f.acquire(3)
                next.register(cap("service-stops"))
                plane.stop()
                client.stop()
                PlaneCarrier.unmount()
                next.release().awaitCleanup()
                assertEquals(1, f.closes.get())
            } finally {
                f.leases.forEach { it.release().awaitCleanup() }
                PlaneCarrier.unmount()
                client.stop()
                plane.stop()
                scope.cancel()
            }
        }
    }

    @Test fun originalCoreHandleWaitsForCollectorWhenSameObjectIsRegisteredAgain() = runBlocking {
        Fixture().use { f ->
            val lease = f.acquire(1)
            val entered = CompletableDeferred<Unit>()
            val retiring = CompletableDeferred<Unit>()
            val allowCleanup = CompletableDeferred<Unit>()
            val replacementCollecting = CompletableDeferred<Unit>()
            val sendReplacementEvent = CompletableDeferred<Unit>()
            val collections = AtomicInteger()
            val stream = flow<DebugEvent> {
                if (collections.incrementAndGet() == 1) {
                    entered.complete(Unit)
                    try { awaitCancellation() } finally {
                        retiring.complete(Unit)
                        withContext(NonCancellable) { allowCleanup.await() }
                    }
                } else {
                    replacementCollecting.complete(Unit)
                    sendReplacementEvent.await()
                    emit(DebugEvent("replacement_update"))
                    awaitCancellation()
                }
            }
            val capability = object : Capability by cap("same") { override fun events() = stream }
            val original = lease.plane.registerOwned(capability)
            try {
                withTimeout(4000) { entered.await() }
                val closed = lease.plane.closeBegin(capability.scope, capability.id)
                withTimeout(4000) { retiring.await() }
                lease.plane.register(capability)
                withTimeout(4000) { replacementCollecting.await() }
                original.closeBegin()
                val drain = async(start = CoroutineStart.UNDISPATCHED) { original.closeAwait() }
                assertFalse(drain.isCompleted)
                val snapshot = lease.plane.capabilitySnapshot()["capabilities"] as List<*>
                assertEquals("same", (snapshot.single() as Map<*, *>)["id"])
                allowCleanup.complete(Unit)
                withTimeout(4000) { drain.await() }
                lease.plane.closeAwait(closed)
                val listener = lease.subscribe(setOf("replacement_update"))
                sendReplacementEvent.complete(Unit)
                assertEquals("replacement_update", withTimeout(4000) { listener.events.first() }.type)
                assertTrue(lease.plane.dispatchHub(RouteRequest("GET", listOf("same"))) is RouteResult.Ok)
                assertEquals(2, collections.get())
            } finally { allowCleanup.complete(Unit) }
        }
    }

    @Test fun lateChannelResultMatchesOriginalCallAfterTimeout() = runBlocking {
        Fixture().use { f ->
            val channel = FakeMethodChannel()
            val bridge = NativeControlPlaneBridge(channel, this)
            bridge.invokeTimeoutMs = 200
            val lease = f.acquire(17)
            val identity = BridgeCapabilityIdentity.app("remote")
            val entered = CompletableDeferred<FakeMethodChannel.RecordedInvoke>()
            channel.dartAnswer = { entered.complete(it) }
            val remote = BridgeCapability("remote", CapabilityScope.app(), listOf(Resource("GET", listOf("remote"))),
                emptyList(), emptyFlow(), { emptyMap() }, { kind, index, context ->
                    bridge.invokeHubHandler(identity, kind, index, context, "reg17", 17, "inv17")
                })
            val disposed = AtomicInteger()
            lease.register(remote) { disposed.incrementAndGet() }
            val request = async { lease.plane.dispatchHub(RouteRequest("GET", listOf("remote"))) }
            val send = withTimeout(4000) { entered.await() }
            assertEquals("outcome_unknown", (request.await() as RouteResult.Error).code)
            assertTrue(bridge.pending.isEmpty())
            val close = lease.release()
            assertTrue(close.outcomeUnknown)
            val proof = mapOf("registrationId" to "reg17", "engineEpoch" to 17L, "invocationId" to "inv17",
                "result" to emptyMap<String, Any>())
            suspend fun assertQuarantined(description: String, accepted: Boolean) {
                assertFalse(description, accepted)
                expectCode("hub_closing") { f.acquire(18) }
                assertEquals(0, disposed.get())
            }
            assertQuarantined("wrong method", bridge.completeState(send.reqId, emptyMap(), proof))
            assertQuarantined("wrong request", bridge.completeInvoke(send.reqId + 1, proof))
            for (wrong in listOf("engineEpoch" to 18L, "engineEpoch" to 17.5, "engineEpoch" to 17.0,
                    "engineEpoch" to "17", "registrationId" to "other", "invocationId" to "other")) {
                assertQuarantined("wrong $wrong", bridge.completeInvoke(send.reqId, proof + wrong))
            }
            assertTrue(bridge.completeInvoke(send.reqId, proof + ("engineEpoch" to 17)))
            assertFalse(bridge.completeInvoke(send.reqId, proof))
            close.awaitCleanup()
            assertEquals(1, disposed.get())
        }
    }

    private val remoteId = BridgeCapabilityIdentity.app("remote")

    private fun remote(bridge: NativeControlPlaneBridge) = BridgeCapability(
        "remote", CapabilityScope.app(), listOf(Resource("GET", listOf("remote"))),
        emptyList(), emptyFlow(), { emptyMap() }, { kind, index, ctx ->
            bridge.invokeHubHandler(remoteId, kind, index, ctx, "reg17", 17, "inv17")
        },
    )

    @OptIn(ExperimentalCoroutinesApi::class)
    @Test fun timeoutOrCancellationWhileMainThreadWaitsForAdmissionPreventsSend() = runTest {
        Fixture().use { f ->
            val lease = f.acquire(17)
            val channel = FakeMethodChannel()
            lateinit var queued: Runnable
            val bridge = NativeControlPlaneBridge(channel, this, Executor { queued = it })
            bridge.invokeTimeoutMs = 100
            lease.register(remote(bridge))
            for (cancel in listOf(false, true)) {
                val call = async { lease.plane.dispatchHub(RouteRequest("GET", listOf("remote"))) }
                runCurrent() // The handler is admitted locally, and the main executor has the pending send.
                val worker = Thread(queued, "pending-hub-dispatch")
                synchronized(PlaneCarrier) {
                    worker.start()
                    // Confirm the runnable has reached the carrier admission lock before advancing time.
                    val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3)
                    while (worker.state != Thread.State.BLOCKED) {
                        check(System.nanoTime() < deadline) { "main executor never reached carrier admission" }
                        Thread.yield()
                    }
                    if (cancel) call.cancel() else testScheduler.advanceTimeBy(101)
                    runCurrent()
                    assertTrue(call.isCompleted)
                    assertTrue(bridge.pending.isEmpty())
                }
                worker.join(3000)
                assertFalse(worker.isAlive)
                if (cancel) assertTrue(call.isCancelled)
                else assertEquals("internal_error", (call.await() as RouteResult.Error).code)
                assertTrue("withdrawn call reached the channel", channel.invokes.isEmpty())
            }
            val close = lease.release()
            assertFalse(close.outcomeUnknown)
            close.awaitCleanup()
        }
    }

    private class CallbackChannel(private val beforeDelivery: () -> Unit = {}) :
        MethodChannel(FakeBinaryMessenger(), ChannelProtocol.METHOD_CHANNEL) {
        val sent = CompletableDeferred<Pair<Long, MethodChannel.Result>>()
        val sends = AtomicInteger()
        override fun invokeMethod(method: String, args: Any?, callback: MethodChannel.Result?) {
            beforeDelivery()
            sends.incrementAndGet()
            sent.complete(((args as Map<*, *>)["reqId"] as Long) to checkNotNull(callback))
        }
    }

    @OptIn(ExperimentalCoroutinesApi::class)
    @Test fun committedSendSurvivesTimeoutOrCancellationWithNoOwnerLockHeldAcrossDelivery() = runTest {
        for (cancel in listOf(false, true)) Fixture().use { f ->
            val entered = CountDownLatch(1)
            val resume = CountDownLatch(1)
            val channel = CallbackChannel {
                entered.countDown()
                check(resume.await(5, TimeUnit.SECONDS))
            }
            lateinit var worker: Thread
            val bridge = NativeControlPlaneBridge(channel, this, Executor { task ->
                worker = Thread(task, "committed-hub-dispatch")
                worker.start()
            })
            val lease = f.acquire(17)
            bridge.invokeTimeoutMs = 100
            lease.register(remote(bridge))
            val request = async { lease.plane.dispatchHub(RouteRequest("GET", listOf("remote"))) }
            runCurrent()
            try {
                assertTrue(entered.await(3, TimeUnit.SECONDS))
                if (cancel) request.cancel() else testScheduler.advanceTimeBy(101)
                runCurrent()
                assertTrue(request.isCompleted)
                if (cancel) assertTrue(request.isCancelled)
                else assertEquals("outcome_unknown", (request.await() as RouteResult.Error).code)
                val exit = lease.release()
                assertTrue(exit.outcomeUnknown)
                assertEquals(0, channel.sends.get())
                expectCode("hub_closing") { f.acquire(18) }
                resume.countDown()
                worker.join(3000)
                assertFalse(worker.isAlive)
                val (id, _) = channel.sent.await()
                assertTrue(bridge.completeInvoke(id, mapOf("registrationId" to "reg17", "engineEpoch" to 17,
                    "invocationId" to "inv17", "result" to emptyMap<String, Any>())))
                exit.awaitCleanup()
                assertEquals(1, channel.sends.get())
            } finally {
                resume.countDown()
                worker.join(3000)
            }
        }
    }

    @Test fun channelErrorTeardownAndWaiterCancellationAfterAdmissionStayUnknown() = runBlocking {
        for (cause in listOf("channel", "teardown", "cancel")) Fixture().use { f ->
            val lease = f.acquire(17)
            val channel = CallbackChannel()
            val bridge = NativeControlPlaneBridge(channel, this)
            val disposed = AtomicInteger()
            lease.register(remote(bridge)) { disposed.incrementAndGet() }
            val request = async { lease.plane.dispatchHub(RouteRequest("GET", listOf("remote"))) }
            val (id, callback) = withTimeout(4000) { channel.sent.await() }
            when (cause) {
                "channel" -> callback.error("disconnected", "test disconnect", null)
                "teardown" -> bridge.teardownCapability(remoteId)
                else -> request.cancelAndJoin()
            }
            if (cause != "cancel") assertEquals(cause, "outcome_unknown", (request.await() as RouteResult.Error).code)
            val exit = lease.release()
            assertTrue(exit.outcomeUnknown)
            expectCode("hub_closing") { f.acquire(18) }
            val proof = mapOf("registrationId" to "reg17", "engineEpoch" to 17L, "invocationId" to "inv17",
                "result" to emptyMap<String, Any>())
            assertEquals(0, disposed.get())
            assertEquals(1, channel.sends.get())
            assertTrue(bridge.completeInvoke(id, proof))
            assertFalse(bridge.completeInvoke(id, proof))
            exit.awaitCleanup()
            assertEquals(1, disposed.get())
        }
    }

    @Test fun unconfirmedCallOutlivesBothEngines() = runBlocking {
        Fixture().use { f ->
            val a = f.acquire(1)
            val b = f.acquire(2)
            f.accept()
            val admitted = CompletableDeferred<SharedHubInvocation>()
            val reply = CompletableDeferred<Unit>()
            val disposed = AtomicInteger()
            lateinit var registered: SharedHubRegistration
            registered = a.register(cap("a") {
                admitted.complete(registered.beginInvocation())
                reply.await()
            }) { disposed.incrementAndGet() }
            val request = RouteRequest("GET", listOf("a"))
            val waiter = launch { a.plane.dispatchHub(request) }
            val invocation = withTimeout(4000) { admitted.await() }
            val retiring = a.release()
            assertTrue(retiring.outcomeUnknown)
            assertFalse("a" in b.plane.registeredIds)
            expectCode("hub_registration_closed") { registered.beginInvocation() }
            assertTrue(b.plane.dispatchHub(request) is RouteResult.Error)
            waiter.cancelAndJoin() // Dart has not acknowledged termination.
            f.sockets.single().close()
            val last = b.release()
            assertTrue(last.outcomeUnknown)
            val cancelled = launch(start = CoroutineStart.UNDISPATCHED) { last.awaitCleanup() }
            cancelled.cancelAndJoin()
            assertEquals(0, disposed.get())
            assertEquals(0, f.closes.get())
            expectCode("hub_closing") { f.acquire(3) }
            assertTrue(invocation.confirmCompleted())
            assertFalse(invocation.confirmCompleted())
            withTimeout(4000) { last.awaitCleanup() }
            assertEquals(1, disposed.get())
            assertEquals(1, f.closes.get())
            val fresh = f.acquire(1)
            a.release().awaitCleanup()
            assertNotSame(a.plane, fresh.plane)
            expectCode("hub_already_started") { f.acquire(1) }
        }
    }

    @Test fun throwingDisposeReportsFailureAfterAllHandlersDrainAndAllowsRestart() = runBlocking {
        Fixture().use { f ->
            val lease = f.acquire(1)
            val badDispose = CompletableDeferred<Unit>()
            val goodDispose = CompletableDeferred<Unit>()
            val pendingDisposed = AtomicInteger()
            val failure = IllegalStateException("test disposal failed")
            lease.register(cap("bad")) { badDispose.complete(Unit); throw failure }
            lease.register(cap("good")) { goodDispose.complete(Unit) }
            val sent = lease.register(cap("uncertain")) { pendingDisposed.incrementAndGet() }.beginInvocation()
            val exit = lease.release()
            try {
                withTimeout(4000) { badDispose.await(); goodDispose.await() }
                expectCode("hub_closing") { f.acquire(2) }
                assertEquals(0, f.closes.get())
                assertEquals(0, pendingDisposed.get())
                assertTrue(exit.outcomeUnknown)
                val reported = async(start = CoroutineStart.UNDISPATCHED) {
                    runCatching { exit.awaitCleanup() }.exceptionOrNull()
                }
                assertFalse(reported.isCompleted)
                assertTrue(sent.confirmCompleted())
                assertEquals(failure.message, withTimeout(4000) { reported.await() }?.message)
                assertFalse(exit.pendingCleanup)
                assertEquals(1, pendingDisposed.get())
                assertEquals(1, f.closes.get())
                assertEquals(HubConnectionPhase.STOPPED, lease.state.value.phase)
                assertNotSame(lease.plane, f.acquire(1).plane)
            } finally {
                sent.confirmCompleted()
                runCatching { withTimeout(4000) { exit.awaitCleanup() } }
                f.leases.remove(lease) // Its callback intentionally reports an error on every await.
            }
        }
    }

    @Test fun handlerCanBeginItsOwnReleaseAndAwaitOutside() = runBlocking {
        Fixture().use { f ->
            val lease = f.acquire(1)
            val rejected = CompletableDeferred<String?>()
            lease.register(cap("self") {
                val exit = lease.release()
                rejected.complete(runCatching { withTimeout(2000) { exit.awaitCleanup() } }.exceptionOrNull()?.message)
            })
            assertTrue(lease.plane.dispatchHub(RouteRequest("GET", listOf("self"))) is RouteResult.Ok)
            assertEquals("scope_close_reentrant", rejected.await())
            lease.release().awaitCleanup()
            assertEquals(1, f.closes.get())
        }
    }

    @Test fun confirmedExecutionEnvironmentTermination() = runBlocking {
        Fixture().use { f ->
            val a = f.acquire(1)
            val b = f.acquire(2)
            val left = a.register(cap("left")).beginInvocation()
            val right = b.register(cap("right")).beginInvocation()
            val closeLeft = a.release()
            val last = b.release()
            a.confirmEnvironmentTerminated()
            closeLeft.awaitCleanup()
            assertFalse(left.confirmCompleted())
            expectCode("hub_closing") { f.acquire(3) }
            b.confirmEnvironmentTerminated()
            assertFalse(right.confirmCompleted())
            last.awaitCleanup()
            assertEquals(1, f.closes.get())
        }
    }
}
