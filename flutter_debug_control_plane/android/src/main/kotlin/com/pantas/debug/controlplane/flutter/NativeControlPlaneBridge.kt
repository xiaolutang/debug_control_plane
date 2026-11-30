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
 * Dart fill-in completes it. B4 timeout: no fill-in within
 * [ChannelProtocol.INVOKE_TIMEOUT_MS] (30s) resolves as a 500
 * `internal_error` [RouteFailure].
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
    private val overflowedEvents = mutableSetOf<BridgeCapabilityIdentity>()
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
        if (identity in overflowedEvents || eventFlows[identity] !== flow) return false
        if (!flow.tryEmit(event)) {
            overflowedEvents.add(identity)
            PlaneCarrier.plane?.let { plane ->
                failedPlanes[identity] = plane
                plane.failHubEventSource(this to identity)
            }
            return false
        }
        return true
    }

    /**
     * Drop a capability's event flow + fail **its own** pending invokes
     * (unregister path), keyed by the full scoped [identity] — R003-FF002
     * KD-4: an app teardown must not touch a page capability sharing the
     * same capId, and vice versa.
     */
    @Synchronized
    fun teardownCapability(identity: BridgeCapabilityIdentity) {
        overflowedEvents.remove(identity)
        failedPlanes.remove(identity)?.clearHubEventSource(this to identity)
        eventFlows.remove(identity)
        // Only the invokes belonging to this scoped key fail — killing every
        // pending entry here would also abort in-flight reverse invokes of
        // unrelated capabilities. The plane's error funnel maps these to 500.
        val doomed = pending.entries.filter { it.value.owner == identity }
        doomed.forEach { (reqId, deferred) ->
            failWaiter(reqId, deferred, RouteFailure(500, "internal_error", "capability $identity torn down"))
        }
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
        val request = OwnedDeferred(reverseInvokeOwner(args), args[ChannelProtocol.REGISTRATION_ID] as? String,
            args[ChannelProtocol.ENGINE_EPOCH].wireEpoch(), args[ChannelProtocol.INVOCATION_ID] as? String)
        request.method = method
        request.tracksHubSend = registration != null
        val wireArgs = mapOf("reqId" to reqId) + args.toFlutterWire()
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
                val sent = registration.beginInvocation()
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

    @Synchronized
    private fun takeReply(reqId: Long, method: String, payload: Map<String, Any?>): OwnedDeferred? {
        val request = unconfirmed[reqId] ?: pending[reqId] ?: return null
        if (request.tracksHubSend && request.sent == null) return null
        if (request.method != null && request.method != method) return null
        if (request.registrationId != null && (
                payload[ChannelProtocol.REGISTRATION_ID] != request.registrationId ||
                payload[ChannelProtocol.ENGINE_EPOCH].wireEpoch() != request.engineEpoch ||
                (method == ChannelProtocol.CAPABILITY_INVOKE && payload[ChannelProtocol.INVOCATION_ID] != request.invocationId)
            )) return null
        if (request.sent != null && method == ChannelProtocol.CAPABILITY_INVOKE &&
            payload["result"] !is Map<*, *> && payload["error"] !is Map<*, *>) return null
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
    internal var method: String? = null
    internal var tracksHubSend: Boolean = false
    @Volatile internal var sent: SharedHubInvocation? = null

    internal fun failureWithoutConfirmation(cause: Throwable): Throwable =
        if (sent == null) cause else RouteFailure(504, "outcome_unknown", "Dart handler completion unconfirmed")
}

/** StandardMessageCodec represents Dart integers on Android as Integer or Long. */
private fun Any?.wireEpoch(): Long? = when (this) {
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
    private var rollingBack = false
    private data class ServiceHub(val config: HubConfig, val client: HubClient)

    /** Legacy/service mount. Hub-only plugin sessions never expose an HTTP lifecycle handle here. */
    @Volatile
    var plane: ControlPlane? = null
        @Synchronized set(value) {
            if (field === value) return
            check(!rollingBack) { "hub_closing" }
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
        check(this.plane === plane && current == null) { "hub_in_use" }
        check(client.state.value.phase !in setOf(HubConnectionPhase.STOPPED, HubConnectionPhase.STOPPING)) {
            "hub_service_ownership_required"
        }
        config.validate()
        serviceHub = ServiceHub(config, client)
    }

    fun unmount() { plane = null }

    /** Called once per explicit engine start. Constructors and start() do not wait for network I/O. */
    internal suspend fun acquireHub(
        engine: Long,
        config: HubConfig,
        createTransport: (CoroutineScope) -> Transport = { HttpSseTransport(it) },
    ): SharedHubLease {
        var ownedScope: CoroutineScope? = null
        var ownedPlane: ControlPlane? = null
        var ownedClient: HubClient? = null
        val failure = synchronized(this) {
            check(!rollingBack) { "hub_closing" }
            val existing = current
            if (existing != null) return existing.join(engine, config)
            val mounted = plane
            val service = serviceHub
            if (mounted != null) {
                check(service != null && service.client.state.value.phase !in
                    setOf(HubConnectionPhase.STOPPED, HubConnectionPhase.STOPPING)) { "hub_service_ownership_required" }
                check(config == service.config) { "hub_config_conflict" }
            }
            val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            ownedScope = scope
            try {
                val hubPlane = mounted ?: ControlPlane(createTransport(scope), scope).also { ownedPlane = it }
                val client = service?.client ?: HubClient(config, hubPlane).also {
                    ownedClient = it
                    it.start()
                }
                val session = SharedHubSession(config, hubPlane, client, scope, mounted == null)
                val lease = session.join(engine, config)
                current = session
                return lease
            } catch (cause: Throwable) {
                rollingBack = true
                cause
            }
        }
        // No later acquire can observe or replace the partially constructed session during rollback.
        withContext(NonCancellable) {
            try {
                try { ownedClient?.stop() } finally { ownedPlane?.stop() }
            } catch (cleanup: Throwable) {
                failure.addSuppressed(cleanup)
            } finally {
                ownedScope?.cancel()
                synchronized(this@PlaneCarrier) { rollingBack = false }
            }
        }
        throw failure
    }

    internal fun finished(session: SharedHubSession) = synchronized(this) {
        check(current === session)
        current = null
    }
}

/** State protected by the carrier monitor. Only this session may stop plugin-owned resources. */
internal class SharedHubSession(
    private val config: HubConfig,
    val plane: ControlPlane,
    private val client: HubClient,
    val scope: CoroutineScope,
    private val pluginOwned: Boolean,
) {
    val state get() = client.state
    private val active = mutableMapOf<Long, SharedHubLease>()
    private val retiring = mutableMapOf<SharedHubLease, Deferred<Throwable?>>()
    private var closing = false

    fun revokeServiceMount() {
        check(!pluginOwned) { "hub_in_use" }
        active.values.toList().forEach { release(it) }
    }

    fun join(engine: Long, requested: HubConfig): SharedHubLease {
        check(!closing) { "hub_closing" }
        check(engine !in active) { "hub_already_started" }
        check(requested == config) { "hub_config_conflict" }
        if (!pluginOwned) check(state.value.phase !in setOf(HubConnectionPhase.STOPPED, HubConnectionPhase.STOPPING)) {
            "hub_service_ownership_required"
        }
        return SharedHubLease(this, engine).also { active[engine] = it }
    }

    fun release(lease: SharedHubLease): SharedHubClose = synchronized(PlaneCarrier) {
        lease.exit?.let { return it }
        check(active.remove(lease.engine) === lease)
        val last = active.isEmpty()
        if (last) closing = true
        val drains = lease.hideRegistrations()
        val retired = scope.async {
            // Visit every registration even if an already-drained dispose callback failed.
            drains.map { it.awaitDisposalFailure() }.firstOrNull { it != null }
        }
        retiring[lease] = retired
        val participants = if (last) retiring.keys.toSet() else setOf(lease)
        val unknown = participants.any { it.hasUnconfirmedCalls }
        val completion = if (last) {
            val allRetired = retiring.values.toList()
            scope.async {
                if (pluginOwned) client.stop()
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
    val state get() = session.state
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
    fun beginInvocation(): SharedHubInvocation = admit(inEngine = true)

    private fun admit(inEngine: Boolean): SharedHubInvocation = synchronized(PlaneCarrier) {
        check(draining == null) { "hub_registration_closed" }
        SharedHubInvocation(this, inEngine).also { calls.add(it) }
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
internal class SharedHubInvocation(private val registration: SharedHubRegistration, internal val inEngine: Boolean) {
    private val terminal = CompletableDeferred<Unit>()
    internal suspend fun awaitTerminal() = terminal.await()
    internal fun onTerminal(callback: () -> Unit) { terminal.invokeOnCompletion { callback() } }
    fun confirmCompleted(): Boolean = registration.confirm(this) && terminal.complete(Unit)
}
