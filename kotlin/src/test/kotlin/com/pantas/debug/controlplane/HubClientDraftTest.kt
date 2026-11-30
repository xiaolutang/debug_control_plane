package com.pantas.debug.controlplane

import java.util.concurrent.CopyOnWriteArrayList
import kotlinx.coroutines.*
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class HubClientDraftTest {
    private class Socket : HubConnection {
        val sent = CopyOnWriteArrayList<String>()
        @Volatile var closed = false
        @Volatile var rejectSend = false
        @Volatile var throwSend = false
        @Volatile var blockEvent: java.util.concurrent.CountDownLatch? = null
        val eventStarted = java.util.concurrent.CountDownLatch(1)
        override fun send(text: String): Boolean { if (text.contains("\"type\":\"event\"")) { eventStarted.countDown(); blockEvent?.await() }; if (throwSend) throw IllegalStateException("send failed"); if (rejectSend) return false; sent.add(text); return true }
        override fun close() { closed = true }
    }
    private class Dialer : HubDialer {
        val sockets = CopyOnWriteArrayList<Socket>()
        val stops = CopyOnWriteArrayList<() -> Unit>()
        val receives = CopyOnWriteArrayList<(String) -> Unit>()
        override fun connect(url: String, onOpen: (HubConnection) -> Unit, onEnd: (HubConnection, Throwable?) -> Unit, onMessage: (HubConnection, String) -> Unit): HubConnection {
            val socket = Socket(); sockets.add(socket); stops.add { onEnd(socket, null) }; receives.add { onMessage(socket, it) }
            onOpen(socket) // synchronous callback exercises connection registration race
            return socket
        }
    }
    private suspend fun until(check: () -> Boolean) { withTimeout(3000) { while (!check()) delay(5) } }
    @Test fun reconnectReusesIdentityAndStopCancelsRetry() = runBlocking {
        val dialer = Dialer(); val id = "01".repeat(16)
        val client = HubClient(HubConfig("ws://localhost:18080/app", "d", "Device", "app", "App"), dialer, id, 10)
        client.start(); until { dialer.sockets.size == 1 && dialer.sockets[0].sent.isNotEmpty() }
        val first = JSONObject(dialer.sockets[0].sent.single())
        assertEquals(id, first.getString("instanceId")); assertEquals("app", first.getString("appId"))
        dialer.stops[0](); until { dialer.sockets.size >= 2 && dialer.sockets[1].sent.isNotEmpty() }
        assertEquals(id, JSONObject(dialer.sockets[1].sent.single()).getString("instanceId"))
        client.stop(); val count = dialer.sockets.size; delay(60)
        assertEquals(count, dialer.sockets.size); assertTrue(dialer.sockets.all { it.closed })
    }
    @Test fun clientsInOneProcessShareIdentity() = runBlocking {
        val id1 = HubProcessIdentity.value; val id2 = HubProcessIdentity.value
        assertTrue(Regex("[0-9a-f]{32}").matches(id1)); assertEquals(id1, id2)
        val d1 = Dialer(); val d2 = Dialer()
        val first = HubClient(HubConfig("ws://localhost:18080/app", "device", "D", "project-one", "One"), d1, id1, 10)
        val second = HubClient(HubConfig("ws://localhost:18080/app", "device", "D", "project-two", "Two"), d2, id2, 10)
        first.start(); second.start()
        until { d1.sockets.firstOrNull()?.sent?.isNotEmpty() == true && d2.sockets.firstOrNull()?.sent?.isNotEmpty() == true }
        assertEquals("project-one", JSONObject(d1.sockets[0].sent.single()).getString("appId"))
        assertEquals("project-two", JSONObject(d2.sockets[0].sent.single()).getString("appId"))
        assertEquals(JSONObject(d1.sockets[0].sent.single()).getString("instanceId"), JSONObject(d2.sockets[0].sent.single()).getString("instanceId"))
        first.stop(); second.stop()
    }
    @Test fun synchronousDialFailureRetries() = runBlocking {
        val delegate = Dialer(); var attempts = 0
        val dialer = object : HubDialer {
            override fun connect(url: String, onOpen: (HubConnection) -> Unit, onEnd: (HubConnection, Throwable?) -> Unit, onMessage: (HubConnection, String) -> Unit): HubConnection {
                if (attempts++ == 0) throw IllegalStateException("offline")
                return delegate.connect(url, onOpen, onEnd, onMessage)
            }
        }
        val client = HubClient(HubConfig("ws://localhost:18080/app", "d", "Device", "app", "App"), dialer, "01".repeat(16), 10)
        client.start(); until { delegate.sockets.isNotEmpty() && delegate.sockets[0].sent.isNotEmpty() }
        assertTrue(attempts >= 2); client.stop()
    }
    @Test fun welcomeValidationAndTimeoutRetry() = runBlocking {
        val d = Dialer(); val id = "01".repeat(16)
        val client = HubClient(HubConfig("ws://localhost:18080/app", "d", "Device", "a", "App"), d, id, 10, 80)
        client.start(); until { d.sockets.size == 1 && d.sockets[0].sent.isNotEmpty() }
        d.receives[0]("""{"type":"welcome","hubProtocol":1,"instanceId":"$id","generation":7}""")
        until { client.state.value.phase == HubConnectionPhase.CONNECTED }
        assertEquals(7L, client.state.value.generation)
        d.stops[0](); until { d.sockets.size >= 2 && d.sockets[1].sent.isNotEmpty() }
        d.receives[1]("""{"type":"welcome","hubProtocol":1,"instanceId":"${"ff".repeat(16)}","generation":1}""")
        until { d.sockets.size >= 3 && d.sockets[2].sent.isNotEmpty() }
        assertTrue(d.sockets[1].closed)
        until { d.sockets.size >= 4 }
        assertTrue(d.sockets[2].closed)
        client.stop(); assertEquals(HubConnectionPhase.STOPPED, client.state.value.phase)
    }
    @Test fun malformedOrOversizeWelcomeIsRejected() = runBlocking {
        val id = "01".repeat(16)
        val valid = """{"type":"welcome","hubProtocol":1,"instanceId":"$id","generation":1}"""
        val invalid = listOf(valid.replace("\"", "'"), valid + " trailing", valid.dropLast(1) + ",}",
            valid.replace("\"generation\":1", "\"generation\":1,\"generation\":2"),
            valid.replace(id, "雪".repeat(350000)))
        for (frame in invalid) {
            val dialer = Dialer()
            val client = HubClient(HubConfig("ws://localhost:18080/app", "d", "Device", "a", "App"), dialer, id, 10, 1000)
            client.start(); until { dialer.sockets.size == 1 && dialer.sockets[0].sent.isNotEmpty() }
            dialer.receives[0](frame)
            until { dialer.sockets.size >= 2 }
            assertTrue(dialer.sockets[0].closed)
            assertNotEquals(HubConnectionPhase.CONNECTED, client.state.value.phase)
            client.stop()
        }
    }
    @Test fun rejectsInvalidConfigBeforeConnecting() = runBlocking {
        val dialer = Dialer(); val client = HubClient(HubConfig("http://localhost/app", "d", "Device", "a", "App"), dialer, "01".repeat(16), 10)
        try { client.start(); fail("expected invalid config") } catch (_: IllegalArgumentException) {}
        assertTrue(dialer.sockets.isEmpty()); client.stop()
    }
    @Test fun snapshotAndRequestUseControlPlane() = runBlocking {
        val d=Dialer(); val id="01".repeat(16); val plane=ControlPlane(FakeTransport(),this)
        val client=HubClient(HubConfig("ws://localhost:18080/app","d","D","a","A"),d,id,10,1000,plane)
        client.start(); until { d.sockets.isNotEmpty() && d.sockets[0].sent.isNotEmpty() }
        d.receives[0]("""{"type":"welcome","hubProtocol":1,"instanceId":"$id","generation":1}""")
        until { client.state.value.phase==HubConnectionPhase.CONNECTED }
        d.receives[0]("""{"type":"snapshot","hubProtocol":1,"instanceId":"$id","generation":1,"requestId":"s"}""")
        until { d.sockets[0].sent.size>=2 }
        assertEquals("snapshotResult",JSONObject(d.sockets[0].sent[1]).getString("type"))
        d.receives[0]("""{"type":"request","hubProtocol":1,"instanceId":"$id","generation":1,"requestId":"r","method":"GET","segments":["state"],"headers":{},"body":null}""")
        until { d.sockets[0].sent.size>=3 }
        assertEquals("r",JSONObject(d.sockets[0].sent[2]).getString("requestId"))
        client.stop()
    }
    @Test fun lateRequestResultDoesNotReachNewConnection() = runBlocking {
        val d=Dialer(); val id="01".repeat(16); val planeScope=CoroutineScope(SupervisorJob()+Dispatchers.Default); val plane=ControlPlane(FakeTransport(),planeScope)
        val entered=CompletableDeferred<Unit>(); val release=CompletableDeferred<Unit>()
        val cap=FakeCapability("slow",resources=listOf(Resource("GET",listOf("slow"))))
        cap.onResource={ _,_ -> entered.complete(Unit); release.await(); mapOf("ok" to true) }; plane.register(cap)
        val client=HubClient(HubConfig("ws://localhost:18080/app","d","D","a","A"),d,id,10,1000,plane)
        client.start(); until { d.sockets.isNotEmpty() && d.sockets[0].sent.isNotEmpty() }
        d.receives[0]("""{"type":"welcome","hubProtocol":1,"instanceId":"$id","generation":1}""")
        until { client.state.value.phase==HubConnectionPhase.CONNECTED }
        d.receives[0]("""{"type":"request","hubProtocol":1,"instanceId":"$id","generation":1,"requestId":"old","method":"GET","segments":["slow"],"headers":{},"body":null}""")
        entered.await(); d.stops[0](); until { d.sockets.size>=2 && d.sockets[1].sent.isNotEmpty() }
        d.receives[1]("""{"type":"welcome","hubProtocol":1,"instanceId":"$id","generation":2}""")
        until { client.state.value.generation==2L }
        release.complete(Unit); delay(50)
        assertEquals(1,d.sockets[0].sent.size); assertEquals(1,d.sockets[1].sent.size)
        client.stop(); planeScope.cancel()
    }
    @Test fun nonObjectPostReturns400AndGetIgnoresBody() = runBlocking {
        val d=Dialer(); val id="01".repeat(16); val plane=ControlPlane(FakeTransport(),this)
        val client=HubClient(HubConfig("ws://localhost:18080/app","d","D","a","A"),d,id,10,1000,plane)
        client.start(); until { d.sockets.isNotEmpty() && d.sockets[0].sent.isNotEmpty() }
        d.receives[0]("""{"type":"welcome","hubProtocol":1,"instanceId":"$id","generation":1}""")
        until { client.state.value.phase==HubConnectionPhase.CONNECTED }
        fun frame(method: String,id2: String) = """{"type":"request","hubProtocol":1,"instanceId":"$id","generation":1,"requestId":"$id2","method":"$method","segments":["state"],"headers":{},"body":[1]}"""
        d.receives[0](frame("GET","g")); until { d.sockets[0].sent.size>=2 }
        assertEquals(200,JSONObject(d.sockets[0].sent[1]).getInt("status"))
        d.receives[0](frame("POST","p")); until { d.sockets[0].sent.size>=3 }
        val response=JSONObject(d.sockets[0].sent[2]); assertEquals(400,response.getInt("status")); assertEquals("invalid_request",response.getJSONObject("body").getString("code"))
        d.receives[0](frame("POST","n").replace("[1]","null")); until { d.sockets[0].sent.size>=4 }
        assertEquals(400,JSONObject(d.sockets[0].sent[3]).getInt("status"))
        assertEquals(HubConnectionPhase.CONNECTED,client.state.value.phase); client.stop()
    }
    @Test fun responseSendFailureClosesAndRetries() = runBlocking {
        val d=Dialer(); val id="01".repeat(16); val plane=ControlPlane(FakeTransport(),this)
        val client=HubClient(HubConfig("ws://localhost:18080/app","d","D","a","A"),d,id,10,1000,plane)
        client.start(); until { d.sockets.isNotEmpty() && d.sockets[0].sent.isNotEmpty() }
        d.receives[0]("""{"type":"welcome","hubProtocol":1,"instanceId":"$id","generation":1}""")
        until { client.state.value.phase==HubConnectionPhase.CONNECTED }
        d.sockets[0].rejectSend=true
        d.receives[0]("""{"type":"snapshot","hubProtocol":1,"instanceId":"$id","generation":1,"requestId":"s"}""")
        until { d.sockets.size>=2 }; assertTrue(d.sockets[0].closed); client.stop()
    }
    @Test fun inFlightLimitClosesAndCancelsRequests() = runBlocking {
        val d=Dialer(); val id="01".repeat(16); val planeScope=CoroutineScope(SupervisorJob()+Dispatchers.Default); val plane=ControlPlane(FakeTransport(),planeScope)
        val count=java.util.concurrent.atomic.AtomicInteger(0); val cancelled=java.util.concurrent.atomic.AtomicInteger(0)
        val cap=FakeCapability("slow",resources=listOf(Resource("GET",listOf("slow"))))
        cap.onResource={ _,_ -> count.incrementAndGet(); try { awaitCancellation() } finally { cancelled.incrementAndGet() } }; plane.register(cap)
        val client=HubClient(HubConfig("ws://localhost:18080/app","d","D","a","A"),d,id,10,1000,plane)
        client.start(); until { d.sockets.isNotEmpty() && d.sockets[0].sent.isNotEmpty() }
        d.receives[0]("""{"type":"welcome","hubProtocol":1,"instanceId":"$id","generation":1}""")
        until { client.state.value.phase==HubConnectionPhase.CONNECTED }
        for (i in 1..64) {
            d.receives[0]("""{"type":"request","hubProtocol":1,"instanceId":"$id","generation":1,"requestId":"$i","method":"GET","segments":["slow"],"headers":{},"body":null}""")
            until { count.get()>=i }
        }
        d.receives[0]("""{"type":"request","hubProtocol":1,"instanceId":"$id","generation":1,"requestId":"65","method":"GET","segments":["slow"],"headers":{},"body":null}""")
        until { d.sockets.size>=2 }; until { cancelled.get()==64 }
        assertEquals(64,count.get()); assertTrue(d.sockets[0].closed); client.stop(); planeScope.cancel()
    }
    @Test fun subscriptionsAcknowledgeFilterAndRelease() = runBlocking {
        val d=Dialer(); val id="01".repeat(16); val planeScope=CoroutineScope(SupervisorJob()+Dispatchers.Default); val plane=ControlPlane(FakeTransport(),planeScope)
        val cap=FakeCapability("events"); plane.register(cap); delay(30)
        val client=HubClient(HubConfig("ws://localhost:18080/app","d","D","a","A"),d,id,10,1000,plane)
        client.start(); until { d.sockets.isNotEmpty() && d.sockets[0].sent.isNotEmpty() }
        d.receives[0]("""{"type":"welcome","hubProtocol":1,"instanceId":"$id","generation":1}""")
        until { client.state.value.phase==HubConnectionPhase.CONNECTED }
        d.receives[0]("""{"type":"subscribe","hubProtocol":1,"instanceId":"$id","generation":1,"subscriptionId":"sub","eventTypes":["wanted"]}""")
        until { d.sockets[0].sent.size>=2 }; assertEquals("subscribed",JSONObject(d.sockets[0].sent[1]).getString("type"))
        cap.emit(DebugEvent("ignored")); delay(30); assertEquals(2,d.sockets[0].sent.size)
        cap.emit(DebugEvent("wanted",payload=mapOf("x" to 1))); until { d.sockets[0].sent.size>=3 }
        assertEquals("event",JSONObject(d.sockets[0].sent[2]).getString("type"))
        d.receives[0]("""{"type":"unsubscribe","hubProtocol":1,"instanceId":"$id","generation":1,"subscriptionId":"sub"}""")
        until { d.sockets[0].sent.size>=4 }; assertEquals("subscriptionEnd",JSONObject(d.sockets[0].sent[3]).getString("type"))
        cap.emit(DebugEvent("wanted")); delay(30); assertEquals(4,d.sockets[0].sent.size)
        d.receives[0]("""{"type":"subscribe","hubProtocol":1,"instanceId":"$id","generation":1,"subscriptionId":"again","eventTypes":[]}""")
        until { d.sockets[0].sent.size>=5 }; d.stops[0]()
        until { d.sockets.size>=2 && d.sockets[1].sent.isNotEmpty() }
        d.receives[1]("""{"type":"welcome","hubProtocol":1,"instanceId":"$id","generation":2}""")
        until { client.state.value.generation==2L }
        cap.emit(DebugEvent("wanted")); delay(30)
        assertEquals(5,d.sockets[0].sent.size); assertEquals(1,d.sockets[1].sent.size)
        client.stop(); planeScope.cancel()
    }
    @Test fun oversizedOutboundResponseClosesConnection() = runBlocking {
        val d=Dialer(); val id="01".repeat(16); val planeScope=CoroutineScope(SupervisorJob()+Dispatchers.Default)
        val plane=ControlPlane(FakeTransport(),planeScope)
        plane.register(FakeCapability("large",stateMap=mapOf("value" to "雪".repeat(400000))))
        val client=HubClient(HubConfig("ws://localhost:18080/app","d","D","a","A"),d,id,10,1000,plane)
        client.start(); until { d.sockets.isNotEmpty() && d.sockets[0].sent.isNotEmpty() }
        d.receives[0]("""{"type":"welcome","hubProtocol":1,"instanceId":"$id","generation":1}""")
        until { client.state.value.phase==HubConnectionPhase.CONNECTED }
        d.receives[0]("""{"type":"request","hubProtocol":1,"instanceId":"$id","generation":1,"requestId":"r","method":"GET","segments":["state"],"headers":{},"body":null}""")
        until { d.sockets.size>=2 }; assertEquals(1,d.sockets[0].sent.size); assertTrue(d.sockets[0].closed)
        client.stop(); planeScope.cancel()
    }
    @Test fun eventSendExceptionClosesConnection() = runBlocking {
        val d=Dialer(); val id="01".repeat(16); val planeScope=CoroutineScope(SupervisorJob()+Dispatchers.Default); val plane=ControlPlane(FakeTransport(),planeScope)
        val cap=FakeCapability("events"); plane.register(cap); delay(30)
        val client=HubClient(HubConfig("ws://localhost:18080/app","d","D","a","A"),d,id,10,1000,plane)
        client.start(); until { d.sockets.isNotEmpty() && d.sockets[0].sent.isNotEmpty() }
        d.receives[0]("""{"type":"welcome","hubProtocol":1,"instanceId":"$id","generation":1}""")
        until { client.state.value.phase==HubConnectionPhase.CONNECTED }
        d.receives[0]("""{"type":"subscribe","hubProtocol":1,"instanceId":"$id","generation":1,"subscriptionId":"s","eventTypes":[]}""")
        until { d.sockets[0].sent.size>=2 }; d.sockets[0].throwSend=true
        cap.emit(DebugEvent("event")); until { d.sockets.size>=2 }
        assertTrue(d.sockets[0].closed); client.stop(); planeScope.cancel()
    }
    @Test fun overflowEndsSubscriptionWithoutSilentDrop() = runBlocking {
        val d=Dialer(); val id="01".repeat(16); val planeScope=CoroutineScope(SupervisorJob()+Dispatchers.Default); val plane=ControlPlane(FakeTransport(),planeScope)
        val cap=FakeCapability("events"); plane.register(cap); delay(30)
        val client=HubClient(HubConfig("ws://localhost:18080/app","d","D","a","A"),d,id,10,1000,plane)
        client.start(); until { d.sockets.isNotEmpty() && d.sockets[0].sent.isNotEmpty() }
        d.receives[0]("""{"type":"welcome","hubProtocol":1,"instanceId":"$id","generation":1}"""); until { client.state.value.phase==HubConnectionPhase.CONNECTED }
        d.receives[0]("""{"type":"subscribe","hubProtocol":1,"instanceId":"$id","generation":1,"subscriptionId":"s","eventTypes":[]}"""); until { d.sockets[0].sent.size>=2 }
        val gate=java.util.concurrent.CountDownLatch(1); d.sockets[0].blockEvent=gate
        cap.emit(DebugEvent("first")); withContext(Dispatchers.IO) { assertTrue(d.sockets[0].eventStarted.await(2,java.util.concurrent.TimeUnit.SECONDS)) }
        repeat(100) { cap.emit(DebugEvent("more")); delay(2) }
        gate.countDown(); until { d.sockets[0].sent.any { it.contains("subscription_overflow") } }
        val end=d.sockets[0].sent.map(::JSONObject).first { it.optString("reason")=="subscription_overflow" }
        assertEquals("subscriptionEnd",end.getString("type")); client.stop(); planeScope.cancel()
    }
}
