package com.pantas.debug.controlplane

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
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import org.json.JSONObject
import com.google.gson.Gson

/** Hub connection configuration; the complete cross-platform integration remains in progress. */
data class HubConfig(val url: String, val deviceId: String, val deviceName: String, val appId: String, val appName: String) {
    fun validate() {
        val u = URI(url)
        require((u.scheme == "ws" || u.scheme == "wss") && !u.host.isNullOrBlank() && u.path == "/app" && u.userInfo == null && u.query == null && u.fragment == null)
        require(listOf(deviceId, deviceName, appId, appName).all { it.isNotBlank() })
    }
}

private fun strictWelcomeSyntax(text: String): Boolean {
    var i = 0
    fun space() { while (i < text.length && text[i] in " \t\r\n") i++ }
    fun string(): Boolean {
        if (i >= text.length || text[i++] != '"') return false
        while (i < text.length) {
            val c = text[i++]
            if (c == '"') return true
            if (c.code < 0x20) return false
            if (c == '\\') {
                if (i >= text.length) return false
                when (text[i++]) {
                    '"', '\\', '/', 'b', 'f', 'n', 'r', 't' -> Unit
                    'u' -> repeat(4) { if (i >= text.length || text[i++] !in "0123456789abcdefABCDEF") return false }
                    else -> return false
                }
            }
        }
        return false
    }
    fun value(): Boolean {
        if (i < text.length && text[i] == '"') return string()
        if (i < text.length && text[i] == '-') i++
        if (i >= text.length) return false
        if (text[i] == '0') i++ else {
            if (text[i] !in '1'..'9') return false
            while (i < text.length && text[i] in '0'..'9') i++
        }
        return true
    }
    space(); if (i >= text.length || text[i++] != '{') return false; space()
    while (true) {
        if (!string()) return false
        space(); if (i >= text.length || text[i++] != ':') return false; space()
        if (!value()) return false
        space(); if (i >= text.length) return false
        when (text[i++]) {
            '}' -> { space(); return i == text.length }
            ',' -> space()
            else -> return false
        }
    }
}

internal object HubProcessIdentity {
    val value: String by lazy {
        val bytes = ByteArray(16)
        SecureRandom().nextBytes(bytes)
        bytes.joinToString("") { "%02x".format(it.toInt() and 0xff) }
    }
}

enum class HubConnectionPhase { STOPPED, CONNECTING, AWAITING_WELCOME, CONNECTED, RETRYING, STOPPING }
data class HubConnectionState(val phase: HubConnectionPhase, val error: String? = null, val generation: Long? = null)

internal interface HubConnection { fun send(text: String): Boolean; fun close() }
internal interface HubDialer { fun connect(url: String, onOpen: (HubConnection) -> Unit, onEnd: (HubConnection, Throwable?) -> Unit, onMessage: (HubConnection, String) -> Unit): HubConnection }

internal class OkHttpHubDialer(private val client: OkHttpClient = OkHttpClient()) : HubDialer {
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
) {
    constructor(config: HubConfig) : this(config, OkHttpHubDialer(), HubProcessIdentity.value)
    constructor(config: HubConfig, plane: ControlPlane) : this(config, OkHttpHubDialer(), HubProcessIdentity.value, plane=plane)
    private val lock = Any()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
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
                while (isActive) {
                    val ended = CompletableDeferred<Throwable?>()
                    val opened = CompletableDeferred<HubConnection>()
                    val messages = Channel<Pair<HubConnection, String>>(64)
                    var connection: HubConnection? = null
                    val requestJobs = SupervisorJob(currentCoroutineContext()[Job])
                    val inFlight = AtomicInteger(0)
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
                            mutableState.value = HubConnectionState(HubConnectionPhase.AWAITING_WELCOME)
                            val welcome = withTimeoutOrNull(handshakeMillis) {
                                select<Pair<HubConnection, String>?> {
                                    messages.onReceive { it }
                                    ended.onAwait { throw IllegalStateException(it?.message ?: "connection_closed") }
                                }
                            } ?: throw IllegalStateException("welcome_timeout")
                            require(welcome.first === connection) { "invalid_welcome_connection" }
                            require(welcome.second.toByteArray(Charsets.UTF_8).size <= 1024 * 1024) { "frame_too_large" }
                            require(strictWelcomeSyntax(welcome.second)) { "invalid_welcome" }
                            val data = JSONObject(welcome.second)
                            require(data.keySet() == setOf("type", "hubProtocol", "instanceId", "generation")) { "invalid_welcome" }
                            require(data.opt("type") == "welcome" && data.opt("hubProtocol") == 1 && data.opt("instanceId") == instance) { "invalid_welcome" }
                            val generation = data.opt("generation")
                            require((generation is Int || generation is Long) && (generation as Number).toLong() > 0) { "invalid_welcome" }
                            val runJob = currentCoroutineContext()[Job]!!
                            mutableState.value = HubConnectionState(HubConnectionPhase.CONNECTED, generation = generation.toLong())
                            while (!ended.isCompleted && isActive) {
                                val incoming = select<Pair<HubConnection,String>?> {
                                    messages.onReceive { it }
                                    ended.onAwait { null }
                                } ?: break
                                require(incoming.first === connection) { "invalid_connection" }
                                val frame = HubJson.parse(incoming.second)
                                require(frame["hubProtocol"] == 1L && frame["instanceId"] == instance && frame["generation"] == generation.toLong()) { "invalid_identity" }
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
                                        if (job != null) sendResponse(mapOf("type" to "subscriptionEnd","hubProtocol" to 1,"instanceId" to instance,"generation" to generation.toLong(),"subscriptionId" to sid,"reason" to "cancelled"))
                                    } else {
                                        val types=frame["eventTypes"]
                                        require(types is List<*> && types.all { it is String } && !subscriptions.containsKey(sid)) { "invalid_frame" }
                                        val subscription=targetPlane.subscribeHubEvents(eventTypes=types.filterIsInstance<String>().toSet())
                                        lateinit var job: Job
                                        job=CoroutineScope(requestJobs+Dispatchers.IO).launch(start=CoroutineStart.LAZY) {
                                            try {
                                                subscription.events.collect { event ->
                                                    if (subscription.isOverflowed) throw HubEventOverflow()
                                                    sendResponse(mapOf("type" to "event","hubProtocol" to 1,"instanceId" to instance,"generation" to generation.toLong(),"subscriptionId" to sid,"payload" to event.toJson()))
                                                }
                                                if (subscription.isOverflowed) throw HubEventOverflow()
                                            } catch (_: HubEventOverflow) {
                                                sendResponse(mapOf("type" to "subscriptionEnd","hubProtocol" to 1,"instanceId" to instance,"generation" to generation.toLong(),"subscriptionId" to sid,"reason" to "subscription_overflow"))
                                            } finally {
                                                subscription.close()
                                                subscriptions.remove(sid,job)
                                            }
                                        }
                                        subscriptions[sid]=job
                                        if (sendResponse(mapOf("type" to "subscribed","hubProtocol" to 1,"instanceId" to instance,"generation" to generation.toLong(),"subscriptionId" to sid))) job.start()
                                        else { subscriptions.remove(sid,job); job.cancel(); subscription.close() }
                                    }
                                    continue
                                }
                                val expected=if (type == "snapshot") common else common+setOf("method","segments","headers","body")
                                require(frame.keys == expected && frame["requestId"] is String && (frame["requestId"] as String).isNotEmpty()) { "invalid_frame" }
                                val id=frame["requestId"] as String
                                if (type == "snapshot") {
                                    val response=mapOf("type" to "snapshotResult","hubProtocol" to 1,"instanceId" to instance,"generation" to generation.toLong(),"requestId" to id)+targetPlane.capabilitySnapshot()
                                    sendResponse(response)
                                } else {
                                    val method=frame["method"]; val parts=frame["segments"]; val headers=frame["headers"]; val body=frame["body"]
                                    require(method in listOf("GET","POST") && parts is List<*> && parts.all { it is String } && headers is Map<*,*> && headers.all { it.key is String && it.value is String }) { "invalid_frame" }
                                    if (method == "POST" && body !is Map<*,*>) {
                                        sendResponse(mapOf("type" to "response","hubProtocol" to 1,"instanceId" to instance,"generation" to generation.toLong(),"requestId" to id,"status" to 400,"body" to mapOf("ok" to false,"code" to "invalid_request","message" to "Request body must be a JSON object.")))
                                        continue
                                    }
                                    @Suppress("UNCHECKED_CAST") val req=RouteRequest(method as String, parts as List<String>, (if (method == "GET" || body == null) emptyMap<String,Any?>() else body) as Map<String,Any?>, headers=headers as Map<String,String>)
                                    if (inFlight.incrementAndGet() > 64) { inFlight.decrementAndGet(); throw IllegalStateException("busy") }
                                    CoroutineScope(requestJobs + Dispatchers.IO).launch {
                                      try {
                                        val result=targetPlane.dispatchHub(req)
                                        val status=when(result) { is RouteResult.Ok -> result.status; is RouteResult.Error -> result.statusCode }
                                        val responseBody=when(result) { is RouteResult.Ok -> result.body; is RouteResult.Error -> mapOf("ok" to false,"code" to result.code,"message" to result.message) }
                                        val response=mapOf("type" to "response","hubProtocol" to 1,"instanceId" to instance,"generation" to generation.toLong(),"requestId" to id,"status" to status,"body" to responseBody)
                                        sendResponse(response)
                                      } finally { inFlight.decrementAndGet() }
                                    }
                                }
                            }
                            val error = ended.await()
                            mutableState.value = HubConnectionState(HubConnectionPhase.RETRYING, error?.message ?: "connection_closed")
                        } else if (socket == null && isActive) {
                            val error = ended.await()
                            mutableState.value = HubConnectionState(HubConnectionPhase.RETRYING, error?.message ?: "connection_closed")
                        }
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (error: Exception) {
                        mutableState.value = HubConnectionState(HubConnectionPhase.RETRYING, error.message ?: error.javaClass.simpleName)
                    } finally {
                        requestJobs.cancel()
                        synchronized(lock) { if (active === connection) active = null }
                        messages.close()
                        connection?.close()
                    }
                    delay(retryMillis)
                }
            }.also { it.start() }
        }
    }

    suspend fun stop() {
        val job = synchronized(lock) {
            running?.also { mutableState.value = HubConnectionState(HubConnectionPhase.STOPPING) }
        } ?: return
        withContext(NonCancellable) {
            job.cancelAndJoin()
            synchronized(lock) {
                if (running === job) {
                    running = null
                    mutableState.value = HubConnectionState(HubConnectionPhase.STOPPED)
                }
            }
        }
    }
}
