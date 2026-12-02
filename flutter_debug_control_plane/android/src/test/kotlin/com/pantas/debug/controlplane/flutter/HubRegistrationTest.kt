package com.pantas.debug.controlplane.flutter

import com.pantas.debug.controlplane.*
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.FlutterException
import io.flutter.plugin.common.MethodChannel
import io.flutter.plugin.common.StandardMethodCodec
import java.nio.ByteBuffer
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.first
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Test
import java.io.DataInputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketTimeoutException
import java.security.MessageDigest
import java.util.Base64
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executor
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

class HubRegistrationTest {
    private val server = ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"))
    private val config = mapOf("hubUrl" to "ws://127.0.0.1:${server.localPort}/app",
        "deviceId" to "device", "deviceName" to "Device", "appId" to "app", "appName" to "App")
    private val engines = mutableListOf<Engine>()
    private val sockets = mutableListOf<Socket>()

    private data class Reply(val value: Any? = null, val error: String? = null) {
        fun ok(): Any? { assertNull(error, error); return value }
        fun fields() = ok() as Map<*, *>
    }

    private fun send(handler: MethodChannel.MethodCallHandler, method: String, args: Map<String, Any?>): Deferred<Reply> {
        val answer = CompletableDeferred<Reply>()
        handler.onMethodCall(methodCall(method, args), object : MethodChannel.Result {
            override fun success(result: Any?) { check(answer.complete(Reply(result))) }
            override fun error(code: String, message: String?, details: Any?) { check(answer.complete(Reply(error = code))) }
            override fun notImplemented() { check(answer.complete(Reply(error = "not_implemented"))) }
        })
        return answer
    }

    private inner class Engine(executor: Executor) {
        val plugin = DebugControlPlaneFlutterPlugin()
        val channel = FakeMethodChannel()
        init { plugin.attachChannel(channel, executor) }
        val handler get() = checkNotNull(channel.handler) { "no installed handler" }
        val epoch = runBlocking { (call(ChannelProtocol.ENGINE_DESCRIBE).fields()["engineEpoch"] as Long) }
        val originalLeases: MutableSet<SharedHubLease> = java.util.Collections.synchronizedSet(mutableSetOf())
        val lease get() = DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("hubLease")
            .apply { isAccessible = true }.get(plugin) as? SharedHubLease
        fun remember() { lease?.let { originalLeases.add(it) } }
        suspend fun call(method: String, args: Map<String, Any?> = emptyMap()) =
            withTimeout(4000) { send(handler, method, args).await() }
        fun args(id: String, registration: String = id, token: String = "token-$registration") = mapOf(
            "capId" to id, "registrationId" to registration, "engineEpoch" to epoch, "eventToken" to token,
            "resources" to listOf(mapOf("path" to listOf(id))))
        suspend fun register(id: String) = call(ChannelProtocol.CAPABILITY_REGISTER, args(id)).also { remember() }
        suspend fun start() = call(ChannelProtocol.PLANE_START_HUB, config).also { remember() }
        suspend fun state() = call(ChannelProtocol.PLANE_HUB_STATE).fields()
        fun sent(method: String) = synchronized(channel.invokes) { channel.invokes.filter { it.method == method } }
        suspend fun nextInvoke(count: Int = 1): Map<String, Any?> = withTimeout(4000) {
            while (sent(ChannelProtocol.CAPABILITY_INVOKE).size < count) delay(2)
            sent(ChannelProtocol.CAPABILITY_INVOKE)[count - 1].arguments
        }
        fun detach() { remember(); plugin.detachChannel() }
    }

    private fun engine(executor: Executor = Executor { it.run() }) = Engine(executor).also { engines.add(it) }

    @After fun cleanup() = runBlocking {
        try {
            for (engine in engines) {
                engine.detach()
                engine.plugin.confirmEngineTerminated(engine.epoch)
            }
            withTimeout(5000) { engines.flatMap { it.originalLeases }.forEach { it.release().awaitCleanup() } }
        } finally { sockets.forEach { it.close() }; server.close() }
    }

    private fun accept(): Socket {
        server.soTimeout = 3500
        return server.accept().also { sockets.add(it); it.soTimeout = 3500 }
    }

    private fun assertNoConnection() {
        server.soTimeout = 100
        try { server.accept().use { fail("unexpected additional connection") } } catch (_: SocketTimeoutException) { }
    }

    private fun ids(plane: ControlPlane) = (plane.capabilitySnapshot()["capabilities"] as List<*>)
        .map { (it as Map<*, *>)["id"] }.toSet()

    @Test fun describeBeforeNetwork() = runBlocking {
        val engine = engine()
        assertTrue(engine.epoch > 0)
        assertEquals("stopped", engine.state()["phase"])
        assertEquals("committed", engine.register("before").fields()["status"])
        assertEquals(setOf("before"), ids(engine.lease!!.plane))
        assertNoConnection()
        assertEquals("invalid_arguments", engine.call(ChannelProtocol.PLANE_START_HUB,
            config + ("hubUrl" to "ws://192.0.2.1:8765/app")).error)
        assertNoConnection()
    }

    @Test fun commitVisibleBeforeReply() = runBlocking {
        val engine = engine()
        engine.start().ok()
        val plane = engine.lease!!.plane
        val prepared = CompletableDeferred<Unit>()
        val deliver = CompletableDeferred<Unit>()
        val committed = CountDownLatch(1)
        val reply = CountDownLatch(1)
        val args = engine.args("calculator")
        val registering = async(Dispatchers.IO) {
            prepared.complete(Unit)
            deliver.await()
            engine.handler.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER, args), object : MethodChannel.Result {
                override fun success(result: Any?) {
                    assertEquals("committed", (result as Map<*, *>)["status"])
                    committed.countDown()
                    check(reply.await(5, TimeUnit.SECONDS))
                }
                override fun error(code: String, message: String?, details: Any?) = fail(message)
                override fun notImplemented() = fail("not implemented")
            })
        }
        try {
            prepared.await()
            assertEquals(emptySet<String>(), ids(plane))
            deliver.complete(Unit)
            assertTrue(committed.await(4, TimeUnit.SECONDS))
            assertEquals(setOf("calculator"), ids(plane))
            val dispatch = async { plane.dispatchHub(RouteRequest("GET", listOf("calculator"))) }
            val invocation = engine.nextInvoke()
            assertEquals("calculator", invocation["registrationId"])
            assertEquals(engine.epoch, invocation["engineEpoch"])
            assertTrue(invocation["invocationId"] is String)
            val proof = invocation + ("result" to mapOf("answer" to 42))
            coroutineScope {
                val duplicates = List(2) { async(Dispatchers.Default) { engine.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT, proof) } }.awaitAll()
                assertEquals(1, duplicates.count { it.error == null })
            }
            assertEquals(42, (dispatch.await() as RouteResult.Ok).body["answer"])
            assertFalse(registering.isCompleted)
        } finally { reply.countDown() }
        registering.await()
        assertEquals("committed", engine.call(ChannelProtocol.CAPABILITY_RESOLVE_OR_ABORT, args).fields()["status"])
        assertEquals("committed", engine.call(ChannelProtocol.CAPABILITY_REGISTER, args).fields()["status"])
        assertEquals("registration_conflict", engine.call(ChannelProtocol.CAPABILITY_REGISTER, args + ("eventToken" to "other")).error)
        assertEquals("duplicate", engine.call(ChannelProtocol.CAPABILITY_REGISTER, engine.args("calculator", "other")).error)
    }

    @Test fun abortBeforeCommitAndCapacity() = runBlocking {
        val e = engine()
        val gate = CompletableDeferred<Unit>()
        val delayed = async(start = CoroutineStart.UNDISPATCHED) {
            gate.await()
            e.call(ChannelProtocol.CAPABILITY_REGISTER, e.args("cap", "aborted"))
        }
        suspend fun resolve(id: String) = e.call(ChannelProtocol.CAPABILITY_RESOLVE_OR_ABORT,
            mapOf("engineEpoch" to e.epoch, "registrationId" to id)).fields()["status"]
        assertEquals("aborted", resolve("aborted"))
        gate.complete(Unit)
        assertEquals("registration_aborted", delayed.await().error)
        assertNull(e.lease)
        e.register("cap").ok()
        assertEquals(setOf("cap"), ids(e.lease!!.plane))
        repeat(1022) { assertEquals("aborted", resolve("missing-$it")) }
        assertEquals("indeterminate", resolve("overflow"))
        assertEquals("registration_limit", e.register("overflow").error)
        assertEquals("aborted", resolve("aborted"))
        assertEquals("committed", resolve("cap"))
    }

    // A real loopback WebSocket handshake lets the native HubClient publish a generation.
    private fun welcome(socket: Socket, generation: Long, beforeWelcomeFrame: () -> Unit = {}) {
        val input = DataInputStream(socket.getInputStream())
        val headers = StringBuilder()
        while (!headers.endsWith("\r\n\r\n")) headers.append(input.readUnsignedByte().toChar())
        val key = headers.lines().first { it.startsWith("Sec-WebSocket-Key:", true) }.substringAfter(':').trim()
        val digest = MessageDigest.getInstance("SHA-1").digest((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").toByteArray())
        val output = socket.getOutputStream()
        output.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n" +
            "Sec-WebSocket-Accept: ${Base64.getEncoder().encodeToString(digest)}\r\n\r\n").toByteArray())
        assertEquals(0x81, input.readUnsignedByte())
        val length = input.readUnsignedByte() and 127
        val body = ByteArray(if (length == 126) input.readUnsignedShort() else length)
        val mask = ByteArray(4).also { input.readFully(it) }
        input.readFully(body)
        for (i in body.indices) body[i] = (body[i].toInt() xor mask[i % 4].toInt()).toByte()
        val hello = JSONObject(String(body))
        assertEquals("hello", hello.getString("type"))
        // R009-BF013 flip: the shared native client defaults to v2 — anchor it
        // and echo the hello's hubProtocol back (BF006 LoopbackHubServer form).
        assertEquals(2, hello.getInt("hubProtocol"))
        val frame = JSONObject().put("type", "welcome").put("hubProtocol", hello.get("hubProtocol"))
            .put("instanceId", hello.getString("instanceId")).put("generation", generation).toString().toByteArray()
        beforeWelcomeFrame()
        check(frame.size < 126)
        output.write(byteArrayOf(0x81.toByte(), frame.size.toByte()) + frame)
        output.flush()
    }

    @Test fun restartRejectsQueuedStates() = runBlocking {
        val queued = LinkedBlockingQueue<Runnable>()
        val e = engine(Executor { queued.add(it) })
        val old = e.start().fields()["operationId"]
        val beforeWelcome = queued.poll(3, TimeUnit.SECONDS)!!
        lateinit var awaitingWelcome: Runnable
        welcome(accept(), 42) { awaitingWelcome = queued.poll(3, TimeUnit.SECONDS)!! }
        withTimeout(4000) { while (e.state()["generation"] != 42L) delay(2) }
        val connected = queued.poll(3, TimeUnit.SECONDS)!!
        e.call(ChannelProtocol.PLANE_STOP_HUB).ok()
        val next = e.start().fields()["operationId"]
        assertNotEquals(old, next)
        assertFalse(e.state().containsKey("generation"))
        assertEquals("stale_operation", e.call(ChannelProtocol.PLANE_STOP_HUB, mapOf("operationId" to old)).error)
        welcome(accept(), 43)
        withTimeout(4000) {
            while (e.state()["generation"] != 43L) delay(2)
            beforeWelcome.run()
            awaitingWelcome.run()
            connected.run()
            while (e.sent(ChannelProtocol.PLANE_HUB_STATE_CHANGED).none { it.arguments["generation"] == 43L }) {
                queued.poll()?.run() ?: delay(2)
            }
        }
        assertTrue(e.sent(ChannelProtocol.PLANE_HUB_STATE_CHANGED).all {
            it.arguments["engineEpoch"] == e.epoch && it.arguments["operationId"] == next
        })
        e.call(ChannelProtocol.PLANE_STOP_HUB).ok()
        e.detach()
        e.plugin.attachChannel(e.channel, Executor { it.run() })
        val current = e.channel.handler!!
        try {
            val epoch = send(current, ChannelProtocol.ENGINE_DESCRIBE, emptyMap()).await().fields()["engineEpoch"]
            assertNotEquals(e.epoch, epoch)
            val valid = e.args("new") + ("engineEpoch" to epoch)
            send(current, ChannelProtocol.CAPABILITY_REGISTER, valid).await().ok()
            e.remember()
            for (bad in listOf(e.epoch, (epoch as Long).toDouble(), epoch.toDouble() + 0.5, epoch.toString())) {
                val invalid = valid + ("engineEpoch" to bad)
                for (method in listOf(ChannelProtocol.CAPABILITY_REGISTER, ChannelProtocol.CAPABILITY_RESOLVE_OR_ABORT,
                        ChannelProtocol.CAPABILITY_CLOSE_BEGIN, ChannelProtocol.CAPABILITY_CLOSE_AWAIT,
                        ChannelProtocol.PLANE_START_HUB, ChannelProtocol.PLANE_STOP_HUB, ChannelProtocol.PLANE_HUB_STATE,
                        ChannelProtocol.EVENTS_EMIT)) {
                    assertNotNull(method, send(current, method, config + invalid + ("event" to mapOf("type" to "x"))).await().error)
                }
            }
            assertEquals(setOf("new"), ids(e.lease!!.plane))
        } finally { e.detach() }
    }

    @Test fun oldEventAfterReplacement() = runBlocking {
        val e = engine()
        e.register("cap").ok()
        val old = e.args("cap")
        val gate = CompletableDeferred<Unit>()
        suspend fun emit(args: Map<String, Any?>, n: Int) = e.call(ChannelProtocol.EVENTS_EMIT,
            args + ("event" to mapOf("type" to "number", "payload" to mapOf("n" to n))))
        val stale = async(start = CoroutineStart.UNDISPATCHED) { gate.await(); emit(old, 1) }
        val id = e.call(ChannelProtocol.CAPABILITY_CLOSE_BEGIN, old).fields()["closeId"]
        e.call(ChannelProtocol.CAPABILITY_CLOSE_AWAIT, old + ("closeId" to id)).ok()
        val next = e.args("cap", "second")
        assertEquals("event_token_reused", e.call(ChannelProtocol.CAPABILITY_REGISTER, next + ("eventToken" to old["eventToken"])).error)
        e.call(ChannelProtocol.CAPABILITY_REGISTER, next).ok()
        val listener = e.lease!!.subscribe(setOf("number"))
        try {
            gate.complete(Unit)
            assertEquals("invalid_request", stale.await().error)
            assertEquals("invalid_request", emit(next + ("eventToken" to old["eventToken"]), 2).error)
            assertEquals("invalid_request", emit(next - "eventToken", 3).error)
            assertEquals("invalid_request", e.call(ChannelProtocol.CAPABILITY_CLOSE_BEGIN, old).error)
            emit(next, 4).ok()
            assertEquals(4, withTimeout(3000) { listener.events.first() }.payload["n"])
        } finally { listener.close() }
    }

    @Test fun independentEngineChannels() = runBlocking {
        val a = engine()
        val b = engine()
        a.register("one").ok()
        b.register("two").ok()
        val plane = b.lease!!.plane
        assertSame(a.lease!!.plane, plane)
        assertNoConnection()
        val joins = coroutineScope { List(2) { async(Dispatchers.Default) { a.start() } }.awaitAll() }
        assertEquals(listOf("hub_already_started"), joins.mapNotNull { it.error })
        assertEquals("hub_config_conflict", b.call(ChannelProtocol.PLANE_START_HUB, config + ("appName" to "other")).error)
        b.start().ok()
        accept()
        assertNoConnection()
        assertEquals(setOf("one", "two"), ids(plane))
        val dispatchA = async { plane.dispatchHub(RouteRequest("GET", listOf("one"))) }
        val invokeA = a.nextInvoke()
        a.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT, invokeA + ("result" to mapOf("actor" to "a"))).ok()
        assertEquals("a", (dispatchA.await() as RouteResult.Ok).body["actor"])
        a.detach()
        assertEquals(setOf("two"), ids(plane))
        val dispatch = async { plane.dispatchHub(RouteRequest("GET", listOf("two"))) }
        val invokeB = b.nextInvoke()
        assertEquals(b.epoch, invokeB["engineEpoch"])
        b.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT, invokeB + ("result" to mapOf("actor" to "b"))).ok()
        assertEquals("b", (dispatch.await() as RouteResult.Ok).body["actor"])
        val listener = b.lease!!.subscribe(setOf("tick"))
        try {
            val event = mapOf("type" to "tick", "payload" to mapOf("actor" to "b"))
            assertEquals("invalid_request", b.call(ChannelProtocol.EVENTS_EMIT, b.args("two") + ("engineEpoch" to a.epoch) + ("event" to event)).error)
            b.call(ChannelProtocol.EVENTS_EMIT, b.args("two") + ("event" to event)).ok()
            assertEquals("b", withTimeout(3000) { listener.events.first() }.payload["actor"])
        } finally { listener.close() }
    }

    @Test fun closeWaitsForOriginalHandler() = runBlocking {
        for (environmentTerminated in listOf(false, true)) {
            val a = engine()
            val b = engine()
            a.register("work").ok()
            a.start().ok()
            b.start().ok()
            val lease = a.lease!!
            val dispatch = async { lease.plane.dispatchHub(RouteRequest("GET", listOf("work"))) }
            val invoked = a.nextInvoke()
            val close = a.call(ChannelProtocol.CAPABILITY_CLOSE_BEGIN, a.args("work") + ("invocationId" to invoked["invocationId"])).fields()["closeId"]
            val awaitArgs = mapOf("engineEpoch" to a.epoch, "closeId" to close)
            assertTrue(ids(lease.plane).isEmpty())
            assertTrue(lease.plane.dispatchHub(RouteRequest("GET", listOf("work"))) is RouteResult.Error)
            assertEquals("scope_close_reentrant", a.call(ChannelProtocol.CAPABILITY_CLOSE_AWAIT,
                awaitArgs + ("invocationId" to invoked["invocationId"])).error)
            assertEquals("unknown_invocation_id", a.call(ChannelProtocol.CAPABILITY_CLOSE_AWAIT,
                awaitArgs + ("invocationId" to "unproven")).error)
            val wait = send(a.handler, ChannelProtocol.CAPABILITY_CLOSE_AWAIT, awaitArgs)
            assertFalse(wait.isCompleted)
            a.detach()
            assertEquals("not_attached", a.call(ChannelProtocol.ENGINE_DESCRIBE).error)
            assertEquals("outcome_unknown", (dispatch.await() as RouteResult.Error).code)
            val last = b.call(ChannelProtocol.PLANE_STOP_HUB).fields()
            assertEquals(true, last["pendingCleanup"])
            assertEquals(true, last["outcomeUnknown"])
            val proof = invoked + ("result" to mapOf("done" to true))
            assertEquals("invalid_request", b.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT, proof).error)
            assertEquals("invalid_request", a.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT, proof + ("invocationId" to "other")).error)
            assertEquals("hub_closing", b.start().error)
            if (environmentTerminated) a.plugin.confirmEngineTerminated(a.epoch)
            else a.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT, proof).ok()
            withTimeout(4000) { b.originalLeases.single().release().awaitCleanup() }
            assertNull(a.channel.handler)
            assertEquals(1, a.sent(ChannelProtocol.CAPABILITY_INVOKE).size)
            b.start().ok()
            b.call(ChannelProtocol.PLANE_STOP_HUB).ok()
        }
    }

    @Test fun cancelledHandlerClosesAfterOriginalReplyOnly() = runBlocking {
        val e = engine()
        e.register("work").ok()
        val plane = e.lease!!.plane
        val dispatch = launch { plane.dispatchHub(RouteRequest("GET", listOf("work"))) }
        val old = e.nextInvoke()
        dispatch.cancelAndJoin()
        val close = e.call(ChannelProtocol.CAPABILITY_CLOSE_BEGIN, e.args("work")).fields()["closeId"]
        val awaitArgs = mapOf("engineEpoch" to e.epoch, "closeId" to close)
        assertEquals("scope_close_reentrant", e.call(ChannelProtocol.CAPABILITY_CLOSE_AWAIT,
            awaitArgs + ("invocationId" to old["invocationId"])).error)
        val waiting = send(e.handler, ChannelProtocol.CAPABILITY_CLOSE_AWAIT, awaitArgs)
        val replacement = e.args("work", "replacement")
        e.call(ChannelProtocol.CAPABILITY_REGISTER, replacement).ok()
        val current = async { plane.dispatchHub(RouteRequest("GET", listOf("work"))) }
        val fresh = e.nextInvoke(2)
        assertNotEquals(old["invocationId"], fresh["invocationId"])
        assertEquals("replacement", fresh["registrationId"])
        e.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT, fresh + ("result" to emptyMap<String, Any>())).ok()
        assertTrue(current.await() is RouteResult.Ok)
        assertFalse(waiting.isCompleted)
        val proof = old + ("result" to mapOf("done" to true))
        for (bad in listOf("reqId" to (old["reqId"] as Long).toDouble(), "engineEpoch" to e.epoch.toDouble(),
                "registrationId" to "replacement", "invocationId" to fresh["invocationId"],
                "error" to mapOf("code" to "ambiguous"))) {
            assertEquals("invalid_request", e.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT, proof + bad).error)
            assertFalse(waiting.isCompleted)
        }
        val bothFields = listOf<Any?>(null, "", "bad", 0, false, emptyList<Any>())
        for (invalid in bothFields) {
            val goodResult = proof + ("error" to invalid)
            val goodError = old + ("error" to mapOf("code" to "failed")) + ("result" to invalid)
            for (frame in listOf(goodResult, goodError, old + ("error" to invalid), old + ("result" to invalid), old)) {
                assertEquals("invalid_request", e.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT, frame).error)
                assertFalse(waiting.isCompleted)
            }
        }
        e.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT, proof).ok()
        withTimeout(3000) { waiting.await().ok() }
        assertEquals(setOf("work"), ids(plane))
        val state = async { plane.dispatchHub(RouteRequest("GET", listOf("state"))) }
        val pull = withTimeout(3000) {
            while (e.sent(ChannelProtocol.CAPABILITY_STATE_PULL).isEmpty()) delay(2)
            e.sent(ChannelProtocol.CAPABILITY_STATE_PULL).single().arguments
        }
        assertEquals("replacement", pull["registrationId"])
        assertEquals(e.epoch, pull["engineEpoch"])
        val stateProof = pull + ("state" to mapOf("ready" to true))
        assertEquals("invalid_request", e.call(ChannelProtocol.CAPABILITY_STATE_RESULT, stateProof + ("registrationId" to "work")).error)
        e.call(ChannelProtocol.CAPABILITY_STATE_RESULT, stateProof).ok()
        assertTrue(state.await() is RouteResult.Ok)
    }

    /** Represents the embedding's handler slot, including wire encoding and null replies for an empty slot. */
    private class TestMessenger : BinaryMessenger {
        private val codec = StandardMethodCodec.INSTANCE
        @Volatile private var installed: BinaryMessenger.BinaryMessageHandler? = null
        val invocations = kotlinx.coroutines.channels.Channel<Map<String, Any?>>(8)

        override fun setMessageHandler(name: String, handler: BinaryMessenger.BinaryMessageHandler?) {
            check(name == ChannelProtocol.METHOD_CHANNEL)
            installed = handler
        }

        override fun send(name: String, message: ByteBuffer?) = send(name, message, null)
        override fun send(name: String, message: ByteBuffer?, callback: BinaryMessenger.BinaryReply?) {
            check(name == ChannelProtocol.METHOD_CHANNEL)
            val call = codec.decodeMethodCall(message!!.apply { flip() })
            if (call.method == ChannelProtocol.CAPABILITY_INVOKE) check(invocations.trySend(checkNotNull(call.arguments<Map<String, Any?>>())).isSuccess)
        }

        suspend fun deliver(method: String, args: Map<String, Any?> = emptyMap()): Reply {
            val handler = installed ?: return Reply(error = "missing_plugin")
            val answer = CompletableDeferred<Reply>()
            handler.onMessage(codec.encodeMethodCall(methodCall(method, args)).apply { flip() }) { response ->
                answer.complete(try {
                    if (response == null) Reply(error = "missing_plugin")
                    else Reply(codec.decodeEnvelope(response.apply { flip() }))
                } catch (e: FlutterException) { Reply(error = e.code) })
            }
            return withTimeout(3000) { answer.await() }
        }
    }

    @Test fun repeatedStopReportsPendingUntilTheLastHandlerIsConfirmed() = runBlocking {
        for (confirmDestruction in listOf(false, true)) {
            val worker = engine()
            val lastPlugin = DebugControlPlaneFlutterPlugin()
            val messenger = TestMessenger()
            lastPlugin.attachChannel(messenger, Executor { it.run() })
            try {
                worker.register("work").ok()
                worker.start().ok()
                val original = messenger.deliver(ChannelProtocol.PLANE_START_HUB, config).fields()["operationId"]
                val plane = worker.lease!!.plane
                val dispatch = async { plane.dispatchHub(RouteRequest("GET", listOf("work"))) }
                val sent = worker.nextInvoke()
                worker.detach()
                assertEquals("outcome_unknown", (dispatch.await() as RouteResult.Error).code)
                val expected = mapOf("pendingCleanup" to true, "outcomeUnknown" to true)
                repeat(2) {
                    assertEquals(expected, messenger.deliver(ChannelProtocol.PLANE_STOP_HUB).ok())
                    assertEquals("hub_closing", messenger.deliver(ChannelProtocol.PLANE_START_HUB, config).error)
                }
                if (confirmDestruction) worker.plugin.confirmEngineTerminated(worker.epoch)
                else worker.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT, sent + ("result" to mapOf("done" to true))).ok()
                withTimeout(3000) {
                    while (true) {
                        val status = messenger.deliver(ChannelProtocol.PLANE_STOP_HUB).ok() ?: break
                        assertEquals(expected, status)
                        delay(2)
                    }
                }
                val next = messenger.deliver(ChannelProtocol.PLANE_START_HUB, config).fields()["operationId"]
                assertNotEquals(original, next)
                assertEquals("stale_operation", messenger.deliver(ChannelProtocol.PLANE_STOP_HUB, mapOf("operationId" to original)).error)
                assertEquals(next, messenger.deliver(ChannelProtocol.PLANE_HUB_STATE).fields()["operationId"])
                assertNull(messenger.deliver(ChannelProtocol.PLANE_STOP_HUB, mapOf("operationId" to next)).ok())
            } finally {
                worker.detach()
                worker.plugin.confirmEngineTerminated(worker.epoch)
                try { messenger.deliver(ChannelProtocol.PLANE_STOP_HUB) } finally { lastPlugin.detachChannel() }
            }
        }
    }

    @Test fun messengerDeliversDetachedReplyAcrossReplacementAndReclaimsRoute() = runBlocking {
        val peer = engine()
        for (replace in listOf(false, true)) {
            val messenger = TestMessenger()
            val oldPlugin = DebugControlPlaneFlutterPlugin()
            val newPlugin = DebugControlPlaneFlutterPlugin()
            val queued = LinkedBlockingQueue<Runnable>()
            val delayCleanup = java.util.concurrent.atomic.AtomicBoolean(false)
            val executor = Executor { if (delayCleanup.get()) queued.add(it) else it.run() }
            oldPlugin.attachChannel(messenger, executor)
            val epoch = messenger.deliver(ChannelProtocol.ENGINE_DESCRIBE).fields()["engineEpoch"] as Long
            try {
                val args = peer.args("work") + ("engineEpoch" to epoch)
                messenger.deliver(ChannelProtocol.CAPABILITY_REGISTER, args).ok()
                peer.start().ok()
                val plane = peer.lease!!.plane
                val dispatch = async { plane.dispatchHub(RouteRequest("GET", listOf("work"))) }
                val sent = withTimeout(3000) { messenger.invocations.receive() }
                oldPlugin.detachChannel()
                assertEquals("outcome_unknown", (dispatch.await() as RouteResult.Error).code)
                assertEquals("not_attached", messenger.deliver(ChannelProtocol.ENGINE_DESCRIBE).error)
                val pending = peer.call(ChannelProtocol.PLANE_STOP_HUB).fields()
                assertEquals(true, pending["outcomeUnknown"])
                val last = peer.originalLeases.last().release()
                val proof = sent + ("result" to mapOf("done" to true))
                assertEquals("invalid_request", messenger.deliver(ChannelProtocol.CAPABILITY_INVOKE_RESULT,
                    proof + ("invocationId" to "wrong")).error)
                delayCleanup.set(true)
                if (replace) {
                    newPlugin.attachChannel(messenger, Executor { it.run() })
                    val replacement = messenger.deliver(ChannelProtocol.ENGINE_DESCRIBE).fields()["engineEpoch"]
                    assertNotEquals(epoch, replacement)
                    messenger.deliver(ChannelProtocol.CAPABILITY_INVOKE_RESULT, proof).ok()
                    assertEquals("invalid_request", messenger.deliver(ChannelProtocol.CAPABILITY_INVOKE_RESULT, proof).error)
                    queued.poll(3, TimeUnit.SECONDS)!!.run()
                    assertEquals(replacement, messenger.deliver(ChannelProtocol.ENGINE_DESCRIBE).fields()["engineEpoch"])
                    // Both bridges allocate reqId 1. An old scoped proof cannot satisfy an unscoped HTTP call.
                    val bridge = DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("bridge")
                        .apply { isAccessible = true }.get(newPlugin) as NativeControlPlaneBridge
                    val legacy = async { bridge.invokeHandler(BridgeCapabilityIdentity.app("legacy"),
                        ChannelProtocol.ROUTE_KIND_RESOURCE, 0, RouteContext()) }
                    val legacyRequest = withTimeout(3000) { messenger.invocations.receive() }
                    assertEquals(sent["reqId"], legacyRequest["reqId"])
                    assertEquals("invalid_request", messenger.deliver(ChannelProtocol.CAPABILITY_INVOKE_RESULT, proof).error)
                    assertFalse(legacy.isCompleted)
                    messenger.deliver(ChannelProtocol.CAPABILITY_INVOKE_RESULT, legacyRequest + ("result" to mapOf("legacy" to true))).ok()
                    assertEquals(mapOf("legacy" to true), legacy.await())
                    newPlugin.detachChannel()
                } else {
                    oldPlugin.confirmEngineTerminated(epoch)
                    queued.poll(3, TimeUnit.SECONDS)!!.run()
                }
                assertEquals("missing_plugin", messenger.deliver(ChannelProtocol.ENGINE_DESCRIBE).error)
                withTimeout(3000) { last.awaitCleanup() }
            } finally {
                delayCleanup.set(false)
                oldPlugin.detachChannel()
                oldPlugin.confirmEngineTerminated(epoch)
                newPlugin.detachChannel()
                while (true) (queued.poll() ?: break).run()
                messenger.invocations.close()
            }
        }
    }

    @Test fun committedEventWaitsForNativeCollector() = runBlocking {
        val dispatcher = java.util.concurrent.Executors.newSingleThreadExecutor().asCoroutineDispatcher()
        val owner = CoroutineScope(SupervisorJob() + dispatcher)
        val barrier = CountDownLatch(1)
        owner.launch { check(barrier.await(4, TimeUnit.SECONDS)) }
        val plane = PlaneCarrier.mount(FakeTransport(), owner)
        val e = engine()
        val subscription = plane.subscribeHubEvents(setOf("first"))
        try {
            e.register("cap").ok()
            e.call(ChannelProtocol.EVENTS_EMIT, e.args("cap") + ("event" to mapOf("type" to "first"))).ok()
            barrier.countDown()
            assertEquals("first", withTimeout(2000) { subscription.events.first() }.type)
        } finally {
            barrier.countDown()
            subscription.close()
            e.call(ChannelProtocol.PLANE_STOP_HUB).ok()
            PlaneCarrier.unmount()
            plane.stop()
            owner.cancel()
            dispatcher.close()
        }
    }

    @Test fun serviceOwnsConnection() = runBlocking {
        val ownerScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        val transport = FakeTransport()
        val plane = PlaneCarrier.mount(transport, ownerScope)
        val settings = HubConfig(config.getValue("hubUrl"), "device", "Device", "app", "App")
        val service = HubClient(settings, plane)
        try {
            val e = engine()
            e.register("service-client").ok()
            assertEquals("hub_service_ownership_required", e.start().error)
            service.start()
            PlaneCarrier.mountServiceHub(plane, settings, service)
            e.start().ok()
            accept()
            assertNoConnection()
            e.call(ChannelProtocol.PLANE_STOP_HUB).ok()
            assertNotEquals(HubConnectionPhase.STOPPED, service.state.value.phase)
            assertFalse(transport.closed)
            assertTrue(ids(plane).isEmpty())
        } finally {
            service.stop()
            PlaneCarrier.unmount()
            plane.stop()
            ownerScope.cancel()
        }
    }
}
