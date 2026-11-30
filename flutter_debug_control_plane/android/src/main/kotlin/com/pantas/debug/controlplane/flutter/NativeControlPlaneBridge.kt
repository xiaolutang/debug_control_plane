package com.pantas.debug.controlplane.flutter

import com.pantas.debug.controlplane.Capability
import com.pantas.debug.controlplane.CapabilityRegistration
import com.pantas.debug.controlplane.Command
import com.pantas.debug.controlplane.Resource
import com.pantas.debug.controlplane.HubClient
import com.pantas.debug.controlplane.HubConfig
import com.pantas.debug.controlplane.HubConnectionPhase
import com.pantas.debug.controlplane.HubEventSubscription
import com.pantas.debug.controlplane.Transport
import com.pantas.debug.controlplane.CapabilityScopeType
import com.pantas.debug.controlplane.ControlPlane
import com.pantas.debug.controlplane.DebugAuthManager
import com.pantas.debug.controlplane.DebugEvent
import com.pantas.debug.controlplane.HttpSseTransport
import com.pantas.debug.controlplane.RouteContext
import com.pantas.debug.controlplane.RouteFailure
import io.flutter.plugin.common.MethodChannel
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.cancel
import kotlinx.coroutines.withContext
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.withTimeout
import kotlin.coroutines.AbstractCoroutineContextElement
import kotlin.coroutines.CoroutineContext
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executor
import java.util.concurrent.atomic.AtomicLong

/**
 * FF001-2: reverse-invoke machinery — the native side of the Dart handlers.
 *
 * MethodChannel reverse invokes (native -> Dart):
 *  - `capability.invoke` `{reqId, capId, routeKind, routeIndex, scope,
 *    pageId?, pathParams, body}` — Dart runs the handler and fills
 *    `capability.invoke.result`, routing by the scope-aware key (R003-FF002
 *    KD-4 / FF001 KD-4).
 *  - `capability.state.pull` `{reqId, capId, scope, pageId?}` — Dart fills
 *    `capability.state.result`.
 *
 * reqId correlation: every reverse call registers a [CompletableDeferred]
 * (identity-tagged, see [OwnedDeferred]) in [pending] before invoking; the
 * Dart fill-in completes it. A timeout before a Hub send (or on the legacy path)
 * returns 500 internal_error. After a Hub send, an unconfirmed timeout returns
 * 504 outcome_unknown and keeps the remote execution lease until terminal evidence.
 *
 * `events.emit` frames land in [eventFlows] — one [MutableSharedFlow] per
 * scoped identity (R003-FF002 KD-4), feeding the matching
 * [BridgeCapability.events] (the plane collects it once and assigns the
 * global sequence; Dart-side sequences are discarded, PROTOCOL.md §3.1).
 *
 * Injectable [channel] + [scope] + [mainExecutor] keep this
 * JVM-unit-testable with a fake channel (no io.flutter engine).
 *
 * Threading (R026 e2e fix): Flutter requires native->Dart `invokeMethod` to
 * run on the Android main thread — real-device /hello hit
 * "Methods marked with @UiThread must be executed on the main thread" when
 * reverseInvoke ran it on the NanoHTTPD request processor. The post is now
 * dispatched through [mainExecutor] (production: the plugin injects a
 * main-looper Handler executor; JVM tests default to a direct passthrough,
 * preserving the fake-channel testability above). The `pending[reqId]`
 * registration happens BEFORE the post so a fast Dart fill-in never races
 * the registration.
 *
 * Wire types (R026 e2e defect #2): `RouteContext.body` can carry
 * org.json JSONObject/JSONArray (the Kotlin core parses POST bodies with
 * org.json). `StandardMessageCodec` rejects those with a FATAL
 * IllegalArgumentException, so args are converted to codec-safe plain
 * types at this outgoing boundary (see FlutterWire.kt); the Kotlin core
 * stays Flutter-agnostic and Dart sees the same plain Map/List shapes as
 * on iOS/macOS.
 */
open class NativeControlPlaneBridge(
    private val channel: MethodChannel,
    private val scope: CoroutineScope,
    /** Executor that must run the reverse `invokeMethod` (main thread in production). */
    private val mainExecutor: Executor = Executor { it.run() },
) : DartReverseInvoker {

    /** In-flight reverse invokes, keyed by reqId. */
    val pending = ConcurrentHashMap<Long, OwnedDeferred>()

    // A reply waiter may disappear before Dart stops executing. Keep only sent calls here.
    private val unconfirmed = ConcurrentHashMap<Long, OwnedDeferred>()

    /** Per-scoped-key hot event flows (Dart -> native upstream) — R003-FF002 KD-4. */
    val eventFlows = ConcurrentHashMap<BridgeCapabilityIdentity, MutableSharedFlow<DebugEvent>>()
    // A committed Hub registration may emit before the core schedules its single collector.
    private val hubEvents = ConcurrentHashMap<BridgeCapabilityIdentity, Channel<DebugEvent>>()

    override fun hubEventFlow(identity: BridgeCapabilityIdentity): Flow<DebugEvent> =
        hubEvents.getOrPut(identity) { Channel(64) }.receiveAsFlow()

    internal fun hasEventSource(identity: BridgeCapabilityIdentity) = identity in hubEvents.keys || identity in eventFlows.keys

    private val overflowedEvents = mutableSetOf<BridgeCapabilityIdentity>()
    internal val eventPlanes = ConcurrentHashMap<BridgeCapabilityIdentity, ControlPlane>()
    private val failedPlanes = mutableMapOf<BridgeCapabilityIdentity, ControlPlane>()

    /** Monotonic reqId allocator (starts at 1; 0 is never a valid reqId). */
    private val nextReqId = AtomicLong(1)

    /** Reverse-invoke timeout override for tests (default 30s, B4). */
    var invokeTimeoutMs: Long = ChannelProtocol.INVOKE_TIMEOUT_MS

    override fun eventFlow(identity: BridgeCapabilityIdentity): MutableSharedFlow<DebugEvent> =
        eventFlows.getOrPut(identity) {
            MutableSharedFlow(extraBufferCapacity = 64)
        }

    /**
     * The already-registered event flow for [identity], or null.
     *
     * M3: `events.emit` for an unknown scoped key must not `getOrPut` — that
     * would create a permanent, never-collected entry (unbounded growth).
     */
    fun registeredEventFlow(identity: BridgeCapabilityIdentity): MutableSharedFlow<DebugEvent>? =
        eventFlows[identity]

    @Synchronized
    fun emitEvent(identity: BridgeCapabilityIdentity, flow: MutableSharedFlow<DebugEvent>, event: DebugEvent): Boolean {
        if (eventFlows[identity] !== flow) return false
        return emitUnlessOverflowed(identity) { flow.tryEmit(event) }
    }

    @Synchronized
    internal fun emitHubEvent(identity: BridgeCapabilityIdentity, event: DebugEvent): Boolean {
        val source = hubEvents[identity] ?: return false
        return emitUnlessOverflowed(identity) { source.trySend(event).isSuccess }
    }

    private inline fun emitUnlessOverflowed(identity: BridgeCapabilityIdentity, send: () -> Boolean): Boolean {
        if (identity in overflowedEvents) return false
        if (send()) return true
        overflowedEvents.add(identity)
        (eventPlanes[identity] ?: PlaneCarrier.plane)?.let { plane ->
            failedPlanes[identity] = plane
            plane.failHubEventSource(this to identity)
        }
        return false
    }

    /**
     * Drop a capability's event flow + fail **its own** pending invokes
     * (unregister path), keyed by the full scoped [identity] — R003-FF002
     * KD-4: an app teardown must not touch a page capability sharing the
     * same capId, and vice versa.
     */
    @Synchronized
    internal fun forgetEvents(identity: BridgeCapabilityIdentity) {
        eventPlanes.remove(identity)
        overflowedEvents.remove(identity)
        failedPlanes.remove(identity)?.clearHubEventSource(this to identity)
        eventFlows.remove(identity)
        hubEvents.remove(identity)?.cancel()
    }

    @Synchronized
    fun teardownCapability(identity: BridgeCapabilityIdentity) {
        forgetEvents(identity)
        // Only the invokes belonging to this scoped key fail — killing every
        // pending entry here would also abort in-flight reverse invokes of
        // unrelated capabilities. The plane's error funnel maps these to 500.
        val doomed = pending.entries.filter { it.value.owner == identity }
        doomed.forEach { (reqId, deferred) ->
            failWaiter(reqId, deferred, RouteFailure(500, "internal_error", "capability $identity torn down"))
        }
    }

    internal fun unconfirmedInvocations(): List<SharedHubInvocation> = unconfirmed.values.mapNotNull { it.sent }

    internal fun detachWaiters() {
        pending.forEach { (id, request) -> failWaiter(id, request, RouteFailure(500, "internal_error", "engine detached")) }
    }

    // -------------------------------------------------------------------------
    // Reverse invoke: handler
    // -------------------------------------------------------------------------

    override suspend fun invokeHandler(
        identity: BridgeCapabilityIdentity,
        routeKind: String,
        routeIndex: Int,
        context: RouteContext,
    ): Map<String, Any?> = reverseInvoke(
        ChannelProtocol.CAPABILITY_INVOKE,
        scopeAwarePayload(identity) + mapOf(
            "routeKind" to routeKind,
            "routeIndex" to routeIndex,
            "pathParams" to context.pathParams,
            "body" to context.body,
        ),
    )

    override suspend fun invokeLegacyHandler(
        identity: BridgeCapabilityIdentity, routeKind: String, routeIndex: Int, context: RouteContext, invocationId: String?,
    ): Map<String, Any?> = reverseInvoke(
        ChannelProtocol.CAPABILITY_INVOKE,
        scopeAwarePayload(identity) + mapOf(
            "routeKind" to routeKind, "routeIndex" to routeIndex,
            "pathParams" to context.pathParams, "body" to context.body,
            ChannelProtocol.INVOCATION_ID to invocationId,
        ),
    )

    override suspend fun invokeHubHandler(
        identity: BridgeCapabilityIdentity, routeKind: String, routeIndex: Int, context: RouteContext,
        registrationId: String, engineEpoch: Long, invocationId: String?,
    ): Map<String, Any?> = reverseInvoke(
        ChannelProtocol.CAPABILITY_INVOKE,
        scopeAwarePayload(identity) + mapOf(
            "routeKind" to routeKind, "routeIndex" to routeIndex,
            "pathParams" to context.pathParams, "body" to context.body,
            ChannelProtocol.REGISTRATION_ID to registrationId, ChannelProtocol.ENGINE_EPOCH to engineEpoch,
            ChannelProtocol.INVOCATION_ID to invocationId,
        ),
    )

    // -------------------------------------------------------------------------
    // Reverse invoke: state pull (rare — Dart pushes eagerly, §3.2.4)
    // -------------------------------------------------------------------------

    override suspend fun pullState(identity: BridgeCapabilityIdentity): Map<String, Any?> = reverseInvoke(
        ChannelProtocol.CAPABILITY_STATE_PULL,
        scopeAwarePayload(identity),
    )

    override suspend fun pullHubState(identity: BridgeCapabilityIdentity, registrationId: String, engineEpoch: Long): Map<String, Any?> = reverseInvoke(
        ChannelProtocol.CAPABILITY_STATE_PULL,
        scopeAwarePayload(identity) + mapOf(ChannelProtocol.REGISTRATION_ID to registrationId, ChannelProtocol.ENGINE_EPOCH to engineEpoch),
    )

    /**
     * Fire-and-forget auth pending signal. Auth lifecycle is owned by the
     * native auth manager, so this must not use the capability pending map,
     * fill-in methods, or 30s capability reverse-invoke timeout.
     */
    internal fun publishHubState(state: Map<String, Any?>, isCurrent: () -> Boolean) {
        mainExecutor.execute {
            if (isCurrent()) channel.invokeMethod(ChannelProtocol.PLANE_HUB_STATE_CHANGED, state, null)
        }
    }

    fun requestAuthorization(args: Map<String, Any?>) {
        val wireArgs = args.toFlutterWire()
        try {
            mainExecutor.execute {
                try {
                    channel.invokeMethod(ChannelProtocol.AUTH_REQUEST, wireArgs, object : MethodChannel.Result {
                        override fun success(result: Any?) = Unit
                        override fun error(errorCode: String, errorMessage: String?, errorDetails: Any?) = Unit
                        override fun notImplemented() = Unit
                    })
                } catch (_: Throwable) {
                    // Same detach-safety contract as executor rejection.
                }
            }
        } catch (_: Throwable) {
            // Detach/executor rejection must not corrupt pending auth state or
            // crash the app. The manager still exposes status/claim outcomes.
        }
    }

    private suspend fun reverseInvoke(method: String, args: Map<String, Any?>): Map<String, Any?> {
        val reqId = nextReqId.getAndIncrement()
        val registration = currentCoroutineContext()[SharedHubRegistration]
        val outgoing = if (registration != null && args[ChannelProtocol.INVOCATION_ID] == null)
            args + (ChannelProtocol.INVOCATION_ID to java.util.UUID.randomUUID().toString())
        else args
        val request = OwnedDeferred(reverseInvokeOwner(args), args[ChannelProtocol.REGISTRATION_ID] as? String,
            args[ChannelProtocol.ENGINE_EPOCH].wireEpoch(), outgoing[ChannelProtocol.INVOCATION_ID] as? String)
        request.method = method
        request.tracksHubSend = registration != null
        val wireArgs = mapOf("reqId" to reqId) + outgoing.toFlutterWire()
        val callback = object : MethodChannel.Result {
            // The actual handler result arrives separately via capability.*.result.
            override fun success(result: Any?) {
                if (result is Map<*, *> && result.containsKey("error")) {
                    failWaiter(reqId, request, result["error"].asRouteFailure())
                }
            }

            override fun error(errorCode: String, errorMessage: String?, errorDetails: Any?) {
                failWaiter(reqId, request, RouteFailure(500, "internal_error", "channel error: $errorCode $errorMessage"))
            }

            override fun notImplemented() {
                failWaiter(reqId, request, RouteFailure(500, "internal_error", "method $method not implemented"))
            }
        }
        pending[reqId] = request
        return try {
            withTimeout(invokeTimeoutMs) {
                val waiting = currentCoroutineContext().job
                mainExecutor.execute {
                    try {
                        if (claimSend(reqId, request, registration, waiting)) {
                            channel.invokeMethod(method, wireArgs, callback)
                        }
                    } catch (cause: Exception) {
                        failWaiter(reqId, request, cause)
                    }
                }
                request.await()
            }
        } catch (e: TimeoutCancellationException) {
            withdraw(reqId, request)
            throw request.failureWithoutConfirmation(RouteFailure(500, "internal_error", "reverse invoke timed out after ${invokeTimeoutMs}ms"))
        } finally {
            withdraw(reqId, request)
        }
    }

    private fun claimSend(reqId: Long, request: OwnedDeferred, registration: SharedHubRegistration?, waiting: Job): Boolean {
        fun claim(): Boolean = synchronized(request) {
            if (!waiting.isActive || pending[reqId] !== request) return false
            if (registration != null) {
                val sent = registration.beginInvocation(request.invocationId)
                request.sent = sent
                unconfirmed[reqId] = request
                sent.onTerminal { unconfirmed.remove(reqId, request) }
            }
            true
        }
        // A runnable waiting for owner admission can still be withdrawn. Only the short claim
        // takes both monitors (owner first); channel I/O runs after both have been released.
        return if (registration == null) claim() else synchronized(PlaneCarrier) { claim() }
    }

    private fun withdraw(reqId: Long, request: OwnedDeferred): Boolean =
        synchronized(request) { pending.remove(reqId, request) }

    private fun failWaiter(reqId: Long, request: OwnedDeferred, cause: Throwable) {
        if (withdraw(reqId, request)) request.completeExceptionally(request.failureWithoutConfirmation(cause))
    }

    /** Derive the owning scoped identity from a reverse-invoke payload (teardown filtering). */
    private fun reverseInvokeOwner(args: Map<String, Any?>): BridgeCapabilityIdentity =
        BridgeCapabilityIdentity(
            args["scope"]?.let { CapabilityScopeType.fromWire(it as String) } ?: CapabilityScopeType.APP,
            args["pageId"] as? String,
            args["capId"] as? String ?: "",
        )

    // -------------------------------------------------------------------------
    // Dart fill-ins (called from the plugin's onMethodCall)
    // -------------------------------------------------------------------------

    /** `capability.invoke.result` `{reqId, result | error}`. */
    fun completeInvoke(reqId: Long, payload: Map<String, Any?>): Boolean {
        val deferred = takeReply(reqId, ChannelProtocol.CAPABILITY_INVOKE, payload) ?: return false
        val error = payload["error"]
        val delivered = if (error != null) {
            deferred.completeExceptionally(error.asRouteFailure())
        } else {
            @Suppress("UNCHECKED_CAST")
            deferred.complete(payload["result"] as? Map<String, Any?> ?: emptyMap())
        }
        return delivered || deferred.sent != null
    }

    /** `capability.state.result` `{reqId, state}`. */
    fun completeState(reqId: Long, state: Map<String, Any?>, payload: Map<String, Any?> = emptyMap()): Boolean {
        val deferred = takeReply(reqId, ChannelProtocol.CAPABILITY_STATE_PULL, payload) ?: return false
        return deferred.complete(state) || deferred.sent != null
    }

    private fun takeReply(reqId: Long, method: String, payload: Map<String, Any?>): OwnedDeferred? {
        val request = unconfirmed[reqId] ?: pending[reqId] ?: return null
        if (request.tracksHubSend && request.sent == null) return null
        if (request.method != null && request.method != method) return null
        if (request.registrationId == null &&
            (payload.containsKey(ChannelProtocol.REGISTRATION_ID) || payload.containsKey(ChannelProtocol.ENGINE_EPOCH))) return null
        if (request.registrationId != null && (
                payload[ChannelProtocol.REGISTRATION_ID] != request.registrationId ||
                payload[ChannelProtocol.ENGINE_EPOCH].wireEpoch() != request.engineEpoch ||
                (method == ChannelProtocol.CAPABILITY_INVOKE && payload[ChannelProtocol.INVOCATION_ID] != request.invocationId)
            )) return null
        if (request.sent != null && method == ChannelProtocol.CAPABILITY_INVOKE) {
            val hasResult = payload.containsKey("result")
            if (hasResult == payload.containsKey("error")) return null
            if (payload[if (hasResult) "result" else "error"] !is Map<*, *>) return null
        }
        if (!request.replyClaimed.compareAndSet(false, true)) return null
        val waiting = withdraw(reqId, request)
        val confirmed = request.sent?.confirmCompleted() == true
        return request.takeIf { waiting || confirmed }
    }
}

/** Reverse-invoke payload head shared by `capability.invoke` / `capability.state.pull` (KD-4): capId + scope, pageId only for a page key. */
private fun scopeAwarePayload(identity: BridgeCapabilityIdentity): Map<String, Any?> = buildMap {
    put("capId", identity.capId)
    put("scope", identity.type.wireValue)
    if (identity.pageId != null) put("pageId", identity.pageId)
}

/**
 * Pending reverse invoke tagged with its owning scoped identity, so
 * [NativeControlPlaneBridge.teardownCapability] only fails the invokes that
 * belong to the unregistered `(scope, pageId?, capId)` key (previously it
 * killed every entry; KD-4 narrows that to the exact scoped key).
 */
class OwnedDeferred(
    /** The scoped identity the reverse invoke was issued for. */
    val owner: BridgeCapabilityIdentity,
    val registrationId: String? = null,
    val engineEpoch: Long? = null,
    val invocationId: String? = null,
) : CompletableDeferred<Map<String, Any?>> by CompletableDeferred() {
    internal val replyClaimed = java.util.concurrent.atomic.AtomicBoolean(false)
    internal var method: String? = null
    internal var tracksHubSend: Boolean = false
    @Volatile internal var sent: SharedHubInvocation? = null

    internal fun failureWithoutConfirmation(cause: Throwable): Throwable =
        if (sent == null) cause else RouteFailure(504, "outcome_unknown", "Dart handler completion unconfirmed")
}

/** StandardMessageCodec represents Dart integers on Android as Integer or Long. */
internal fun Any?.wireEpoch(): Long? = when (this) {
    is Int -> toLong()
    is Long -> this
    else -> null
}

/**
 * Decode an error envelope `{statusCode, code, message}` (the single
 * construction site of RouteFailure from channel payloads — previously two
 * near-identical copies in reverseInvoke/completeInvoke).
 */
private fun Any?.asRouteFailure(): RouteFailure {
    val err = this as? Map<*, *> ?: emptyMap<Any?, Any?>()
    return RouteFailure(
        (err["statusCode"] as? Number)?.toInt() ?: 500,
        (err["code"] as? String) ?: "internal_error",
        (err["message"] as? String) ?: "unknown error",
    )
}

/**
 * Reverse-invoke surface consumed by [DartCapabilityRegistry] /
 * [BridgeCapability] (kept interface-typed so the registry stays testable
 * without io.flutter). All routes carry the scoped identity (R003-FF002 KD-4).
 */
interface DartReverseInvoker {
    /** The per-scoped-key hot event flow fed by `events.emit`. */
    fun eventFlow(identity: BridgeCapabilityIdentity): MutableSharedFlow<DebugEvent>

    fun hubEventFlow(identity: BridgeCapabilityIdentity): Flow<DebugEvent> = eventFlow(identity)

    /** Reverse-invoke a Dart resource/command handler by routeIndex. */
    suspend fun invokeHandler(
        identity: BridgeCapabilityIdentity,
        routeKind: String,
        routeIndex: Int,
        context: RouteContext,
    ): Map<String, Any?>

    suspend fun invokeLegacyHandler(identity: BridgeCapabilityIdentity, routeKind: String, routeIndex: Int, context: RouteContext, invocationId: String?): Map<String, Any?> =
        invokeHandler(identity, routeKind, routeIndex, context)
    suspend fun invokeHubHandler(
        identity: BridgeCapabilityIdentity, routeKind: String, routeIndex: Int, context: RouteContext,
        registrationId: String, engineEpoch: Long, invocationId: String?,
    ): Map<String, Any?> = invokeHandler(identity, routeKind, routeIndex, context)

    /** Reverse-invoke a Dart state pull (rare fallback, §3.2.4). */
    suspend fun pullState(identity: BridgeCapabilityIdentity): Map<String, Any?>
    suspend fun pullHubState(identity: BridgeCapabilityIdentity, registrationId: String, engineEpoch: Long): Map<String, Any?> = pullState(identity)
}

/**
 * FF001-2: server carrier entry point.
 *
 * The plugin does NOT auto-start the plane on engine attach — per design
 * S5/S3 the carrier is FF002-2's foreground Service. This function wires a
 * [ControlPlane] with an [HttpSseTransport] and mounts the given [plane]
 * instance into the process-wide [PlaneCarrier] so the plugin's
 * `plane.start` / `capability.register` calls reach it. Callers own the
 * [scope] lifecycle (cancel on service destroy).
 */
object PlaneCarrier {
    private var current: SharedHubSession? = null
    private var serviceHub: ServiceHub? = null
    private data class ServiceHub(val config: HubConfig, val client: HubClient)

    /** Legacy/service mount. Hub-only plugin sessions never expose an HTTP lifecycle handle here. */
    @Volatile
    var plane: ControlPlane? = null
        @Synchronized set(value) {
            if (field === value) return
            current?.revokeServiceMount()
            serviceHub = null
            field = value
        }

    fun mount(
        transport: Transport,
        scope: CoroutineScope,
        authManager: DebugAuthManager? = null,
        appMeta: (suspend () -> Map<String, Any?>)? = null,
    ): ControlPlane = ControlPlane(transport, scope, appMeta, authManager).also { plane = it }

    /** Service advertises its already-running connection. The service retains stop authority. */
    @Synchronized
    fun mountServiceHub(plane: ControlPlane, config: HubConfig, client: HubClient) {
        check(this.plane === plane && current?.hasStarted != true) { "hub_in_use" }
        check(client.state.value.phase !in setOf(HubConnectionPhase.STOPPED, HubConnectionPhase.STOPPING)) {
            "hub_service_ownership_required"
        }
        config.validate()
        serviceHub = ServiceHub(config, client)
    }

    fun unmount() { plane = null }

    /** Reserve the shared plane without binding HTTP or dialing the Hub. */
    @Synchronized
    internal fun prepareHub(
        engine: Long,
        createTransport: (CoroutineScope) -> Transport = { HttpSseTransport(it) },
    ): SharedHubLease {
        val session = current ?: run {
            val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            try {
                val mounted = plane
                SharedHubSession(mounted ?: ControlPlane(createTransport(scope), scope), scope, mounted == null)
                    .also { current = it }
            } catch (cause: Throwable) {
                scope.cancel()
                throw cause
            }
        }
        return session.reserve(engine)
    }

    @Synchronized
    internal fun serviceClient(config: HubConfig): HubClient {
        val service = serviceHub
        check(service != null && service.client.state.value.phase !in
            setOf(HubConnectionPhase.STOPPED, HubConnectionPhase.STOPPING)) { "hub_service_ownership_required" }
        check(config == service.config) { "hub_config_conflict" }
        return service.client
    }

    internal suspend fun acquireHub(
        engine: Long, config: HubConfig,
        createTransport: (CoroutineScope) -> Transport = { HttpSseTransport(it) },
    ): SharedHubLease {
        val (failure, close) = synchronized(this) {
            val lease = prepareHub(engine, createTransport)
            try {
                lease.start(config)
                return lease
            } catch (cause: Throwable) {
                cause to lease.release()
            }
        }
        withContext(NonCancellable) { close.awaitCleanup() }
        throw failure
    }

    internal fun isKnownInvocation(id: String) = synchronized(this) { current?.knowsInvocation(id) == true }

    internal fun finished(session: SharedHubSession) = synchronized(this) {
        check(current === session)
        current = null
    }
}

/** State protected by the carrier monitor. Only this session may stop plugin-owned resources. */
internal class SharedHubSession(
    val plane: ControlPlane,
    val scope: CoroutineScope,
    private val pluginOwned: Boolean,
) {
    private var config: HubConfig? = null
    private var client: HubClient? = null
    private var stoppingClient: Deferred<Unit>? = null
    private val started = mutableSetOf<SharedHubLease>()
    val hasStarted get() = started.isNotEmpty()
    private val active = mutableMapOf<Long, SharedHubLease>()
    private val retiring = mutableMapOf<SharedHubLease, Deferred<Throwable?>>()
    private var closing = false

    fun knowsInvocation(id: String) = (active.values + retiring.keys).any { it.knowsInvocation(id) }

    fun revokeServiceMount() {
        check(!pluginOwned) { "hub_in_use" }
        active.values.toList().forEach { release(it) }
    }

    fun reserve(engine: Long): SharedHubLease {
        check(!closing) { "hub_closing" }
        check(engine !in active) { "hub_already_started" }
        return SharedHubLease(this, engine).also { active[engine] = it }
    }

    fun start(lease: SharedHubLease, requested: HubConfig): HubClient = synchronized(PlaneCarrier) {
        check(active[lease.engine] === lease) { "hub_lease_released" }
        check(lease !in started) { "hub_already_started" }
        check(stoppingClient?.let { it.isCompleted && !it.isCancelled } != false) { "hub_closing" }
        check(config == null || requested == config) { "hub_config_conflict" }
        val selected = if (pluginOwned) client ?: HubClient(requested, plane).also { it.start() }
                       else PlaneCarrier.serviceClient(requested)
        client = selected
        config = requested
        started.add(lease)
        selected
    }

    fun release(lease: SharedHubLease): SharedHubClose = synchronized(PlaneCarrier) {
        lease.exit?.let { return it }
        check(active.remove(lease.engine) === lease)
        val last = active.isEmpty()
        if (last) closing = true
        if (started.remove(lease) && started.isEmpty()) {
            val oldClient = client
            if (pluginOwned && oldClient != null) stoppingClient = scope.async { oldClient.stop() }
            client = null
            config = null
        }
        val networkStop = stoppingClient
        val drains = lease.hideRegistrations()
        val retired = scope.async {
            // Visit every registration even if an already-drained dispose callback failed.
            networkStop?.await()
            drains.map { it.awaitDisposalFailure() }.firstOrNull { it != null }
        }
        retiring[lease] = retired
        val participants = if (last) retiring.keys.toSet() else setOf(lease)
        val unknown = participants.any { it.hasUnconfirmedCalls }
        val completion = if (last) {
            val allRetired = retiring.values.toList()
            scope.async {
                val disposalFailures = allRetired.awaitAll()
                if (pluginOwned) plane.stop()
                PlaneCarrier.finished(this@SharedHubSession)
                disposalFailures.firstOrNull { it != null }
            }.also { done -> done.invokeOnCompletion { if (it == null) scope.cancel() } }
        } else retired
        retired.invokeOnCompletion { failure ->
            if (failure == null) synchronized(PlaneCarrier) { retiring.remove(lease) }
        }
        SharedHubClose(unknown, completion) { it.lease in participants }.also { lease.exit = it }
    }
}

internal class SharedHubClose(
    val outcomeUnknown: Boolean,
    private val completion: Deferred<Throwable?>,
    private val includes: (SharedHubRegistration) -> Boolean,
) {
    val pendingCleanup: Boolean get() = !completion.isCompleted || completion.isCancelled
    fun whenFinished(block: () -> Unit) { completion.invokeOnCompletion { if (it == null) block() } }
    suspend fun awaitCleanup() {
        val registration = currentCoroutineContext()[SharedHubRegistration]
        check(registration == null || !includes(registration) || completion.isCompleted) { "scope_close_reentrant" }
        awaitDisposalFailure()?.let { throw it }
    }

    // A returned error is exclusively from a callback executed after the handler/collector barrier.
    // An exception from the barrier itself propagates and keeps the resources isolated.
    internal suspend fun awaitDisposalFailure(): Throwable? = completion.await()
}

internal class SharedHubLease(
    private val session: SharedHubSession,
    val engine: Long,
) {
    val plane get() = session.plane
    private lateinit var client: HubClient
    val state get() = client.state
    fun start(config: HubConfig) { client = session.start(this, config) }
    internal var exit: SharedHubClose? = null
    private val registrations = mutableSetOf<SharedHubRegistration>()
    private val subscriptions = mutableSetOf<HubEventSubscription>()
    internal val hasUnconfirmedCalls get() = registrations.any { it.hasUnconfirmedCalls }

    fun register(capability: Capability, dispose: () -> Unit = {}): SharedHubRegistration = synchronized(PlaneCarrier) {
        check(exit == null) { "hub_lease_released" }
        SharedHubRegistration(this, capability, dispose).also {
            it.mount(plane)
            registrations.add(it)
        }
    }

    fun subscribe(eventTypes: Set<String> = emptySet()): HubEventSubscription = synchronized(PlaneCarrier) {
        check(exit == null) { "hub_lease_released" }
        plane.subscribeHubEvents(eventTypes).also { subscriptions.add(it) }
    }

    internal fun knowsInvocation(id: String) = registrations.any { it.ownsInvocation(id) }

    fun release(): SharedHubClose = session.release(this)

    /** Only for positive platform evidence that this lease's execution environment has terminated. */
    fun confirmEnvironmentTerminated() = synchronized(PlaneCarrier) {
        check(exit != null) { "hub_lease_active" }
        registrations.forEach { it.confirmEnvironmentTerminated() }
    }

    internal fun hideRegistrations(): List<SharedHubClose> {
        subscriptions.forEach { it.close() }
        subscriptions.clear()
        return registrations.toList().map { it.close() }
    }

    internal fun drain(registration: SharedHubRegistration, cleanup: suspend () -> Throwable?): Deferred<Throwable?> =
        session.scope.async {
            val disposalFailure = cleanup()
            synchronized(PlaneCarrier) { registrations.remove(registration) }
            disposalFailure
        }
}

/** A registration can leave discovery while the original Dart invocation still owns its resources. */
internal class SharedHubRegistration(
    internal val lease: SharedHubLease,
    private val capability: Capability,
    private val dispose: () -> Unit,
) : AbstractCoroutineContextElement(Key), Capability by capability {
    companion object Key : CoroutineContext.Key<SharedHubRegistration>

    // The core drains native page leases. App handlers and remote continuations also need fencing.
    private suspend fun runHandler(block: suspend () -> Map<String, Any?>): Map<String, Any?> {
        val local = admit(inEngine = false)
        return try { withContext(this) { block() } } finally { local.confirmCompleted() }
    }

    override suspend fun handleResource(resource: Resource, context: RouteContext) =
        runHandler { capability.handleResource(resource, context) }

    override suspend fun handleCommand(command: Command, context: RouteContext) =
        runHandler { capability.handleCommand(command, context) }

    override suspend fun state() = runHandler { capability.state() }

    private lateinit var core: CapabilityRegistration
    internal fun mount(plane: ControlPlane) { core = plane.registerOwned(this) }

    private val calls = mutableSetOf<SharedHubInvocation>()
    private var draining: SharedHubClose? = null
    internal val hasUnconfirmedCalls get() = calls.isNotEmpty()

    /** Take a fresh terminal-evidence handle before sending each reverse invocation. */
    fun beginInvocation(invocationId: String? = null): SharedHubInvocation = admit(inEngine = true, invocationId)
    internal fun ownsInvocation(id: String): Boolean = calls.any { it.id == id }

    private fun admit(inEngine: Boolean, id: String? = null): SharedHubInvocation = synchronized(PlaneCarrier) {
        check(draining == null) { "hub_registration_closed" }
        SharedHubInvocation(this, inEngine, id).also { calls.add(it) }
    }

    internal fun confirm(call: SharedHubInvocation): Boolean = synchronized(PlaneCarrier) {
        calls.remove(call)
    }

    internal fun confirmEnvironmentTerminated() {
        calls.filter { it.inEngine }.forEach { it.confirmCompleted() }
    }

    fun close(): SharedHubClose = synchronized(PlaneCarrier) {
        draining?.let { return it }
        core.closeBegin()
        val admitted = calls.toList()
        val cleanup = lease.drain(this) {
            core.closeAwait()
            admitted.forEach { it.awaitTerminal() }
            runCatching { dispose() }.exceptionOrNull()
        }
        SharedHubClose(admitted.isNotEmpty(), cleanup) { it === this }.also { draining = it }
    }
}

/** Identity is per send, across registrations and engine restarts. Cancellation never confirms a send. */
internal class SharedHubInvocation(private val registration: SharedHubRegistration, internal val inEngine: Boolean, internal val id: String?) {
    private val terminal = CompletableDeferred<Unit>()
    internal suspend fun awaitTerminal() = terminal.await()
    internal fun onTerminal(callback: () -> Unit) { terminal.invokeOnCompletion { callback() } }
    fun confirmCompleted(): Boolean = registration.confirm(this) && terminal.complete(Unit)
}
