package com.pantas.debug.controlplane.flutter

import com.pantas.debug.controlplane.CapabilityScope
import com.pantas.debug.controlplane.CapabilityScopeType
import com.pantas.debug.controlplane.Command
import com.pantas.debug.controlplane.ControlPlane
import com.pantas.debug.controlplane.DebugEvent
import com.pantas.debug.controlplane.HubConnectionState
import com.pantas.debug.controlplane.HubConnectionPhase
import com.pantas.debug.controlplane.HubConfig
import com.pantas.debug.controlplane.HttpSseTransport
import com.pantas.debug.controlplane.Resource
import io.flutter.embedding.engine.plugins.FlutterPlugin
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.Job
import java.util.UUID
import java.util.concurrent.Executor

/**
 * FF001-2: Android FlutterPlugin — the MethodChannel bridge between Dart
 * capabilities and the native Kotlin [ControlPlane] core.
 *
 * Channel: `debug_control_plane/method` (see [ChannelProtocol], FF001-1).
 *
 * Composition (design §3.2):
 *  - [NativeControlPlaneBridge]: reqId-correlated reverse invokes with the
 *    per-send terminal tracking, plus the per-capability event
 *    hot flows fed by `events.emit`.
 *  - [DartCapabilityRegistry]: Decl deserialization (path is a JSON array,
 *    PROTOCOL.md §2.3) into [BridgeCapability] instances registered on the
 *    native plane.
 *  - Plane lifecycle: the plane itself is mounted by the FF002-2 Service
 *    carrier via [PlaneCarrier.mount]; this plugin's `plane.start`/`stop`
 *    drive [ControlPlane.start]/[stop] on it. A fallback self-mount (JVM /
 *    no-carrier environments) builds an [HttpSseTransport] here.
 *
 * attach/detach pairing: [onAttachedToEngine] creates the channel + handler,
 * [onDetachedFromEngine] clears the handler, cancels the scope and unmounts
 * the fallback plane — no channel leak.
 */
class DebugControlPlaneFlutterPlugin : FlutterPlugin, MethodChannel.MethodCallHandler {

    private var channel: MethodChannel? = null
    private var bridge: NativeControlPlaneBridge? = null
    private var routes: EngineChannelRoutes? = null
    private var registry: DartCapabilityRegistry? = null
    private var authStore: PluginDebugAuthStore = processAuthStore
    private var authManager: PluginDebugAuthManager? = null
    private var scope: CoroutineScope? = null
    private var ownsPlane = false
    private var authUpgraded = false
    private var engineEpoch: Long = 0
    private var registrationLedger: EngineRegistrationLedger? = null
    private var hubLease: SharedHubLease? = null
    private var pendingStop: SharedHubClose? = null
    private var operationId: String? = null
    private var stateObserver: Job? = null
    private val registrations = mutableMapOf<BridgeCapabilityIdentity, SharedHubRegistration>()
    private val retiring = mutableSetOf<SharedHubLease>()
    private val hubCloses = mutableMapOf<String, Pair<SharedHubRegistration, SharedHubClose>>()
    private val pendingCloses = java.util.concurrent.ConcurrentHashMap<String, BridgeCapabilityIdentity>()

    companion object {
        private val nextEngineEpoch = java.util.concurrent.atomic.AtomicLong(1)
        private var processAuthStore: PluginDebugAuthStore = InMemoryPluginDebugAuthStore()

        /**
         * R004-FF001: lazily upgrade the process store to a FileBacked one.
         * Returns the current store unchanged unless it is still the untouched
         * initial InMemory working set (host injection via
         * [setAuthStoreForHost] or a prior upgrade disables the upgrade).
         */
        @Synchronized
        private fun upgradeProcessStore(context: android.content.Context): PluginDebugAuthStore {
            val current = processAuthStore
            if (current !is InMemoryPluginDebugAuthStore) return current
            val upgraded = FileBackedPluginDebugAuthStore(context, current)
            processAuthStore = upgraded
            return upgraded
        }
    }

    /** Host/test injection point. The default process store is used otherwise. */
    fun setAuthStoreForHost(store: PluginDebugAuthStore) {
        authStore = store
        authUpgraded = true
        val pluginBridge = bridge
        if (pluginBridge != null) {
            authManager = PluginDebugAuthManager(pluginBridge, authStore)
        }
    }

    override fun onAttachedToEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        // R004-FF001 (design §3.1, plan A lazy upgrade): the first attach that
        // finds the process store still untouched (initial InMemory, no host
        // injection) swaps in a FileBacked decorator over the same working
        // set — tokens survive app restarts (overlay-install keeps filesDir),
        // pending stays memory-only. Idempotent: subsequent attaches and
        // post-injection attaches keep the current store.
        if (!authUpgraded) {
            authStore = upgradeProcessStore(binding.applicationContext)
            authUpgraded = true
            // Zero-copy migration: the FileBacked store wraps the pre-upgrade
            // InMemory working set as its delegate — flush it to disk once.
            (authStore as? FileBackedPluginDebugAuthStore)?.persistNow()
        } else {
            authStore = processAuthStore
        }
        attachChannel(binding.binaryMessenger, Executor { command ->
            android.os.Handler(android.os.Looper.getMainLooper()).post(command)
        })
    }

    internal fun attachChannel(messenger: BinaryMessenger, mainExecutor: Executor) =
        attachChannel(MethodChannel(messenger, ChannelProtocol.METHOD_CHANNEL), mainExecutor, messenger)

    internal fun attachChannel(methodChannel: MethodChannel, mainExecutor: Executor, messengerKey: Any = methodChannel) {
        engineEpoch = nextEngineEpoch.getAndIncrement()
        registrationLedger = EngineRegistrationLedger(engineEpoch)
        val pluginScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
        val pluginBridge = NativeControlPlaneBridge(methodChannel, pluginScope, mainExecutor)
        channel = methodChannel
        scope = pluginScope
        bridge = pluginBridge
        authManager = PluginDebugAuthManager(pluginBridge, authStore)
        registry = DartCapabilityRegistry(pluginBridge)
        routes = EngineChannelRoutes.attach(messengerKey, methodChannel, this, mainExecutor)
    }

    override fun onDetachedFromEngine(binding: FlutterPlugin.FlutterPluginBinding) = detachChannel()

    internal fun detachChannel() {
        val oldEpoch = engineEpoch
        val oldRegistry = registry
        val oldBridge = bridge
        val oldScope = scope ?: return
        val oldPlane = PlaneCarrier.plane
        val oldOwned = ownsPlane
        synchronized(PlaneCarrier) {
            releaseHub()
            pendingStop = null
            hubCloses.clear()
            registrationLedger = null
            engineEpoch = 0
        }
        oldBridge?.let {
            it.detachWaiters()
            routes?.detach(this, oldEpoch, it)
        }
        routes = null
        channel = null
        registry = null
        bridge = null
        authManager = null
        scope = null
        ownsPlane = false
        val closes = pendingCloses.keys.toMutableList()
        pendingCloses.clear()
        oldRegistry?.identities()?.forEach { identity ->
            oldBridge?.teardownCapability(identity)
            if (oldPlane != null) {
                try {
                    val capScope = if (identity.type == CapabilityScopeType.PAGE) CapabilityScope.page(identity.pageId!!) else CapabilityScope.app()
                    closes.add(oldPlane.closeBegin(capScope, identity.capId))
                } catch (_: Exception) { /* already closing or plane stopped */ }
            }
        }
        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
            try {
                closes.forEach { id -> try { oldPlane?.closeAwait(id) } catch (_: Exception) { } }
                if (oldOwned && PlaneCarrier.plane === oldPlane) {
                    oldPlane?.stop()
                    if (PlaneCarrier.plane === oldPlane) PlaneCarrier.unmount()
                }
            } finally { oldScope.cancel() }
        }
    }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        val pluginBridge = bridge
        val pluginRegistry = registry
        val pluginAuth = authManager
        val pluginScope = scope
        if (pluginBridge == null || pluginRegistry == null || pluginAuth == null || pluginScope == null) {
            result.error("not_attached", "plugin detached", null)
            return
        }
        when (call.method) {
            ChannelProtocol.ENGINE_DESCRIBE -> result.success(mapOf(ChannelProtocol.ENGINE_EPOCH to engineEpoch))

            ChannelProtocol.PLANE_START_HUB -> {
                val config = try {
                    HubConfig(
                        call.argument<String>(ChannelProtocol.HUB_URL).orEmpty(),
                        call.argument<String>(ChannelProtocol.DEVICE_ID).orEmpty(),
                        call.argument<String>(ChannelProtocol.DEVICE_NAME).orEmpty(),
                        call.argument<String>(ChannelProtocol.APP_ID).orEmpty(),
                        call.argument<String>(ChannelProtocol.APP_NAME).orEmpty(),
                    ).also { it.validate() }
                } catch (error: Exception) {
                    result.error(ChannelProtocol.ERROR_INVALID_ARGUMENTS, error.message, null)
                    return
                }
                channelResult(result) {
                    synchronized(PlaneCarrier) {
                        validateEpochIfPresent(call)
                        check(operationId == null) { "hub_already_started" }
                        val prepared = hubLease
                        val lease = prepared ?: PlaneCarrier.prepareHub(engineEpoch)
                        try {
                            lease.start(config)
                        } catch (cause: Exception) {
                            if (prepared == null) lease.release()
                            throw cause
                        }
                        hubLease = lease
                        pendingStop = null
                        val operation = UUID.randomUUID().toString()
                        val epoch = engineEpoch
                        operationId = operation
                        stateObserver = pluginScope.launch {
                            lease.state.collect { state ->
                                pluginBridge.publishHubState(statePayload(epoch, operation, state)) {
                                    synchronized(PlaneCarrier) { operation == operationId && epoch == engineEpoch && lease.exit == null }
                                }
                            }
                        }
                        statePayload(epoch, operation, lease.state.value)
                    }
                }
            }

            ChannelProtocol.PLANE_HUB_STATE -> channelResult(result) {
                synchronized(PlaneCarrier) {
                    validateOperation(call)
                    check(hubLease?.exit == null) { "hub_lease_released" }
                    statePayload(engineEpoch, operationId, if (operationId == null) null else hubLease?.state?.value)
                }
            }

            ChannelProtocol.CAPABILITY_RESOLVE_OR_ABORT -> channelResult(result) {
                val ledger = registrationLedger ?: error("not_attached")
                val id = call.argument<String>(ChannelProtocol.REGISTRATION_ID) ?: error("invalid_request")
                mapOf("status" to ledger.resolveOrAbort(requireEpoch(call), id))
            }

            ChannelProtocol.CAPABILITY_CLOSE_BEGIN -> channelResult(result) {
                synchronized(PlaneCarrier) {
                    requireEpoch(call)
                    val capId = call.argument<String>("capId") ?: error("invalid_request")
                    val capScope = parseScope(call)
                    val key = identityOf(capScope, capId)
                    val registration = registrations[key]
                    val invocation = call.argument<String>(ChannelProtocol.INVOCATION_ID)
                    val closeId = if (registration != null) {
                        val ledger = checkNotNull(registrationLedger)
                        require(ledger.idFor(key) == call.argument<String>(ChannelProtocol.REGISTRATION_ID)) { "invalid_request" }
                        if (invocation != null) require(PlaneCarrier.isKnownInvocation(invocation)) { "unknown_invocation_id" }
                        val close = registration.close()
                        hideRegistration(key)
                        UUID.randomUUID().toString().also { hubCloses[it] = registration to close }
                    } else {
                        require(call.argument<Any>(ChannelProtocol.REGISTRATION_ID) == null && pluginRegistry.isLegacy(key)) { "invalid_request" }
                        val plane = PlaneCarrier.plane ?: error("not_started")
                        plane.closeBegin(capScope, capId, invocation).also { pendingCloses[it] = key }
                    }
                    mapOf(ChannelProtocol.CLOSE_ID to closeId)
                }
            }

            ChannelProtocol.CAPABILITY_CLOSE_AWAIT -> {
                val id = call.argument<String>(ChannelProtocol.CLOSE_ID)
                val invocation = call.argument<String>(ChannelProtocol.INVOCATION_ID)
                val hub = try {
                    synchronized(PlaneCarrier) {
                        requireEpoch(call)
                        require(id != null) { "invalid_request" }
                        val entry = hubCloses[id]
                        require(entry != null || pendingCloses.containsKey(id)) { "invalid_request" }
                        if (entry != null && invocation != null) {
                            check(!entry.first.ownsInvocation(invocation)) { ChannelProtocol.ERROR_SCOPE_CLOSE_REENTRANT }
                            require(PlaneCarrier.isKnownInvocation(invocation)) { "unknown_invocation_id" }
                        }
                        entry
                    }
                } catch (error: Exception) {
                    result.error(error.message ?: "invalid_request", error.message, null)
                    return
                }
                val plane = PlaneCarrier.plane
                pluginScope.launch {
                    try {
                        if (hub != null) {
                            hub.second.awaitCleanup()
                            synchronized(PlaneCarrier) { hubCloses.remove(id) }
                        } else {
                            checkNotNull(plane).closeAwait(id!!, invocation)
                            pendingCloses.remove(id)?.let { identity ->
                                pluginRegistry.remove(identity.scope(), identity.capId)
                                pluginBridge.teardownCapability(identity)
                            }
                        }
                        result.success(null)
                    } catch (error: Exception) { result.error(error.message ?: "invalid_request", error.message, null) }
                }
            }

            ChannelProtocol.PLANE_START -> {
                val address = call.argument<String>("address")
                val port = call.argument<Int>("port") ?: 0
                @Suppress("UNCHECKED_CAST")
                val appMeta = call.argument<Map<String, Any?>>("appMeta")
                // R006: optional authPolicy. Absent keeps the default policy
                // (byte-compatible with 0.5.1); an unknown value fails fast
                // BEFORE the plane is started — no silent fallback (D5).
                val authPolicy = call.argument<String>(ChannelProtocol.AUTH_POLICY)
                    ?: ChannelProtocol.AUTH_POLICY_DEFAULT
                if (authPolicy !in ChannelProtocol.AUTH_POLICY_VALUES) {
                    result.error(
                        ChannelProtocol.ERROR_INVALID_ARGUMENTS,
                        "unknown authPolicy: $authPolicy",
                        null,
                    )
                    return
                }
                pluginScope.launch {
                    try {
                        val plane = ensurePlane(pluginScope, port, appMeta, authPolicy)
                        // Start-once join (R026): the Kotlin core guarantees the
                        // first call really binds and later calls join the
                        // cached result/failure — a carrier plane the Service
                        // already bound is never re-bound here.
                        val uri = plane.start(port)
                        result.success(mapOf("uri" to uri?.toString()))
                    } catch (e: java.net.BindException) {
                        // FF002-3 maps this to Dart SocketException(errorCode=98)
                        // for the R024 degradation catch to reuse unchanged.
                        result.error(ChannelProtocol.ERROR_BIND_FAILED, e.message, null)
                    } catch (e: Throwable) {
                        result.error("internal_error", e.toString(), null)
                    }
                }
            }

            ChannelProtocol.PLANE_STOP_HUB -> {
                val close = try {
                    synchronized(PlaneCarrier) { validateOperation(call); releaseHub() }
                } catch (error: Exception) {
                    result.error(error.message ?: "invalid_request", error.message, null)
                    return
                }
                if (close?.outcomeUnknown == true && close.pendingCleanup) {
                    result.success(mapOf("pendingCleanup" to true, "outcomeUnknown" to true))
                } else pluginScope.launch {
                    try { close?.awaitCleanup(); result.success(null) }
                    catch (error: Exception) { result.error("hub_stop_failed", error.message, null) }
                }
            }

            ChannelProtocol.PLANE_STOP -> {
                synchronized(PlaneCarrier) { releaseHub() }
                pluginScope.launch {
                    try {
                        // R026 ownership (design §1.3): only a plane this
                        // plugin mounted (fallback) is stopped+unmounted here.
                        // A Service-mounted carrier plane outlives a Dart
                        // dispose — its lifecycle belongs to the Service's
                        // onDestroy.
                        if (ownsPlane) {
                            PlaneCarrier.plane?.stop()
                            PlaneCarrier.unmount()
                            ownsPlane = false
                        }
                        result.success(null)
                    } catch (e: Throwable) {
                        result.error("internal_error", e.toString(), null)
                    }
                }
            }

            ChannelProtocol.CAPABILITY_REGISTER -> {
                val capId = call.argument<String>("capId")
                if (capId == null) {
                    result.error("invalid_request", "missing capId", null)
                    return
                }
                val decl = try {
                    parseDecl(call)
                } catch (e: IllegalArgumentException) {
                    result.error("invalid_request", e.message, null)
                    return
                }
                channelResult(result) {
                    synchronized(PlaneCarrier) {
                        val id = call.argument<String>(ChannelProtocol.REGISTRATION_ID)
                        val token = call.argument<String>(ChannelProtocol.EVENT_TOKEN)
                        val key = identityOf(decl.scope, capId)
                        if (id == null && !call.hasArgument(ChannelProtocol.ENGINE_EPOCH)) {
                            check(operationId == null) { "hub_registration_identity_required" }
                            val plane = PlaneCarrier.plane ?: error("not_started")
                            require(token == null || token.isNotBlank()) { "invalid_request" }
                            val cap = pluginRegistry.register(capId, decl, decl.scope, eventToken = token) { plane.currentPageInvocationId() }
                            try { plane.register(cap) } catch (error: Exception) {
                                pluginRegistry.remove(decl.scope, capId)
                                pluginBridge.forgetEvents(key)
                                throw error
                            }
                            null
                        } else {
                            val epoch = requireEpoch(call)
                            require(!id.isNullOrBlank()) { "invalid_request" }
                            val ledger = checkNotNull(registrationLedger)
                            val eventToken = token ?: id
                            val status = ledger.register(epoch, id, key, decl, eventToken) {
                                val existing = hubLease
                                val lease = existing ?: PlaneCarrier.prepareHub(epoch)
                                try {
                                    val cap = pluginRegistry.register(capId, decl, decl.scope, id, epoch)
                                    try {
                                        registrations[key] = lease.register(cap)
                                        pluginBridge.eventPlanes[key] = lease.plane
                                    } catch (error: Exception) {
                                        pluginRegistry.remove(decl.scope, capId)
                                        pluginBridge.forgetEvents(key)
                                        throw error
                                    }
                                    hubLease = lease
                                } catch (error: Exception) {
                                    if (existing == null) lease.release()
                                    throw error
                                }
                            }
                            mapOf("status" to status, ChannelProtocol.EVENT_TOKEN to eventToken)
                        }
                    }
                }
            }

            ChannelProtocol.CAPABILITY_UNREGISTER -> {
                val capId = call.argument<String>("capId")
                if (capId == null) {
                    result.error("invalid_request", "missing capId", null)
                    return
                }
                // KD-3: scope/pageId default to app-only — a legacy
                // unregister(id) never touches page entries sharing the capId.
                val scope = try {
                    parseScope(call)
                } catch (e: IllegalArgumentException) {
                    result.error("invalid_request", e.message, null)
                    return
                }
                val identity = identityOf(scope, capId)
                if (!pluginRegistry.isLegacy(identity) && pluginRegistry.get(scope, capId) != null) {
                    result.error("invalid_request", "use closeBegin with registrationId", null)
                    return
                }
                pluginRegistry.remove(scope, capId)?.let { cap ->
                    PlaneCarrier.plane?.unregisterScoped(cap.scope, cap.id)
                    pluginBridge.teardownCapability(identity)
                }
                result.success(null)
            }

            ChannelProtocol.EVENTS_EMIT -> {
                val capId = call.argument<String>("capId")
                @Suppress("UNCHECKED_CAST")
                val event = call.argument<Map<String, Any?>>("event")
                if (capId == null || event == null) {
                    result.error("invalid_request", "missing capId/event", null)
                    return
                }
                @Suppress("UNCHECKED_CAST")
                val payload = (event["payload"] as? Map<String, Any?>) ?: emptyMap<String, Any?>()
                // KD-3: explicit scope/pageId selects the scoped key directly;
                // omitted fields mirror FF001 Dart `_scopeFor` — the app entry
                // for capId wins, falling back to its first registered key.
                val hasExplicitScope =
                    call.argument<Any?>("scope") != null || call.argument<Any?>("pageId") != null
                val target = if (!hasExplicitScope) {
                    pluginRegistry.resolveEmitTarget(capId)
                } else {
                    try {
                        identityOf(parseScope(call), capId)
                    } catch (e: IllegalArgumentException) {
                        result.error("invalid_request", e.message, null)
                        return
                    }
                }
                // M3: an unregistered scoped key must not getOrPut a permanent
                // flow entry (unbounded eventFlows growth) — reject instead.
                if (!pluginBridge.hasEventSource(target)) {
                    result.error("not_started", "capability $target not registered", null)
                    return
                }
                val eventEpoch = call.argument<Any>(ChannelProtocol.ENGINE_EPOCH).wireEpoch()
                val eventRegistration = call.argument<String>(ChannelProtocol.REGISTRATION_ID)
                val debugEvent = DebugEvent(
                    type = event["type"] as? String ?: "unknown",
                    sequence = 0L,
                    payload = payload,
                )
                var emitted = false
                val accepted = if (pluginRegistry.isLegacy(target)) {
                    if (!call.hasArgument(ChannelProtocol.ENGINE_EPOCH) && eventRegistration == null) {
                        pluginRegistry.emitLegacy(target, call.argument<String>(ChannelProtocol.EVENT_TOKEN)) {
                            emitted = pluginBridge.registeredEventFlow(target)?.let { pluginBridge.emitEvent(target, it, debugEvent) } == true
                        }
                    } else false
                } else {
                    synchronized(PlaneCarrier) {
                        hubLease?.exit == null && registrationLedger?.emitIfActive(
                            eventEpoch, eventRegistration, target, call.argument<String>(ChannelProtocol.EVENT_TOKEN),
                        ) { emitted = pluginBridge.emitHubEvent(target, debugEvent) } == true
                    }
                }
                if (!accepted) {
                    result.error("invalid_request", "stale event registration", null)
                    return
                }
                if (!emitted) {
                    result.error("event_overflow", "event stream terminated after overflow", null)
                    return
                }
                result.success(null)
            }

            ChannelProtocol.CAPABILITY_STATE_UPDATE -> {
                // Accepted no-op (implementer deviation 1, kept): design
                // §3.2.4 planned a native cached-state aggregate updated by
                // this push, but the Kotlin core's Capability.state() is a
                // suspend fun — the per-cap BridgeCapability pulls live state
                // over the reverse invoke instead, so there is no cache to
                // update. The method stays in the protocol for completeness.
                result.success(null)
            }

            ChannelProtocol.CAPABILITY_INVOKE_RESULT, ChannelProtocol.CAPABILITY_STATE_RESULT ->
                replyToDartCall(call, result, pluginBridge)

            ChannelProtocol.AUTH_APPROVE -> {
                val requestId = call.argument<String>("requestId")
                if (requestId == null) {
                    result.error("invalid_request", "missing requestId", null)
                    return
                }
                try {
                    result.success(
                        pluginAuth.approve(
                            requestId,
                            call.argument<Int>("ttlSeconds"),
                            call.argument<String>("clientLabel"),
                        ),
                    )
                } catch (e: IllegalArgumentException) {
                    result.error("invalid_request", e.message, null)
                }
            }

            ChannelProtocol.AUTH_DENY -> {
                val requestId = call.argument<String>("requestId")
                if (requestId == null) {
                    result.error("invalid_request", "missing requestId", null)
                    return
                }
                try {
                    pluginAuth.deny(requestId, call.argument<String>("reason"))
                    result.success(null)
                } catch (e: IllegalArgumentException) {
                    result.error("invalid_request", e.message, null)
                }
            }

            ChannelProtocol.AUTH_REVOKE -> {
                try {
                    pluginAuth.revoke(
                        call.argument<String>("tokenId"),
                        call.argument<Boolean>("all") ?: false,
                    )
                    result.success(null)
                } catch (e: IllegalArgumentException) {
                    result.error("invalid_request", e.message, null)
                }
            }

            ChannelProtocol.AUTH_STATUS -> {
                result.success(pluginAuth.status(call.argument<String>("requestId")))
            }

            else -> result.notImplemented()
        }
    }

    // -------------------------------------------------------------------------
    // Internals
    // -------------------------------------------------------------------------

    private fun requireEpoch(call: MethodCall): Long {
        val epoch = call.argument<Any>(ChannelProtocol.ENGINE_EPOCH).wireEpoch()
        require(epoch != null && epoch == engineEpoch && epoch != 0L) { "invalid_request" }
        return epoch
    }

    private fun validateEpochIfPresent(call: MethodCall) {
        if (call.hasArgument(ChannelProtocol.ENGINE_EPOCH)) requireEpoch(call)
    }

    private fun validateOperation(call: MethodCall) {
        validateEpochIfPresent(call)
        if (call.hasArgument(ChannelProtocol.OPERATION_ID))
            require(call.argument<String>(ChannelProtocol.OPERATION_ID) == operationId) { "stale_operation" }
    }

    private fun statePayload(epoch: Long, operation: String?, state: HubConnectionState?) = buildMap<String, Any?> {
        put(ChannelProtocol.ENGINE_EPOCH, epoch)
        put(ChannelProtocol.OPERATION_ID, operation)
        put("phase", (state?.phase ?: HubConnectionPhase.STOPPED).name.lowercase())
        state?.generation?.let { put(ChannelProtocol.GENERATION, it) }
        state?.error?.let { put("error", it) }
    }

    private fun channelResult(result: MethodChannel.Result, action: () -> Any?) {
        val value = try { action() } catch (error: Exception) {
            val message = error.message
            val code = if (message?.startsWith("Capability already registered") == true) ChannelProtocol.ERROR_DUPLICATE
                       else message ?: "invalid_request"
            result.error(code, message, null)
            return
        }
        result.success(value)
    }

    private fun BridgeCapabilityIdentity.scope() =
        if (type == CapabilityScopeType.PAGE) CapabilityScope.page(pageId!!) else CapabilityScope.app()

    private fun hideRegistration(key: BridgeCapabilityIdentity) {
        registrations.remove(key)
        registrationLedger?.release(key)
        registry?.remove(key.scope(), key.capId)
        bridge?.forgetEvents(key)
    }

    /** Called under the owner lock. Invalidate queued state callbacks before starting cleanup. */
    private fun releaseHub(): SharedHubClose? {
        operationId = null
        stateObserver?.cancel()
        stateObserver = null
        val lease = hubLease ?: return pendingStop
        hubLease = null
        val close = lease.release()
        pendingStop = close
        registrations.keys.toList().forEach(::hideRegistration)
        retiring.add(lease)
        close.whenFinished {
            synchronized(PlaneCarrier) {
                retiring.remove(lease)
                if (pendingStop === close) pendingStop = null
            }
        }
        return close
    }

    /** Trusted host callback, after destruction of the identified engine has completed. */
    fun confirmEngineTerminated(engineEpoch: Long) = synchronized(PlaneCarrier) {
        require(this.engineEpoch != engineEpoch) { "engine_still_attached" }
        retiring.filter { it.engine == engineEpoch }.forEach { it.confirmEnvironmentTerminated() }
    }

    private suspend fun ensurePlane(
        pluginScope: CoroutineScope,
        port: Int,
        appMeta: Map<String, Any?>?,
        authPolicy: String,
    ): ControlPlane {
        // R026 (design §1.2): a Service-mounted carrier plane is JOINED, not
        // replaced — but the Dart-side identity fields are post-injected via
        // updateAppMeta so /hello carries them (C2). A null appMeta keeps the
        // plane's existing one (a late join without identity must not wipe
        // what the Service set).
        // R006: the policy of an already-mounted plane is immutable — a JOIN
        // never rebuilds its auth manager (start-time assembly semantics).
        PlaneCarrier.plane?.let {
            it.updateAppMeta(appMeta?.let { meta -> { meta } })
            return it
        }
        // Fallback self-mount (JVM / no-carrier). The Dart-requested port is
        // passed through to the transport (C4): port=0 keeps the OS-pick
        // semantics, an explicit port pins the bind.
        // R006 (design §4.2): three-policy assembly. `default` keeps the
        // attach-time authManager; `auto` rebuilds it over the same bridge/
        // store with autoApprove=true; `none` mounts with no auth gate.
        val manager = when (authPolicy) {
            ChannelProtocol.AUTH_POLICY_NONE -> null
            ChannelProtocol.AUTH_POLICY_AUTO -> {
                val pluginBridge = bridge
                    ?: throw IllegalStateException("bridge not attached for authPolicy=auto")
                PluginDebugAuthManager(pluginBridge, authStore, autoApprove = true)
            }
            else -> authManager
        }
        val transport = HttpSseTransport(pluginScope, port)
        val plane = PlaneCarrier.mount(transport, pluginScope, manager) { appMeta ?: emptyMap() }
        ownsPlane = true
        return plane
    }

    /** Deserialize the register Decl payload (path is a JSON array, §2.3). */
    private fun parseDecl(call: MethodCall): CapabilityDecl {
        @Suppress("UNCHECKED_CAST")
        val resourcesRaw = call.argument<List<Map<String, Any?>>>("resources") ?: emptyList()
        @Suppress("UNCHECKED_CAST")
        val commandsRaw = call.argument<List<Map<String, Any?>>>("commands") ?: emptyList()
        val resources = resourcesRaw.mapIndexed { index, raw ->
            Resource(
                method = raw["method"] as? String ?: "GET",
                path = parsePath(raw["path"], "resources[$index]"),
                description = raw["description"] as? String,
            )
        }
        val commands = commandsRaw.mapIndexed { index, raw ->
            Command(
                method = raw["method"] as? String ?: "POST",
                path = parsePath(raw["path"], "commands[$index]"),
                description = raw["description"] as? String,
            )
        }
        return CapabilityDecl(resources, commands, parseScope(call, validatePageId = true))
    }

    /**
     * KD-2: parse the optional `scope`/`pageId` channel fields. Missing
     * `scope` defaults to app (legacy Dart versions / hand-built payloads);
     * unknown wire values and page scopes without a non-blank pageId throw
     * IAE (mapped to `invalid_request` upstream). `pageName` is display
     * metadata only — never part of the identity.
     */
    private fun parseScope(call: MethodCall, validatePageId: Boolean = true): CapabilityScope {
        val rawScope = call.argument<Any?>("scope")
        val type = if (rawScope == null) {
            CapabilityScopeType.APP
        } else {
            CapabilityScopeType.fromWire(rawScope as String)
        }
        val pageId = call.argument<String>("pageId")?.trim()?.takeIf { it.isNotEmpty() }
        if (validatePageId && type == CapabilityScopeType.PAGE && pageId == null) {
            throw IllegalArgumentException("scope=page requires a non-blank pageId")
        }
        return when (type) {
            CapabilityScopeType.APP -> CapabilityScope.app()
            CapabilityScopeType.PAGE ->
                CapabilityScope.page(
                    pageId = pageId,
                    pageName = call.argument<String>("pageName"),
                )
        }
    }

    private fun identityOf(
        scope: CapabilityScope,
        capId: String,
    ): BridgeCapabilityIdentity = BridgeCapabilityIdentity(scope.type, scope.pageId, capId)

    private fun parsePath(raw: Any?, where: String): List<String> {
        if (raw is List<*>) {
            return raw.map { it?.toString() ?: throw IllegalArgumentException("$where path segment null") }
        }
        throw IllegalArgumentException(
            "$where.path must be a JSON array of strings (PROTOCOL.md §2.3), got: $raw",
        )
    }
}

private fun replyToDartCall(call: MethodCall, result: MethodChannel.Result, target: NativeControlPlaneBridge): Boolean {
    if (call.method != ChannelProtocol.CAPABILITY_INVOKE_RESULT && call.method != ChannelProtocol.CAPABILITY_STATE_RESULT) return false
    val id = call.argument<Any>("reqId").wireEpoch()
    @Suppress("UNCHECKED_CAST")
    val payload = call.arguments as? Map<String, Any?> ?: emptyMap()
    val accepted = when {
        id == null -> false
        call.method == ChannelProtocol.CAPABILITY_INVOKE_RESULT -> target.completeInvoke(id, payload)
        else -> {
            @Suppress("UNCHECKED_CAST")
            val state = payload["state"] as? Map<String, Any?>
            state != null && target.completeState(id, state, payload)
        }
    }
    if (accepted) result.success(null) else result.error("invalid_request", "invalid reply", null)
    return true
}

/** Flutter installs one handler per messenger and channel name. A new attachment shares
 * that handler with sent calls still awaiting positive terminal evidence from an older epoch. */
private class EngineChannelRoutes(
    private val messengerKey: Any,
    private val channel: MethodChannel,
    private val mainExecutor: Executor,
) : MethodChannel.MethodCallHandler {
    private var active: DebugControlPlaneFlutterPlugin? = null
    private val detached = mutableMapOf<Long, NativeControlPlaneBridge>()

    companion object {
        private val installed = java.util.IdentityHashMap<Any, EngineChannelRoutes>()

        fun attach(key: Any, channel: MethodChannel, plugin: DebugControlPlaneFlutterPlugin, executor: Executor) =
            synchronized(installed) {
                installed.getOrPut(key) {
                    EngineChannelRoutes(key, channel, executor).also { channel.setMethodCallHandler(it) }
                }.also { it.active = plugin }
            }
    }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        val reply = call.method == ChannelProtocol.CAPABILITY_INVOKE_RESULT || call.method == ChannelProtocol.CAPABILITY_STATE_RESULT
        val epoch = if (reply) call.argument<Any>(ChannelProtocol.ENGINE_EPOCH).wireEpoch() else null
        val (plugin, oldBridge) = synchronized(installed) { active to detached[epoch] }
        when {
            oldBridge != null -> replyToDartCall(call, result, oldBridge)
            plugin != null -> plugin.onMethodCall(call, result)
            reply -> result.error("invalid_request", "invalid reply", null)
            else -> result.error("not_attached", "engine detached", null)
        }
    }

    fun detach(plugin: DebugControlPlaneFlutterPlugin, epoch: Long, bridge: NativeControlPlaneBridge) {
        // The owner has synchronously closed admissions before this snapshot.
        val inFlight = bridge.unconfirmedInvocations()
        synchronized(installed) {
            if (active === plugin) active = null
            if (inFlight.isEmpty()) {
                uninstallIfIdle()
                return
            }
            detached[epoch] = bridge
        }
        val remaining = java.util.concurrent.atomic.AtomicInteger(inFlight.size)
        inFlight.forEach { invocation ->
            invocation.onTerminal {
                if (remaining.decrementAndGet() == 0) mainExecutor.execute {
                    synchronized(installed) {
                        detached.remove(epoch)
                        uninstallIfIdle()
                    }
                }
            }
        }
    }

    /** Called on the platform thread with installed locked. A later attachment owns its route. */
    private fun uninstallIfIdle() {
        if (active == null && detached.isEmpty() && installed[messengerKey] === this) {
            channel.setMethodCallHandler(null)
            installed.remove(messengerKey)
        }
    }
}
