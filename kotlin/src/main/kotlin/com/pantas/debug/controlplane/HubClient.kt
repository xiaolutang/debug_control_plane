package com.pantas.debug.controlplane

import java.net.InetAddress
import java.net.Proxy
import java.net.URI
import java.security.SecureRandom
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.ConcurrentHashMap
import kotlinx.coroutines.*
import kotlinx.coroutines.selects.select
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import okhttp3.Dns
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import org.json.JSONObject
import com.google.gson.Gson

/** A host-selected local debugging endpoint. Validation never resolves an external name. */
data class HubConfig(val url: String, val deviceId: String, val deviceName: String, val appId: String, val appName: String) {
    fun validate() {
        val uri = URI.create(url)
        require(uri.scheme in setOf("ws", "wss") && uri.host != null &&
            uri.rawPath == "/app" && uri.rawUserInfo == null && uri.rawQuery == null && uri.rawFragment == null &&
            (uri.port == -1 || uri.port in 1..65535) && !uri.rawAuthority.endsWith(":")) { "invalid_hub_url" }
        loopbackAddresses(uri.host)
        require(listOf(deviceId, deviceName, appId, appName).all { it.isNotBlank() })
    }
}

private fun loopbackAddresses(host: String): List<InetAddress> {
    if (host.equals("localhost", ignoreCase = true)) {
        return listOf(InetAddress.getByAddress(byteArrayOf(127, 0, 0, 1)),
            InetAddress.getByAddress(ByteArray(16).apply { this[15] = 1 }))
    }
    val literal = host.removeSurrounding("[", "]")
    if (':' in literal && literal.all { it in "0123456789abcdefABCDEF:" }) {
        // A colon-bearing numeric literal cannot trigger hostname lookup.
        val address = InetAddress.getByName(literal)
        require(address.isLoopbackAddress) { "hub_requires_loopback" }
        return listOf(address)
    }
    val octets = literal.split('.')
    require(octets.size == 4 && octets[0] == "127") { "hub_requires_loopback" }
    val address = octets.map {
        val octet = it.toIntOrNull()
        require(octet != null && octet in 0..255 && octet.toString() == it) { "hub_requires_loopback" }
        octet.toByte()
    }
    return listOf(InetAddress.getByAddress(address.toByteArray()))
}

internal object HubProcessIdentity {
    val value: String by lazy { generate(SecureRandom()::nextBytes) }

    internal fun generate(fill: (ByteArray) -> Unit): String =
        ByteArray(16).also(fill).joinToString("") { "%02x".format(it.toInt() and 0xff) }
}

enum class HubConnectionPhase { STOPPED, CONNECTING, AWAITING_WELCOME, CONNECTED, RETRYING, STOPPING }
data class HubConnectionState(val phase: HubConnectionPhase, val error: String? = null, val generation: Long? = null)

internal interface HubConnection { fun send(text: String): Boolean; fun close() }
internal interface HubDialer { fun connect(url: String, onOpen: (HubConnection) -> Unit, onEnd: (HubConnection, Throwable?) -> Unit, onMessage: (HubConnection, String) -> Unit): HubConnection }

internal class OkHttpHubDialer : HubDialer {
    private val client = OkHttpClient.Builder()
        .proxy(Proxy.NO_PROXY)
        .followRedirects(false)
        .followSslRedirects(false)
        .dns(object : Dns {
            override fun lookup(hostname: String) = loopbackAddresses(hostname)
        })
        .build()

    override fun connect(url: String, onOpen: (HubConnection) -> Unit, onEnd: (HubConnection, Throwable?) -> Unit, onMessage: (HubConnection, String) -> Unit): HubConnection {
        val conn = object : HubConnection {
            @Volatile var socket: WebSocket? = null
            override fun send(text: String) = socket?.send(text) ?: false
            override fun close() { socket?.cancel() }
        }
        val listener = object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) { conn.socket = webSocket; onOpen(conn) }
            override fun onMessage(webSocket: WebSocket, text: String) { onMessage(conn, text) }
            override fun onMessage(webSocket: WebSocket, bytes: ByteString) { onEnd(conn, IllegalStateException("invalid_frame")) }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) { onEnd(conn, t) }
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) { onEnd(conn, null) }
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { webSocket.close(code, reason) }
        }
        conn.socket = client.newWebSocket(Request.Builder().url(url).build(), listener)
        return conn
    }
}

class HubClient internal constructor(
    private val config: HubConfig,
    private val dialer: HubDialer,
    private val instance: String,
    private val retryMillis: Long = 1000,
    private val handshakeMillis: Long = 5000,
    private val plane: ControlPlane? = null,
    private val dispatcher: CoroutineDispatcher = Dispatchers.IO,
) {
    constructor(config: HubConfig) : this(config, OkHttpHubDialer(), HubProcessIdentity.value)
    constructor(config: HubConfig, plane: ControlPlane) : this(config, OkHttpHubDialer(), HubProcessIdentity.value, plane=plane)
    private val lock = Any()
    private val scope = CoroutineScope(SupervisorJob() + dispatcher)
    private var running: Job? = null
    private var active: HubConnection? = null
    private val mutableState = MutableStateFlow(HubConnectionState(HubConnectionPhase.STOPPED))
    val state: StateFlow<HubConnectionState> = mutableState.asStateFlow()
    val instanceId: String get() = instance

    fun start() {
        config.validate()
        require(Regex("[0-9a-f]{32}").matches(instance))
        synchronized(lock) {
            check(running == null) { "already started" }
            mutableState.value = HubConnectionState(HubConnectionPhase.CONNECTING)
            running = scope.launch(start = CoroutineStart.LAZY) {
                val runJob = currentCoroutineContext().job
                val inFlight = AtomicInteger(0)
                fun publish(state: HubConnectionState) = synchronized(lock) {
                    if (runJob.isActive) mutableState.value = state
                }
                while (isActive) {
                    val ended = CompletableDeferred<Throwable?>()
                    val opened = CompletableDeferred<HubConnection>()
                    val messages = Channel<Pair<HubConnection, String>>(64)
                    var connection: HubConnection? = null
                    val requestJobs = SupervisorJob(runJob)
                    val subscriptionJobs = SupervisorJob(requestJobs)
                    val subscriptions = ConcurrentHashMap<String, Job>()
                    try {
                        connection = dialer.connect(config.url, { opened.complete(it) }, { _, error -> synchronized(lock) { ended.complete(error) } },
                            { source, text -> if (messages.trySend(source to text).isFailure) ended.complete(IllegalStateException("unexpected_frame")) })
                        synchronized(lock) { active = connection }
                        val socket = select<HubConnection?> {
                            opened.onAwait { it }
                            ended.onAwait { null }
                        }
                        if (socket != null && socket === connection && isActive) {
                            val hello = JSONObject().put("type", "hello").put("hubProtocol", 1)
                                .put("deviceId", config.deviceId).put("deviceName", config.deviceName)
                                .put("appId", config.appId).put("appName", config.appName)
                                .put("instanceId", instance).toString()
                            if (!socket.send(hello)) throw IllegalStateException("hello_send_failed")
                            publish(HubConnectionState(HubConnectionPhase.AWAITING_WELCOME))
                            val welcome = withTimeoutOrNull(handshakeMillis) {
                                select<Pair<HubConnection, String>?> {
                                    messages.onReceive { it }
                                    ended.onAwait { throw IllegalStateException(it?.message ?: "connection_closed") }
                                }
                            } ?: throw IllegalStateException("welcome_timeout")
                            require(welcome.first === connection) { "invalid_welcome_connection" }
                            require(welcome.second.toByteArray(Charsets.UTF_8).size <= 1024 * 1024) { "frame_too_large" }
                            val data = HubJson.parse(welcome.second)
                            require(data.keys == setOf("type", "hubProtocol", "instanceId", "generation") &&
                                data["type"] == "welcome" && data["hubProtocol"] == 1L &&
                                data["instanceId"] == instance) { "invalid_welcome" }
                            val generation = data["generation"]
                            require(generation is Long && generation > 0) { "invalid_welcome" }
                            publish(HubConnectionState(HubConnectionPhase.CONNECTED, generation = generation))
                            while (!ended.isCompleted && isActive) {
                                val incoming = select<Pair<HubConnection,String>?> {
                                    messages.onReceive { it }
                                    ended.onAwait { null }
                                } ?: break
                                require(incoming.first === connection) { "invalid_connection" }
                                val frame = HubJson.parse(incoming.second)
                                require(frame["hubProtocol"] == 1L && frame["instanceId"] == instance && frame["generation"] == generation) { "invalid_identity" }
                                val type=frame["type"]
                                val common=setOf("type","hubProtocol","instanceId","generation","requestId")
                                require(type in listOf("snapshot","request","subscribe","unsubscribe")) { "invalid_frame" }
                                val targetPlane=plane ?: throw IllegalStateException("control_plane_unavailable")
                                val socketRef=connection
                                fun sendResponse(response: Map<String,Any?>): Boolean {
                                    synchronized(lock) {
                                        if (active !== socketRef || ended.isCompleted || !runJob.isActive) return false
                                        try {
                                            val encoded=Gson().toJson(response)
                                            if (encoded.toByteArray(Charsets.UTF_8).size > 1024*1024 || !socketRef.send(encoded)) {
                                                ended.complete(IllegalStateException("response_send_failed")); return false
                                            }
                                        } catch (error: Exception) {
                                            ended.complete(IllegalStateException("response_send_failed",error)); return false
                                        }
                                        return true
                                    }
                                }
                                if (type == "subscribe" || type == "unsubscribe") {
                                    val required=setOf("type","hubProtocol","instanceId","generation","subscriptionId") + if (type == "subscribe") setOf("eventTypes") else emptySet()
                                    val sid=frame["subscriptionId"]
                                    require(frame.keys == required && sid is String && sid.isNotEmpty()) { "invalid_frame" }
                                    if (type == "unsubscribe") {
                                        val job=subscriptions.remove(sid)
                                        job?.cancelAndJoin()
                                        if (job != null) sendResponse(mapOf("type" to "subscriptionEnd","hubProtocol" to 1,"instanceId" to instance,"generation" to generation,"subscriptionId" to sid,"reason" to "cancelled"))
                                    } else {
                                        val types=frame["eventTypes"]
                                        require(types is List<*> && types.all { it is String } && !subscriptions.containsKey(sid)) { "invalid_frame" }
                                        val subscription=targetPlane.subscribeHubEvents(eventTypes=types.filterIsInstance<String>().toSet())
                                        val job = CoroutineScope(subscriptionJobs + dispatcher).launch(start=CoroutineStart.LAZY) {
                                            try {
                                                subscription.events.collect { event ->
                                                    if (subscription.isOverflowed) throw HubEventOverflow()
                                                    sendResponse(mapOf("type" to "event","hubProtocol" to 1,"instanceId" to instance,"generation" to generation,"subscriptionId" to sid,"payload" to event.toJson()))
                                                }
                                                if (subscription.isOverflowed) throw HubEventOverflow()
                                            } catch (_: HubEventOverflow) {
                                                sendResponse(mapOf("type" to "subscriptionEnd","hubProtocol" to 1,"instanceId" to instance,"generation" to generation,"subscriptionId" to sid,"reason" to "subscription_overflow"))
                                            }
                                        }
                                        subscriptions[sid] = job
                                        // Completion also runs if cancellation precedes the first collector instruction.
                                        job.invokeOnCompletion {
                                            subscription.close()
                                            subscriptions.remove(sid, job)
                                        }
                                        if (sendResponse(mapOf("type" to "subscribed","hubProtocol" to 1,"instanceId" to instance,"generation" to generation,"subscriptionId" to sid))) job.start()
                                        else job.cancel()
                                    }
                                    continue
                                }
                                val expected=if (type == "snapshot") common else common+setOf("method","segments","headers","body")
                                require(frame.keys == expected && frame["requestId"] is String && (frame["requestId"] as String).isNotEmpty()) { "invalid_frame" }
                                val id=frame["requestId"] as String
                                if (type == "snapshot") {
                                    val response=mapOf("type" to "snapshotResult","hubProtocol" to 1,"instanceId" to instance,"generation" to generation,"requestId" to id)+targetPlane.capabilitySnapshot()
                                    sendResponse(response)
                                } else {
                                    val method=frame["method"]; val parts=frame["segments"]; val headers=frame["headers"]; val body=frame["body"]
                                    require(method in listOf("GET","POST") && parts is List<*> && parts.all { it is String } && headers is Map<*,*> && headers.all { it.key is String && it.value is String }) { "invalid_frame" }
                                    if (method == "POST" && body !is Map<*,*>) {
                                        sendResponse(mapOf("type" to "response","hubProtocol" to 1,"instanceId" to instance,"generation" to generation,"requestId" to id,"status" to 400,"body" to mapOf("ok" to false,"code" to "invalid_request","message" to "Request body must be a JSON object.")))
                                        continue
                                    }
                                    @Suppress("UNCHECKED_CAST") val req=RouteRequest(method as String, parts as List<String>, (if (method == "GET" || body == null) emptyMap<String,Any?>() else body) as Map<String,Any?>, headers=headers as Map<String,String>)
                                    if (inFlight.incrementAndGet() > 64) { inFlight.decrementAndGet(); throw IllegalStateException("busy") }
                                    CoroutineScope(requestJobs + dispatcher).launch {
                                        val result=targetPlane.dispatchHub(req)
                                        val status=when(result) { is RouteResult.Ok -> result.status; is RouteResult.Error -> result.statusCode }
                                        val responseBody=when(result) { is RouteResult.Ok -> result.body; is RouteResult.Error -> mapOf("ok" to false,"code" to result.code,"message" to result.message) }
                                        val response=mapOf("type" to "response","hubProtocol" to 1,"instanceId" to instance,"generation" to generation,"requestId" to id,"status" to status,"body" to responseBody)
                                        sendResponse(response)
                                    }.invokeOnCompletion { inFlight.decrementAndGet() }
                                }
                            }
                            val error = ended.await()
                            publish(HubConnectionState(HubConnectionPhase.RETRYING, error?.message ?: "connection_closed"))
                        } else if (socket == null && isActive) {
                            val error = ended.await()
                            publish(HubConnectionState(HubConnectionPhase.RETRYING, error?.message ?: "connection_closed"))
                        }
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (error: Exception) {
                        publish(HubConnectionState(HubConnectionPhase.RETRYING, error.message ?: error.javaClass.simpleName))
                    } finally {
                        synchronized(lock) { if (active === connection) active = null }
                        requestJobs.cancel()
                        messages.close()
                        connection?.close()
                        // A retiring handler keeps its lease and its slot under runJob until it finishes.
                        // Its response stays fenced to this socket; only collectors must drain before redial.
                        withContext(NonCancellable) { subscriptionJobs.join() }
                    }
                    delay(retryMillis)
                }
            }.also { it.start() }
        }
    }

    suspend fun stop() {
        val job = synchronized(lock) {
            running?.also {
                mutableState.value = HubConnectionState(HubConnectionPhase.STOPPING)
                it.cancel()
            }
        } ?: return
        withContext(NonCancellable) {
            job.join()
            synchronized(lock) {
                if (running === job) {
                    running = null
                    mutableState.value = HubConnectionState(HubConnectionPhase.STOPPED)
                }
            }
        }
    }
}
