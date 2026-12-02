package com.debugplane.debug_control_plane_acceptance_example

import android.content.Context
import android.os.Handler
import android.os.Looper
import com.pantas.debug.controlplane.Capability
import com.pantas.debug.controlplane.CapabilityScope
import com.pantas.debug.controlplane.Command
import com.pantas.debug.controlplane.ControlPlane
import com.pantas.debug.controlplane.DebugEvent
import com.pantas.debug.controlplane.HubClient
import com.pantas.debug.controlplane.HubConfig
import com.pantas.debug.controlplane.HttpSseTransport
import com.pantas.debug.controlplane.Resource
import com.pantas.debug.controlplane.RouteContext
import com.pantas.debug.controlplane.RouteRequest
import com.pantas.debug.controlplane.RouteResult
import com.pantas.debug.controlplane.flutter.DebugControlPlaneFlutterPlugin
import com.pantas.debug.controlplane.flutter.PlaneCarrier
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import io.flutter.plugin.common.StandardMethodCodec
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.io.BufferedOutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.nio.ByteBuffer
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

/**
 * R008-BF025 debug-only double-engine instrumentation host.
 *
 * Same-process fixture exercising the BF028 shared-plane lifecycle over two
 * REAL [FlutterEngine]s (no Dart entrypoint executed — the engines exist for
 * the real plugin attachment, engine-epoch allocation and per-engine
 * MethodChannel routing; capability handlers for hub registrations
 * reverse-invoke Dart, which is out of scope here and owned by the hub-side
 * flows of BF016).
 *
 * Ownership model (architecture.md: the shared plane owner is independent of
 * any single engine — this host plays the FF002-2 carrier/service role):
 *  - The host mounts the shared [ControlPlane] and owns the one [HubClient]
 *    connection via [PlaneCarrier.mountServiceHub]; engine leases JOIN that
 *    connection with an identical config (service-owned plane semantics).
 *  - Engine detach = `engine.getPlugins().remove(pluginClass)` — the real
 *    [DebugControlPlaneFlutterPlugin.onDetachedFromEngine] path (reference
 *    decrement, closing barrier, never stops the service-owned connection).
 *  - Confirmation barrier: [DebugControlPlaneFlutterPlugin.confirmEngineTerminated]
 *    is the trusted-host callback that completes the release of the last
 *    reference with unconfirmed handlers.
 *
 * Test control plane: a REAL [MethodChannel] (example-private name, debug
 * source set only — never shipped in release builds) whose handler is
 * registered on engine A's messenger. The androidTest side injects frames
 * through the real [DartMessenger] dispatch pipeline
 * ([DartMessenger.handleMessageFromDart] — the same entry FlutterJNI uses for
 * Dart→platform messages), so calls traverse the real StandardMethodCodec
 * round-trip and the platform task queue. Physical replies terminate in the
 * (absent) Dart isolate, so completions are bridged through a future keyed by
 * the injected reply id (`replyId` rides along in the args). The DartMessenger
 * instance is reached via reflection because `DartExecutor` only exposes the
 * wrapper — debug fixture, embedding-stable field.
 *
 * Plugin-protocol invocations from the host use the REAL handler entry
 * (`plugin.onMethodCall`) with a full codec round-trip
 * (encode → decode → [MethodCall]); the BF012/BF028 lock, ledger and lease
 * semantics are therefore the production code paths, exactly as reached by a
 * Dart caller.
 */
object TwoEngineTestHost {

    /** Example-private control channel (never the plugin protocol namespace). */
    const val CONTROL_CHANNEL =
        "debug_control_plane_acceptance_example/two_engine_control"

    private const val TAG = "TwoEngineTestHost"

    private val mainHandler = Handler(Looper.getMainLooper())

    private val engines = LinkedHashMap<String, FlutterEngine>()
    private val plugins = LinkedHashMap<String, DebugControlPlaneFlutterPlugin>()
    private val engineEpochs = LinkedHashMap<String, Long>()
    private var appContext: Context? = null

    // Host-owned shared plane (service/carrier role, BF028 semantics).
    private var hostScope: CoroutineScope? = null
    private var hostPlane: ControlPlane? = null
    private var hostClient: HubClient? = null
    private var hostConfig: HubConfig? = null

    // Control-plane plumbing.
    private var controlChannel: MethodChannel? = null
    private val pendingReplies = ConcurrentHashMap<Int, CompletableFuture<Map<String, Any?>>>()
    private val nextReplyId = AtomicInteger(1)

    // Host page capability (the dispatchable handler on the shared plane).
    private var hostCap: HostPageCapability? = null
    private var hangGate: CompletableDeferred<Unit>? = null
    private val collectedEvents = mutableListOf<Map<String, Any?>>()
    private var eventsJob: kotlinx.coroutines.Job? = null
    private var lastDispatch: Map<String, Any?>? = null
    private val hostEvents = MutableSharedFlow<DebugEvent>(extraBufferCapacity = 64)

    // R009-BF009 coordinator control plane: a loopback-only TCP server that
    // exposes the SAME control vocabulary the androidTest uses, so the
    // host-side Python coordinator can drive the A-stop / B-commit timing
    // (the 3s list_changed bound needs a coordinator-anchored event start).
    // Debug source set only, never shipped in release builds; the port is
    // chosen by the coordinator and passed in as an instrumentation arg
    // (no stdout dependency for the port exposure).
    private var controlServer: ServerSocket? = null
    @Volatile private var controlStopped = false
    private val engineStartInfo = LinkedHashMap<String, Pair<Long, String>>()
    private var coordinatorLatch: CountDownLatch? = null
    @Volatile private var coordinatorPayload: Map<String, Any?>? = null

    // -------------------------------------------------------------------------
    // Lifecycle
    // -------------------------------------------------------------------------

    /** Must run on the main thread (FlutterEngine construction requirement). */
    @Synchronized
    fun ensureStarted(context: Context) {
        if (engines.isNotEmpty()) return
        appContext = context.applicationContext
        newEngineInternal(appContext!!, "A")
        newEngineInternal(appContext!!, "B")
        val messenger = engines.getValue("A").dartExecutor.binaryMessenger
        controlChannel = MethodChannel(messenger, CONTROL_CHANNEL)
        controlChannel?.setMethodCallHandler(::onControlCall)
    }

    private fun newEngineInternal(context: Context, tag: String) {
        // No automatic plugin registration (4-arg ctor: waitForRestorationData
        // = false, automaticallyRegisterPlugins = false): the host registers
        // (and holds a reference to) the plugin instance per engine, mirroring
        // what the generated registrant does for a running app — and keeping
        // exactly one plugin instance per engine.
        val engine = FlutterEngine(context, null, false, false)
        val plugin = DebugControlPlaneFlutterPlugin()
        engine.getPlugins().add(plugin)
        engines[tag] = engine
        plugins[tag] = plugin
        engineEpochs[tag] = describeEpoch(plugin)
    }

    private fun describeEpoch(plugin: DebugControlPlaneFlutterPlugin): Long =
        callPlugin(plugin, "engine.describe", emptyMap())["value"]
            .let { it as? Map<*, *> }
            ?.get("engineEpoch") as? Long
            ?: error("engine.describe did not return an epoch")

    private fun pluginOf(tag: String): DebugControlPlaneFlutterPlugin =
        plugins[tag] ?: error("unknown engine tag: $tag")

    // -------------------------------------------------------------------------
    // androidTest → host control transport (real MethodChannel pipeline)
    // -------------------------------------------------------------------------

    /**
     * Invoke a control op over the real channel pipeline: encode with
     * [StandardMethodCodec], inject through the DartMessenger's
     * `handleMessageFromDart` (the Dart→platform entry the JNI uses — the
     * class is package-private in the embedding, hence full reflection),
     * await the completion bridged by reply id.
     */
    fun call(method: String, args: Map<String, Any?> = emptyMap()): Map<String, Any?> {
        val engine = engines.getValue("A")
        val replyId = nextReplyId.getAndIncrement()
        val future = CompletableFuture<Map<String, Any?>>()
        pendingReplies[replyId] = future
        val buffer = StandardMethodCodec.INSTANCE
            .encodeMethodCall(MethodCall(method, mapOf("replyId" to replyId) + args))
        // encodeMethodCall returns a WRITE-mode buffer (position == limit);
        // the messenger hands the buffer to the channel handler at its
        // current position, so flip to read mode exactly like the JNI
        // delivery would.
        buffer.flip()
        mainHandler.post {
            try {
                injectFrame(engine, CONTROL_CHANNEL, buffer, replyId)
            } catch (t: Throwable) {
                pendingReplies.remove(replyId)?.complete(
                    mapOf("ok" to false, "code" to "inject_failed", "message" to "${t.message}"))
            }
        }
        return future.get(45, TimeUnit.SECONDS)
    }

    /** Reflectively deliver a Dart→platform frame through the real messenger. */
    private fun injectFrame(engine: FlutterEngine, channel: String, buffer: ByteBuffer, replyId: Int) {
        val executor = engine.dartExecutor
        val field = executor.javaClass.getDeclaredField("dartMessenger")
        field.isAccessible = true
        val dartMessenger = field.get(executor)
        val method = dartMessenger.javaClass.getMethod(
            "handleMessageFromDart",
            String::class.java,
            ByteBuffer::class.java,
            Int::class.javaPrimitiveType,
            Long::class.javaPrimitiveType,
        )
        method.invoke(dartMessenger, channel, buffer, replyId, 0L)
    }

    // -------------------------------------------------------------------------
    // Host control handler (runs on the platform task queue / main thread)
    // -------------------------------------------------------------------------

    private fun onControlCall(call: MethodCall, result: MethodChannel.Result) {
        val replyId = (call.argument<Int>("replyId")) ?: run {
            result.error("invalid_request", "missing replyId", null)
            return
        }

        fun done(value: Map<String, Any?>) {
            // The physical reply terminates in the absent Dart isolate; still
            // submit it through the real Result so the handler contract holds.
            mainHandler.post { runCatching { result.success(null) } }
            pendingReplies.remove(replyId)?.complete(value)
        }

        fun fail(t: Throwable) {
            android.util.Log.e(TAG, "control op ${call.method} failed", t)
            done(mapOf("ok" to false, "code" to (t.message ?: "host_error")))
        }

        try {
            when (call.method) {
                "ping" -> done(mapOf("ok" to true, "engines" to engines.keys.toList()))

                "newEngine" -> {
                    val tag = call.argument<String>("tag") ?: error("missing tag")
                    if (engines.containsKey(tag)) error("engine tag exists: $tag")
                    // Already on the platform (main) thread — synchronous.
                    newEngineInternal(appContext ?: error("host not started"), tag)
                    done(mapOf("ok" to true, "engineEpoch" to engineEpochs.getValue(tag)))
                }

                "describe" -> done(callPlugin(pluginOf(tag(call)), "engine.describe", emptyMap()))

                "start" -> {
                    val config = configOf(call)
                    ensureServiceHub(config)
                    // Same shape as a first Dart-side startHub: no epoch on
                    // the wire (the engine attach already owns the epoch).
                    val reply = callPlugin(pluginOf(tag(call)), "plane.startHub", mapOf(
                        "hubUrl" to config.url,
                        "deviceId" to config.deviceId,
                        "deviceName" to config.deviceName,
                        "appId" to config.appId,
                        "appName" to config.appName,
                    ))
                    // R009-BF009: remember the engine's start identity so the
                    // coordinator can drive stopHub/hubState with the real
                    // epoch/operationId pair without a second status face.
                    (reply["value"] as? Map<*, *>)?.let { value ->
                        val startedEpoch = (value["engineEpoch"] as? Number)?.toLong()
                        val startedOp = value["operationId"] as? String
                        if (startedEpoch != null && startedOp != null) {
                            engineStartInfo[tag(call)] = startedEpoch to startedOp
                        }
                    }
                    done(reply)
                }

                "startInfo" -> {
                    val info = engineStartInfo[tag(call)]
                        ?: error("engine ${tag(call)} has no recorded start")
                    done(mapOf("ok" to true, "value" to mapOf(
                        "engineEpoch" to info.first,
                        "operationId" to info.second)))
                }

                "coordinatorDone" -> {
                    // Releases the androidTest's bounded wait; the payload
                    // carries what the coordinator committed (e.g. newCapId)
                    // so the device-side oracle can verify it natively.
                    coordinatorPayload = argsOf(call)
                    coordinatorLatch?.countDown()
                    done(mapOf("ok" to true, "released" to true))
                }

                "hubState" -> done(callPlugin(pluginOf(tag(call)), "plane.hubState", argsOf(call)))

                "stopHub" -> done(callPlugin(pluginOf(tag(call)), "plane.stopHub", argsOf(call)))

                "register" -> {
                    val args = argsOf(call)
                    val epoch = (args["engineEpoch"] as? Number)?.toLong()
                        ?: error("engineEpoch required")
                    val regId = args["registrationId"] as? String ?: error("registrationId required")
                    val capId = args["capId"] as? String ?: error("capId required")
                    val pageId = args["pageId"] as? String ?: error("pageId required")
                    val token = args["eventToken"] as? String ?: regId
                    val payload = mapOf(
                        "capId" to capId,
                        "scope" to "page",
                        "pageId" to pageId,
                        "resources" to listOf(mapOf("method" to "GET", "path" to listOf("pages", pageId))),
                        "commands" to listOf(mapOf("method" to "POST", "path" to listOf("pages", pageId))),
                        "engineEpoch" to epoch,
                        "registrationId" to regId,
                        "eventToken" to token,
                    )
                    if (args["unconfirmed"] == true) {
                        // Committed-but-unconfirmed (R1): fire the real
                        // plugin call but never observe the reply future —
                        // the native commit completes while the "caller"
                        // stays indeterminate.
                        callPluginAsync(pluginOf(tag(call)), "capability.register", payload)
                        done(mapOf("ok" to true, "dispatched" to true, "unconfirmed" to true))
                    } else {
                        done(callPlugin(pluginOf(tag(call)), "capability.register", payload))
                    }
                }

                "emit" -> {
                    val args = argsOf(call)
                    val epoch = (args["engineEpoch"] as? Number)?.toLong() ?: error("engineEpoch required")
                    val regId = args["registrationId"] as? String ?: error("registrationId required")
                    val token = args["eventToken"] as? String ?: regId
                    val capId = args["capId"] as? String ?: error("capId required")
                    val pageId = args["pageId"] as? String ?: error("pageId required")
                    val type = args["type"] as? String ?: "two_engine_event"
                    done(callPlugin(pluginOf(tag(call)), "events.emit", mapOf(
                        "capId" to capId,
                        "event" to mapOf("type" to type, "payload" to mapOf("engine" to tag(call))),
                        "scope" to "page",
                        "pageId" to pageId,
                        "registrationId" to regId,
                        "eventToken" to token,
                        "engineEpoch" to epoch,
                    )))
                }

                "registerHostCap" -> {
                    val plane = hostPlane ?: error("service hub not mounted")
                    val capId = call.argument<String>("capId") ?: error("capId required")
                    val pageId = call.argument<String>("pageId") ?: error("pageId required")
                    if (hostCap != null) error("host capability already registered")
                    val cap = HostPageCapability(capId, pageId)
                    cap.selfCloseOnInvoke = call.argument<Boolean>("selfClose") == true
                    plane.register(cap)
                    hostCap = cap
                    done(mapOf("ok" to true, "value" to plane.capabilitySnapshot()))
                }

                "releaseHostCap" -> {
                    val plane = hostPlane ?: error("service hub not mounted")
                    val cap = hostCap ?: error("no host capability registered")
                    val scope = hostScope ?: error("host scope missing")
                    scope.launch {
                        try {
                            // Outside any invocation context: the handler has
                            // terminated, the outer closeAwait must complete.
                            val closeId = plane.closeBegin(CapabilityScope.page(cap.pageId), cap.capId)
                            plane.closeAwait(closeId)
                            hostCap = null
                            done(mapOf("ok" to true, "value" to plane.capabilitySnapshot()))
                        } catch (t: Throwable) {
                            fail(t)
                        }
                    }
                }

                "dispatch" -> {
                    val plane = hostPlane ?: error("service hub not mounted")
                    val method = call.argument<String>("method") ?: "POST"
                    val segments = call.argument<List<String>>("segments") ?: error("segments required")
                    @Suppress("UNCHECKED_CAST")
                    val body = (call.argument<Map<String, Any?>>("body")) ?: emptyMap()
                    val hang = call.argument<Boolean>("hang") == true
                    if (call.argument<Boolean>("selfClose") == true && hostCap != null) {
                        hostCap?.selfCloseOnInvoke = true
                    }
                    val scope = hostScope ?: error("host scope missing")
                    scope.launch {
                        try {
                            val res = plane.dispatchHub(RouteRequest(method, segments, body))
                            val payload: Map<String, Any?> = when (res) {
                                is RouteResult.Ok -> mapOf("statusCode" to res.status, "body" to res.body)
                                is RouteResult.Error -> mapOf(
                                    "statusCode" to res.statusCode, "code" to res.code, "message" to res.message)
                            }
                            lastDispatch = mapOf("ok" to true, "result" to payload,
                                "selfCloseReentrant" to (hostCap?.lastSelfCloseReentrant == true))
                            if (!hang) done(lastDispatch!!)
                        } catch (t: Throwable) {
                            lastDispatch = mapOf("ok" to false, "code" to (t.message ?: "dispatch_failed"))
                            if (!hang) done(lastDispatch!!)
                        }
                    }
                    if (hang) done(mapOf("ok" to true, "dispatched" to true, "hanging" to true))
                }

                "dispatchResult" -> done(mapOf("ok" to true, "value" to lastDispatch))

                "awaitSelfClose" -> {
                    // Outside any invocation context: reuses the closeId the
                    // handler itself began (core semantics: closeBegin inside
                    // the invocation removed the registration; the reentrant
                    // closeAwait threw scope_close_reentrant; once the handler
                    // terminated the drain completes and this outer await on
                    // the SAME closeId returns).
                    val cap = hostCap ?: error("no host capability registered")
                    val closeId = cap.lastSelfCloseId ?: error("no self-close was begun")
                    val plane = hostPlane ?: error("service hub not mounted")
                    val scope = hostScope ?: error("host scope missing")
                    scope.launch {
                        try {
                            plane.closeAwait(closeId)
                            hostCap = null
                            done(mapOf("ok" to true, "value" to plane.capabilitySnapshot()))
                        } catch (t: Throwable) {
                            fail(t)
                        }
                    }
                }

                "hang" -> {
                    if (hangGate != null) error("already hanging")
                    hangGate = CompletableDeferred()
                    done(mapOf("ok" to true, "hanging" to true))
                }

                "releaseHang" -> {
                    hangGate?.complete(Unit)
                    hangGate = null
                    done(mapOf("ok" to true, "released" to true))
                }

                "detach" -> {
                    val engineTag = tag(call)
                    val engine = engines.getValue(engineTag)
                    // Real onDetachedFromEngine path via the connection
                    // registry (class-keyed remove locates the instance the
                    // host added); the engine (and its messenger) stays alive.
                    engine.getPlugins().remove(DebugControlPlaneFlutterPlugin::class.java)
                    done(mapOf("ok" to true, "engine" to engineTag, "detached" to true))
                }

                "confirmTerminated" -> {
                    val engineTag = tag(call)
                    val epoch = (call.argument<Number>("engineEpoch"))?.toLong()
                        ?: error("engineEpoch required")
                    pluginOf(engineTag).confirmEngineTerminated(epoch)
                    done(mapOf("ok" to true, "engine" to engineTag, "confirmed" to epoch))
                }

                "snapshot" -> {
                    val plane = hostPlane
                        ?: PlaneCarrier.plane
                        ?: error("no plane mounted")
                    done(mapOf("ok" to true, "value" to plane.capabilitySnapshot()))
                }

                "events" -> {
                    val snapshot: List<Map<String, Any?>>
                    synchronized(collectedEvents) { snapshot = collectedEvents.toList() }
                    done(mapOf("ok" to true, "value" to mapOf(
                        "count" to snapshot.size, "events" to snapshot)))
                }

                "teardown" -> {
                    done(mapOf("ok" to true, "tearingDown" to true))
                    // Defer destruction so the reply Future completes first
                    // (the control channel lives on engine A's messenger).
                    mainHandler.postDelayed({ runCatching { teardownInternal() } }, 150)
                }

                else -> done(mapOf("ok" to false, "code" to "unknown_op"))
            }
        } catch (t: Throwable) {
            fail(t)
        }
    }

    private fun tag(call: MethodCall): String =
        call.argument<String>("engine") ?: error("engine tag required")

    private fun argsOf(call: MethodCall): Map<String, Any?> =
        (call.arguments as? Map<*, *>)?.entries?.associate { it.key.toString() to it.value }
            ?: emptyMap()

    // -------------------------------------------------------------------------
    // R009-BF009 coordinator control plane (loopback TCP, same-id POST)
    // -------------------------------------------------------------------------

    /**
     * Starts the coordinator control server on the loopback interface.
     *
     * The port is chosen by the host-side coordinator and passed in as an
     * instrumentation arg; 0 binds an ephemeral port (returned). Requests are
     * one POST per connection with a JSON body `{"id", "op", "args"}` and are
     * dispatched through the SAME [call] pipeline the androidTest uses (the
     * real MethodChannel injection path), replying `{"id", "result"}` or
     * `{"id", "error"}` — the BF024 control protocol shape, so the Python
     * coordinator reuses its `_control_sync` form verbatim.
     */
    @Synchronized
    fun startControlServer(port: Int): Int {
        if (controlServer != null) error("control server already started")
        val server = ServerSocket(port, 8, InetAddress.getLoopbackAddress())
        controlStopped = false
        coordinatorLatch = CountDownLatch(1)
        coordinatorPayload = null
        val thread = Thread({ serveControlLoop(server) }, "TwoEngineControlServer")
        thread.isDaemon = true
        thread.start()
        controlServer = server
        return server.localPort
    }

    /** Blocks the instrumentation thread for the coordinator window (bounded). */
    fun awaitCoordinator(timeoutSeconds: Int): Map<String, Any?>? {
        val latch = coordinatorLatch ?: error("control server not started")
        if (!latch.await(timeoutSeconds.toLong(), TimeUnit.SECONDS)) return null
        return coordinatorPayload
    }

    private fun serveControlLoop(server: ServerSocket) {
        while (!controlStopped) {
            // Blocking accept: teardown closes the socket, which is the only
            // way out of the loop (no soTimeout is set on the server socket).
            val client = try {
                server.accept()
            } catch (closed: Exception) {
                break // server closed by teardown
            }
            Thread({ runCatching { serveControlClient(client) } }, "TwoEngineControlConn")
                .apply { isDaemon = true }
                .start()
        }
    }

    private fun serveControlClient(socket: Socket) {
        socket.use { client ->
            client.soTimeout = 70_000 // above the 45s control-future bound
            val body = readHttpPostBody(client) ?: run {
                writeControlReply(client, null, "bad_request")
                return
            }
            val frame = try {
                JSONObject(body)
            } catch (parse: Exception) {
                writeControlReply(client, null, "bad_json")
                return
            }
            val replyId = frame.optString("id")
            val op = frame.optString("op")
            val args = jsonToMap(frame.optJSONObject("args"))
            val reply = try {
                call(op, args)
            } catch (failure: Throwable) {
                writeControlReply(client, replyId, failure.message ?: "control_failed")
                return
            }
            if (reply["ok"] == true) {
                writeControlReply(client, replyId, null, reply)
            } else {
                val code = reply["code"] ?: "op_failed"
                val message = reply["message"]
                writeControlReply(
                    client, replyId,
                    "$code${if (message != null) ": $message" else ""}")
            }
        }
    }

    /** Reads one Content-Length-bounded POST body from the socket (UTF-8). */
    private fun readHttpPostBody(client: Socket): String? {
        val raw = client.getInputStream()
        val header = ByteArray(8192)
        var headerLen = 0
        var headerEnd = -1
        while (headerEnd < 0) {
            if (headerLen >= header.size) return null
            val n = raw.read(header, headerLen, header.size - headerLen)
            if (n < 0) return null
            headerLen += n
            headerEnd = indexOfHeaderEnd(header, headerLen)
        }
        val headerText = String(header, 0, headerEnd, Charsets.UTF_8)
        var contentLength = -1
        for (line in headerText.split("\r\n")) {
            val colon = line.indexOf(':')
            if (colon > 0 && line.substring(0, colon).trim().equals("Content-Length", ignoreCase = true)) {
                contentLength = line.substring(colon + 1).trim().toIntOrNull() ?: -1
            }
        }
        if (contentLength < 0 || contentLength > 1 shl 20) return null
        val alreadyRead = headerLen - (headerEnd + 4)
        val body = ByteArray(contentLength)
        System.arraycopy(header, headerEnd + 4, body, 0, alreadyRead.coerceAtMost(contentLength))
        var read = alreadyRead.coerceAtMost(contentLength)
        while (read < contentLength) {
            val n = raw.read(body, read, contentLength - read)
            if (n < 0) return null
            read += n
        }
        return String(body, Charsets.UTF_8)
    }

    private fun indexOfHeaderEnd(bytes: ByteArray, length: Int): Int {
        for (i in 0..length - 4) {
            if (bytes[i] == '\r'.code.toByte() && bytes[i + 1] == '\n'.code.toByte() &&
                bytes[i + 2] == '\r'.code.toByte() && bytes[i + 3] == '\n'.code.toByte()
            ) return i
        }
        return -1
    }

    private fun writeControlReply(client: Socket, id: String?, error: String?, result: Map<String, Any?>? = null) {
        val payload = JSONObject()
        if (id != null) payload.put("id", id)
        // Android org.json put() does NOT auto-wrap Maps (unlike the desktop
        // library): an unwrapped Map would stringify as a Java map literal and
        // the coordinator would see a string, not a JSON object.
        if (error != null) {
            payload.put("error", error)
        } else {
            payload.put("result", JSONObject(result ?: emptyMap<Any, Any?>()))
        }
        val bytes = payload.toString().toByteArray(Charsets.UTF_8)
        val head = ("HTTP/1.1 200 OK\r\n" +
            "Content-Type: application/json\r\n" +
            "Content-Length: ${bytes.size}\r\n" +
            "Connection: close\r\n\r\n").toByteArray(Charsets.UTF_8)
        val out = BufferedOutputStream(client.getOutputStream())
        out.write(head)
        out.write(bytes)
        out.flush()
    }

    private fun jsonToMap(obj: JSONObject?): Map<String, Any?> {
        if (obj == null) return emptyMap()
        val map = LinkedHashMap<String, Any?>()
        for (key in obj.keys()) {
            val value = obj.get(key)
            map[key] = when (value) {
                is JSONObject -> jsonToMap(value)
                else -> value
            }
        }
        return map
    }

    private fun configOf(call: MethodCall): HubConfig {
        @Suppress("UNCHECKED_CAST")
        val config = call.argument<Map<String, String>>("config") ?: error("config required")
        return HubConfig(
            url = config["url"] ?: error("config.url required"),
            deviceId = config["deviceId"] ?: error("config.deviceId required"),
            deviceName = config["deviceName"] ?: error("config.deviceName required"),
            appId = config["appId"] ?: error("config.appId required"),
            appName = config["appName"] ?: error("config.appName required"),
        )
    }

    /**
     * The host (service/carrier role) mounts the shared plane and owns the
     * one hub connection. Only the first start's config becomes the service
     * config; every later engine start is validated against it by the native
     * session (hub_config_conflict) — including conflict probes.
     */
    @Synchronized
    private fun ensureServiceHub(config: HubConfig) {
        if (hostPlane == null) {
            val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            val plane = PlaneCarrier.mount(HttpSseTransport(scope), scope)
            hostScope = scope
            hostPlane = plane
            eventsJob = scope.launch {
                plane.eventBus.collect { event ->
                    synchronized(collectedEvents) {
                        collectedEvents.add(mapOf(
                            "type" to event.type,
                            "sequence" to event.sequence,
                            "payload" to event.payload,
                        ))
                    }
                }
            }
        }
        if (hostClient == null) {
            val client = HubClient(config, hostPlane!!)
            client.start()
            PlaneCarrier.mountServiceHub(hostPlane!!, config, client)
            hostClient = client
            hostConfig = config
        }
    }

    @Synchronized
    private fun teardownInternal() {
        runCatching { hangGate?.complete(Unit) }
        hangGate = null
        // R009-BF009: stop the coordinator control plane first so no request
        // races the engine teardown; release any pending bounded wait.
        controlStopped = true
        runCatching { controlServer?.close() }
        controlServer = null
        coordinatorLatch?.countDown()
        coordinatorLatch = null
        coordinatorPayload = null
        engineStartInfo.clear()
        for (tag in plugins.keys.toList()) {
            runCatching {
                engines[tag]?.getPlugins()?.remove(DebugControlPlaneFlutterPlugin::class.java)
            }
        }
        eventsJob?.cancel()
        eventsJob = null
        val client = hostClient
        val scope = hostScope
        // R008-BF025 evidence :138 registered this capture fix: the release
        // coroutine used to re-read the hostPlane field AFTER it was nulled,
        // racing the plane stop away. Capture the local before nulling.
        val plane = hostPlane
        hostClient = null
        hostConfig = null
        hostCap = null
        lastDispatch = null
        synchronized(collectedEvents) { collectedEvents.clear() }
        scope?.launch {
            runCatching { client?.stop() }
            runCatching { plane?.stop() }
            PlaneCarrier.unmount()
            scope.cancel()
        }
        hostPlane = null
        hostScope = null
        controlChannel = null
        for ((_, engine) in engines.toList()) {
            runCatching { engine.destroy() }
        }
        engines.clear()
        plugins.clear()
        engineEpochs.clear()
        pendingReplies.clear()
    }

    // -------------------------------------------------------------------------
    // Real plugin-protocol invocation (full codec round-trip)
    // -------------------------------------------------------------------------

    /**
     * Invoke a Dart→native plugin method through the production handler:
     * encode → decode (real StandardMethodCodec round-trip) →
     * [DebugControlPlaneFlutterPlugin.onMethodCall]. The synchronous part runs
     * on the caller thread (main, like the platform task queue would);
     * asynchronous results complete the future from the plugin's IO scope.
     */
    private fun callPlugin(
        plugin: DebugControlPlaneFlutterPlugin,
        method: String,
        args: Map<String, Any?>,
    ): Map<String, Any?> {
        val future = callPluginAsync(plugin, method, args)
        return future.get(45, TimeUnit.SECONDS)
    }

    /** Same as [callPlugin] without joining the reply future. */
    private fun callPluginAsync(
        plugin: DebugControlPlaneFlutterPlugin,
        method: String,
        args: Map<String, Any?>,
    ): CompletableFuture<Map<String, Any?>> {
        val codec = StandardMethodCodec.INSTANCE
        val buffer = codec.encodeMethodCall(MethodCall(method, args))
        // Write-mode buffer out of encodeMethodCall — flip before decoding.
        buffer.flip()
        val decoded = codec.decodeMethodCall(buffer)
        val future = CompletableFuture<Map<String, Any?>>()
        plugin.onMethodCall(decoded, object : MethodChannel.Result {
            override fun success(result: Any?) {
                future.complete(mapOf("ok" to true, "value" to result))
            }

            override fun error(errorCode: String, errorMessage: String?, errorDetails: Any?) {
                future.complete(mapOf(
                    "ok" to false,
                    "code" to errorCode,
                    "message" to errorMessage,
                ))
            }

            override fun notImplemented() {
                future.complete(mapOf("ok" to false, "code" to "not_implemented"))
            }
        })
        return future
    }

    // -------------------------------------------------------------------------
    // Host page capability: dispatchable handler with hang + self-close
    // -------------------------------------------------------------------------

    /**
     * A real Kotlin [Capability] on the shared plane. Its handler can hang
     * (lease acquired, handler paused — the "unconfirmed handler" of the
     * last-reference barrier) and can self-close from inside the invocation
     * context (core `scope_close_reentrant` — the Kotlin-side mirror of the
     * Dart handler's closeAwait-in-handler).
     */
    private class HostPageCapability(
        val capId: String,
        val pageId: String,
    ) : Capability {
        override val id: String = capId
        override val scope: CapabilityScope = CapabilityScope.page(pageId)
        var lastSelfCloseReentrant: Boolean = false
        var lastSelfCloseId: String? = null
        var selfCloseOnInvoke: Boolean = false
        var invocations: Int = 0

        private val events = MutableSharedFlow<DebugEvent>(extraBufferCapacity = 16)

        override fun resources(): List<Resource> = listOf(
            Resource(method = "GET", path = listOf("pages", pageId)),
        )

        override fun commands(): List<Command> = listOf(
            Command(method = "POST", path = listOf("pages", pageId)),
        )

        override fun events(): Flow<DebugEvent> = events

        override suspend fun state(): Map<String, Any?> = mapOf(
            "pageId" to pageId,
            "invocations" to invocations,
            "hanging" to (hangGate != null),
        )

        override suspend fun handleResource(resource: Resource, context: RouteContext): Map<String, Any?> =
            handle(context)

        override suspend fun handleCommand(command: Command, context: RouteContext): Map<String, Any?> =
            handle(context)

        private suspend fun handle(context: RouteContext): Map<String, Any?> {
            invocations++
            // Lease acquired, handler paused (barrier semantics: the call is
            // in-flight and unconfirmed while this suspension holds).
            hangGate?.await()
            var reentrant = false
            if (selfCloseOnInvoke) {
                val plane = hostPlane ?: error("plane released")
                val invocationId = plane.currentPageInvocationId()
                if (invocationId != null) {
                    val closeId = plane.closeBegin(scope, capId, invocationId)
                    lastSelfCloseId = closeId
                    try {
                        plane.closeAwait(closeId, invocationId)
                    } catch (error: IllegalStateException) {
                        if (error.message == "scope_close_reentrant") reentrant = true else throw error
                    }
                }
            }
            lastSelfCloseReentrant = reentrant
            return mapOf(
                "handled" to true,
                "pageId" to pageId,
                "body" to context.body,
                "selfCloseReentrant" to reentrant,
            )
        }
    }
}
