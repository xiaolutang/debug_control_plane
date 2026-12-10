package com.pantas.debug.controlplane

import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Proxy
import java.net.ProxySelector
import java.net.ServerSocket
import java.net.SocketAddress
import java.net.SocketTimeoutException
import java.net.URI
import java.io.IOException
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.test.*
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class HubClientTest {
    private val loopback = InetAddress.getByAddress(byteArrayOf(127, 0, 0, 1))
    private fun config(url: String) = HubConfig(url, "device", "Device", "app", "App")

    @Test fun nonLoopbackOrChangedPathIsRejectedBeforeDial() {
        var attempts = 0
        val dialer = object : HubDialer {
            override fun connect(url: String, onOpen: (HubConnection) -> Unit,
                onEnd: (HubConnection, Throwable?) -> Unit, onMessage: (HubConnection, String) -> Unit): HubConnection {
                attempts++
                error("unexpected dial")
            }
        }
        for (url in listOf("ws://192.0.2.1/app", "wss://example.invalid/app", "ws://[::]/app",
            "ws://127.0.0.1/%61pp", "ws://localhost:65536/app", "ws://localhost:0/app")) {
            val client = HubClient(config(url), dialer, "aa".repeat(16))
            try {
                assertThrows(url, IllegalArgumentException::class.java) { client.start() }
                assertEquals(HubConnectionPhase.STOPPED, client.state.value.phase)
            } finally { runBlocking { client.stop() } }
        }
        assertEquals(0, attempts)
    }

    private interface WsPeer {
        suspend fun send(frame: JSONObject)
        suspend fun next(type: String): JSONObject
    }

    private open class Peer : WebSocketListener(), WsPeer {
        val frames = Channel<JSONObject>(Channel.UNLIMITED)
        private val opened = CompletableDeferred<WebSocket>()
        override fun onOpen(webSocket: WebSocket, response: Response) { opened.complete(webSocket) }
        override fun onMessage(webSocket: WebSocket, text: String) { frames.trySend(JSONObject(text)) }
        override suspend fun send(frame: JSONObject) { assertTrue(opened.await().send(frame.toString())) }
        suspend fun disconnect() { assertTrue(opened.await().close(1000, "fixture disconnect")) }
        override suspend fun next(type: String): JSONObject = withTimeout(5000) {
            frames.receive().also { assertEquals(type, it.getString("type")) }
        }
    }

    // R009-BF013 flip: the default client speaks v2, so every legacy peer
    // frame helper carries hubProtocol=2 (v1 stays reachable only through the
    // explicit internal constructor injection).
    private fun frame(type: String, instance: String, generation: Long) =
        JSONObject().put("type", type).put("hubProtocol", 2).put("instanceId", instance).put("generation", generation)

    private suspend fun HubClient.awaitPhase(phase: HubConnectionPhase) =
        withTimeout(5000) { state.first { it.phase == phase } }

    private fun assertNoConnection(socket: ServerSocket) {
        socket.soTimeout = 200
        assertThrows(SocketTimeoutException::class.java) { socket.accept().use {} }
    }

    @Test fun redirectDoesNotOpenAnotherLocalEndpoint() = runBlocking {
        ServerSocket(0, 1, loopback).use { observer ->
            MockWebServer().use { hub ->
                hub.start(loopback, 0)
                hub.enqueue(MockResponse().setResponseCode(302).addHeader("Location", "http://127.0.0.1:${observer.localPort}/app"))
                val client = HubClient(config("ws://127.0.0.1:${hub.port}/app"))
                try {
                    client.start()
                    val retry = client.awaitPhase(HubConnectionPhase.RETRYING)
                    assertTrue(retry.error.orEmpty(), retry.error.orEmpty().contains("302"))
                    assertEquals("/app", hub.takeRequest().path)
                    assertNoConnection(observer)
                } finally { client.stop() }
            }
        }
    }

    // Inspect the actual EventBus registration without adding an introspection API to the SDK.
    private fun subscriptions(plane: ControlPlane): List<HubEventSubscription> {
        fun field(owner: Any, name: String): Any = owner.javaClass.getDeclaredField(name)
            .apply { isAccessible = true }.get(owner)
        val bus = field(plane, "bus")
        return synchronized(field(bus, "subscriberLock")) {
            (field(bus, "hubSubscribers") as Set<*>).filterIsInstance<HubEventSubscription>()
        }
    }

    @Test fun hostStartsDirectLocalSessionAndOwnsQueriesEventsAndReconnect() = runBlocking {
        ServerSocket(0, 1, loopback).use { observer ->
            MockWebServer().use { hub ->
                hub.start(loopback, 0)
                val peers = List(2) { Peer().also { hub.enqueue(MockResponse().withWebSocketUpgrade(it)) } }
                val previous = ProxySelector.getDefault()
                val proxy = Proxy(Proxy.Type.HTTP, InetSocketAddress(loopback, observer.localPort))
                val proxySelector = object : ProxySelector() {
                    override fun select(uri: URI) = listOf(proxy)
                    override fun connectFailed(uri: URI, sa: SocketAddress, ioe: IOException) {}
                }
                val planeScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
                val transport = FakeTransport()
                val plane = ControlPlane(transport, planeScope)
                val capability = FakeCapability("reader", resources = listOf(Resource("GET", listOf("value"))))
                capability.onResource = { _, _ -> mapOf("result" to 7) }
                plane.register(capability)
                ProxySelector.setDefault(proxySelector)
                try {
                    val client = HubClient(config("ws://localhost:${hub.port}/app"), plane)
                    val id = client.instanceId
                    try {
                        assertEquals(0, hub.requestCount)
                        assertEquals(HubConnectionPhase.STOPPED, client.state.value.phase)
                        client.start()
                        val first = peers.first()
                        suspend fun handshake(peer: Peer, gen: Long) {
                            val hello = peer.next("hello")
                            assertEquals(id, hello.getString("instanceId"))
                            assertEquals("device", hello.getString("deviceId"))
                            assertEquals("app", hello.getString("appId"))
                            assertEquals("/app", hub.takeRequest().path)
                            client.awaitPhase(HubConnectionPhase.AWAITING_WELCOME)
                            peer.send(frame("welcome", id, gen))
                            assertEquals(gen, client.awaitPhase(HubConnectionPhase.CONNECTED).generation)
                        }
                        handshake(first, 1)
                        first.send(frame("snapshot", id, 1).put("requestId", "s"))
                        val snapshot = first.next("snapshotResult")
                        assertEquals("s", snapshot.getString("requestId"))
                        assertEquals("reader", snapshot.getJSONArray("capabilities").getJSONObject(0).getString("id"))
                        for (path in listOf("value", "missing")) {
                            first.send(frame("request", id, 1).put("requestId", path).put("method", "GET")
                                .put("segments", listOf(path)).put("headers", JSONObject()).put("body", JSONObject.NULL))
                            val response = first.next("response")
                            assertEquals(id, response.getString("instanceId"))
                            assertEquals(1L, response.getLong("generation"))
                            assertEquals(path, response.getString("requestId"))
                            if (path == "value") {
                                assertEquals(200, response.getInt("status"))
                                assertEquals(7, response.getJSONObject("body").getInt("result"))
                            } else {
                                assertEquals(404, response.getInt("status"))
                                assertEquals("not_found", response.getJSONObject("body").getString("code"))
                            }
                        }
                        suspend fun subscribe(peer: Peer, gen: Long) {
                            peer.send(frame("subscribe", id, gen).put("subscriptionId", "sub").put("eventTypes", listOf("wanted")))
                            val ack = peer.next("subscribed")
                            assertEquals("sub", ack.getString("subscriptionId"))
                            assertEquals(1, subscriptions(plane).size)
                        }
                        subscribe(first, 1)
                        capability.emit(DebugEvent("ignored"))
                        capability.emit(DebugEvent("wanted"))
                        val event = first.next("event")
                        assertEquals("sub", event.getString("subscriptionId"))
                        assertEquals("wanted", event.getJSONObject("payload").getString("type"))
                        first.send(frame("unsubscribe", id, 1).put("subscriptionId", "sub"))
                        assertEquals("cancelled", first.next("subscriptionEnd").getString("reason"))
                        assertTrue(subscriptions(plane).isEmpty())
                        subscribe(first, 1)
                        first.disconnect()
                        handshake(peers.last(), 2)
                        assertTrue(subscriptions(plane).isEmpty())
                        subscribe(peers.last(), 2)
                        client.stop()
                        assertEquals(HubConnectionPhase.STOPPED, client.state.value.phase)
                        assertTrue(subscriptions(plane).isEmpty())
                        assertEquals(2, hub.requestCount)
                        assertNull(transport.handler)
                        assertNoConnection(observer)
                    } finally { client.stop() }
                } finally {
                    ProxySelector.setDefault(previous)
                    planeScope.cancel()
                }
            }
        }
    }

    private class Session(
        private val onMessage: (HubConnection, String) -> Unit,
        private val onEnd: (HubConnection, Throwable?) -> Unit,
    ) : HubConnection {
        val sent = mutableListOf<JSONObject>()
        var onAck: () -> Unit = {}
        var closed = false
        override fun send(text: String): Boolean {
            val data = JSONObject(text)
            sent.add(data)
            if (data.getString("type") == "subscribed") onAck()
            return true
        }
        fun receive(data: JSONObject) = onMessage(this, data.toString())
        fun disconnect() = onEnd(this, null)
        override fun close() { closed = true }
    }

    private class LocalDialer : HubDialer {
        val sessions = mutableListOf<Session>()
        val secondDial = CompletableDeferred<Session>()
        override fun connect(url: String, onOpen: (HubConnection) -> Unit,
            onEnd: (HubConnection, Throwable?) -> Unit, onMessage: (HubConnection, String) -> Unit): HubConnection =
            Session(onMessage, onEnd).also { session ->
                sessions.add(session)
                onOpen(session)
                if (sessions.size == 2) secondDial.complete(session)
            }
    }

    @Test fun thirtySecondSilenceReconnectsAndStopCancelsBackoff() = runTest {
        val dialer = LocalDialer()
        val id = "23".repeat(16)
        val client = HubClient(config("ws://localhost/app"), dialer, id, dispatcher = StandardTestDispatcher(testScheduler))
        try {
            client.start()
            runCurrent()
            val first = dialer.sessions.single()
            first.receive(frame("welcome", id, 1))
            runCurrent()
            launch { delay(30_000); first.disconnect() }
            advanceTimeBy(29_999)
            assertEquals(1L, client.state.value.generation)
            assertFalse(first.closed)
            advanceTimeBy(1)
            runCurrent()
            assertTrue(first.closed)
            assertEquals(HubConnectionPhase.RETRYING, client.state.value.phase)
            advanceTimeBy(1000)
            runCurrent()
            val second = dialer.sessions[1]
            assertEquals(first.sent.single().getString("instanceId"), second.sent.single().getString("instanceId"))
            second.receive(frame("welcome", id, 2))
            runCurrent()
            first.receive(frame("snapshot", id, 1).put("requestId", "old"))
            first.disconnect()
            runCurrent()
            assertEquals(2L, client.state.value.generation)
            assertEquals(1, second.sent.size)
            second.disconnect()
            runCurrent()
            assertEquals(HubConnectionPhase.RETRYING, client.state.value.phase)
            client.stop()
            advanceTimeBy(30_000)
            runCurrent()
            assertEquals(2, dialer.sessions.size)
            assertEquals(HubConnectionPhase.STOPPED, client.state.value.phase)
        } finally { client.stop() }
    }

    @Test fun cancelBeforeCollectionUnregistersOnStopDisconnectAndUnsubscribe() = runTest {
        val id = "ed".repeat(16)
        for (action in listOf("stop", "disconnect", "unsubscribe")) {
            val dialer = LocalDialer()
            val plane = ControlPlane(FakeTransport(), this)
            val client = HubClient(config("ws://localhost/app"), dialer, id, plane = plane,
                dispatcher = StandardTestDispatcher(testScheduler))
            try {
                client.start()
                runCurrent()
                val session = dialer.sessions.single()
                session.receive(frame("welcome", id, 1))
                runCurrent()
                lateinit var registered: HubEventSubscription
                session.onAck = {
                    registered = subscriptions(plane).single()
                    when (action) {
                        "stop" -> launch(start = CoroutineStart.UNDISPATCHED) { client.stop() }
                        "disconnect" -> session.disconnect()
                        "unsubscribe" -> session.receive(frame("unsubscribe", id, 1).put("subscriptionId", "sub"))
                    }
                }
                session.receive(frame("subscribe", id, 1).put("subscriptionId", "sub").put("eventTypes", emptyList<String>()))
                runCurrent()
                val collected = registered.javaClass.getDeclaredField("collected").apply { isAccessible = true }
                assertFalse(action, (collected.get(registered) as AtomicBoolean).get())
                assertTrue(action, subscriptions(plane).isEmpty())
                assertTrue(action, registered.channel.trySend(DebugEvent("late")).isClosed)
                val types = session.sent.map { it.getString("type") }
                if (action == "unsubscribe") {
                    assertEquals(listOf("hello", "subscribed", "subscriptionEnd"), types)
                    assertEquals("cancelled", session.sent.last().getString("reason"))
                } else {
                    assertEquals(listOf("hello", "subscribed"), types)
                    assertTrue(session.closed)
                }
            } finally { client.stop() }
        }
    }

    private fun Session.get(instance: String, generation: Long, id: String, path: String) =
        receive(frame("request", instance, generation).put("requestId", id).put("method", "GET")
            .put("segments", listOf(path)).put("headers", JSONObject()).put("body", JSONObject.NULL))

    @Test fun reconnectsWhileOldHandlerHoldsLeaseAndStopWaitsForCleanup() = runTest {
        val id = "42".repeat(16)
        val plane = ControlPlane(FakeTransport(), backgroundScope)
        val dialer = LocalDialer()
        val client = HubClient(config("ws://localhost/app"), dialer, id, plane = plane,
            dispatcher = StandardTestDispatcher(testScheduler))
        val gates = List(2) { CompletableDeferred<Unit>() }
        var entered = 0
        val page = CapabilityScope.page("details")
        val slow = FakeCapability("slow", resources = listOf(Resource("GET", listOf("slow"))), scope = page)
        slow.onResource = { _, _ ->
            val gate = gates[entered++]
            withContext(NonCancellable) { gate.await() }
            mapOf("result" to "late")
        }
        plane.register(slow)
        try {
            client.start()
            runCurrent()
            val first = dialer.sessions.single()
            first.receive(frame("welcome", id, 1))
            first.receive(frame("subscribe", id, 1).put("subscriptionId", "old").put("eventTypes", emptyList<String>()))
            first.get(id, 1, "old-query", "slow")
            first.get(id, 1, "other-old-query", "slow")
            runCurrent()
            assertEquals(2, entered)
            assertEquals(1, subscriptions(plane).size)
            first.disconnect()
            // Subscription cleanup crosses Dispatchers.Default before backoff starts.
            val second = dialer.secondDial.await()
            assertEquals(2, dialer.sessions.size)
            assertTrue(first.closed)
            assertTrue(subscriptions(plane).isEmpty())
            second.receive(frame("welcome", id, 2))
            second.get(id, 2, "current", "state")
            runCurrent()
            assertEquals(2L, client.state.value.generation)
            assertEquals("current", second.sent.last().getString("requestId"))
            assertEquals(200, second.sent.last().getInt("status"))
            val closing = plane.closeBegin(page, "slow")
            val leaseReleased = async { plane.closeAwait(closing) }
            gates.first().complete(Unit)
            runCurrent()
            assertEquals(listOf("hello", "subscribed"), first.sent.map { it.getString("type") })
            assertEquals(2, second.sent.size)

            assertFalse(leaseReleased.isCompleted)
            val stopped = async { client.stop() }
            runCurrent()
            assertEquals(HubConnectionPhase.STOPPING, client.state.value.phase)
            assertFalse(stopped.isCompleted)
            assertFalse(leaseReleased.isCompleted)
            assertTrue(second.closed)
            gates.last().complete(Unit)
            stopped.await()
            leaseReleased.await()
            assertEquals(HubConnectionPhase.STOPPED, client.state.value.phase)
            assertEquals(2, second.sent.size)
        } finally {
            gates.forEach { it.complete(Unit) }
            client.stop()
        }
    }

    @Test fun inFlightLimitIncludesHandlersFromPreviousConnections() = runTest {
        val id = "64".repeat(16)
        val plane = ControlPlane(FakeTransport(), backgroundScope)
        val dialer = LocalDialer()
        val gate = CompletableDeferred<Unit>()
        var entered = 0
        val slow = FakeCapability("slow", resources = listOf(Resource("GET", listOf("slow"))))
        slow.onResource = { _, _ ->
            entered++
            withContext(NonCancellable) { gate.await() }
            emptyMap()
        }
        plane.register(slow)
        val client = HubClient(config("ws://localhost/app"), dialer, id, plane = plane,
            dispatcher = StandardTestDispatcher(testScheduler))
        try {
            client.start()
            for (generation in 1L..2L) {
                runCurrent()
                assertEquals(generation.toInt(), dialer.sessions.size)
                val session = dialer.sessions.last()
                session.receive(frame("welcome", id, generation))
                repeat(32) { session.get(id, generation, "r$it", "slow") }
                runCurrent()
                assertEquals(generation.toInt() * 32, entered)
                session.disconnect()
                runCurrent()
                advanceTimeBy(1000)
            }
            runCurrent()
            val third = dialer.sessions[2]
            third.receive(frame("welcome", id, 3))
            third.get(id, 3, "over-limit", "slow")
            runCurrent()
            assertEquals(64, entered)
            assertEquals("busy", client.state.value.error)
            assertTrue(third.closed)
            gate.complete(Unit)
            runCurrent()
            advanceTimeBy(1000)
            runCurrent()
            val fourth = dialer.sessions[3]
            fourth.receive(frame("welcome", id, 4))
            fourth.get(id, 4, "available", "slow")
            runCurrent()
            assertEquals(65, entered)
            assertEquals("available", fourth.sent.last().getString("requestId"))
            assertEquals(200, fourth.sent.last().getInt("status"))
        } finally {
            gate.complete(Unit)
            client.stop()
        }
    }

    @Test fun identityUsesSixteenBytesAndPropagatesRandomSourceFailure() {
        val id = HubProcessIdentity.generate { bytes ->
            assertEquals(16, bytes.size)
            bytes.indices.forEach { bytes[it] = (0xf0 + it).toByte() }
        }
        assertEquals("f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff", id)
        val failure = IllegalStateException("random unavailable")
        assertSame(failure, assertThrows(IllegalStateException::class.java) {
            HubProcessIdentity.generate { throw failure }
        })
    }

    // -------------------------------------------------------------------------
    // R009-BF005: v2 observer, bounded same-generation outbox, reconnect
    // -------------------------------------------------------------------------

    private fun v2frame(type: String, instance: String, generation: Long) =
        JSONObject().put("type", type).put("hubProtocol", 2).put("instanceId", instance).put("generation", generation)

    private suspend fun awaitGeneration(client: HubClient, generation: Long) = withTimeout(5000) {
        client.state.first { it.phase == HubConnectionPhase.CONNECTED && it.generation == generation }
    }

    /** Real-ws v2 handshake incl. the hub's post-welcome snapshot request (server.py BF012 shape). */
    private suspend fun v2Handshake(peer: WsPeer, client: HubClient, generation: Long, requestId: String = "s") {
        val hello = peer.next("hello")
        assertEquals(2, hello.getInt("hubProtocol"))
        assertEquals(client.instanceId, hello.getString("instanceId"))
        peer.send(v2frame("welcome", client.instanceId, generation))
        awaitGeneration(client, generation)
        peer.send(v2frame("snapshot", client.instanceId, generation).put("requestId", requestId))
        peer.next("snapshotResult")
    }

    private fun v2Client(url: String, plane: ControlPlane?, id: String, retryMillis: Long = 1000) =
        HubClient(config(url), OkHttpHubDialer(), id, retryMillis = retryMillis, plane = plane, protocolVersion = 2)

    /** Real-ws peer that also observes the server-side socket termination (cancel/close). */
    private class ClosingPeer : Peer() {
        private val ended = CompletableDeferred<Unit>()
        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { ended.complete(Unit) }
        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) { ended.complete(Unit) }
        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) { ended.complete(Unit) }
        suspend fun awaitTermination() { withTimeout(5000) { ended.await() } }
    }

    /** Peer that rejects the handshake with a server-initiated close(code, reason). */
    private class RejectingPeer(private val reason: String) : WebSocketListener() {
        private val opened = CompletableDeferred<WebSocket>()
        private val hello = CompletableDeferred<Unit>()
        override fun onOpen(webSocket: WebSocket, response: Response) { opened.complete(webSocket) }
        override fun onMessage(webSocket: WebSocket, text: String) { hello.complete(Unit) }
        suspend fun reject(code: Int) { hello.await(); assertTrue(opened.await().close(code, reason)) }
    }

    /** Controlled session whose send() can be switched to failing (write-failure window orchestration). */
    private class FailureSession(
        private val onMessage: (HubConnection, String) -> Unit,
        private val onEnd: (HubConnection, Throwable?) -> Unit,
    ) : HubConnection {
        val sent = mutableListOf<JSONObject>()
        var failSends = false
        var closed = false
        override fun send(text: String): Boolean {
            if (failSends) return false
            sent.add(JSONObject(text))
            return true
        }
        fun receive(data: JSONObject) = onMessage(this, data.toString())
        fun disconnect() = onEnd(this, null)
        override fun close() { closed = true }
    }

    private class FailureDialer : HubDialer {
        val sessions = mutableListOf<FailureSession>()
        override fun connect(url: String, onOpen: (HubConnection) -> Unit,
            onEnd: (HubConnection, Throwable?) -> Unit, onMessage: (HubConnection, String) -> Unit): HubConnection =
            FailureSession(onMessage, onEnd).also { sessions.add(it); onOpen(it) }
    }

    // Boundary inverted by the R009-BF013 flip: default construction speaks
    // the v2 wire (hello=2, snapshotResult=2) AND has the live outbox face —
    // a post-snapshot commit really emits capabilitiesChanged on the socket.
    // (The former v1DefaultKeepsHelloOneAndHasNoOutboxFace counterexample is
    // now the v1-positive: only an explicitly injected protocolVersion=1 has
    // no send face — the unchanged BF005 sendRevision guard holds that
    // boundary; this test pins the positive v2 side.)
    @Test fun defaultSpeaksV2AndSendsCapabilitiesChanged() = runTest {
        val id = "31".repeat(16)
        val dialer = LocalDialer()
        val plane = ControlPlane(FakeTransport(), backgroundScope)
        val client = HubClient(config("ws://localhost/app"), dialer, id, plane = plane,
            dispatcher = StandardTestDispatcher(testScheduler))
        try {
            client.start()
            runCurrent()
            val session = dialer.sessions.single()
            assertEquals(2, session.sent.single().getInt("hubProtocol"))
            session.receive(frame("welcome", id, 1))
            session.receive(frame("snapshot", id, 1).put("requestId", "s"))
            runCurrent()
            val snapshot = session.sent.last()
            assertEquals("snapshotResult", snapshot.getString("type"))
            assertEquals(2L, snapshot.getLong("hubProtocol"))
            assertEquals(0L, snapshot.getLong("registryRevision"))
            plane.register(FakeCapability("cap"))
            runCurrent()
            val signal = session.sent.last()
            assertEquals("capabilitiesChanged", signal.getString("type"))
            assertEquals(2, signal.getInt("hubProtocol"))
            assertEquals(1L, signal.getLong("registryRevision"))
            assertEquals(1L, signal.getLong("generation"))
        } finally { client.stop() }
    }

    // Scenario 1 (real ws): the hub snapshot request wins the race — the response already
    // carries the new revision, yet the pending signal is NOT cleared and still goes out
    // after the snapshotResult (observable frame order on the same socket).
    @Test fun v2SnapshotResponseDoesNotClearPendingSignal() = runBlocking {
        MockWebServer().use { hub ->
            hub.start(loopback, 0)
            val peer = Peer().also { hub.enqueue(MockResponse().withWebSocketUpgrade(it)) }
            val planeScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            val plane = ControlPlane(FakeTransport(), planeScope)
            val client = v2Client("ws://127.0.0.1:${hub.port}/app", plane, "5c".repeat(16))
            try {
                client.start()
                val hello = peer.next("hello")
                assertEquals(2, hello.getInt("hubProtocol"))
                peer.send(v2frame("welcome", client.instanceId, 1))
                awaitGeneration(client, 1)
                // Commit BEFORE any snapshot request: a pending signal exists, gate closed.
                plane.register(FakeCapability("late"))
                // The hub snapshot request arrives after the commit; the response already
                // contains the new revision.
                peer.send(v2frame("snapshot", client.instanceId, 1).put("requestId", "s"))
                val snapshot = peer.next("snapshotResult")
                assertEquals(1L, snapshot.getLong("registryRevision"))
                // The snapshot response did not clear the pending signal.
                val signal = peer.next("capabilitiesChanged")
                assertEquals(setOf("type", "hubProtocol", "instanceId", "generation", "registryRevision"), signal.keySet())
                assertEquals(2, signal.getInt("hubProtocol"))
                assertEquals(client.instanceId, signal.getString("instanceId"))
                assertEquals(1L, signal.getLong("generation"))
                assertEquals(1L, signal.getLong("registryRevision"))
            } finally {
                client.stop()
                planeScope.cancel()
            }
        }
    }

    // Scenario 2 (real ws): peer disconnect, offline commit carried by the reconnect
    // snapshot (snapshot first, then new-generation signal), stale-generation send refused.
    @Test fun v2DisconnectRecoverySnapshotFirstAndStaleRefusal() = runBlocking {
        MockWebServer().use { hub ->
            hub.start(loopback, 0)
            val peers = List(2) { Peer().also { hub.enqueue(MockResponse().withWebSocketUpgrade(it)) } }
            val planeScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            val plane = ControlPlane(FakeTransport(), planeScope)
            val client = v2Client("ws://127.0.0.1:${hub.port}/app", plane, "9a".repeat(16), retryMillis = 100)
            try {
                client.start()
                val first = peers[0]
                val hello = first.next("hello")
                assertEquals(2, hello.getInt("hubProtocol"))
                first.send(v2frame("welcome", client.instanceId, 1))
                awaitGeneration(client, 1)
                first.send(v2frame("snapshot", client.instanceId, 1).put("requestId", "s1"))
                assertEquals(0L, first.next("snapshotResult").getLong("registryRevision"))
                plane.register(FakeCapability("capA"))
                assertEquals(1L, first.next("capabilitiesChanged").getLong("registryRevision"))
                // The peer drops the connection.
                first.disconnect()
                client.awaitPhase(HubConnectionPhase.RETRYING)
                // Commit while disconnected: recovery rides the reconnect snapshot.
                plane.register(FakeCapability("capB"))
                // Reconnect on a fresh generation; snapshot arrives before any signal.
                val second = peers[1]
                assertEquals(2, second.next("hello").getInt("hubProtocol"))
                second.send(v2frame("welcome", client.instanceId, 2))
                awaitGeneration(client, 2)
                second.send(v2frame("snapshot", client.instanceId, 2).put("requestId", "s2"))
                val snapshot = second.next("snapshotResult")
                assertEquals(2L, snapshot.getLong("registryRevision"))
                // New-generation signal after the snapshot.
                plane.register(FakeCapability("capC"))
                val signal = second.next("capabilitiesChanged")
                assertEquals(2L, signal.getLong("generation"))
                assertEquals(3L, signal.getLong("registryRevision"))
                // Old-generation send is refused: nothing lands on the new socket.
                assertFalse(client.sendRevision(1, 3L))
                assertTrue(second.frames.tryReceive().isFailure)
                // The live connection is unaffected by the refused stale call.
                second.send(v2frame("snapshot", client.instanceId, 2).put("requestId", "s3"))
                val resnapshot = second.next("snapshotResult")
                assertEquals("s3", resnapshot.getString("requestId"))
                assertEquals(3L, resnapshot.getLong("registryRevision"))
            } finally {
                client.stop()
                planeScope.cancel()
            }
        }
    }

    // Write-failure branch (controlled window): capabilitiesChanged send failure closes the
    // connection and reconnect recovery keeps the snapshot-first order.
    @Test fun v2WriteFailureClosesConnectionAndRecoversSnapshotFirst() = runTest {
        val id = "86".repeat(16)
        val dialer = FailureDialer()
        val plane = ControlPlane(FakeTransport(), backgroundScope)
        val client = HubClient(config("ws://localhost/app"), dialer, id, plane = plane,
            dispatcher = StandardTestDispatcher(testScheduler), protocolVersion = 2)
        try {
            client.start()
            runCurrent()
            val first = dialer.sessions.single()
            first.receive(v2frame("welcome", id, 1))
            first.receive(v2frame("snapshot", id, 1).put("requestId", "s"))
            runCurrent()
            assertEquals("snapshotResult", first.sent.last().getString("type"))
            // The next capabilitiesChanged write fails on the live socket.
            first.failSends = true
            plane.register(FakeCapability("cap"))
            runCurrent()
            assertTrue(first.closed)
            val retrying = client.state.value
            assertEquals(HubConnectionPhase.RETRYING, retrying.phase)
            assertTrue(retrying.error.orEmpty(), retrying.error.orEmpty().contains("capabilities_changed_send_failed"))
            // Recovery: reconnect, full snapshot first, then the new-generation signal.
            advanceTimeBy(1000)
            runCurrent()
            val second = dialer.sessions[1]
            second.receive(v2frame("welcome", id, 2))
            second.receive(v2frame("snapshot", id, 2).put("requestId", "s2"))
            runCurrent()
            val snapshot = second.sent.last()
            assertEquals("snapshotResult", snapshot.getString("type"))
            assertEquals(1L, snapshot.getLong("registryRevision"))
            plane.register(FakeCapability("cap2"))
            runCurrent()
            val signal = second.sent.last()
            assertEquals("capabilitiesChanged", signal.getString("type"))
            assertEquals(2L, signal.getLong("generation"))
            assertEquals(2L, signal.getLong("registryRevision"))
        } finally { client.stop() }
    }

    // Scenario 3 (controlled scheduling): install/snapshot-copy/send/confirm windows.
    // Complementary to the real-ws scenarios 1/2/4 (network plane there, window
    // interleaving here on a single-threaded scheduler).
    @Test fun v2OutboxWindowsInstallSnapshotSendConfirm() = runTest {
        val id = "57".repeat(16)
        val dialer = LocalDialer()
        val plane = ControlPlane(FakeTransport(), backgroundScope)
        plane.register(FakeCapability("pre")) // install baseline: never signalled
        val client = HubClient(config("ws://localhost/app"), dialer, id, plane = plane,
            dispatcher = StandardTestDispatcher(testScheduler), protocolVersion = 2)
        try {
            client.start()
            runCurrent()
            val first = dialer.sessions.single()
            assertEquals(2, first.sent.single().getInt("hubProtocol"))
            first.receive(v2frame("welcome", id, 1))
            runCurrent()
            // Window: install — the baseline commit produced no signal even after welcome+snapshot.
            first.receive(v2frame("snapshot", id, 1).put("requestId", "s1"))
            runCurrent()
            assertEquals("snapshotResult", first.sent.last().getString("type"))
            assertEquals(1L, first.sent.last().getLong("registryRevision"))
            assertTrue(first.sent.none { it.getString("type") == "capabilitiesChanged" })
            // Window: snapshot copy — a post-copy commit stays observable.
            plane.register(FakeCapability("post-copy"))
            runCurrent()
            val postCopy = first.sent.last()
            assertEquals("capabilitiesChanged", postCopy.getString("type"))
            assertEquals(2L, postCopy.getLong("registryRevision"))
            // Window: record→send — commits merging before the drain send the max only.
            plane.register(FakeCapability("merge-a"))
            plane.register(FakeCapability("merge-b"))
            runCurrent()
            val merged = first.sent.last()
            assertEquals(4L, merged.getLong("registryRevision"))
            assertEquals(0, first.sent.count { it.getString("type") == "capabilitiesChanged" && it.getLong("registryRevision") == 3L })
            // Window: confirm — confirmed watermark does not regress; stale/dup refused.
            assertFalse(client.sendRevision(1, 2L))
            assertFalse(client.sendRevision(99, 9L))
            assertEquals(merged, first.sent.last())
            // Window: before welcome — no outbound signal on a fresh connection.
            first.disconnect()
            runCurrent()
            advanceTimeBy(1000)
            runCurrent()
            val second = dialer.sessions[1]
            plane.register(FakeCapability("while-down"))
            runCurrent()
            assertEquals(listOf("hello"), second.sent.map { it.getString("type") })
            second.receive(v2frame("welcome", id, 2))
            second.receive(v2frame("snapshot", id, 2).put("requestId", "s2"))
            runCurrent()
            assertEquals(5L, second.sent.last().getLong("registryRevision"))
            plane.register(FakeCapability("after"))
            runCurrent()
            val signal = second.sent.last()
            assertEquals("capabilitiesChanged", signal.getString("type"))
            assertEquals(6L, signal.getLong("registryRevision"))
            assertEquals(2L, signal.getLong("generation"))
        } finally { client.stop() }
    }

    // Concurrency: A.stop() does not touch B — B's commit still reaches ITS real socket.
    @Test fun singleClientStopDoesNotAffectOtherClientOutbox() = runBlocking {
        val planeScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        MockWebServer().use { hubA -> MockWebServer().use { hubB ->
            hubA.start(loopback, 0)
            hubB.start(loopback, 0)
            val peerA = Peer().also { hubA.enqueue(MockResponse().withWebSocketUpgrade(it)) }
            val peerB = Peer().also { hubB.enqueue(MockResponse().withWebSocketUpgrade(it)) }
            val planeA = ControlPlane(FakeTransport(), planeScope)
            val planeB = ControlPlane(FakeTransport(), planeScope)
            val a = v2Client("ws://127.0.0.1:${hubA.port}/app", planeA, "01".repeat(16))
            val b = v2Client("ws://127.0.0.1:${hubB.port}/app", planeB, "02".repeat(16))
            try {
                a.start()
                b.start()
                v2Handshake(peerA, a, 1, "sa")
                v2Handshake(peerB, b, 1, "sb")
                a.stop()
                assertEquals(HubConnectionPhase.STOPPED, a.state.value.phase)
                // B keeps working: its commit reaches B's real socket (peer really receives it).
                planeB.register(FakeCapability("b-cap"))
                val signal = peerB.next("capabilitiesChanged")
                assertEquals(b.instanceId, signal.getString("instanceId"))
                assertEquals(1L, signal.getLong("generation"))
                assertEquals(1L, signal.getLong("registryRevision"))
                // A's late commits only record — nothing is sent, no reconnect happens.
                planeA.register(FakeCapability("a-late"))
                delay(300)
                assertTrue(peerA.frames.tryReceive().isFailure)
                assertEquals(1, hubA.requestCount)
                assertEquals(HubConnectionPhase.STOPPED, a.state.value.phase)
            } finally {
                a.stop()
                b.stop()
                planeScope.cancel()
            }
        } }
    }

    // Failure: v2 + v1-only hub — the peer rejects the handshake with close(1008,
    // "protocol_incompatible"); the client stops retrying with an identifiable state.
    @Test fun v2VersionRejectionStopsRetry() = runBlocking {
        MockWebServer().use { hub ->
            hub.start(loopback, 0)
            val rejecting = RejectingPeer("protocol_incompatible")
            hub.enqueue(MockResponse().withWebSocketUpgrade(rejecting))
            val planeScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            val plane = ControlPlane(FakeTransport(), planeScope)
            val client = v2Client("ws://127.0.0.1:${hub.port}/app", plane, "77".repeat(16), retryMillis = 100)
            try {
                client.start()
                launch { rejecting.reject(1008) }
                val terminal = withTimeout(5000) { client.state.first { it.phase == HubConnectionPhase.INCOMPATIBLE } }
                assertEquals("protocol_incompatible", terminal.error)
                delay(400)
                assertEquals(1, hub.requestCount)
            } finally {
                client.stop()
                planeScope.cancel()
            }
        }
    }

    // Failure-boundary: another 1008-family close reason is NOT a version rejection —
    // the client keeps reconnecting (protocol_incompatible is the only stop-retry marker).
    @Test fun v2Other1008CloseStillReconnects() = runBlocking {
        MockWebServer().use { hub ->
            hub.start(loopback, 0)
            val rejecting = RejectingPeer("invalid_frame")
            val recovered = Peer()
            hub.enqueue(MockResponse().withWebSocketUpgrade(rejecting))
            hub.enqueue(MockResponse().withWebSocketUpgrade(recovered))
            val planeScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            val plane = ControlPlane(FakeTransport(), planeScope)
            val client = v2Client("ws://127.0.0.1:${hub.port}/app", plane, "78".repeat(16), retryMillis = 100)
            try {
                client.start()
                launch { rejecting.reject(1008) }
                client.awaitPhase(HubConnectionPhase.RETRYING)
                v2Handshake(recovered, client, 2, "s")
                assertEquals(2, hub.requestCount)
            } finally {
                client.stop()
                planeScope.cancel()
            }
        }
    }

    // Scenario 4 (real ws): inject the boundary, one real commit trips the fail-closed
    // exhaustion; the hub observes the real socket close, old ops are refused, no
    // reconnect, and a fresh instance (new plane + new client) recovers from zero.
    @Test fun v2RevisionExhaustionClosesRealSocketRefusesOldOpsAndNewInstanceRecovers() = runBlocking {
        MockWebServer().use { hub ->
            hub.start(loopback, 0)
            val watcher = ClosingPeer().also { hub.enqueue(MockResponse().withWebSocketUpgrade(it)) }
            val planeScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            val plane = ControlPlane(FakeTransport(), planeScope)
            plane.register(FakeCapability("seed"))
            val client = v2Client("ws://127.0.0.1:${hub.port}/app", plane, "3f".repeat(16), retryMillis = 150)
            try {
                client.start()
                v2Handshake(watcher, client, 1, "s1")
                // Pin the registry at the safe-integer bound, then one real commit trips it.
                plane.injectScopeRevisionForTesting(ControlPlane.MAX_REGISTRY_REVISION)
                assertThrows(IllegalStateException::class.java) { plane.register(FakeCapability("over")) }
                // The hub-side socket really closed.
                watcher.awaitTermination()
                // Terminal state is identifiable and distinct from RETRYING.
                val terminal = withTimeout(5000) { client.state.first { it.phase == HubConnectionPhase.EXHAUSTED } }
                assertEquals("registry_revision_exhausted", terminal.error)
                // Old-connection operations are refused.
                assertFalse(client.sendRevision(1, ControlPlane.MAX_REGISTRY_REVISION))
                // No reconnect from the exhausted instance.
                delay(500)
                assertEquals(1, hub.requestCount)
                // Recovery: a new instance restarts from zero (new plane + new client).
                val recovered = ClosingPeer().also { hub.enqueue(MockResponse().withWebSocketUpgrade(it)) }
                val plane2 = ControlPlane(FakeTransport(), planeScope)
                plane2.register(FakeCapability("fresh"))
                val client2 = v2Client("ws://127.0.0.1:${hub.port}/app", plane2, "e2".repeat(16))
                try {
                    client2.start()
                    v2Handshake(recovered, client2, 9, "r")
                    // The new instance's registry starts from zero.
                    recovered.send(v2frame("snapshot", client2.instanceId, 9).put("requestId", "r2"))
                    assertEquals(1L, recovered.next("snapshotResult").getLong("registryRevision"))
                    plane2.register(FakeCapability("post"))
                    val signal = recovered.next("capabilitiesChanged")
                    assertEquals(2L, signal.getLong("registryRevision"))
                    assertEquals(9L, signal.getLong("generation"))
                } finally { client2.stop() }
            } finally {
                client.stop()
                planeScope.cancel()
            }
        }
    }
}
