package com.pantas.debug.controlplane.flutter

import com.pantas.debug.controlplane.ControlPlane
import com.pantas.debug.controlplane.HubConnectionPhase
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNotSame
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test
import org.json.JSONArray
import org.json.JSONObject
import java.io.DataInputStream
import java.io.EOFException
import java.io.IOException
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketTimeoutException
import java.security.MessageDigest
import java.util.Base64
import java.util.concurrent.atomic.AtomicLong

/**
 * FF001-2 unit tests: the plugin's forward MethodCall handling over a fake
 * channel — register (Decl -> plane registry), events.emit, invoke result
 * fill-in, attach/detach pairing.
 */
class DebugControlPlaneFlutterPluginTest {

    private lateinit var plugin: DebugControlPlaneFlutterPlugin
    private lateinit var channel: FakeMethodChannel

    @Before
    fun setUp() {
        plugin = DebugControlPlaneFlutterPlugin()
        channel = FakeMethodChannel()
        plugin.attachChannel(channel, java.util.concurrent.Executor { it.run() })

        // Mount a plane over a fake transport so CAPABILITY_REGISTER has a target.
        PlaneCarrier.mount(FakeTransport(), FakeMethodChannel.scope)
    }

    @After
    fun tearDown() {
        val lease = DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("hubLease").apply { isAccessible = true }.get(plugin) as? SharedHubLease
        plugin.detachChannel()
        runBlocking { kotlinx.coroutines.withTimeout(4000) { lease?.release()?.awaitCleanup() } }
        PlaneCarrier.unmount()
    }

    @Test
    fun attachedEngineCanDescribeItsEpochBeforeStart() {
        val result = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.ENGINE_DESCRIBE, emptyMap()), result)
        assertFalse("engine.describe missing", result.notImplementedFlag)
        assertTrue((result.successValue as Map<*, *>)["engineEpoch"] is Long)
    }

    @Test
    fun `hub registration retry abort and stale epoch`() {
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("engineEpoch").apply { isAccessible=true; setLong(plugin, 7L) }
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("registrationLedger").apply { isAccessible=true; set(plugin,EngineRegistrationLedger(7L)) }
        val args=mapOf("capId" to "hub", "resources" to emptyList<Any>(), "commands" to emptyList<Any>(), "engineEpoch" to 7, "registrationId" to "r1")
        val first=RecordingResult(); plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER,args),first)
        assertEquals("committed",(first.successValue as Map<*,*>)["status"])
        val retry=RecordingResult(); plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER,args),retry)
        assertEquals("committed",(retry.successValue as Map<*,*>)["status"])
        val abort=RecordingResult(); plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_RESOLVE_OR_ABORT,mapOf("engineEpoch" to 7,"registrationId" to "r2")),abort)
        assertEquals("aborted",(abort.successValue as Map<*,*>)["status"])
        val late=RecordingResult(); plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER,args + mapOf("registrationId" to "r2","capId" to "later")),late)
        assertEquals("registration_aborted",late.errorCode)
        val stale=RecordingResult(); plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_RESOLVE_OR_ABORT,mapOf("engineEpoch" to 6,"registrationId" to "r1")),stale)
        assertEquals("invalid_request",stale.errorCode)
    }

    @Test
    fun `unmanaged carrier rejects hub start and preserves legacy in flight reverse invocation`() = runBlocking {
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("engineEpoch").apply { isAccessible = true; setLong(plugin, 7L) }
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("registrationLedger").apply { isAccessible = true; set(plugin, EngineRegistrationLedger(7L)) }
        val registration = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER, mapOf("capId" to "legacy")), registration)
        assertNull(registration.errorCode)
        val bridge = bridgeOf()
        val pending = async { bridge.invokeHandler(BridgeCapabilityIdentity.app("legacy"), ChannelProtocol.ROUTE_KIND_RESOURCE, 0, com.pantas.debug.controlplane.RouteContext()) }
        channel.awaitInvokeCount(1)
        val request = channel.invokes.single()
        val start = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.PLANE_START_HUB, mapOf(
            "hubUrl" to "ws://127.0.0.1:8765/app", "deviceId" to "d", "deviceName" to "D", "appId" to "a", "appName" to "A")), start)
        kotlinx.coroutines.withTimeout(2000) { while (!start.done) delay(10) }
        assertEquals("hub_service_ownership_required", start.errorCode)
        assertTrue(bridge.completeInvoke(request.reqId, mapOf("result" to mapOf("ok" to true))))
        assertEquals(mapOf("ok" to true), pending.await())
        val stop = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.PLANE_STOP_HUB, emptyMap()), stop)
        kotlinx.coroutines.withTimeout(2000) { while (!stop.done) delay(10) }
        assertNull(stop.errorCode)
        val registry = DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("registry").apply { isAccessible = true }.get(plugin) as DartCapabilityRegistry
        assertNotNull(registry.get(com.pantas.debug.controlplane.CapabilityScope.app(), "legacy"))
    }

    @Test
    fun `legacy page dispatch exposes invocation identity for reentrant close`() = runBlocking {
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("engineEpoch").apply { isAccessible = true; setLong(plugin, 7L) }
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("registrationLedger").apply { isAccessible = true; set(plugin, EngineRegistrationLedger(7L)) }
        val registration = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER, mapOf(
            "capId" to "legacy", "scope" to "page", "pageId" to "p", "resources" to listOf(mapOf("path" to listOf("page")))
        )), registration)
        assertNull(registration.errorCode)
        val pending = async { PlaneCarrier.plane!!.dispatchHub(com.pantas.debug.controlplane.RouteRequest("GET", listOf("page"))) }
        channel.awaitInvokeCount(1)
        val request = channel.invokes.single()
        val invocationId = request.arguments["invocationId"] as String
        val close = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_CLOSE_BEGIN, mapOf("capId" to "legacy", "scope" to "page", "pageId" to "p", "engineEpoch" to 7, "invocationId" to invocationId)), close)
        assertNull(close.errorCode)
        val closeId = (close.successValue as Map<*, *>)["closeId"] as String
        val wait = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_CLOSE_AWAIT, mapOf("closeId" to closeId, "engineEpoch" to 7, "invocationId" to invocationId)), wait)
        kotlinx.coroutines.withTimeout(1000) { while (!wait.done) delay(10) }
        assertEquals("scope_close_reentrant", wait.errorCode)
        assertTrue(bridgeOf().completeInvoke(request.reqId, mapOf("result" to mapOf("ok" to true))))
        pending.await()
        val final = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_CLOSE_AWAIT, mapOf("closeId" to closeId, "engineEpoch" to 7)), final)
        kotlinx.coroutines.withTimeout(1000) { while (!final.done) delay(10) }
        assertNull(final.errorCode)
    }

    @Test
    fun `legacy event token rejects previous registration after same key reregister`() {
        fun register(token: String) {
            val result = RecordingResult()
            plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER, mapOf("capId" to "cap", "eventToken" to token)), result)
            assertNull(result.errorCode)
        }
        fun emit(token: String): RecordingResult {
            val result = RecordingResult()
            plugin.onMethodCall(methodCall(ChannelProtocol.EVENTS_EMIT, mapOf("capId" to "cap", "eventToken" to token, "event" to mapOf("type" to "x"))), result)
            return result
        }
        register("old")
        assertNull(emit("old").errorCode)
        val close = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_UNREGISTER, mapOf("capId" to "cap")), close)
        assertNull(close.errorCode)
        register("new")
        assertEquals("invalid_request", emit("old").errorCode)
        assertNull(emit("new").errorCode)
    }

    @Test
    fun `events require current hub registration and epoch`() {
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("engineEpoch").apply { isAccessible = true; setLong(plugin, 7L) }
        val ledger = EngineRegistrationLedger(7L)
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("registrationLedger").apply { isAccessible = true; set(plugin, ledger) }
        val args = mapOf("capId" to "cap", "scope" to "page", "pageId" to "page", "engineEpoch" to 7, "registrationId" to "old")
        val first = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER, args), first)
        assertNull(first.errorCode)
        val closed = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_CLOSE_BEGIN, args), closed)
        assertNull(closed.errorCode)
        val second = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER, args + ("registrationId" to "new")), second)
        assertNull(second.errorCode)
        fun emit(fields: Map<String, Any>): RecordingResult {
            val result = RecordingResult()
            plugin.onMethodCall(methodCall(ChannelProtocol.EVENTS_EMIT, mapOf("capId" to "cap", "scope" to "page", "pageId" to "page", "event" to mapOf("type" to "changed")) + fields), result)
            return result
        }
        assertEquals("invalid_request", emit(mapOf("engineEpoch" to 7, "registrationId" to "old")).errorCode)
        assertEquals("invalid_request", emit(mapOf("engineEpoch" to 8, "registrationId" to "new")).errorCode)
        assertEquals("invalid_request", emit(emptyMap()).errorCode)
        assertNull(emit(mapOf("engineEpoch" to 7, "registrationId" to "new", "eventToken" to "new")).errorCode)
    }

    @Test
    fun `slow capability event collector terminates hub subscriptions on overflow`() = runBlocking {
        val bridge = bridgeOf()
        val identity = BridgeCapabilityIdentity.app("slow")
        val flow = bridge.eventFlow(identity)
        val entered = kotlinx.coroutines.CompletableDeferred<Unit>()
        val release = kotlinx.coroutines.CompletableDeferred<Unit>()
        val collector = launch {
            flow.collect { entered.complete(Unit); release.await() }
        }
        kotlinx.coroutines.yield()
        val subscription = PlaneCarrier.plane!!.subscribeHubEvents()
        val event = com.pantas.debug.controlplane.DebugEvent(type = "x", sequence = 0, payload = emptyMap())
        assertTrue(bridge.emitEvent(identity, flow, event))
        entered.await()
        repeat(64) { assertTrue(bridge.emitEvent(identity, flow, event)) }
        assertFalse(bridge.emitEvent(identity, flow, event))
        assertFalse(bridge.emitEvent(identity, flow, event))
        try { subscription.events.collect {}; org.junit.Assert.fail("subscription did not terminate") }
        catch (_: com.pantas.debug.controlplane.HubEventOverflow) {}
        val late = PlaneCarrier.plane!!.subscribeHubEvents()
        try { late.events.collect {}; org.junit.Assert.fail("new subscription accepted broken source") }
        catch (_: com.pantas.debug.controlplane.HubEventOverflow) {}
        bridge.teardownCapability(identity)
        val recovered = PlaneCarrier.plane!!.subscribeHubEvents()
        assertFalse(recovered.isOverflowed)
        recovered.close()
        release.complete(Unit)
        collector.cancel()
    }

    @Test
    fun `stop hub retires hub registration while preserving carrier and epoch`() = runBlocking {
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("engineEpoch").apply { isAccessible = true; setLong(plugin, 7L) }
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("registrationLedger").apply { isAccessible = true; set(plugin, EngineRegistrationLedger(7L)) }
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("ownsPlane").apply { isAccessible = true; setBoolean(plugin, true) }
        val plane = PlaneCarrier.plane
        val args = mapOf("capId" to "hub", "engineEpoch" to 7, "registrationId" to "r1")
        val registration = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER, args), registration)
        assertNull(registration.errorCode)
        val stop = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.PLANE_STOP_HUB, emptyMap()), stop)
        kotlinx.coroutines.withTimeout(1000) { while (!stop.done) delay(10) }
        assertNull(stop.errorCode)
        assertTrue(plane === PlaneCarrier.plane)
        val resolve = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_RESOLVE_OR_ABORT, mapOf("engineEpoch" to 7, "registrationId" to "r1")), resolve)
        assertEquals("registration_closed", resolve.errorCode)
    }

    @Test
    fun `capability register populates the native plane`() = runBlocking {
        val result = RecordingResult()
        plugin.onMethodCall(
            methodCall(
                ChannelProtocol.CAPABILITY_REGISTER,
                mapOf(
                    "capId" to "gamepad",
                    "resources" to listOf(
                        mapOf(
                            "method" to "GET",
                            "path" to listOf("virtual", "{id}"),
                            "description" to "state",
                        ),
                    ),
                    "commands" to listOf(
                        mapOf("method" to "POST", "path" to listOf("virtual", "press")),
                    ),
                ),
            ),
            result,
        )
        delay(50) // async handler on the plugin scope

        assertNull(result.errorCode)
        assertTrue("gamepad" in PlaneCarrier.plane!!.registeredIds)
    }

    @Test
    fun `duplicate register replies error duplicate`() = runBlocking {
        val args = mapOf(
            "capId" to "gamepad",
            "resources" to emptyList<Map<String, Any?>>(),
            "commands" to emptyList<Map<String, Any?>>(),
        )
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER, args), RecordingResult())
        delay(50)

        val dup = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER, args), dup)
        delay(50)
        assertEquals(ChannelProtocol.ERROR_DUPLICATE, dup.errorCode)
    }

    @Test
    fun `register with slash-joined path string replies invalid_request`() = runBlocking {
        val result = RecordingResult()
        plugin.onMethodCall(
            methodCall(
                ChannelProtocol.CAPABILITY_REGISTER,
                mapOf(
                    "capId" to "gamepad",
                    "resources" to listOf(
                        mapOf("method" to "GET", "path" to "/virtual/state"),
                    ),
                    "commands" to emptyList<Map<String, Any?>>(),
                ),
            ),
            result,
        )
        delay(50)
        assertEquals("invalid_request", result.errorCode)
        assertTrue(result.errorMessage!!.contains("JSON array"))
    }

    @Test
    fun `events emit delivers the frame into the reverse-invoker flow`() = runBlocking {
        val bridge = bridgeOf()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER, mapOf("capId" to "gamepad")), RecordingResult())

        val collected = mutableListOf<String>()
        val collector = FakeMethodChannel.scope.launch {
            bridge.eventFlow(BridgeCapabilityIdentity.app("gamepad")).collect { collected += it.type }
        }
        delay(50)

        plugin.onMethodCall(
            methodCall(
                ChannelProtocol.EVENTS_EMIT,
                mapOf(
                    "capId" to "gamepad",
                    "event" to mapOf(
                        "type" to "pressed",
                        "payload" to mapOf("key" to "A", "sequence" to 99),
                    ),
                ),
            ),
            RecordingResult(),
        )
        delay(100)
        collector.cancel()

        assertEquals(listOf("pressed"), collected)
    }

    @Test
    fun `events emit for unregistered capId replies not_started and creates no flow`() = runBlocking {
        // M3: an events.emit before capability.register must not getOrPut a
        // permanent eventFlows entry (unbounded growth), it is rejected.
        val bridge = bridgeOf()

        val result = RecordingResult()
        plugin.onMethodCall(
            methodCall(
                ChannelProtocol.EVENTS_EMIT,
                mapOf(
                    "capId" to "ghost",
                    "event" to mapOf("type" to "pressed", "payload" to emptyMap<String, Any?>()),
                ),
            ),
            result,
        )
        delay(50)

        assertEquals("not_started", result.errorCode)
        assertNull(
            "no permanent flow entry for an unknown capId",
            bridge.eventFlows[BridgeCapabilityIdentity.app("ghost")],
        )
    }

    @Test
    fun `invoke result fill-in completes the pending reverse call`() = runBlocking {
        val bridge = bridgeOf()
        var recordRef: FakeMethodChannel.RecordedInvoke? = null
        channel.dartAnswer = { record ->
            recordRef = record
            // Defer the fill-in until the test observed the reverse call.
        }

        val waiter = FakeMethodChannel.scope.async {
            bridge.invokeHandler(BridgeCapabilityIdentity.app("gamepad"), ChannelProtocol.ROUTE_KIND_COMMAND, 0, com.pantas.debug.controlplane.RouteContext())
        }
        kotlinx.coroutines.withTimeout(2000) {
            while (recordRef == null) delay(10)
        }
        val reqId = recordRef!!.reqId
        bridge.invokeTimeoutMs = 2000

        // Simulate the Dart fill-in through the plugin handler.
        val fill = RecordingResult()
        plugin.onMethodCall(
            methodCall(
                ChannelProtocol.CAPABILITY_INVOKE_RESULT,
                mapOf("reqId" to reqId.toInt(), "result" to mapOf("ok" to true)),
            ),
            fill,
        )

        assertEquals(mapOf("ok" to true), waiter.await())
        assertNull(fill.errorCode)
    }

    @Test
    fun `unknown method replies notImplemented`() {
        val result = RecordingResult()
        plugin.onMethodCall(methodCall("bogus", emptyMap<String, Any?>()), result)
        assertTrue(result.notImplementedFlag)
    }

    @Test
    fun `auth methods reply notImplemented after the authorization removal`() {
        // R008-BF015: the auth.* handlers are gone — legacy Dart callers hit
        // the channel's notImplemented default (Dart raises
        // MissingPluginException) instead of a silent stub. The public Dart
        // API removal itself lands in BF021.
        for (method in listOf(
            ChannelProtocol.AUTH_APPROVE,
            ChannelProtocol.AUTH_DENY,
            ChannelProtocol.AUTH_REVOKE,
            ChannelProtocol.AUTH_STATUS,
        )) {
            val result = RecordingResult()
            plugin.onMethodCall(methodCall(method, mapOf("requestId" to "legacy")), result)
            assertTrue("$method must reply notImplemented", result.notImplementedFlag)
        }
        // No auth.request reverse callback can originate from the bridge either.
        assertTrue(channel.invokes.none { it.method == ChannelProtocol.AUTH_REQUEST })
    }

    // ---- R003-FF002: scope-aware payload handling (KD-2/KD-3) ----------------

    private fun bridgeOf(): NativeControlPlaneBridge =
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("bridge").let {
            it.isAccessible = true
            it.get(plugin) as NativeControlPlaneBridge
        }

    private fun regArgs(scope: Map<String, Any?> = emptyMap()) = mapOf<String, Any?>(
        "capId" to "gamepad",
        "resources" to emptyList<Map<String, Any?>>(),
        "commands" to emptyList<Map<String, Any?>>(),
    ) + scope

    private suspend fun registerScope(args: Map<String, Any?>): RecordingResult {
        val result = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_REGISTER, args), result)
        delay(50) // async handler on the plugin scope
        return result
    }

    /**
     * Read the plane's private scoped registry
     * (`LinkedHashMap<ScopedCapabilityKey, CapabilityEntry> _capabilities`)
     * via reflection — the mirror state this task feeds (BF005/BF006 source).
     * Returns pairs of (scope wire value, pageId).
     */
    @Suppress("UNCHECKED_CAST")
    private fun planeScopedKeys(): List<Pair<String, String?>> {
        val field = Class.forName("com.pantas.debug.controlplane.ControlPlane")
            .getDeclaredField("_capabilities")
        field.isAccessible = true
        val map = field.get(PlaneCarrier.plane) as Map<Any?, Any?>
        return map.keys.map { key ->
            checkNotNull(key)
            val type = key.javaClass.getDeclaredField("scope").let { it.isAccessible = true; it.get(key) }
                as com.pantas.debug.controlplane.CapabilityScopeType
            val pageId = key.javaClass.getDeclaredField("pageId").let { it.isAccessible = true; it.get(key) } as String?
            Pair(type.name, pageId)
        }
    }

    /** Read each registered capability's [com.pantas.debug.controlplane.Capability.scope] off the plane. */
    @Suppress("UNCHECKED_CAST")
    private fun planeCapabilityScopes(): Map<String, com.pantas.debug.controlplane.CapabilityScope> {
        val field = Class.forName("com.pantas.debug.controlplane.ControlPlane")
            .getDeclaredField("_capabilities")
        field.isAccessible = true
        val map = field.get(PlaneCarrier.plane) as Map<Any?, Any?>
        return map.values.associate { entry ->
            checkNotNull(entry)
            val cap = entry.javaClass.getDeclaredField("capability").let { it.isAccessible = true; it.get(entry) }
                as com.pantas.debug.controlplane.Capability
            Pair(cap.id, cap.scope)
        }
    }

    @Test
    fun `register without scope defaults to app key on plane and bridge`() = runBlocking {
        val result = registerScope(regArgs())

        assertNull(result.errorCode)
        assertTrue(PlaneCarrier.plane!!.registeredIds.contains("gamepad"))
        // ScopedCapabilityKey.from(app scope, gamepad): type APP + null pageId.
        assertEquals(listOf(Pair("APP", null)), planeScopedKeys())
        assertTrue(bridgeOf().eventFlows.containsKey(BridgeCapabilityIdentity.app("gamepad")))
    }

    @Test
    fun `register page scope parses pageId pageName into the scoped key`() = runBlocking {
        val result = registerScope(
            regArgs(mapOf("scope" to "page", "pageId" to "page-battle", "pageName" to "Battle")),
        )

        assertNull(result.errorCode)
        assertTrue(bridgeOf().eventFlows.containsKey(BridgeCapabilityIdentity.page("page-battle", "gamepad")))
        // The plane side mirrors the page scope metadata (BF006 consumers).
        val mirrored = planeCapabilityScopes().getValue("gamepad")
        assertEquals(com.pantas.debug.controlplane.CapabilityScopeType.PAGE, mirrored.type)
        assertEquals("page-battle", mirrored.pageId)
        assertEquals("Battle", mirrored.pageName)
    }

    @Test
    fun `page scope without pageId replies invalid_request`() = runBlocking {
        val result = registerScope(regArgs(mapOf("scope" to "page")))

        assertEquals("invalid_request", result.errorCode)
        assertTrue(result.errorMessage!!.contains("pageId"))
    }

    @Test
    fun `unknown scope value replies invalid_request`() = runBlocking {
        val result = registerScope(regArgs(mapOf("scope" to "galaxy")))

        assertEquals("invalid_request", result.errorCode)
        assertTrue(result.errorMessage!!.contains("scope"))
    }

    @Test
    fun `same scoped key duplicate replies duplicate`() = runBlocking {
        registerScope(regArgs(mapOf("scope" to "page", "pageId" to "p1")))

        val dup = registerScope(regArgs(mapOf("scope" to "page", "pageId" to "p1")))
        assertEquals(ChannelProtocol.ERROR_DUPLICATE, dup.errorCode)

        // Same three-field key with a different pageName is STILL a duplicate.
        val dupName = registerScope(
            regArgs(mapOf("scope" to "page", "pageId" to "p1", "pageName" to "Other")),
        )
        assertEquals(ChannelProtocol.ERROR_DUPLICATE, dupName.errorCode)
    }

    @Test
    fun `app and page entries sharing a capId coexist`() = runBlocking {
        assertNull(registerScope(regArgs()).errorCode)
        assertNull(registerScope(regArgs(mapOf("scope" to "page", "pageId" to "p1"))).errorCode)

        val bridge = bridgeOf()
        assertTrue(bridge.eventFlows.containsKey(BridgeCapabilityIdentity.app("gamepad")))
        assertTrue(bridge.eventFlows.containsKey(BridgeCapabilityIdentity.page("p1", "gamepad")))
    }

    @Test
    fun `unregister defaults to app-only and keeps same-capId page entry`() = runBlocking {
        registerScope(regArgs())
        registerScope(regArgs(mapOf("scope" to "page", "pageId" to "p1")))
        val bridge = bridgeOf()

        // Legacy payload: no scope fields.
        val legacy = RecordingResult()
        plugin.onMethodCall(methodCall(ChannelProtocol.CAPABILITY_UNREGISTER, mapOf("capId" to "gamepad")), legacy)
        delay(50)

        assertNull(legacy.errorCode)
        assertFalse(bridge.eventFlows.containsKey(BridgeCapabilityIdentity.app("gamepad")))
        assertTrue("page entry must survive app-only unregister", bridge.eventFlows.containsKey(BridgeCapabilityIdentity.page("p1", "gamepad")))
    }

    @Test
    fun `scoped unregister removes exactly that key`() = runBlocking {
        registerScope(regArgs())
        registerScope(regArgs(mapOf("scope" to "page", "pageId" to "p1")))
        registerScope(regArgs(mapOf("scope" to "page", "pageId" to "p2")))
        val bridge = bridgeOf()

        val result = RecordingResult()
        plugin.onMethodCall(
            methodCall(
                ChannelProtocol.CAPABILITY_UNREGISTER,
                mapOf("capId" to "gamepad", "scope" to "page", "pageId" to "p1"),
            ),
            result,
        )
        delay(50)

        assertNull(result.errorCode)
        assertFalse(bridge.eventFlows.containsKey(BridgeCapabilityIdentity.page("p1", "gamepad")))
        assertTrue(bridge.eventFlows.containsKey(BridgeCapabilityIdentity.app("gamepad")))
        assertTrue(bridge.eventFlows.containsKey(BridgeCapabilityIdentity.page("p2", "gamepad")))
        // Plane-side mirror also dropped only that key (state_consistency):
        // exactly the app key and the page-p2 key remain.
        assertEquals(
            setOf(Pair("APP", null), Pair("PAGE", "p2")),
            planeScopedKeys().toSet(),
        )
    }

    @Test
    fun `unregister of an absent scoped key is a no-op success`() {
        val result = RecordingResult()
        plugin.onMethodCall(
            methodCall(
                ChannelProtocol.CAPABILITY_UNREGISTER,
                mapOf("capId" to "ghost", "scope" to "page", "pageId" to "nowhere"),
            ),
            result,
        )
        assertNull(result.errorCode)
    }

    @Test
    fun `events emit routes by explicit scope pageId`() = runBlocking {
        registerScope(regArgs())
        registerScope(regArgs(mapOf("scope" to "page", "pageId" to "p1")))
        val bridge = bridgeOf()

        val collected = mutableListOf<String>()
        val collector = FakeMethodChannel.scope.launch {
            bridge.eventFlow(BridgeCapabilityIdentity.page("p1", "gamepad")).collect { collected += it.type }
        }
        delay(50)
        plugin.onMethodCall(
            methodCall(
                ChannelProtocol.EVENTS_EMIT,
                mapOf(
                    "capId" to "gamepad",
                    "scope" to "page",
                    "pageId" to "p1",
                    "event" to mapOf("type" to "pressed", "payload" to emptyMap<String, Any?>()),
                ),
            ),
            RecordingResult(),
        )
        delay(100)
        collector.cancel()

        assertEquals(listOf("pressed"), collected)
    }

    @Test
    fun `events emit without scope routes the app entry when both exist`() = runBlocking {
        registerScope(regArgs())
        registerScope(regArgs(mapOf("scope" to "page", "pageId" to "p1")))
        val bridge = bridgeOf()

        val collected = mutableListOf<String>()
        val collector = FakeMethodChannel.scope.launch {
            bridge.eventFlow(BridgeCapabilityIdentity.app("gamepad")).collect { collected += it.type }
        }
        delay(50)
        plugin.onMethodCall(
            methodCall(
                ChannelProtocol.EVENTS_EMIT,
                mapOf(
                    "capId" to "gamepad",
                    "event" to mapOf("type" to "tapped", "payload" to emptyMap<String, Any?>()),
                ),
            ),
            RecordingResult(),
        )
        delay(100)
        collector.cancel()

        assertEquals(listOf("tapped"), collected)
    }

    @Test
    fun `events emit for unregistered scoped key replies not_started creating no flow`() = runBlocking {
        val bridge = bridgeOf()
        val result = RecordingResult()
        plugin.onMethodCall(
            methodCall(
                ChannelProtocol.EVENTS_EMIT,
                mapOf(
                    "capId" to "gamepad",
                    "scope" to "page",
                    "pageId" to "never-registered",
                    "event" to mapOf("type" to "pressed", "payload" to emptyMap<String, Any?>()),
                ),
            ),
            result,
        )
        delay(50)

        assertEquals("not_started", result.errorCode)
        assertNull(bridge.eventFlows[BridgeCapabilityIdentity.page("never-registered", "gamepad")])
    }

    @Test
    fun `reverse invoke reaches Dart with scope and pageId payload fields`() = runBlocking {
        val channel = channelField()
        var invokeRecord: FakeMethodChannel.RecordedInvoke? = null
        var pullRecord: FakeMethodChannel.RecordedInvoke? = null
        channel.dartAnswer = { record ->
            if (record.method == ChannelProtocol.CAPABILITY_INVOKE && record.arguments["pageId"] == "p9") {
                invokeRecord = record
                bridgeOf().completeInvoke(record.reqId, mapOf("result" to mapOf("ok" to true)))
            } else if (record.method == ChannelProtocol.CAPABILITY_STATE_PULL && record.arguments["pageId"] == "p7") {
                pullRecord = record
                bridgeOf().completeState(record.reqId, mapOf("connected" to true))
            }
        }
        // Drive reverse invokes straight through the bridge (KD-4 assertions).
        FakeMethodChannel.scope.async {}
        kotlinx.coroutines.runBlocking {
            bridgeOf().invokeHandler(
                BridgeCapabilityIdentity(com.pantas.debug.controlplane.CapabilityScopeType.PAGE, "p9", "gamepad"),
                ChannelProtocol.ROUTE_KIND_COMMAND,
                0,
                com.pantas.debug.controlplane.RouteContext(),
            )
            bridgeOf().pullState(
                BridgeCapabilityIdentity(com.pantas.debug.controlplane.CapabilityScopeType.PAGE, "p7", "gamepad"),
            )
        }

        val invoke = invokeRecord!!
        assertEquals("gamepad", invoke.arguments["capId"])
        assertEquals("page", invoke.arguments["scope"])
        assertEquals("p9", invoke.arguments["pageId"])
        val pull = pullRecord!!
        assertEquals("gamepad", pull.arguments["capId"])
        assertEquals("page", pull.arguments["scope"])
        assertEquals("p7", pull.arguments["pageId"])
    }

    private fun channelField(): FakeMethodChannel =
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("channel").let {
            it.isAccessible = true
            it.get(plugin) as FakeMethodChannel
        }

    // ---- R009-BF006: shared-connection engine lifecycle (scenarios 1-4) ------

    /**
     * Hand-rolled loopback WebSocket hub server (HubRegistrationTest's
     * welcome() mechanism: real OkHttp dial + real RFC6455 101 handshake +
     * hello/welcome exchange), carrying the two BF013 forward-compat
     * obligations of the R009-BF006 contract:
     *  - the welcome frame ECHOES the hubProtocol value carried by the client
     *    hello (never hardcoded) and every server frame reuses that echo;
     *  - client-frame reads tolerate every legal frame type — a v2 client may
     *    also send capabilitiesChanged — so no closed-set assertion on frame
     *    types or protocol values exists here. The v2 default flip (BF013)
     *    must leave this file green with zero edits.
     */
    private class LoopbackHubServer : AutoCloseable {
        val server = ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"))
        val sockets = mutableListOf<Socket>()
        val config = mapOf(
            "hubUrl" to "ws://127.0.0.1:${server.localPort}/app",
            "deviceId" to "d", "deviceName" to "Device", "appId" to "a", "appName" to "App",
        )
        private val requests = AtomicLong()

        init { server.soTimeout = 3500 }

        override fun close() {
            try { sockets.forEach { it.close() } } finally { server.close() }
        }

        fun accept(): Socket {
            server.soTimeout = 3500 // assertNoConnection() leaves a 100ms window behind
            return server.accept().also { sockets.add(it); it.soTimeout = 3500 }
        }

        fun assertNoConnection() {
            server.soTimeout = 100
            try { server.accept().use { fail("unexpected additional connection") } }
            catch (_: SocketTimeoutException) { }
        }

        /** Real 101 handshake; returns the parsed client hello (welcome NOT written yet). */
        fun handshake(socket: Socket): JSONObject {
            val input = DataInputStream(socket.getInputStream())
            val headers = StringBuilder()
            while (!headers.endsWith("\r\n\r\n")) headers.append(input.readUnsignedByte().toChar())
            val key = headers.lines().first { it.startsWith("Sec-WebSocket-Key:", true) }.substringAfter(':').trim()
            val digest = MessageDigest.getInstance("SHA-1").digest((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").toByteArray())
            socket.getOutputStream().write(
                ("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n" +
                    "Sec-WebSocket-Accept: ${Base64.getEncoder().encodeToString(digest)}\r\n\r\n").toByteArray())
            val hello = JSONObject(readFrame(socket))
            check(hello.getString("type") == "hello") { "expected hello, got ${hello.optString("type")}" }
            return hello
        }

        /** Welcome frame echoing the hello's hubProtocol + instanceId (BF013 flip compat). */
        fun welcome(socket: Socket, hello: JSONObject, generation: Long) {
            writeFrame(socket, JSONObject()
                .put("type", "welcome")
                .put("hubProtocol", hello.get("hubProtocol"))
                .put("instanceId", hello.getString("instanceId"))
                .put("generation", generation)
                .toString().toByteArray(Charsets.UTF_8))
        }

        /** Accept + handshake + welcome; returns the hello (echo source for later frames). */
        fun acceptWelcome(generation: Long): Pair<Socket, JSONObject> {
            val socket = accept()
            val hello = handshake(socket)
            welcome(socket, hello, generation)
            return socket to hello
        }

        /** One hub snapshot round trip on [socket]; other client frames are tolerated. */
        fun snapshot(socket: Socket, hello: JSONObject, generation: Long): JSONObject {
            sendFrame(socket, hello, generation, JSONObject()
                .put("type", "snapshot")
                .put("requestId", "snap-${requests.incrementAndGet()}"))
            return awaitFrame(socket, "snapshotResult")
        }

        /** Fire a hub request frame without awaiting the response (leaves a pending dispatch). */
        fun fireRequest(socket: Socket, hello: JSONObject, generation: Long, method: String, segments: List<String>) {
            sendFrame(socket, hello, generation, JSONObject()
                .put("type", "request")
                .put("requestId", "req-${requests.incrementAndGet()}")
                .put("method", method)
                .put("segments", JSONArray(segments))
                .put("headers", JSONObject())
                .put("body", JSONObject.NULL))
        }

        /** Read client frames until one of [type]; every other legal frame type is tolerated. */
        fun awaitFrame(socket: Socket, type: String): JSONObject {
            while (true) {
                val frame = JSONObject(readFrame(socket))
                if (frame.optString("type") == type) return frame
                // Tolerated: any other legal client frame (e.g. capabilitiesChanged after the v2 flip).
            }
        }

        /**
         * R009-BF013 adjudicated drain (contract change): a v2 client flushes
         * its bounded outbox once a snapshot round trip opens the ordering
         * gate (BF005 §5 — a snapshot response never clears the pending
         * signal), so legal frames may remain buffered past what awaitFrame
         * consumed. Drains to EOF and returns every leftover frame — the
         * caller still asserts no unexpected residue; a socket that never
         * reaches EOF fails via the read timeout.
         */
        fun drainToEof(socket: Socket): List<JSONObject> {
            val frames = mutableListOf<JSONObject>()
            try {
                while (true) {
                    frames.add(JSONObject(readFrame(socket)))
                }
            } catch (_: EOFException) {
                return frames
            }
        }

        private fun sendFrame(socket: Socket, hello: JSONObject, generation: Long, frame: JSONObject) {
            frame.put("hubProtocol", hello.get("hubProtocol"))
                .put("instanceId", hello.getString("instanceId"))
                .put("generation", generation)
            writeFrame(socket, frame.toString().toByteArray(Charsets.UTF_8))
        }

        /** Read one masked client text frame. */
        private fun readFrame(socket: Socket): String {
            val input = DataInputStream(socket.getInputStream())
            assertEquals(0x81, input.readUnsignedByte())
            var length = input.readUnsignedByte() and 127
            if (length == 126) length = input.readUnsignedShort()
            else if (length == 127) {
                val wide = input.readLong()
                check(wide in 0..Int.MAX_VALUE.toLong()) { "oversized frame" }
                length = wide.toInt()
            }
            val body = ByteArray(length)
            val mask = ByteArray(4).also { input.readFully(it) }
            input.readFully(body)
            for (i in body.indices) body[i] = (body[i].toInt() xor mask[i % 4].toInt()).toByte()
            return String(body, Charsets.UTF_8)
        }

        /** Write one unmasked server text frame. */
        private fun writeFrame(socket: Socket, body: ByteArray) {
            val output = socket.getOutputStream()
            when {
                body.size < 126 -> output.write(byteArrayOf(0x81.toByte(), body.size.toByte()))
                body.size < 65536 -> {
                    output.write(byteArrayOf(0x81.toByte(), 126.toByte()))
                    output.write(byteArrayOf((body.size shr 8).toByte(), body.size.toByte()))
                }
                else -> {
                    output.write(byteArrayOf(0x81.toByte(), 127.toByte()))
                    val wide = body.size.toLong()
                    repeat(8) { bit -> output.write(((wide shr (56 - 8 * bit)).toInt() and 0xff)) }
                }
            }
            output.write(body)
            output.flush()
        }
    }

    /**
     * R009-BF006 engine double — controlled duplication of HubRegistrationTest's
     * private Engine (that file is outside this task's write set; extracting a
     * shared test-infra file would exceed the write set too).
     */
    private class HubEngine {
        val plugin = DebugControlPlaneFlutterPlugin()
        val channel = FakeMethodChannel()

        init { plugin.attachChannel(channel, java.util.concurrent.Executor { it.run() }) }

        val epoch: Long = DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("engineEpoch")
            .apply { isAccessible = true }.getLong(plugin)
        val originalLeases = java.util.Collections.synchronizedSet(mutableSetOf<SharedHubLease>())

        val lease: SharedHubLease?
            get() = DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("hubLease")
                .apply { isAccessible = true }.get(plugin) as? SharedHubLease

        fun remember() { lease?.let { originalLeases.add(it) } }

        suspend fun call(method: String, args: Map<String, Any?> = emptyMap()): RecordingResult {
            val result = RecordingResult()
            plugin.onMethodCall(methodCall(method, args), result)
            withTimeout(4000) { while (!result.done) delay(2) }
            return result
        }

        suspend fun hubState(): Map<String, Any?> = call(ChannelProtocol.PLANE_HUB_STATE).let {
            assertNull(it.errorCode, it.errorMessage)
            @Suppress("UNCHECKED_CAST")
            it.successValue as Map<String, Any?>
        }

        fun sent(method: String): List<Map<String, Any?>> = synchronized(channel.invokes) {
            channel.invokes.filter { it.method == method }.map { it.arguments }
        }

        suspend fun nextInvoke(method: String = ChannelProtocol.CAPABILITY_INVOKE): Map<String, Any?> = withTimeout(4000) {
            while (sent(method).isEmpty()) delay(2)
            sent(method).first()
        }

        fun detach() { remember(); plugin.detachChannel() }
    }

    private fun pageArgs(epoch: Long, capId: String, pageId: String, registrationId: String = "reg-$capId") = mapOf(
        "capId" to capId, "scope" to "page", "pageId" to pageId,
        "resources" to listOf(mapOf("path" to listOf(capId))),
        "engineEpoch" to epoch, "registrationId" to registrationId, "eventToken" to "token-$registrationId",
    )

    private fun ids(plane: ControlPlane): Set<String> =
        (plane.capabilitySnapshot()["capabilities"] as List<*>).map { (it as Map<*, *>)["id"] as String }.toSet()

    private fun revision(plane: ControlPlane): Long = plane.capabilitySnapshot()["registryRevision"] as Long

    private fun wireIds(frame: JSONObject): Set<String> =
        frame.getJSONArray("capabilities").let { caps ->
            (0 until caps.length()).map { caps.getJSONObject(it).getString("id") }.toSet()
        }

    /** Release/confirm/await every engine lease (HubRegistrationTest cleanup order). */
    private suspend fun cleanupHub(vararg engines: HubEngine) {
        for (engine in engines) { engine.remember(); engine.plugin.detachChannel() }
        for (engine in engines) runCatching { engine.plugin.confirmEngineTerminated(engine.epoch) }
        withTimeout(8000) {
            engines.flatMap { it.originalLeases }.forEach { runCatching { it.release().awaitCleanup() } }
        }
    }

    @Test
    fun `one engine stop keeps the shared connection alive for the peer engine`() = runBlocking {
        PlaneCarrier.unmount() // hub start must take the plugin-owned shared path (no service mount)
        LoopbackHubServer().use { hub ->
            val a = HubEngine()
            val b = HubEngine()
            try {
                a.call(ChannelProtocol.PLANE_START_HUB, hub.config).also { assertNull(it.errorCode) }
                val (socket, hello) = hub.acceptWelcome(7)
                b.call(ChannelProtocol.PLANE_START_HUB, hub.config).also { assertNull(it.errorCode) }
                hub.assertNoConnection() // B joined A's connection: no second dial
                assertSame(a.lease!!.plane, b.lease!!.plane)
                assertSame(a.lease!!.state, b.lease!!.state) // one shared client
                val opB = b.hubState()[ChannelProtocol.OPERATION_ID]
                a.call(ChannelProtocol.CAPABILITY_REGISTER, pageArgs(a.epoch, "page-a", "pa")).also { assertNull(it.errorCode) }
                b.call(ChannelProtocol.CAPABILITY_REGISTER, pageArgs(b.epoch, "page-b", "pb")).also { assertNull(it.errorCode) }
                withTimeout(4000) { while (b.lease!!.state.value.phase != HubConnectionPhase.CONNECTED) delay(2) }

                val before = hub.snapshot(socket, hello, 7)
                val r0 = before.getLong("registryRevision")
                assertEquals(setOf("page-a", "page-b"), wireIds(before))

                // A stops EXPLICITLY (plane.stopHub): only its own usage right is dropped.
                a.call(ChannelProtocol.PLANE_STOP_HUB).also { assertNull(it.errorCode) }
                assertEquals(HubConnectionPhase.CONNECTED, b.lease!!.state.value.phase) // shared client NOT stopped
                hub.assertNoConnection()
                assertEquals(setOf("page-b"), ids(b.lease!!.plane)) // A's registration left the shared plane
                assertTrue(revision(b.lease!!.plane) > r0) // A's cleanup itself was a real commit

                // B commits a NEW page capability under B's epoch on the SAME connection:
                b.call(ChannelProtocol.CAPABILITY_REGISTER, pageArgs(b.epoch, "page-b-2", "pb2")).also { assertNull(it.errorCode) }
                val r2 = revision(b.lease!!.plane)
                assertTrue(r2 > r0)
                val after = hub.snapshot(socket, hello, 7)
                assertEquals(r2, after.getLong("registryRevision"))
                assertEquals(setOf("page-b", "page-b-2"), wireIds(after))

                // B's state face keeps publishing under B's epoch/operation across a reconnect:
                val aFrames = a.sent(ChannelProtocol.PLANE_HUB_STATE_CHANGED).size
                socket.close()
                val (socket2, hello2) = hub.acceptWelcome(8)
                withTimeout(6000) {
                    while (b.sent(ChannelProtocol.PLANE_HUB_STATE_CHANGED).none {
                            it[ChannelProtocol.GENERATION] == 8L && it["phase"] == "connected"
                        }) delay(2)
                }
                val frames = b.sent(ChannelProtocol.PLANE_HUB_STATE_CHANGED)
                assertTrue(frames.all { it[ChannelProtocol.ENGINE_EPOCH] == b.epoch && it[ChannelProtocol.OPERATION_ID] == opB })
                assertTrue(frames.any { it[ChannelProtocol.GENERATION] == 8L })
                // A's channel went quiet at its stop — no new-generation publish for the stopped engine:
                assertEquals(aFrames, a.sent(ChannelProtocol.PLANE_HUB_STATE_CHANGED).size)
                // The reconnected shared connection still serves B's committed state:
                val resumed = hub.snapshot(socket2, hello2, 8)
                assertEquals(r2, resumed.getLong("registryRevision"))
                assertEquals(setOf("page-b", "page-b-2"), wireIds(resumed))
                hub.assertNoConnection()
            } finally {
                cleanupHub(a, b)
            }
        }
    }

    @Test
    fun `last engine reference stops the shared client and a fresh start builds a new session`() = runBlocking {
        PlaneCarrier.unmount()
        LoopbackHubServer().use { hub ->
            val a = HubEngine()
            val b = HubEngine()
            try {
                a.call(ChannelProtocol.PLANE_START_HUB, hub.config).also { assertNull(it.errorCode) }
                val (socket, hello) = hub.acceptWelcome(11)
                b.call(ChannelProtocol.PLANE_START_HUB, hub.config).also { assertNull(it.errorCode) }
                hub.assertNoConnection()
                b.call(ChannelProtocol.CAPABILITY_REGISTER, pageArgs(b.epoch, "kept", "pk")).also { assertNull(it.errorCode) }
                withTimeout(4000) { while (b.lease!!.state.value.phase != HubConnectionPhase.CONNECTED) delay(2) }

                // B's commit BEFORE any stop is notified on the wire:
                assertEquals(setOf("kept"), wireIds(hub.snapshot(socket, hello, 11)))
                val plane = b.lease!!.plane

                // A's engine is DESTROYED (detachChannel form): the peer keeps the connection.
                a.detach()
                a.plugin.confirmEngineTerminated(a.epoch)
                assertNotEquals(HubConnectionPhase.STOPPED, b.lease!!.state.value.phase)
                hub.assertNoConnection()
                assertEquals(setOf("kept"), wireIds(hub.snapshot(socket, hello, 11))) // same connection serves B

                // B is now the sole holder: last-reference stop (single-engine stop 即停 boundary).
                val bLease = b.lease!!
                b.call(ChannelProtocol.PLANE_STOP_HUB).also { assertNull(it.errorCode) }
                assertEquals(HubConnectionPhase.STOPPED, bLease.state.value.phase)
                hub.assertNoConnection() // no new dial
                socket.soTimeout = 1500
                // R009-BF013 second adjudicated drain (same class as the earlier
                // migration): B's stop-cleanup unregister is a real commit, so the
                // hub may legally flush a capabilitiesChanged while the client
                // closes — the bare read()==-1 probe is a timing race, not a
                // deterministic EOF check. Consume legal leftovers, then require EOF.
                val leftovers = hub.drainToEof(socket)
                assertTrue(leftovers.toString(), leftovers.all {
                    it.optString("type") == "capabilitiesChanged" && it.optLong("registryRevision", -1) >= 0
                })

                // After the stop the retired registration/token family is refused:
                assertEquals("not_started", b.call(ChannelProtocol.EVENTS_EMIT, mapOf(
                    "capId" to "kept", "scope" to "page", "pageId" to "pk",
                    "engineEpoch" to b.epoch, "registrationId" to "reg-kept", "eventToken" to "token-reg-kept",
                    "event" to mapOf("type" to "x"))).errorCode)
                assertEquals("registration_closed", b.call(ChannelProtocol.CAPABILITY_REGISTER,
                    pageArgs(b.epoch, "kept", "pk", "reg-kept")).errorCode)

                // Full close -> a fresh startHub builds a NEW session (new plane + new client):
                b.call(ChannelProtocol.PLANE_START_HUB, hub.config).also { assertNull(it.errorCode) }
                assertNotSame(plane, b.lease!!.plane)
                hub.acceptWelcome(12)
                withTimeout(4000) {
                    while (b.sent(ChannelProtocol.PLANE_HUB_STATE_CHANGED).none { it[ChannelProtocol.GENERATION] == 12L }) delay(2)
                }
                hub.assertNoConnection()
            } finally {
                cleanupHub(a, b)
            }
        }
    }

    @Test
    fun `concurrent stops and commits race to a single shared client stop`() = runBlocking {
        PlaneCarrier.unmount()
        LoopbackHubServer().use { hub ->
            val a = HubEngine()
            val b = HubEngine()
            val c = HubEngine()
            try {
                a.call(ChannelProtocol.PLANE_START_HUB, hub.config).also { assertNull(it.errorCode) }
                val (socket, hello) = hub.acceptWelcome(21)
                b.call(ChannelProtocol.PLANE_START_HUB, hub.config).also { assertNull(it.errorCode) }
                a.call(ChannelProtocol.CAPABILITY_REGISTER, pageArgs(a.epoch, "ra", "pa")).also { assertNull(it.errorCode) }
                b.call(ChannelProtocol.CAPABILITY_REGISTER, pageArgs(b.epoch, "rb", "pb")).also { assertNull(it.errorCode) }
                withTimeout(4000) { while (b.lease!!.state.value.phase != HubConnectionPhase.CONNECTED) delay(2) }

                // A's stop races B's fresh commit — neither may lose the other's work:
                val commit = async(Dispatchers.Default) { b.call(ChannelProtocol.CAPABILITY_REGISTER, pageArgs(b.epoch, "rb2", "pb2")) }
                val stop = async(Dispatchers.Default) { a.call(ChannelProtocol.PLANE_STOP_HUB) }
                assertNull(commit.await().errorCode)
                assertNull(stop.await().errorCode)
                assertEquals(setOf("rb", "rb2"), ids(b.lease!!.plane)) // A hidden, B's commit landed
                assertNotEquals(HubConnectionPhase.STOPPED, b.lease!!.state.value.phase)
                assertEquals(setOf("rb", "rb2"), wireIds(hub.snapshot(socket, hello, 21))) // same connection serves B

                // C joins, then B and C stop CONCURRENTLY — exactly one client lifetime ends:
                c.call(ChannelProtocol.PLANE_START_HUB, hub.config).also { assertNull(it.errorCode) }
                hub.assertNoConnection()
                val bLease = b.lease!!
                val stops = listOf(
                    async(Dispatchers.Default) { b.call(ChannelProtocol.PLANE_STOP_HUB) },
                    async(Dispatchers.Default) { c.call(ChannelProtocol.PLANE_STOP_HUB) },
                )
                stops.awaitAll().forEach { assertNull(it.errorCode) }
                assertEquals(HubConnectionPhase.STOPPED, bLease.state.value.phase)
                hub.assertNoConnection()
                assertEquals(1, hub.sockets.size) // one dial for the whole shared session
                socket.soTimeout = 1500
                // R009-BF013 adjudicated equivalent-strength drain: consume any
                // post-stop leftovers with a legal-frame whitelist, then require
                // EOF (drainToEof fails on timeout) — the v1-era bare EOF probe
                // assumed no additional outbound frame could exist, which the v2
                // outbox flush (a legal capabilitiesChanged after the snapshot
                // round trip above) now violates.
                val leftovers = hub.drainToEof(socket)
                assertTrue(leftovers.toString(), leftovers.all {
                    it.optString("type") == "capabilitiesChanged" && it.optLong("registryRevision", -1) >= 0
                })
            } finally {
                cleanupHub(a, b, c)
            }
        }
    }

    @Test
    fun `stale tokens operations and epochs are rejected across an engine restart`() = runBlocking {
        PlaneCarrier.unmount()
        LoopbackHubServer().use { hub ->
            val e = HubEngine()
            try {
                val op1 = e.call(ChannelProtocol.PLANE_START_HUB, hub.config).successValue.let { it as Map<*, *> }[ChannelProtocol.OPERATION_ID]
                val socket = hub.accept()
                val hello = hub.handshake(socket)
                // State face BEFORE the welcome: no generation is ever published:
                val preWelcome = e.hubState()
                assertTrue(preWelcome["phase"] == "connecting" || preWelcome["phase"] == "awaiting_welcome")
                assertFalse(preWelcome.containsKey(ChannelProtocol.GENERATION))
                hub.welcome(socket, hello, 42)
                withTimeout(4000) { while (e.hubState()[ChannelProtocol.GENERATION] != 42L) delay(2) }

                e.call(ChannelProtocol.CAPABILITY_REGISTER, pageArgs(e.epoch, "work", "pw", "rw")).also { assertNull(it.errorCode) }

                // A real hub dispatch stays unconfirmed: the stop must report pendingCleanup:
                hub.fireRequest(socket, hello, 42, "GET", listOf("work"))
                val invoke = e.nextInvoke()
                val stop = e.call(ChannelProtocol.PLANE_STOP_HUB).successValue.let { it as Map<*, *> }
                assertEquals(true, stop["pendingCleanup"])
                assertEquals(true, stop["outcomeUnknown"])

                // Retired registrations stay closed under the CURRENT epoch:
                assertEquals("registration_closed", e.call(ChannelProtocol.CAPABILITY_REGISTER,
                    pageArgs(e.epoch, "work", "pw", "rw")).errorCode)
                assertEquals("registration_closed", e.call(ChannelProtocol.CAPABILITY_RESOLVE_OR_ABORT,
                    mapOf("engineEpoch" to e.epoch, "registrationId" to "rw")).errorCode)

                // The original proof settles only the original lease:
                e.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT, invoke + ("result" to mapOf("done" to true)))
                    .also { assertNull(it.errorCode) }

                // Restart once the closing session retires: fresh operation; the old one is stale:
                var op2: Any? = null
                withTimeout(6000) {
                    while (op2 == null) {
                        val restart = e.call(ChannelProtocol.PLANE_START_HUB, hub.config)
                        if (restart.errorCode == null) op2 = (restart.successValue as Map<*, *>)[ChannelProtocol.OPERATION_ID]
                        else {
                            assertEquals("hub_closing", restart.errorCode)
                            delay(5)
                        }
                    }
                }
                assertNotEquals(op1, op2)
                assertEquals("stale_operation", e.call(ChannelProtocol.PLANE_STOP_HUB,
                    mapOf(ChannelProtocol.OPERATION_ID to op1)).errorCode)
                e.call(ChannelProtocol.CAPABILITY_REGISTER, pageArgs(e.epoch, "work2", "pw2", "rw2")).also { assertNull(it.errorCode) }
                // The retired event token is refused while the live registration exists:
                assertEquals("invalid_request", e.call(ChannelProtocol.EVENTS_EMIT, mapOf(
                    "capId" to "work2", "scope" to "page", "pageId" to "pw2",
                    "engineEpoch" to e.epoch, "registrationId" to "rw2", "eventToken" to "token-rw",
                    "event" to mapOf("type" to "x"))).errorCode)

                hub.acceptWelcome(43)
                // Wait on the PUSH face (the state observer publishes off-thread):
                withTimeout(4000) {
                    while (e.sent(ChannelProtocol.PLANE_HUB_STATE_CHANGED).none {
                            it[ChannelProtocol.GENERATION] == 43L && it[ChannelProtocol.OPERATION_ID] == op2
                        }) delay(2)
                }
                assertEquals(43L, e.hubState()[ChannelProtocol.GENERATION])

                // Publish purity across the generation change:
                val frames = e.sent(ChannelProtocol.PLANE_HUB_STATE_CHANGED)
                assertTrue(frames.all {
                    it[ChannelProtocol.ENGINE_EPOCH] == e.epoch &&
                        (it[ChannelProtocol.OPERATION_ID] == op1 || it[ChannelProtocol.OPERATION_ID] == op2)
                })
                assertTrue(frames.none { it[ChannelProtocol.GENERATION] == 43L && it[ChannelProtocol.OPERATION_ID] == op1 })
                assertTrue(frames.any { it[ChannelProtocol.GENERATION] == 43L && it[ChannelProtocol.OPERATION_ID] == op2 })
                // Frames before the first connected phase never carried a generation:
                assertTrue(frames.takeWhile { it["phase"] != "connected" }.all { !it.containsKey(ChannelProtocol.GENERATION) })
            } finally {
                cleanupHub(e)
            }
        }
    }

    @Test
    fun `late confirmations from a destroyed engine stay out of the replacement`() = runBlocking {
        PlaneCarrier.unmount()
        LoopbackHubServer().use { hub ->
            val old = HubEngine()
            val fresh = HubEngine()
            try {
                old.call(ChannelProtocol.PLANE_START_HUB, hub.config).also { assertNull(it.errorCode) }
                val (socket1, hello1) = hub.acceptWelcome(42)
                old.call(ChannelProtocol.CAPABILITY_REGISTER, pageArgs(old.epoch, "work", "pw", "rw")).also { assertNull(it.errorCode) }
                hub.fireRequest(socket1, hello1, 42, "GET", listOf("work"))
                val invoke = old.nextInvoke()

                val framesAtDetach = old.sent(ChannelProtocol.PLANE_HUB_STATE_CHANGED).size
                old.detach()
                old.plugin.confirmEngineTerminated(old.epoch) // settles the destroyed engine's lease

                // The replacement engine (new epoch) on its own channel:
                withTimeout(6000) {
                    while (true) {
                        val registration = fresh.call(ChannelProtocol.CAPABILITY_REGISTER, pageArgs(fresh.epoch, "fresh", "pf", "rf"))
                        if (registration.errorCode == null) break
                        check(registration.errorCode == "hub_closing") { "unexpected register error: ${registration.errorCode}" }
                        delay(5)
                    }
                }
                // APP-scoped entry: aggregateState (GET /state) pulls app capabilities only.
                fresh.call(ChannelProtocol.CAPABILITY_REGISTER, mapOf(
                    "capId" to "appface", "resources" to listOf(mapOf("path" to listOf("appface"))),
                    "engineEpoch" to fresh.epoch, "registrationId" to "raf", "eventToken" to "token-raf",
                )).also { assertNull(it.errorCode) }
                val opF = fresh.call(ChannelProtocol.PLANE_START_HUB, hub.config).successValue.let { it as Map<*, *> }[ChannelProtocol.OPERATION_ID]
                val (socket2, hello2) = hub.acceptWelcome(44)
                withTimeout(4000) { while (fresh.hubState()[ChannelProtocol.GENERATION] != 44L) delay(2) }

                // Late proofs carrying the destroyed engine's fields never enter the replacement:
                assertEquals("invalid_request", fresh.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT,
                    invoke + ("result" to mapOf("late" to true))).errorCode)
                assertEquals("invalid_request", fresh.call(ChannelProtocol.CAPABILITY_STATE_RESULT,
                    (invoke - ChannelProtocol.INVOCATION_ID) + ("state" to mapOf("ready" to true))).errorCode)

                // The replacement's own calls work end to end over the new connection:
                hub.fireRequest(socket2, hello2, 44, "GET", listOf("fresh"))
                val invoke2 = fresh.nextInvoke()
                assertEquals(fresh.epoch, invoke2[ChannelProtocol.ENGINE_EPOCH])
                fresh.call(ChannelProtocol.CAPABILITY_INVOKE_RESULT, invoke2 + ("result" to mapOf("actor" to "fresh")))
                    .also { assertNull(it.errorCode) }
                val response = hub.awaitFrame(socket2, "response")
                assertEquals(200L, response.getLong("status"))
                assertEquals("fresh", response.getJSONObject("body").getString("actor"))

                hub.fireRequest(socket2, hello2, 44, "GET", listOf("state"))
                val pull = fresh.nextInvoke(ChannelProtocol.CAPABILITY_STATE_PULL)
                fresh.call(ChannelProtocol.CAPABILITY_STATE_RESULT, pull + ("state" to mapOf("ready" to true)))
                    .also { assertNull(it.errorCode) }
                assertEquals(200L, hub.awaitFrame(socket2, "response").getLong("status"))

                // Stale epoch family (Long/double/string variants) is refused across the method family:
                for (bad in listOf<Any>(old.epoch, old.epoch.toDouble(), fresh.epoch.toDouble() + 0.5, old.epoch.toString())) {
                    for (method in listOf(ChannelProtocol.CAPABILITY_REGISTER, ChannelProtocol.CAPABILITY_RESOLVE_OR_ABORT,
                            ChannelProtocol.CAPABILITY_CLOSE_BEGIN, ChannelProtocol.CAPABILITY_CLOSE_AWAIT,
                            ChannelProtocol.PLANE_START_HUB, ChannelProtocol.PLANE_STOP_HUB,
                            ChannelProtocol.PLANE_HUB_STATE, ChannelProtocol.EVENTS_EMIT)) {
                        assertNotNull(method, fresh.call(method, hub.config +
                            pageArgs(fresh.epoch, "fresh", "pf", "rf") +
                            ("event" to mapOf("type" to "x")) + (ChannelProtocol.ENGINE_EPOCH to bad)).errorCode)
                    }
                }

                // Publish purity: only the current epoch/operation on the new connection; the old engine stays silent:
                val frames = fresh.sent(ChannelProtocol.PLANE_HUB_STATE_CHANGED)
                assertTrue(frames.all { it[ChannelProtocol.ENGINE_EPOCH] == fresh.epoch && it[ChannelProtocol.OPERATION_ID] == opF })
                assertTrue(frames.none { it[ChannelProtocol.GENERATION] == 42L })
                assertEquals(framesAtDetach, old.sent(ChannelProtocol.PLANE_HUB_STATE_CHANGED).size)
            } finally {
                cleanupHub(old, fresh)
            }
        }
    }

    @Test
    fun `a dropped handshake retries onto a later generation`() = runBlocking {
        PlaneCarrier.unmount()
        LoopbackHubServer().use { hub ->
            val e = HubEngine()
            try {
                e.call(ChannelProtocol.PLANE_START_HUB, hub.config).also { assertNull(it.errorCode) }
                // The first attempt completes the 101 handshake, then the server drops the
                // connection BEFORE welcoming — the client must retry, not die:
                val dead = hub.accept()
                hub.handshake(dead)
                dead.close()
                withTimeout(4000) { while (e.hubState()["phase"] != "retrying") delay(2) }
                val (socket, hello) = hub.acceptWelcome(5)
                withTimeout(4000) { while (e.hubState()["phase"] != "connected") delay(2) }
                assertEquals(5L, e.hubState()[ChannelProtocol.GENERATION])
                hub.assertNoConnection()
                // State face across the failed/retried lifecycle stayed under this engine's identity:
                assertTrue(e.sent(ChannelProtocol.PLANE_HUB_STATE_CHANGED).all { it[ChannelProtocol.ENGINE_EPOCH] == e.epoch })

                val lease = e.lease!!
                e.call(ChannelProtocol.PLANE_STOP_HUB).also { assertNull(it.errorCode) }
                assertEquals(HubConnectionPhase.STOPPED, lease.state.value.phase) // exclusive stop 即停
                socket.soTimeout = 1500
                // R009-BF013 second adjudicated drain, third point (class-level
                // closure): this engine registers nothing before stopping, but the
                // hub-side detach face is not provably push-free — the same
                // whitelist drain keeps the EOF requirement deterministic.
                val leftovers = hub.drainToEof(socket)
                assertTrue(leftovers.toString(), leftovers.all {
                    it.optString("type") == "capabilitiesChanged" && it.optLong("registryRevision", -1) >= 0
                })
            } finally {
                cleanupHub(e)
            }
        }
    }
}
