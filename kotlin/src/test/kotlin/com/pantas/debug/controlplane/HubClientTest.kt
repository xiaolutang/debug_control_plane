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

    private class Peer : WebSocketListener() {
        val frames = Channel<JSONObject>(Channel.UNLIMITED)
        private val opened = CompletableDeferred<WebSocket>()
        override fun onOpen(webSocket: WebSocket, response: Response) { opened.complete(webSocket) }
        override fun onMessage(webSocket: WebSocket, text: String) { frames.trySend(JSONObject(text)) }
        suspend fun send(frame: JSONObject) { assertTrue(opened.await().send(frame.toString())) }
        suspend fun disconnect() { assertTrue(opened.await().close(1000, "fixture disconnect")) }
        suspend fun next(type: String): JSONObject = withTimeout(5000) {
            frames.receive().also { assertEquals(type, it.getString("type")) }
        }
    }

    private fun frame(type: String, instance: String, generation: Long) =
        JSONObject().put("type", type).put("hubProtocol", 1).put("instanceId", instance).put("generation", generation)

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
}
