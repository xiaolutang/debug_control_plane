package com.pantas.debug.controlplane

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.async
import kotlinx.coroutines.launch
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.withContext
import kotlinx.coroutines.CancellationException
import kotlin.coroutines.AbstractCoroutineContextElement
import kotlin.coroutines.CoroutineContext
import java.util.concurrent.atomic.AtomicLong

/**
 * The debug control plane — Kotlin mirror of Dart `control_plane.dart`
 * (PROTOCOL.md is the authoritative spec).
 *
 * Composition:
 *  - capability registry (insertion-ordered; duplicate scoped ids rejected),
 *  - system routes `/hello` `/state` `/events` (§1, plane-owned, GET-only,
 *    win over capability declarations),
 *  - flat prefix-less dispatch with `{name}` single-segment placeholders,
 *    first-match-wins in registration order (§2.4),
 *  - SharedFlow event bus with a global monotonic sequence (§3.1),
 *  - error funnel mapping [RouteFailure] and arbitrary exceptions to the
 *    `{ok:false, code, message}` contract (§4).
 *
 * All aggregation APIs are `suspend` — no `runBlocking` anywhere (Android
 * ANR guard, S3 §5). The [CoroutineScope] is injected; lifecycle belongs to
 * the caller (FF002-2 Service carrier).
 *
 * Registry revision (PROTOCOL.md appendix I.2, R009-BF003): [scopeRevision]
 * is a monotonic non-negative counter in the JSON safe-integer domain
 * `0..[MAX_REGISTRY_REVISION]`, bumped inside the same registry [lock] as
 * every schema commit (register / closeBegin / stop cleanup — DEC-R009-04).
 * The commit facts are observable in-lock via [observeCommittedRevision] and
 * copyable via [snapshot]. A commit that would exceed the bound enters the
 * terminal, in-instance-irreversible exhausted state (fail-closed): new
 * registrations and old selector calls are rejected, local destruction
 * stays allowed, the revision freezes at the bound (no wraparound, no
 * reset); a fresh instance restarts from zero.
 */
class ControlPlane(
    private val transport: Transport,
    private val scope: CoroutineScope,
    appMeta: (suspend () -> Map<String, Any?>)? = null,
) {

    private val lock = Any()

    /**
     * The current `/hello` appMeta supplier. Replaceable after construction
     * via [updateAppMeta] (R026 ownership model: the Service mounts the plane
     * first, Dart injects its identity fields when it calls `plane.start` —
     * the next `/hello` picks them up).
     */
    @Volatile
    private var appMeta: (suspend () -> Map<String, Any?>)? = appMeta

    /** Insertion-ordered registry (PROTOCOL.md §2.2: registeredCapabilities order = registration order). */
    private val _capabilities = LinkedHashMap<ScopedCapabilityKey, CapabilityEntry>()

    /** Per-capability event collection jobs (unregister cancels cleanly). */
    private val _eventSubscriptions = LinkedHashMap<ScopedCapabilityKey, Job>()

    /** Global event bus (BF002-4). */
    private val bus = EventBus()

    /** Transport broadcast bridge: bus -> transport.broadcast. */
    private var pipeJob: Job? = null

    // -------------------------------------------------------------------------
    // Start-once lifecycle state (R026: the Service owns the server, other
    // callers join — design §1.1)
    // -------------------------------------------------------------------------

    /**
     * Guards ONLY the three plain fields below. Hard rule (design review
     * high#1): never suspend inside `synchronized(lifecycleLock)` — the lock
     * covers state reads/writes and job creation only; every await/join
     * happens outside.
     */
    private val lifecycleLock = Any()

    /** Cached successful bind result — later starts join this URI. */
    private var startResult: java.net.URI? = null

    /** Cached failure — rethrown to every later caller until [stop] clears. */
    private var startFailure: Throwable? = null

    /** The in-flight bind (concurrent callers await this Deferred). */
    private var startJob: Deferred<java.net.URI>? = null

    /**
     * Identity token of the current bind attempt. [stop] rotates it, so an
     * in-flight bind completing after a stop can detect it is stale and skip
     * the cache writes (never cache a result for a torn-down server).
     */
    private var startAttempt: Any = Any()

    /** Process-wide monotonic sequence counter, shared across capabilities, starts at 0 (§3.1). */
    private val nextSequence = AtomicLong(0L)

    /** Monotonic registry mirror revision for scope-aware capability metadata. */
    private var scopeRevision: Long = 0L

    /**
     * Terminal fail-closed state (appendix I.2): the revision reached the
     * safe-integer bound and can never bump again in THIS instance. Set
     * once, under [lock]; no reset path exists.
     */
    private var registryExhausted = false

    /**
     * Committed-revision observers (R009-BF003). Installed and notified
     * inside the registry [lock] only — see [observeCommittedRevision].
     */
    private val committedRevisionListeners = mutableListOf<(Long) -> Unit>()

    /** Exhaustion observers — notified once, inside [lock]. See [observeRevisionExhausted]. */
    private val exhaustedListeners = mutableListOf<() -> Unit>()

    private var nextCloseId = 0L
    private val closing = mutableMapOf<String, Pair<CapabilityEntry, CompletableDeferred<Unit>>>()
    private val closingJobs = mutableMapOf<String, Job?>()
    private var nextInvocationId = 0L
    private val invocations = mutableMapOf<String, CapabilityEntry>()
    private var stoppingRegistry = false
    private var stopCompletion: CompletableDeferred<Unit>? = null

    /** The global event bus hot stream (transports / tests collect). */
    val eventBus: kotlinx.coroutines.flow.SharedFlow<DebugEvent> get() = bus.shared

    fun subscribeHubEvents(eventTypes: Set<String> = emptySet()): HubEventSubscription =
        bus.subscribeHub(eventTypes = eventTypes)

    fun failHubEventSource(source: Any) = bus.failHubSource(source)

    fun clearHubEventSource(source: Any) = bus.clearHubSource(source)

    /** All registered capability ids, in registration order. Legacy/debug view only. */
    val registeredIds: Set<String>
        get() = synchronized(lock) { _capabilities.values.map { it.capability.id }.toSet() }

    // -------------------------------------------------------------------------
    // Registry
    // -------------------------------------------------------------------------

    /**
     * Register [cap]. Throws [IllegalArgumentException] if a capability with
     * the same scoped identity is already registered (Dart throws StateError;
     * Kotlin convention maps it to require/IllegalArgumentException — same
     * startup-time semantics, not an HTTP error).
     */
    fun register(cap: Capability) { registerEntry(cap) }

    /** The handle follows this occurrence even if a service removes it and registers the same object again. */
    fun registerOwned(cap: Capability): CapabilityRegistration {
        val entry = registerEntry(cap)
        val key = ScopedCapabilityKey.from(entry.scope, cap.id)
        return object : CapabilityRegistration {
            private var ownCloseId: String? = null

            override fun closeBegin() {
                synchronized(lock) {
                    if (_capabilities[key] === entry) ownCloseId = closeBegin(entry.scope, key.capabilityId)
                }
            }

            override suspend fun closeAwait() {
                val current = currentCoroutineContext()[PageInvocation]
                check(current?.entry !== entry) { "scope_close_reentrant" }
                entry.drained.await()
                entry.collector.join()
                synchronized(lock) {
                    ownCloseId?.let { closing.remove(it); closingJobs.remove(it) }
                }
            }
        }
    }

    private fun registerEntry(cap: Capability): CapabilityEntry {
        val declarations = cap.resources().map { it.toDeclMap() }
        val commands = cap.commands().map { it.toDeclMap() }
        // BF002-4: one collection job per capability, forwarding into the
        // bus (hot-source consumer side; the plane assigns the sequence).
        // Job created + stored inside the same lock as the registry insert,
        // so a concurrent unregister of the same id can never miss it (an
        // orphaned, uncancelled collection job would leak the capability).
        val entry = synchronized(lock) {
            check(!stoppingRegistry) { "plane_stopping" }
            val key = ScopedCapabilityKey.from(cap.scope, cap.id)
            require(!_capabilities.containsKey(key)) {
                "Capability already registered: ${key.describe()}"
            }
            // Fail-closed (appendix I.2): a commit that cannot bump the
            // revision is rejected BEFORE any mutation — no partial insert.
            val revision = commitNextRevision()
                ?: throw IllegalStateException("registry_revision_exhausted")
            val inserted = CapabilityEntry(
                capability = cap,
                scope = cap.scope,
                scopeRevision = revision,
            )
            inserted.declaration = buildMap {
                put("id", cap.id)
                put("scope", inserted.scope.type.wireValue)
                if (inserted.scope.type == CapabilityScopeType.PAGE) put("pageId", inserted.scope.pageId)
                if (inserted.scope.pageName != null) put("pageName", inserted.scope.pageName)
                put("scopeRevision", inserted.scopeRevision)
                put("resources", declarations)
                put("commands", commands)
            }
            _capabilities[key] = inserted
            inserted.collector = scope.launch {
                cap.events().collect { raw ->
                    bus.emit(raw.copy(sequence = nextSequence.getAndIncrement()))
                }
            }
            _eventSubscriptions[key] = inserted.collector
            inserted
        }
        emitScopeChanged("registered", entry)
        return entry
    }

    /** Unregister the app-scoped capability with [id]. No-op if not registered. */
    fun unregister(id: String) {
        unregisterScoped(CapabilityScope.app(), id)
    }

    /** Unregister one scoped capability. Missing scoped keys are a no-op. */
    fun unregisterScoped(scope: CapabilityScope, capabilityId: String) {
        val id = synchronized(lock) {
            val key = ScopedCapabilityKey.from(scope, capabilityId)
            if (!_capabilities.containsKey(key)) return
            closeBegin(scope, capabilityId)
        }
        // Fire-and-forget: a concurrent stop() may drain this same closeId
        // first, after which closeAwait legitimately reports
        // unknown_close_id — the close is complete either way, so the
        // outcome must not surface as an unhandled coroutine exception.
        this.scope.launch { try { closeAwait(id) } catch (_: IllegalStateException) { } }
    }

    /**
     * Atomic registry snapshot for the connection layer (client design §4
     * `snapshotResult`): the revision and the declarations are copied inside
     * the same [lock] boundary as the commits, so a snapshot can never mix a
     * revision with older/newer declarations. Readable in the exhausted
     * state — fail-closed forbids commits, not reads.
     */
    fun snapshot(): RegistrySnapshot = synchronized(lock) {
        RegistrySnapshot(
            registryRevision = scopeRevision,
            capabilities = _capabilities.values.map { copyDeclaration(it) },
        )
    }

    /** Consistent declaration snapshot; never invokes capability state handlers. Same lock and source as [snapshot]. */
    fun capabilitySnapshot(): Map<String, Any?> {
        val snap = snapshot()
        return mapOf("registryRevision" to snap.registryRevision, "capabilities" to snap.capabilities)
    }

    /**
     * Observe committed registry revisions (DEC-R009-04, registry side):
     * every registration, unregistration ([closeBegin]) and `stop` cleanup
     * that bumps the revision notifies installed listeners with the new
     * value. Dispatch is synchronous INSIDE the registry [lock] — the
     * notification leaves in the same critical section as the commit, so an
     * installed observer can never miss a commit. Values arrive strictly
     * increasing (merging by max is the consumer's concern, BF005 outbox).
     *
     * The listener is invoked once at install time with the CURRENT
     * committed revision (baseline, client design §5: install the observer
     * and record the baseline in the same lock — no loss gap).
     *
     * Callback constraints (hard rule: never suspend inside `lock`): the
     * listener must not block, must not throw (a throw would surface inside
     * the caller's critical section, after the bump but before the registry
     * mutation), must not call the plane's `suspend` APIs and must not wait
     * on the registry lock from another thread — record and return; dispatch
     * network writes from outside the lock (BF005).
     */
    fun observeCommittedRevision(listener: (Long) -> Unit) {
        synchronized(lock) {
            committedRevisionListeners.add(listener)
            listener(scopeRevision)
        }
    }

    /**
     * Observe the terminal revision exhaustion (appendix I.2 fail-closed):
     * fired exactly once when the registry enters the state where the
     * revision can no longer bump, dispatched inside the registry [lock]
     * (same callback constraints as [observeCommittedRevision]). Installing
     * after the transition still delivers the notification immediately —
     * installation has no loss gap. Closing the real hub connection on this
     * signal is BF005's duty; this is the testable registry-side signal.
     */
    fun observeRevisionExhausted(listener: () -> Unit) {
        synchronized(lock) {
            exhaustedListeners.add(listener)
            if (registryExhausted) listener()
        }
    }

    /**
     * TEST-ONLY (test design §2 "revision 耗尽"): pin the registry revision
     * to probe the safe-integer boundary. Internal visibility keeps it out
     * of the public API surface — production code mutates the revision only
     * through real commits ([commitNextRevision]).
     */
    internal fun injectScopeRevisionForTesting(revision: Long) {
        synchronized(lock) {
            require(revision in 0L..MAX_REGISTRY_REVISION) {
                "injected revision must stay within 0..$MAX_REGISTRY_REVISION"
            }
            check(!registryExhausted) { "registry_revision_exhausted" }
            scopeRevision = revision
        }
    }

    /**
     * Commit one revision bump. CALLER MUST HOLD [lock] — the bump, the
     * observer notification and the exhausted transition all happen inside
     * the same critical section as the registry mutation (DEC-R009-04
     * registry side: the commit fact is recorded in-lock; the network send
     * it implies stays out-of-lock — BF005).
     *
     * Returns the new revision, or `null` when the revision is already at
     * the safe-integer bound: the registry then enters the terminal
     * exhausted state and the revision freezes there. Registration call
     * sites must treat `null` as a rejection (fail-closed); local
     * destruction call sites proceed with the frozen value.
     */
    private fun commitNextRevision(): Long? {
        if (scopeRevision >= MAX_REGISTRY_REVISION) {
            enterExhaustedLocked()
            return null
        }
        scopeRevision += 1
        committedRevisionListeners.forEach { it(scopeRevision) }
        return scopeRevision
    }

    /** Terminal fail-closed transition (caller holds [lock]); one-shot, never resets. */
    private fun enterExhaustedLocked() {
        if (registryExhausted) return
        registryExhausted = true
        exhaustedListeners.forEach { it() }
    }

    @JvmOverloads
    fun closeBegin(scope: CapabilityScope, capabilityId: String, invocationId: String? = null): String {
        val (id, entry, revision) = synchronized(lock) {
            if (invocationId != null && !invocations.containsKey(invocationId)) throw IllegalStateException("unknown_invocation_id")
            val key = ScopedCapabilityKey.from(scope, capabilityId)
            val entry = _capabilities.remove(key) ?: throw IllegalStateException("capability_not_found")
            val collector = _eventSubscriptions.remove(key)
            collector?.cancel()
            val completion = entry.drained
            if (entry.inFlight == 0) completion.complete(Unit)
            val id = "close-${++nextCloseId}"
            closing[id] = entry to completion
            closingJobs[id] = collector
            // Local destruction stays allowed in the exhausted state — the
            // revision then freezes at the bound instead of overflowing
            // (appendix I.2: "仍允许本地页面关闭和销毁，不回绕").
            Triple(id, entry, commitNextRevision() ?: scopeRevision)
        }
        emitScopeChanged("unregistered", entry, revision)
        return id
    }

    suspend fun currentPageInvocationId(): String? = currentCoroutineContext()[PageInvocation]?.id

    @JvmOverloads
    suspend fun closeAwait(closeId: String, invocationId: String? = null) {
        val item = synchronized(lock) { closing[closeId] } ?: throw IllegalStateException("unknown_close_id")
        val current = currentCoroutineContext()[PageInvocation]
        if (current != null && invocationId != null && current.id != invocationId) throw IllegalStateException("invocation_identity_mismatch")
        val id = current?.id ?: invocationId
        if (id != null) {
            val entry = synchronized(lock) { invocations[id] } ?: throw IllegalStateException("unknown_invocation_id")
            if (entry === item.first) throw IllegalStateException("scope_close_reentrant")
        }
        val collector = synchronized(lock) { closingJobs[closeId] }
        item.second.await()
        collector?.join()
        synchronized(lock) {
            if (closing[closeId] === item) { closing.remove(closeId); closingJobs.remove(closeId) }
        }
    }

    // -------------------------------------------------------------------------
    // Lifecycle
    // -------------------------------------------------------------------------

    /**
     * Start the transport — **start-once with shared result** (R026).
     *
     * First call performs the real bind (dispatcher first, then
     * [Transport.bind], Dart `start()` order) and caches the outcome; later
     * calls join: the same URI is returned, the same cached failure is
     * rethrown, and a concurrent caller awaits the in-flight bind instead of
     * issuing a second one.
     *
     * Ownership model (design §1.1): the Service owns the server lifecycle;
     * `plane.start` from any other caller (e.g. the plugin's PLANE_START) is
     * a join, not a second bind — a double NanoHTTPD bind leaves a broken
     * accept loop (EADDRINUSE + hot-spinning dead socket).
     *
     * Concurrency: [lifecycleLock] never suspends. Bind results are cached by
     * the async body itself (try/catch/finally), so a cancelled first caller
     * cannot lose the cache for the joiners.
     */
    suspend fun start(port: Int): java.net.URI {
        // Two-phase read: decide under the lock — cache hits return/throw the
        // cached outcome right there (throwing inside `synchronized` still
        // releases the monitor; nothing suspended is held) — then await
        // outside it.
        val join: Deferred<java.net.URI> = synchronized(lifecycleLock) {
            startResult?.let { return it }    // joined success
            startFailure?.let { throw it }    // joined failure — callers see the original instance
            val attempt = startAttempt
                startJob ?: scope.async(start = CoroutineStart.UNDISPATCHED) {
                    // The async body owns the cache writes (design hard rule
                    // 2): even if the first caller is cancelled, joiners
                    // still see the outcome.
                    try {
                        doStart(port, attempt).also { uri ->
                            synchronized(lifecycleLock) {
                                // stop() during the bind wins:
                                // `startAttempt` was rotated, never cache a
                                // result for a server that has already been
                                // torn down (design hard rule 3).
                                if (startAttempt === attempt) startResult = uri
                            }
                        }
                    } catch (t: Throwable) {
                        synchronized(lifecycleLock) {
                            if (startAttempt === attempt) startFailure = t
                        }
                        throw t
                    }
                }.also { startJob = it }
            }
        // Await OUTSIDE the lock (design hard rule 1: never suspend holding
        // lifecycleLock). A CancellationException here is the caller's own
        // cancellation — the cache above survives it for the joiners.
        return join.await()
    }

    /**
     * The actual single bind (dispatcher install + pipe + transport bind).
     *
     * H2 orphan-server guard: a real NanoHTTPD `start()` blocks and ignores
     * coroutine cancellation, so a stop-during-bind race can land AFTER the
     * underlying server truly bound — while `stop()`'s `transport.close()`
     * already ran against the not-yet-bound transport (boundPort still 0),
     * leaving an orphan server holding the port until GC. When this attempt
     * turns out stale after a successful bind, it self-cleans (cancel only
     * THIS attempt's pipe, close the transport) and surfaces as a cancelled
     * start — same "no cache for a torn-down cycle" semantics as the stale
     * cache-write rejection above.
     */
    private suspend fun doStart(port: Int, attempt: Any): java.net.URI {
        // Cancel a stale pipe from an earlier start/stop cycle first —
        // otherwise a restart would leak the old bus->transport collector.
        transport.listen(::dispatch)
        val pipe = synchronized(lifecycleLock) {
            if (startAttempt !== attempt) throw kotlinx.coroutines.CancellationException("start superseded by stop")
            pipeJob?.cancel()
            bus.pipeTo(scope, transport).also { pipeJob = it }
        }
        val uri = transport.bind(port)
        val stale = synchronized(lifecycleLock) { startAttempt !== attempt }
        if (stale) {
            pipe.cancel()
            synchronized(lifecycleLock) { if (pipeJob === pipe) pipeJob = null }
            transport.close()
            throw kotlinx.coroutines.CancellationException("start superseded by stop")
        }
        return uri
    }

    /**
     * Replace the `/hello` appMeta supplier (post-injection, R026 C2). Takes
     * effect on the next `/hello` request. `null` keeps the current one
     * (a late Dart join with no identity fields must not wipe the Service's).
     */
    fun updateAppMeta(meta: (suspend () -> Map<String, Any?>)?) {
        if (meta != null) appMeta = meta
    }

    /** Stop the transport and tear down event subscriptions. */
    suspend fun stop() {
        if (currentCoroutineContext()[PageInvocation] != null) throw IllegalStateException("scope_close_reentrant")
        val (owner, completion, drainIds) = synchronized(lock) {
            val current = stopCompletion
            if (current != null) return@synchronized Triple(false, current, emptyList<String>())
            val result = CompletableDeferred<Unit>()
            stopCompletion = result
            stoppingRegistry = true
            val pages = _capabilities.values.filter { it.scope.type == CapabilityScopeType.PAGE }
            pages.forEach { closeBegin(it.scope, it.capability.id) }
            Triple(true, result, closing.keys.toList())
        }
        if (!owner) { completion.await(); return }
        withContext(NonCancellable) {
            var failure: Throwable? = null
            try {
                synchronized(lifecycleLock) {
                    startJob?.cancel(); startJob = null; startAttempt = Any()
                    startResult = null; startFailure = null
                }
                val pipe = synchronized(lifecycleLock) { pipeJob.also { pipeJob = null } }
                pipe?.cancel()
                try { transport.close() } catch (error: Throwable) { failure = error }
                pipe?.join()
                val jobs = synchronized(lock) {
                    val copy = _eventSubscriptions.values.toList()
                    copy.forEach { it.cancel() }
                    _eventSubscriptions.clear()
                    // Cleanup commit: bumps while the domain allows, freezes
                    // at the bound in the exhausted state (never overflows
                    // or wraps — appendix I.2).
                    if (_capabilities.isNotEmpty()) commitNextRevision()
                    _capabilities.values.forEach { it.drained.complete(Unit) }
                    _capabilities.clear()
                    copy
                }
                jobs.forEach { it.join() }
                for (id in drainIds) {
                    val item = synchronized(lock) { closing[id] }
                    val job = synchronized(lock) { closingJobs[id] }
                    item?.second?.await(); job?.join()
                    synchronized(lock) { if (closing[id] === item) { closing.remove(id); closingJobs.remove(id) } }
                }
                if (failure != null) throw failure
                completion.complete(Unit)
            } catch (error: Throwable) {
                completion.completeExceptionally(error)
                throw error
            } finally {
                synchronized(lock) { stoppingRegistry = false; if (stopCompletion === completion) stopCompletion = null }
            }
        }
    }

    // -------------------------------------------------------------------------
    // Routing
    // -------------------------------------------------------------------------

    /**
     * Route a parsed [req] to the matching system route or capability
     * declaration. Public so transports (and tests) can drive the plane
     * without going through [Transport.listen].
     */
    suspend fun dispatch(req: RouteRequest): RouteResult = dispatchInternal(req, hub = false)

    /** Hub-only entry: the hub plane never exposed legacy auth routes either. */
    suspend fun dispatchHub(req: RouteRequest): RouteResult = dispatchInternal(req, hub = true)

    private suspend fun dispatchInternal(req: RouteRequest, hub: Boolean): RouteResult {
        return try {
            if (hub && req.segments.firstOrNull() == "auth") return RouteResult.error(404, "not_found", "Endpoint was not found.")
            if (hub && req.method == "GET" && req.segments == listOf("hello")) return RouteResult.Ok(fullHello(req))
            if (hub && req.method == "GET" && req.segments == listOf("state")) return RouteResult.Ok(handleState(req))
            if (hub && req.method == "GET" && req.segments == listOf("events")) return RouteResult.Ok(handleEvents(req))
            // System routes — handled by the plane itself, GET-only, exact
            // segment match, priority over capability routes (§1.1). The
            // legacy auth routes were removed (R008-BF015): POST /auth/* now
            // falls through to the default 404, matching the hub branch.
            if (!hub) matchSystemRoute(req.method, req.segments)?.let { return it(req) }

            val selector = CapabilitySelector.parse(req.headers)
            if (selector.isPresent) return dispatchSelected(req, selector)

            val flat = dispatchFlat(req, synchronized(lock) { _capabilities.values.toList() })
            if (flat != null) return flat

            RouteResult.error(404, "not_found", "Endpoint was not found.")
        } catch (error: RouteFailure) {
            RouteResult.error(error.statusCode, error.code, error.message ?: "route failure")
        } catch (error: CancellationException) {
            throw error
        } catch (error: Throwable) {
            RouteResult.error(500, "internal_error", error.toString())
        }
    }

    private fun matchSystemRoute(
        method: String,
        segments: List<String>,
    ): (suspend (RouteRequest) -> RouteResult)? {
        if (method == "GET" && segments == listOf("hello")) return ::handleHello
        if (method == "GET" && segments == listOf("state")) return { req -> RouteResult.Ok(handleState(req)) }
        if (method == "GET" && segments == listOf("events")) return { req -> RouteResult.Ok(handleEvents(req)) }
        return null
    }

    // -------------------------------------------------------------------------
    // System route handlers
    // -------------------------------------------------------------------------

    /**
     * `/hello` — field merge order per PROTOCOL.md §1.2 (later spreads win
     * on key collision): protocolVersion -> appMeta -> serverInfo ->
     * eventsEndpoint/profileRevision -> aggregateState ->
     * registeredCapabilities (last, so business keys can't clobber it).
     */
    suspend fun handleHello(req: RouteRequest): RouteResult {
        // R008-BF015: the handshake is always the full hello — the
        // authorization bootstrap variant left with the auth gate.
        return RouteResult.Ok(fullHello(req))
    }

    private suspend fun fullHello(req: RouteRequest): Map<String, Any?> {
        val meta = appMeta?.invoke() ?: emptyMap()
        return buildMap {
            put("protocolVersion", PROTOCOL_VERSION)
            putAll(meta)
            putAll(transport.serverInfo(req.request))
            put("eventsEndpoint", "/events")
            put("profileRevision", 1)
            putAll(aggregateState())
            putAll(aggregateCapabilities())
        }
    }

    /**
     * `/state` — flat aggregate state with NO top-level `ok` field
     * (byte-level hard constraint, PROTOCOL.md §1.3 / fixtures/state-*.json).
     */
    suspend fun handleState(@Suppress("UNUSED_PARAMETER") req: RouteRequest): Map<String, Any?> =
        aggregateState()

    /**
     * `/events` introspection fallback — unreachable under the SSE transport
     * (hijacked before dispatch). Kept for contract completeness (§1.4, U4).
     */
    suspend fun handleEvents(@Suppress("UNUSED_PARAMETER") req: RouteRequest): Map<String, Any?> =
        mapOf(
            "ok" to true,
            "note" to "event_bus_is_stream",
            "eventsEndpoint" to "/events",
        )

    /**
     * Flat aggregate state: every app capability's [Capability.state] entries
     * spread into the top level; later registrations win on key collision
     * (§1.3). Empty object when no capability is registered.
     * Private like Dart `_aggregateState` — reach it via `/state` / `/hello`.
     */
    private suspend fun aggregateState(): Map<String, Any?> {
        val state = LinkedHashMap<String, Any?>()
        val entries = synchronized(lock) { _capabilities.values.toList() }
        for (entry in entries) {
            if (entry.scope.type != CapabilityScopeType.APP) continue
            val cap = entry.capability
            for ((key, value) in cap.state()) {
                state[key] = value
            }
        }
        return state
    }

    /**
     * `/hello.registeredCapabilities` schema (§2.2): array in registration
     * order, each element `{id, resources:[{method, path, description?}],
     * commands:[...]}`; the `description` key is omitted when null; `path`
     * is a JSON array (§2.3 cross-language pitfall).
     */
    private fun aggregateCapabilities(): Map<String, Any?> {
        val entries = synchronized(lock) { _capabilities.values.toList() }
        return mapOf(
            "registeredCapabilities" to entries.map { it.toCapabilityMap() },
        )
    }

    private fun CapabilityEntry.toCapabilityMap(): Map<String, Any?> = buildMap {
        put("id", capability.id)
        put("scope", scope.type.wireValue)
        if (scope.type == CapabilityScopeType.PAGE) put("pageId", scope.pageId)
        if (scope.pageName != null) put("pageName", scope.pageName)
        put("scopeRevision", scopeRevision)
        put("resources", capability.resources().map { it.toDeclMap() })
        put("commands", capability.commands().map { it.toDeclMap() })
    }

    private fun RouteDecl.toDeclMap(): Map<String, Any?> = buildMap {
        put("method", method)
        put("path", path.toList())
        if (description != null) put("description", description)
    }

    private suspend fun dispatchSelected(req: RouteRequest, selector: CapabilitySelector): RouteResult {
        val key = selector.key
            ?: return RouteResult.error(404, "not_found", "Endpoint was not found.")

        val (entry, exhausted) = synchronized(lock) { _capabilities[key] to registryExhausted }
        if (entry == null && key.scope == CapabilityScopeType.PAGE) {
            return RouteResult.error(
                410,
                "page_capability_gone",
                "Page capability is no longer available. Refresh /hello before invoking tools.",
            )
        }
        if (entry == null) {
            return RouteResult.error(404, "not_found", "Endpoint was not found.")
        }
        // Terminal revision exhaustion (appendix I.2 "拒绝旧调用获准"): an old
        // selector call must not be granted even against a fresh, matching
        // mirror. Reuses the existing §5.2 scope-expired family — no second
        // error contract (recovery is instance restart, not a refresh).
        if (exhausted) {
            return RouteResult.error(
                409,
                "capability_scope_expired",
                "Capability scope mirror expired. Refresh /hello before invoking tools.",
            )
        }

        val requestedRevision = selector.scopeRevision
        if (requestedRevision != null && requestedRevision != entry.scopeRevision) {
            return RouteResult.error(
                409,
                "capability_scope_expired",
                "Capability scope mirror expired. Refresh /hello before invoking tools.",
            )
        }

        val result = dispatchFlat(req, listOf(entry))
        if (result == null && key.scope == CapabilityScopeType.PAGE && synchronized(lock) { _capabilities[key] !== entry }) {
            return RouteResult.error(410, "page_capability_gone", "Page capability is no longer available. Refresh /hello before invoking tools.")
        }
        return result ?: RouteResult.error(404, "not_found", "Endpoint was not found.")
    }

    private suspend fun dispatchFlat(req: RouteRequest, entries: List<CapabilityEntry>): RouteResult? {
        if (req.method != "GET" && req.method != "POST") return null
        for (entry in entries) {
            val page = entry.scope.type == CapabilityScopeType.PAGE
            val invocation = if (page) synchronized(lock) {
                val key = ScopedCapabilityKey.from(entry.scope, entry.capability.id)
                if (_capabilities[key] !== entry) null else {
                    entry.inFlight++
                    val id = "invocation-${++nextInvocationId}"
                    invocations[id] = entry
                    id
                }
            } else null
            if (page && invocation == null) continue
            try {
                val invoke: suspend () -> RouteResult? = {
                    if (req.method == "GET") dispatchResources(req, entry.capability) else dispatchCommands(req, entry.capability)
                }
                val result = if (page) withContext(PageInvocation(entry, invocation!!)) { invoke() } else invoke()
                if (result != null) return result
            } finally {
                if (page) synchronized(lock) {
                    invocations.remove(invocation)
                    entry.inFlight--
                    if (entry.inFlight == 0) closing.values.filter { it.first === entry }.forEach { it.second.complete(Unit) }
                }
            }
        }
        return null
    }

    private suspend fun dispatchResources(req: RouteRequest, cap: Capability): RouteResult? {
        for (decl in cap.resources()) {
            if (decl.method != req.method) continue
            val pathParams = mutableMapOf<String, String>()
            if (RoutePath.match(decl.path, req.segments, pathParams)) {
                val ctx = RouteContext(pathParams, req.body, req.request)
                return RouteResult.ok(cap.handleResource(decl, ctx))
            }
        }
        return null
    }

    private suspend fun dispatchCommands(req: RouteRequest, cap: Capability): RouteResult? {
        for (decl in cap.commands()) {
            if (decl.method != req.method) continue
            val pathParams = mutableMapOf<String, String>()
            if (RoutePath.match(decl.path, req.segments, pathParams)) {
                val ctx = RouteContext(pathParams, req.body, req.request)
                return RouteResult.ok(cap.handleCommand(decl, ctx))
            }
        }
        return null
    }

    private fun emitScopeChanged(
        change: String,
        entry: CapabilityEntry,
        scopeRevision: Long = entry.scopeRevision,
    ) {
        val scope = entry.scope
        bus.emit(
            DebugEvent(
                type = "capability_scope_changed",
                sequence = nextSequence.getAndIncrement(),
                payload = buildMap {
                    put("change", change)
                    put("scope", scope.type.wireValue)
                    put("capabilityId", entry.capability.id)
                    if (scope.type == CapabilityScopeType.PAGE) put("pageId", scope.pageId)
                    if (scope.pageName != null) put("pageName", scope.pageName)
                    put("scopeRevision", scopeRevision)
                },
            ),
        )
    }

    companion object {
        /**
         * Cross-language hard constant (PROTOCOL.md §6): `protocolVersion=1`,
         * independent of the package version (Dart 0.1.2 / Python 0.1.1 /
         * Kotlin 0.2.0). Only bumped on incompatible protocol breaks.
         */
        const val PROTOCOL_VERSION: Int = 1

        /**
         * Cross-language hard constant (PROTOCOL.md appendix I.2): the JSON
         * safe-integer upper bound of `registryRevision`, 2^53 − 1. The
         * revision is monotonic non-negative `0..MAX_REGISTRY_REVISION`; a
         * commit that would exceed it fail-closes the registry.
         */
        const val MAX_REGISTRY_REVISION: Long = 9007199254740991L
    }
}

/**
 * Atomic registry snapshot for the connection layer (client design §4
 * `snapshotResult`): [registryRevision] and the declaration list are copied
 * from the same [ControlPlane] lock boundary — one commit order, never a
 * mixed read. The revision field name matches the wire contract (appendix
 * I.2 `registryRevision`).
 */
data class RegistrySnapshot(
    val registryRevision: Long,
    val capabilities: List<Map<String, Any?>>,
)

private class PageInvocation(val entry: CapabilityEntry, val id: String) : AbstractCoroutineContextElement(Key) {
    companion object Key : CoroutineContext.Key<PageInvocation>
}

private fun deepCopyDeclaration(value: Any?): Any? = when (value) {
    is Map<*, *> -> value.entries.associate { it.key to deepCopyDeclaration(it.value) }
    is List<*> -> value.map { deepCopyDeclaration(it) }
    else -> value
}

/** Deep-copied wire-shaped declaration of one registry entry (snapshot source). */
private fun copyDeclaration(entry: CapabilityEntry): Map<String, Any?> =
    deepCopyDeclaration(entry.declaration) as Map<String, Any?>

/** Two-phase close for exactly one occurrence. Concurrent service cleanup shares the original drain. */
interface CapabilityRegistration {
    fun closeBegin()
    suspend fun closeAwait()
}

private class CapabilityEntry(
    val capability: Capability,
    val scope: CapabilityScope,
    val scopeRevision: Long,
) {
    lateinit var declaration: Map<String, Any?>
    var inFlight: Int = 0
    val drained = CompletableDeferred<Unit>()
    lateinit var collector: Job
}

private data class ScopedCapabilityKey(
    val scope: CapabilityScopeType,
    val pageId: String?,
    val capabilityId: String,
) {
    fun describe(): String =
        if (scope == CapabilityScopeType.APP) "app/$capabilityId" else "page/$pageId/$capabilityId"

    companion object {
        fun from(scope: CapabilityScope, capabilityId: String): ScopedCapabilityKey =
            ScopedCapabilityKey(
                scope = scope.type,
                pageId = if (scope.type == CapabilityScopeType.PAGE) scope.pageId else null,
                capabilityId = capabilityId,
            )
    }
}

private data class CapabilitySelector(
    val isPresent: Boolean,
    val key: ScopedCapabilityKey?,
    val scopeRevision: Long?,
) {
    companion object {
        fun parse(headers: Map<String, String>): CapabilitySelector {
            val capabilityId = header(headers, "X-DCP-Capability-Id")
            val scopeValue = header(headers, "X-DCP-Capability-Scope")
            val pageId = header(headers, "X-DCP-Page-Id")
            val revisionValue = header(headers, "X-DCP-Scope-Revision")
            val present = capabilityId != null || scopeValue != null || pageId != null || revisionValue != null
            if (!present) return CapabilitySelector(isPresent = false, key = null, scopeRevision = null)

            val scope = when (scopeValue) {
                CapabilityScopeType.APP.wireValue -> CapabilityScopeType.APP
                CapabilityScopeType.PAGE.wireValue -> CapabilityScopeType.PAGE
                else -> null
            }
            val complete = capabilityId != null &&
                capabilityId.isNotEmpty() &&
                scope != null &&
                (scope == CapabilityScopeType.APP || !pageId.isNullOrEmpty())

            return CapabilitySelector(
                isPresent = true,
                key = if (complete) {
                    ScopedCapabilityKey(
                        scope = scope,
                        pageId = if (scope == CapabilityScopeType.PAGE) pageId else null,
                        capabilityId = capabilityId,
                    )
                } else {
                    null
                },
                scopeRevision = revisionValue?.toLongOrNull(),
            )
        }

        private fun header(headers: Map<String, String>, name: String): String? {
            val lowerName = name.lowercase()
            for ((key, rawValue) in headers) {
                if (key.lowercase() != lowerName) continue
                val value = rawValue.trim()
                return value.ifEmpty { null }
            }
            return null
        }
    }
}
