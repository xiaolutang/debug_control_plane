package com.pantas.debug.controlplane

import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.*
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

object IdentityProcessProbe {
    @JvmStatic fun main(args: Array<String>) { print(HubProcessIdentity.value) }
}

class HubClientLifecycleTest {
    private class Socket : HubConnection {
        val sent = CopyOnWriteArrayList<String>()
        @Volatile var closed = false
        override fun send(text: String): Boolean { sent.add(text); return true }
        override fun close() { closed = true }
    }
    private class Dialer : HubDialer {
        val sockets = CopyOnWriteArrayList<Socket>()
        val callbacks = CopyOnWriteArrayList<(Throwable?) -> Unit>()
        override fun connect(url: String, onOpen: (HubConnection) -> Unit, onEnd: (HubConnection, Throwable?) -> Unit, onMessage: (HubConnection, String) -> Unit): HubConnection {
            val socket = Socket(); sockets.add(socket); callbacks.add { onEnd(socket, it) }
            onOpen(socket)
            return socket
        }
    }
    private suspend fun until(test: () -> Boolean) { withTimeout(5000) { while (!test()) delay(5) } }
    private fun config(app: String = "app") = HubConfig("ws://localhost:18080/app", "device", "Device", app, "App")

    @Test fun sameAppIdentitySurvivesClientReconstruction() {
        val a = HubClient(config("same-app")); val b = HubClient(config("same-app")); val c = HubClient(config("other-app"))
        assertEquals(a.instanceId, b.instanceId)
        assertEquals(a.instanceId, c.instanceId)
        assertTrue(Regex("[0-9a-f]{32}").matches(a.instanceId))
    }
    @Test fun differentAppProcessesReceiveDifferentIds() {
        val classpath = listOf(IdentityProcessProbe::class.java, HubProcessIdentity::class.java, kotlin.Unit::class.java)
            .map { java.io.File(it.protectionDomain.codeSource.location.toURI()).path }
            .distinct().joinToString(java.io.File.pathSeparator)
        fun childId(): String {
            val java = java.io.File(System.getProperty("java.home"), "bin/java").path
            val child = ProcessBuilder(java, "-cp", classpath, IdentityProcessProbe::class.java.name)
                .redirectErrorStream(true).start()
            val output = child.inputStream.bufferedReader().readText()
            assertEquals(output, 0, child.waitFor())
            return output
        }
        val first=childId(); val second=childId()
        assertTrue(Regex("[0-9a-f]{32}").matches(first)); assertNotEquals(first, second)
    }
    @Test fun reconnectKeepsIdentityAndShowsTransportStates() = runBlocking {
        val d = Dialer(); val c = HubClient(config(), d, "01".repeat(16), 20)
        c.start(); until { d.sockets.size == 1 && d.sockets[0].sent.isNotEmpty() }
        assertEquals(HubConnectionPhase.AWAITING_WELCOME, c.state.value.phase)
        d.callbacks[0](IllegalStateException("offline"))
        until { c.state.value.phase == HubConnectionPhase.RETRYING }
        assertEquals("offline", c.state.value.error)
        until { d.sockets.size == 2 && d.sockets[1].sent.isNotEmpty() }
        assertEquals(JSONObject(d.sockets[0].sent.single()).getString("instanceId"), JSONObject(d.sockets[1].sent.single()).getString("instanceId"))
        c.stop(); assertEquals(HubConnectionPhase.STOPPED, c.state.value.phase)
        val count = d.sockets.size; delay(50); assertEquals(count,d.sockets.size)
    }
    @Test fun startCannotRaceWithUnfinishedStop() = runBlocking {
        val entered=CountDownLatch(1); val release=CountDownLatch(1)
        val d = object : HubDialer {
            override fun connect(url: String, onOpen: (HubConnection) -> Unit, onEnd: (HubConnection, Throwable?) -> Unit, onMessage: (HubConnection, String) -> Unit): HubConnection {
                entered.countDown(); check(release.await(3,TimeUnit.SECONDS)); return Socket()
            }
        }
        val c=HubClient(config(),d,"02".repeat(16),10); c.start()
        assertTrue(withContext(Dispatchers.IO) { entered.await(2,TimeUnit.SECONDS) })
        val stopping=async(Dispatchers.Default) { c.stop() }
        until { c.state.value.phase == HubConnectionPhase.STOPPING }
        try { c.start(); fail("start allowed while stopping") } catch (_: IllegalStateException) {}
        release.countDown(); stopping.await(); assertEquals(HubConnectionPhase.STOPPED,c.state.value.phase)
    }
    @Test fun synchronousDialErrorIsObservableAndRetries() = runBlocking {
        var attempts=0; val d=Dialer()
        val failing=object : HubDialer {
            override fun connect(url:String,onOpen:(HubConnection)->Unit,onEnd:(HubConnection,Throwable?)->Unit,onMessage:(HubConnection,String)->Unit):HubConnection {
                if (attempts++==0) throw IllegalStateException("offline")
                return d.connect(url,onOpen,onEnd,onMessage)
            }
        }
        val c=HubClient(config(),failing,"03".repeat(16),100); c.start()
        until { c.state.value.phase==HubConnectionPhase.RETRYING }; assertEquals("offline",c.state.value.error)
        until { d.sockets.isNotEmpty() && d.sockets[0].sent.isNotEmpty() }; c.stop()
    }
}
