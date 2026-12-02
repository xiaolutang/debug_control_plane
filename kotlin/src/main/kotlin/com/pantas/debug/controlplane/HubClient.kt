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

// EXHAUSTED/INCOMPATIBLE (R009-BF005) are terminals: unlike RETRYING they never dial again.
enum class HubConnectionPhase { STOPPED, CONNECTING, AWAITING_WELCOME, CONNECTED, RETRYING, STOPPING, EXHAUSTED, INCOMPATIBLE }
data class HubConnectionState(val phase: HubConnectionPhase, val error: String? = null, val generation: Long? = null)

internal interface HubConnection {
    fun send(text: String): Boolean
    fun close()
    /** Close reason of a server/peer-initiated termination (v2 version-rejection detection); null when unknown. */
    fun closeReason(): String? = null
}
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
            @Volatile var closedReason: String? = null
            override fun send(text: String) = socket?.send(text) ?: false
            override fun close() { socket?.cancel() }
            override fun closeReason(): String? = closedReason
        }
        val listener = object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) { conn.socket = webSocket; onOpen(conn) }
            override fun onMessage(webSocket: WebSocket, text: String) { onMessage(conn, text) }
            override fun onMessage(webSocket: WebSocket, bytes: ByteString) { onEnd(conn, IllegalStateException("invalid_frame")) }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) { onEnd(conn, t) }
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) { conn.closedReason = reason; onEnd(conn, null) }
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { conn.closedReason = reason; webSocket.close(code, reason) }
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
    // R009-BF013 atomical flip (appendix I): the default wire form is v2 — every
    // existing constructor now speaks v2 (hello/welcome/frames = 2, live outbox).
    // An explicit non-2 value is a test-only controlled injection; v1 keeps no
    // send face (appendix H frame table).
    private val protocolVersion: Int = 2,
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

    // R009-BF005 outbox + observer state (all guarded by [lock]):
    //  - [recordedRevision]: max revision ever observed via the BF003 observer; the
    //    install-time callback only sets this baseline (no signal is ever sent for it);
    //  - [pendingRevision]: the single bounded pending fact for the CURRENT generation,
    //    merged by max (client design §3);
    //  - [sentRevisionWatermark]: only writes that reached the current socket confirm
    //    here; sends are strictly above it (no regression);
    //  - [terminalReason]: set by the exhaustion observer; distinguishes the no-retry
    //    EXHAUSTED terminal from RETRYING.
    private var attempt: ConnAttempt? = null
    private var connectedGeneration: Long? = null
    private var pendingRevision: Long? = null
    private var recordedRevision: Long = Long.MIN_VALUE
    private var baselineRecorded = false
    private var sentRevisionWatermark: Long = -1L
    private var terminalReason: String? = null
    private var observersInstalled = false
    private var runJobRef: Job? = null
    private val revisionWakeups = Channel<Unit>(Channel.UNLIMITED)

    /** Per-connection-attempt handles for the outbox sender (fenced by active/generation re-checks). */
    private class ConnAttempt(
        val conn: HubConnection,
        val ended: CompletableDeferred<Throwable?>,
        val snapshotWritten: CompletableDeferred<Unit>,
    )

    fun start() {
        config.validate()
        require(Regex("[0-9a-f]{32}").matches(instance))
        installObserversOnce()
        synchronized(lock) {
            check(running == null) { "already started" }
            mutableState.value = HubConnectionState(HubConnectionPhase.CONNECTING)
            running = scope.launch(start = CoroutineStart.LAZY) {
                val runJob = currentCoroutineContext().job
                synchronized(lock) { runJobRef = runJob }
                // Outbox sender (R009-BF005): single serializer draining the bounded pending
                // fact; cancelled with runJob on stop/terminal, so late commits only record.
                launch { for (wake in revisionWakeups) drainOutboxOnce() }
                val inFlight = AtomicInteger(0)
                fun publish(state: HubConnectionState) = synchronized(lock) {
                    if (runJob.isActive) mutableState.value = state
                }
                while (isActive) {
                    // A terminal (exhaustion) set while retrying/backing off never dials again.
                    val presetTerminal = synchronized(lock) { terminalReason }
                    if (presetTerminal == "registry_revision_exhausted") {
                        publish(HubConnectionState(HubConnectionPhase.EXHAUSTED, error = "registry_revision_exhausted"))
                        break
                    }
                    val ended = CompletableDeferred<Throwable?>()
                    val opened = CompletableDeferred<HubConnection>()
                    val messages = Channel<Pair<HubConnection, String>>(64)
                    var connection: HubConnection? = null
                    val requestJobs = SupervisorJob(runJob)
                    val subscriptionJobs = SupervisorJob(requestJobs)
                    val subscriptions = ConcurrentHashMap<String, Job>()
                    val snapshotWritten = CompletableDeferred<Unit>()
                    fun publishEnded(error: Throwable?): Boolean {
                        val terminal = synchronized(lock) { terminalReason }
                        if (terminal == "registry_revision_exhausted") {
                            publish(HubConnectionState(HubConnectionPhase.EXHAUSTED, error = "registry_revision_exhausted"))
                            return true
                        }
                        // v2 version rejection (appendix I.1 "v2 App + v1 Hub"): the recorded
                        // close reason being the contract-level protocol_incompatible marker
                        // is the only 1008-family member that stops retrying. The marker is
                        // checked regardless of how the cycle surfaced the end (clean close
                        // or the manufactured pre-welcome "connection_closed").
                        if (protocolVersion == 2 && connection?.closeReason() == "protocol_incompatible") {
                            publish(HubConnectionState(HubConnectionPhase.INCOMPATIBLE, error = "protocol_incompatible"))
                            return true
                        }
                        publish(HubConnectionState(HubConnectionPhase.RETRYING, error?.message ?: "connection_closed"))
                        return false
                    }
                    try {
                        connection = dialer.connect(config.url, { opened.complete(it) }, { _, error -> synchronized(lock) { ended.complete(error) } },
                            { source, text -> if (messages.trySend(source to text).isFailure) ended.complete(IllegalStateException("unexpected_frame")) })
                        synchronized(lock) { active = connection; attempt = connection?.let { ConnAttempt(it, ended, snapshotWritten) } }
                        val socket = select<HubConnection?> {
                            opened.onAwait { it }
                            ended.onAwait { null }
                        }
                        if (socket != null && socket === connection && isActive) {
                            val hello = JSONObject().put("type", "hello").put("hubProtocol", protocolVersion)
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
                                data["type"] == "welcome" && data["hubProtocol"] == protocolVersion.toLong() &&
                                data["instanceId"] == instance) { "invalid_welcome" }
                            val generation = data["generation"]
                            require(generation is Long && generation > 0) { "invalid_welcome" }
                            publish(HubConnectionState(HubConnectionPhase.CONNECTED, generation = generation))
                            // Fresh generation: the old generation's pending fact is dropped
                            // (client design §5) — the hub's post-welcome snapshot (BF012)
                            // re-baselines everything committed so far; later commits re-arm
                            // the outbox via the observer.
                            synchronized(lock) {
                                connectedGeneration = generation
                                pendingRevision = null
                            }
                            while (!ended.isCompleted && isActive) {
                                val incoming = select<Pair<HubConnection,String>?> {
                                    messages.onReceive { it }
                                    ended.onAwait { null }
                                } ?: break
                                require(incoming.first === connection) { "invalid_connection" }
                                val frame = HubJson.parse(incoming.second)
                                require(frame["hubProtocol"] == protocolVersion.toLong() && frame["instanceId"] == instance && frame["generation"] == generation) { "invalid_identity" }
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
                                        if (job != null) sendResponse(mapOf("type" to "subscriptionEnd","hubProtocol" to protocolVersion,"instanceId" to instance,"generation" to generation,"subscriptionId" to sid,"reason" to "cancelled"))
                                    } else {
                                        val types=frame["eventTypes"]
                                        require(types is List<*> && types.all { it is String } && !subscriptions.containsKey(sid)) { "invalid_frame" }
                                        val subscription=targetPlane.subscribeHubEvents(eventTypes=types.filterIsInstance<String>().toSet())
                                        val job = CoroutineScope(subscriptionJobs + dispatcher).launch(start=CoroutineStart.LAZY) {
                                            try {
                                                subscription.events.collect { event ->
                                                    if (subscription.isOverflowed) throw HubEventOverflow()
                                                    sendResponse(mapOf("type" to "event","hubProtocol" to protocolVersion,"instanceId" to instance,"generation" to generation,"subscriptionId" to sid,"payload" to event.toJson()))
                                                }
                                                if (subscription.isOverflowed) throw HubEventOverflow()
                                            } catch (_: HubEventOverflow) {
                                                sendResponse(mapOf("type" to "subscriptionEnd","hubProtocol" to protocolVersion,"instanceId" to instance,"generation" to generation,"subscriptionId" to sid,"reason" to "subscription_overflow"))
                                            }
                                        }
                                        subscriptions[sid] = job
                                        // Completion also runs if cancellation precedes the first collector instruction.
                                        job.invokeOnCompletion {
                                            subscription.close()
                                            subscriptions.remove(sid, job)
                                        }
                                        if (sendResponse(mapOf("type" to "subscribed","hubProtocol" to protocolVersion,"instanceId" to instance,"generation" to generation,"subscriptionId" to sid))) job.start()
                                        else job.cancel()
                                    }
                                    continue
                                }
                                val expected=if (type == "snapshot") common else common+setOf("method","segments","headers","body")
                                require(frame.keys == expected && frame["requestId"] is String && (frame["requestId"] as String).isNotEmpty()) { "invalid_frame" }
                                val id=frame["requestId"] as String
                                if (type == "snapshot") {
                                    val response=mapOf("type" to "snapshotResult","hubProtocol" to protocolVersion,"instanceId" to instance,"generation" to generation,"requestId" to id)+targetPlane.capabilitySnapshot()
                                    // The snapshot response never clears the pending signal (client
                                    // design §5); it only opens this generation's ordering gate so
                                    // new-generation signals follow the first snapshotResult.
                                    if (sendResponse(response)) {
                                        synchronized(lock) { if (attempt?.conn === connection) attempt?.snapshotWritten?.complete(Unit) }
                                    }
                                } else {
                                    val method=frame["method"]; val parts=frame["segments"]; val headers=frame["headers"]; val body=frame["body"]
                                    require(method in listOf("GET","POST") && parts is List<*> && parts.all { it is String } && headers is Map<*,*> && headers.all { it.key is String && it.value is String }) { "invalid_frame" }
                                    if (method == "POST" && body !is Map<*,*>) {
                                        sendResponse(mapOf("type" to "response","hubProtocol" to protocolVersion,"instanceId" to instance,"generation" to generation,"requestId" to id,"status" to 400,"body" to mapOf("ok" to false,"code" to "invalid_request","message" to "Request body must be a JSON object.")))
                                        continue
                                    }
                                    @Suppress("UNCHECKED_CAST") val req=RouteRequest(method as String, parts as List<String>, (if (method == "GET" || body == null) emptyMap<String,Any?>() else body) as Map<String,Any?>, headers=headers as Map<String,String>)
                                    if (inFlight.incrementAndGet() > 64) { inFlight.decrementAndGet(); throw IllegalStateException("busy") }
                                    CoroutineScope(requestJobs + dispatcher).launch {
                                        val result=targetPlane.dispatchHub(req)
                                        val status=when(result) { is RouteResult.Ok -> result.status; is RouteResult.Error -> result.statusCode }
                                        val responseBody=when(result) { is RouteResult.Ok -> result.body; is RouteResult.Error -> mapOf("ok" to false,"code" to result.code,"message" to result.message) }
                                        val response=mapOf("type" to "response","hubProtocol" to protocolVersion,"instanceId" to instance,"generation" to generation,"requestId" to id,"status" to status,"body" to responseBody)
                                        sendResponse(response)
                                    }.invokeOnCompletion { inFlight.decrementAndGet() }
                                }
                            }
                            if (publishEnded(ended.await())) break
                        } else if (socket == null && isActive) {
                            if (publishEnded(ended.await())) break
                        }
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (error: Exception) {
                        if (publishEnded(error)) break
                    } finally {
                        synchronized(lock) {
                            if (active === connection) active = null
                            val ctx = attempt
                            if (ctx != null && ctx.conn === connection) {
                                ctx.snapshotWritten.complete(Unit) // never leave the sender parked on a dead attempt
                                attempt = null
                                connectedGeneration = null
                            }
                        }
                        requestJobs.cancel()
                        messages.close()
                        connection?.close()
                        // A retiring handler keeps its lease and its slot under runJob until it finishes.
                        // Its response stays fenced to this socket; only collectors must drain before redial.
                        withContext(NonCancellable) { subscriptionJobs.join() }
                    }
                    delay(retryMillis)
                }
                synchronized(lock) { runJobRef = null }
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

    /**
     * Installs the BF003 observers exactly once per client (BF003 evidence: no uninstall
     * API exists — installation is a one-time setup action; a stop()/start() re-entry on
     * the same client must not install a second listener pair). Lock discipline: the
     * registry calls these callbacks INSIDE its own lock, so the bodies only take this
     * client's [lock] (plane-lock → client-lock, never the reverse) and never suspend,
     * block, throw or wait on the registry lock.
     */
    private fun installObserversOnce() {
        val target = plane ?: return
        synchronized(lock) {
            if (observersInstalled) return
            observersInstalled = true
        }
        target.observeCommittedRevision { revision ->
            synchronized(lock) {
                if (!baselineRecorded) {
                    // Install-time baseline: recorded for comparison only — installation
                    // itself never sends a capabilitiesChanged (client design §5).
                    baselineRecorded = true
                    recordedRevision = revision
                } else if (revision > recordedRevision) {
                    recordedRevision = revision
                    if (protocolVersion == 2) {
                        // Bounded outbox: merge by max — a superseded signal is never sent.
                        pendingRevision = maxOf(pendingRevision ?: Long.MIN_VALUE, revision)
                        revisionWakeups.trySend(Unit)
                    }
                }
            }
        }
        target.observeRevisionExhausted {
            // Close the ACTUAL current socket (resolved through the live attempt reference
            // at signal time, not a cached one) and enter the no-retry terminal.
            val current = synchronized(lock) {
                terminalReason = "registry_revision_exhausted"
                attempt
            }
            current?.ended?.complete(IllegalStateException("registry_revision_exhausted"))
            current?.conn?.close()
        }
    }

    /** One wakeup: drain the pending fact (and any revision merged in during the send). */
    private suspend fun drainOutboxOnce() {
        while (true) {
            val snapshot = synchronized(lock) {
                val generation = connectedGeneration ?: return
                val revision = pendingRevision ?: return
                val gate = attempt?.snapshotWritten ?: return
                Triple(generation, revision, gate)
            }
            snapshot.third.await()
            if (!sendRevision(snapshot.first, snapshot.second)) return
        }
    }

    /**
     * Sends one `capabilitiesChanged` signal frame (appendix I.2, exactly five fields) for
     * [generation] on the current connection. Fence discipline mirrors [sendResponse]:
     * active-connection + generation + runJob re-checks around the write, so an
     * old-socket/old-generation call never writes the new socket and never confirms a
     * watermark. Only a successful write confirms; a write failure closes the connection
     * (recovery rides the reconnect snapshot — DEC-R009-01/03), never a silent loss or an
     * endless single-frame retry.
     */
    suspend fun sendRevision(generation: Long, revision: Long): Boolean {
        // v1 mode has no capabilitiesChanged send face at all (appendix H frame table);
        // BF013 flipped the default to v2 — still never an implicit per-call choice.
        if (protocolVersion != 2) return false
        val target = synchronized(lock) { attempt?.takeIf { connectedGeneration == generation } } ?: return false
        val payload = JSONObject()
            .put("type", "capabilitiesChanged").put("hubProtocol", protocolVersion)
            .put("instanceId", instance).put("generation", generation)
            .put("registryRevision", revision).toString()
        val written = synchronized(lock) {
            if (revision <= sentRevisionWatermark) return false
            val job = runJobRef
            if (active !== target.conn || target.ended.isCompleted || job == null || !job.isActive || terminalReason != null) return false
            try {
                if (payload.toByteArray(Charsets.UTF_8).size > 1024 * 1024 || !target.conn.send(payload)) {
                    target.ended.complete(IllegalStateException("capabilities_changed_send_failed"))
                    return false
                }
                true
            } catch (error: Exception) {
                target.ended.complete(IllegalStateException("capabilities_changed_send_failed", error))
                return false
            }
        }
        if (written) synchronized(lock) {
            // Confirm only if the socket/generation still match — a late confirmation from
            // an old socket must not touch the new generation's watermark.
            if (active === target.conn && connectedGeneration == generation && !target.ended.isCompleted && terminalReason == null) {
                sentRevisionWatermark = maxOf(sentRevisionWatermark, revision)
                if (pendingRevision == revision) pendingRevision = null
            }
        }
        return written
    }
}
