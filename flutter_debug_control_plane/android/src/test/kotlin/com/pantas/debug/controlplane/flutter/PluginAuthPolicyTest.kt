package com.pantas.debug.controlplane.flutter

import com.pantas.debug.controlplane.RouteRequest
import com.pantas.debug.controlplane.RouteResult
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/**
 * R008-BF015: transitional `authPolicy` semantics after the native
 * authorization removal.
 *
 * T1: absent authPolicy — PLANE_START succeeds with a uri and the mounted
 *     fallback plane carries NO auth gate: a real HTTP /hello answers 200
 *     without authRequired/authStatus/authEndpoints and POST /auth/request
 *     is the default 404 `not_found`.
 * T2: any explicit non-null authPolicy (default, auto, none, or an unknown
 *     string) — `result.error(unsupported_auth_policy)` fires BEFORE
 *     ensurePlane, so the plane is never mounted. `none` is rejected too:
 *     deleting the API must not degrade into a silent "none" that pretends
 *     the removal happened (DEC-R008-05 migration boundary).
 */
class PluginAuthPolicyTest {

    private lateinit var plugin: DebugControlPlaneFlutterPlugin
    private lateinit var channel: FakeMethodChannel
    private lateinit var bridge: NativeControlPlaneBridge

    @Before
    fun setUp() {
        plugin = DebugControlPlaneFlutterPlugin()
        channel = FakeMethodChannel()
        bridge = NativeControlPlaneBridge(channel, FakeMethodChannel.scope)
        // Reflection wiring, same pattern as DebugControlPlaneFlutterPluginTest
        // (no Flutter engine on the JVM). No auth assembly is injected: the
        // plugin mounts the fallback plane without any authorization manager.
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("channel").apply {
            isAccessible = true; set(plugin, channel)
        }
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("scope").apply {
            isAccessible = true; set(plugin, FakeMethodChannel.scope)
        }
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("bridge").apply {
            isAccessible = true; set(plugin, bridge)
        }
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("registry").apply {
            isAccessible = true; set(plugin, DartCapabilityRegistry(bridge))
        }
    }

    @After
    fun tearDown() {
        // The fallback plane owns a real HTTP transport — stop it before
        // unmounting so no server thread outlives the test.
        runBlocking { PlaneCarrier.plane?.stop() }
        PlaneCarrier.unmount()
    }

    private suspend fun planeStart(args: Map<String, Any?>): RecordingResult {
        val result = RecordingResult()
        plugin.onMethodCall(
            methodCall(
                ChannelProtocol.PLANE_START,
                mapOf("address" to "0.0.0.0", "port" to 0) + args,
            ),
            result,
        )
        kotlinx.coroutines.withTimeout(2000) {
            while (!result.done) delay(10)
        }
        return result
    }

    private suspend fun helloBody(): Map<String, Any?> {
        val res = PlaneCarrier.plane!!.dispatch(
            RouteRequest(method = "GET", segments = listOf("hello")),
        ) as RouteResult.Ok
        return res.body
    }

    // ---- T1: absent authPolicy mounts an unguarded plane ---------------------

    @Test
    fun `T1 absent authPolicy starts unguarded plane over real http`() = runBlocking {
        val result = planeStart(emptyMap())

        assertNull(result.errorCode)
        assertNotNull("plane must be mounted", PlaneCarrier.plane)
        val uri = (result.successValue as Map<*, *>)["uri"] as String
        assertNotNull(uri)
        assertTrue("uri must be http: $uri", uri.startsWith("http://"))

        // Dispatch-level gate assertions: /hello has no authorization fields
        // and the legacy auth route is the default 404.
        val body = helloBody()
        assertFalse("hello must not carry authRequired", body.containsKey("authRequired"))
        assertFalse("hello must not carry authStatus", body.containsKey("authStatus"))
        assertFalse("hello must not carry authEndpoints", body.containsKey("authEndpoints"))
        val auth = PlaneCarrier.plane!!.dispatch(
            RouteRequest(method = "POST", segments = listOf("auth", "request"), body = mapOf("clientNonce" to "t1")),
        ) as RouteResult.Error
        assertEquals(404, auth.statusCode)
        assertEquals("not_found", auth.code)

        // Real-HTTP smoke over the actually bound fallback server: /hello is
        // usable without any token and POST /auth/request answers 404.
        val port = Regex(":(\\d+)/").find(uri)!!.groupValues[1].toInt()
        val (helloStatus, helloText) = httpText("GET", port, "/hello")
        assertEquals(200, helloStatus)
        assertFalse(helloText.contains("authRequired"))
        assertFalse(helloText.contains("authStatus"))
        assertFalse(helloText.contains("authEndpoints"))
        val (authStatus, authText) = httpText("POST", port, "/auth/request")
        assertEquals(404, authStatus)
        assertEquals("""{"ok":false,"code":"not_found","message":"Endpoint was not found."}""", authText)
    }

    private fun httpText(method: String, port: Int, path: String): Pair<Int, String> {
        val conn = URL("http://127.0.0.1:$port$path").openConnection() as HttpURLConnection
        conn.requestMethod = method
        conn.connectTimeout = 3000
        conn.readTimeout = 5000
        if (method == "POST") {
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json")
            conn.outputStream.use { it.write("{\"clientNonce\":\"t1\"}".toByteArray(Charsets.UTF_8)) }
        }
        return try {
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
            code to text
        } finally {
            conn.disconnect()
        }
    }

    // ---- T2: any non-null authPolicy fails fast, nothing mounts --------------

    @Test
    fun `T2 default authPolicy is rejected as unsupported`() = runBlocking {
        val result = planeStart(mapOf(ChannelProtocol.AUTH_POLICY to ChannelProtocol.AUTH_POLICY_DEFAULT))

        assertEquals("unsupported_auth_policy", result.errorCode)
        assertNull("plane must NOT be mounted", PlaneCarrier.plane)
    }

    @Test
    fun `T2 auto authPolicy is rejected as unsupported`() = runBlocking {
        val result = planeStart(mapOf(ChannelProtocol.AUTH_POLICY to ChannelProtocol.AUTH_POLICY_AUTO))

        assertEquals("unsupported_auth_policy", result.errorCode)
        assertNull(PlaneCarrier.plane)
    }

    @Test
    fun `T2 none authPolicy is rejected as unsupported not silently honored`() = runBlocking {
        val result = planeStart(mapOf(ChannelProtocol.AUTH_POLICY to ChannelProtocol.AUTH_POLICY_NONE))

        assertEquals("unsupported_auth_policy", result.errorCode)
        assertNull("none must not mount an unguarded plane as if requested", PlaneCarrier.plane)
    }

    @Test
    fun `T2 unknown authPolicy string is rejected as unsupported`() = runBlocking {
        val result = planeStart(mapOf(ChannelProtocol.AUTH_POLICY to "bogus"))

        assertEquals("unsupported_auth_policy", result.errorCode)
        assertNull(PlaneCarrier.plane)
    }

    @Test
    fun `T2 null authPolicy value behaves like absent and starts the plane`() = runBlocking {
        // The Dart bridge omits the key when null; a present-but-null value is
        // still "no explicit policy" — it must not fail fast.
        val result = planeStart(mapOf(ChannelProtocol.AUTH_POLICY to null))

        assertNull(result.errorCode)
        assertNotNull(PlaneCarrier.plane)
    }
}
