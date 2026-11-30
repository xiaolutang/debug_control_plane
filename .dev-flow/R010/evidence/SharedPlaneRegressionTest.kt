package com.pantas.debug.controlplane.flutter

import io.flutter.embedding.engine.plugins.FlutterPlugin
import io.flutter.plugin.common.MethodCall
import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test

class SharedPlaneRegressionTest {
    private fun set(plugin: DebugControlPlaneFlutterPlugin, name: String, value: Any?) {
        DebugControlPlaneFlutterPlugin::class.java.getDeclaredField(name).apply { isAccessible = true }.set(plugin, value)
    }

    @Test fun `detaching fallback owner preserves another engine plane`() = runBlocking {
        val scopeA = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        val scopeB = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        val transport = FakeTransport()
        val plane = PlaneCarrier.mount(transport, scopeA)
        val owner = DebugControlPlaneFlutterPlugin()
        set(owner, "scope", scopeA)
        set(owner, "ownsPlane", true)
        val peer = DebugControlPlaneFlutterPlugin()
        val channel = FakeMethodChannel()
        val bridge = NativeControlPlaneBridge(channel, scopeB)
        set(peer, "scope", scopeB)
        set(peer, "bridge", bridge)
        set(peer, "channel", channel)
        set(peer, "registry", DartCapabilityRegistry(bridge))
        set(peer, "authManager", PluginDebugAuthManager(bridge, InMemoryPluginDebugAuthStore()))
        val startDone = CompletableDeferred<String?>()
        peer.onMethodCall(MethodCall(ChannelProtocol.PLANE_START, emptyMap<String, Any>()), object : io.flutter.plugin.common.MethodChannel.Result {
            override fun success(value: Any?) { startDone.complete(null) }
            override fun error(code: String, message: String?, details: Any?) { startDone.complete(code) }
            override fun notImplemented() { startDone.complete("notImplemented") }
        })
        assertNull(withTimeout(2000) { startDone.await() })
        assertEquals(1, transport.bindCount)
        val result = object : io.flutter.plugin.common.MethodChannel.Result {
            var error: String? = null
            override fun success(value: Any?) {}
            override fun error(code: String, message: String?, details: Any?) { error = code }
            override fun notImplemented() { error = "notImplemented" }
        }
        try {
        peer.onMethodCall(MethodCall(ChannelProtocol.CAPABILITY_REGISTER, mapOf("capId" to "peer")), result)
        assertNull(result.error)
        assertTrue(plane.registeredIds.contains("peer"))
        val unsafeClass = Class.forName("sun.misc.Unsafe")
        val uf = unsafeClass.getDeclaredField("theUnsafe").apply { isAccessible = true }
        val binding = unsafeClass.getMethod("allocateInstance", Class::class.java).invoke(uf.get(null), FlutterPlugin.FlutterPluginBinding::class.java) as FlutterPlugin.FlutterPluginBinding
        owner.onDetachedFromEngine(binding)
        withTimeout(2000) { scopeA.coroutineContext[Job]!!.join() }
        assertSame("peer still owns its registration on the same active plane", plane, PlaneCarrier.plane)
        assertTrue(plane.registeredIds.contains("peer"))
        } finally {
            scopeA.cancel()
            scopeB.cancel()
            PlaneCarrier.unmount()
        }
    }

    @Test fun `stopping fallback owner preserves another engine plane`() = runBlocking {
        val scopeA = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        val scopeB = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        val transport = FakeTransport()
        val plane = PlaneCarrier.mount(transport, scopeA)
        val owner = DebugControlPlaneFlutterPlugin()
        set(owner, "scope", scopeA)
        set(owner, "ownsPlane", true)
        val ownerChannel = FakeMethodChannel()
        val ownerBridge = NativeControlPlaneBridge(ownerChannel, scopeA)
        set(owner, "channel", ownerChannel)
        set(owner, "bridge", ownerBridge)
        set(owner, "registry", DartCapabilityRegistry(ownerBridge))
        set(owner, "authManager", PluginDebugAuthManager(ownerBridge, InMemoryPluginDebugAuthStore()))
        val peer = DebugControlPlaneFlutterPlugin()
        val channel = FakeMethodChannel()
        val bridge = NativeControlPlaneBridge(channel, scopeB)
        set(peer, "scope", scopeB)
        set(peer, "bridge", bridge)
        set(peer, "channel", channel)
        set(peer, "registry", DartCapabilityRegistry(bridge))
        set(peer, "authManager", PluginDebugAuthManager(bridge, InMemoryPluginDebugAuthStore()))
        val startDone = CompletableDeferred<String?>()
        peer.onMethodCall(MethodCall(ChannelProtocol.PLANE_START, emptyMap<String, Any>()), object : io.flutter.plugin.common.MethodChannel.Result {
            override fun success(value: Any?) { startDone.complete(null) }
            override fun error(code: String, message: String?, details: Any?) { startDone.complete(code) }
            override fun notImplemented() { startDone.complete("notImplemented") }
        })
        assertNull(withTimeout(2000) { startDone.await() })
        assertEquals(1, transport.bindCount)
        val result = object : io.flutter.plugin.common.MethodChannel.Result {
            var error: String? = null
            override fun success(value: Any?) {}
            override fun error(code: String, message: String?, details: Any?) { error = code }
            override fun notImplemented() { error = "notImplemented" }
        }
        try {
        peer.onMethodCall(MethodCall(ChannelProtocol.CAPABILITY_REGISTER, mapOf("capId" to "peer")), result)
        assertNull(result.error)
        assertTrue(plane.registeredIds.contains("peer"))
        val stopDone = CompletableDeferred<String?>()
        owner.onMethodCall(MethodCall(ChannelProtocol.PLANE_STOP, emptyMap<String, Any>()), object : io.flutter.plugin.common.MethodChannel.Result {
            override fun success(value: Any?) { stopDone.complete(null) }
            override fun error(code: String, message: String?, details: Any?) { stopDone.complete(code) }
            override fun notImplemented() { stopDone.complete("notImplemented") }
        })
        assertNull(withTimeout(2000) { stopDone.await() })
        assertSame("peer still owns its registration on the same active plane", plane, PlaneCarrier.plane)
        assertTrue(plane.registeredIds.contains("peer"))
        } finally {
            scopeA.cancel()
            scopeB.cancel()
            PlaneCarrier.unmount()
        }
    }
    @Test fun `two engines with same config appear once at real hub`() = runBlocking {
        val root = System.getenv("DCP_HUB_ROOT") ?: error("DCP_HUB_ROOT required")
        val python = System.getenv("HUB_TEST_PYTHON") ?: error("HUB_TEST_PYTHON required")
        val proc = ProcessBuilder(python, "$root/python/tests/hub_dart_peer.py").directory(java.io.File(root)).apply { environment()["PYTHONPATH"] = "$root/python" }.start()
        val input = proc.outputStream.bufferedWriter()
        val output = proc.inputStream.bufferedReader()
        val port = Regex("[0-9]+").find(output.readLine())!!.value.toInt()
        val planeScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        PlaneCarrier.mount(FakeTransport(), planeScope)
        fun plugin(epoch: Long): DebugControlPlaneFlutterPlugin {
            val instance = DebugControlPlaneFlutterPlugin()
            val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            val channel = FakeMethodChannel()
            val bridge = NativeControlPlaneBridge(channel, scope)
            set(instance, "scope", scope)
            set(instance, "channel", channel)
            set(instance, "bridge", bridge)
            set(instance, "registry", DartCapabilityRegistry(bridge))
            set(instance, "authManager", PluginDebugAuthManager(bridge, InMemoryPluginDebugAuthStore()))
            set(instance, "engineEpoch", epoch)
            return instance
        }
        val first = plugin(1L)
        val second = plugin(2L)
        suspend fun start(instance: DebugControlPlaneFlutterPlugin) {
            val done = CompletableDeferred<String?>()
            instance.onMethodCall(MethodCall(ChannelProtocol.PLANE_START_HUB, mapOf(
                "hubUrl" to "ws://127.0.0.1:$port/app", "deviceId" to "d", "deviceName" to "D", "appId" to "a", "appName" to "A"
            )), object : io.flutter.plugin.common.MethodChannel.Result {
                override fun success(value: Any?) { done.complete(null) }
                override fun error(code: String, message: String?, details: Any?) { done.complete(code) }
                override fun notImplemented() { done.complete("notImplemented") }
            })
            assertNull(withTimeout(2000) { done.await() })
        }
        try {
            start(first)
            start(second)
            val field = DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("hubClient").apply { isAccessible = true }
            val a = field.get(first) as com.pantas.debug.controlplane.HubClient
            val b = field.get(second) as com.pantas.debug.controlplane.HubClient
            withTimeout(5000) { while (a.state.value.phase != com.pantas.debug.controlplane.HubConnectionPhase.CONNECTED && b.state.value.phase != com.pantas.debug.controlplane.HubConnectionPhase.CONNECTED) delay(10) }
            fun generation(): Long {
                input.write("{\"op\":\"list\"}\n"); input.flush()
                val listing = output.readLine()
                return Regex("\"generation\": ([0-9]+)").find(listing)!!.groupValues[1].toLong()
            }
            val initialGeneration = generation()
            delay(2600)
            val laterGeneration = generation()
            assertEquals("shared engine starts must not replace each other's hub connection", initialGeneration, laterGeneration)

        } finally {
            for (instance in listOf(first, second)) {
                val done = CompletableDeferred<Unit>()
                instance.onMethodCall(MethodCall(ChannelProtocol.PLANE_STOP_HUB, emptyMap<String, Any>()), object : io.flutter.plugin.common.MethodChannel.Result {
                    override fun success(value: Any?) { done.complete(Unit) }
                    override fun error(code: String, message: String?, details: Any?) { done.complete(Unit) }
                    override fun notImplemented() { done.complete(Unit) }
                })
                withTimeout(2000) { done.await() }
                (DebugControlPlaneFlutterPlugin::class.java.getDeclaredField("scope").apply { isAccessible = true }.get(instance) as CoroutineScope).cancel()
            }
            PlaneCarrier.unmount()
            planeScope.cancel()
            input.close()
            if (!proc.waitFor(5, java.util.concurrent.TimeUnit.SECONDS)) proc.destroyForcibly()
        }
    }

}
