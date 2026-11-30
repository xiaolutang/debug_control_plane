package com.pantas.debug.controlplane.flutter

import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** Experimental only. FactoryCleanFailure explicitly certifies that all partial allocations are cleaned. */
internal class SharedStartup(private val factory: () -> Resource) {
    private var terminationVerifier: (Engine, Any) -> Boolean = { _, _ -> false }
    constructor(factory: () -> Resource, verifier: (Engine, Any) -> Boolean): this(factory) { terminationVerifier=verifier }
    class HostAuthority internal constructor()
    private var trustedHost: HostAuthority?=null
    constructor(factory: () -> Resource, authority: HostAuthority): this(factory) { trustedHost=authority }
    constructor(factory: () -> Resource, verifier: (Engine, Any) -> Boolean, authority: HostAuthority): this(factory,verifier) { trustedHost=authority }
    suspend fun resolveForHost(authority:HostAuthority, engine:Engine, operation:String):Resolution? = lock.withLock {
        if (trustedHost !== authority) return@withLock null
        val key=engine to operation
        val detached=detachedRecoveries[key]
        if (detached!=null) return@withLock when {
            detached.relinquished -> Resolution.Aborted
            detached.token.terminal==StopResult.STOPPED -> Resolution.Stopped
            else -> Resolution.PendingCleanup(detached.token)
        }
        if (engine !in engines) return@withLock null
        val old=operations[key] ?: return@withLock null
        resolutionLocked(engine,operation,old)
    }
    suspend fun acknowledgeDetached(authority:HostAuthority, engine:Engine, operation:String):Boolean = lock.withLock {
        if (trustedHost !== authority) return@withLock false
        val key=engine to operation
        val record=detachedRecoveries[key] ?: return@withLock false
        if (!record.relinquished && record.token.terminal!=StopResult.STOPPED) return@withLock false
        detachedRecoveries.remove(key)
        true
    }
    suspend fun retryCleanupFromHost(authority:HostAuthority, token:CleanupToken, waitMillis:Long=2000):StopResult {
        val allowed=lock.withLock { trustedHost === authority && token.owner === this }
        if (!allowed) return StopResult.STALE
        return retryCleanup(token,waitMillis)
    }
    enum class CloseOutcome { SUCCESS, RETRYABLE, UNKNOWN }
    enum class StopResult { STOPPED, STILL_IN_USE, PENDING, STALE }
    /** Owns only the hub connection; it must not stop the shared plane or legacy HTTP. */
    interface Resource { fun start(); suspend fun stop(): CloseOutcome }
    class Registration internal constructor(internal val owner: SharedStartup, internal val engine: Engine, internal val id: String) {
        internal var closing=false
        internal var terminal=false
        internal val handlers=mutableSetOf<HandlerLease>()
        internal val drained=CompletableDeferred<StopResult>()
    }
    enum class HandlerPath { HUB, LEGACY_HTTP }
    class HandlerLease internal constructor(internal val registration: Registration, internal val path: HandlerPath)

    suspend fun register(engine: Engine, id: String): Registration=lock.withLock {
        require(id.isNotBlank() && id.length<=128)
        check(engine in engines && !engine.terminated) { "engine_detached" }
        val key=engine to id
        check(!registrations.containsKey(key)) { "registration_exists" }
        Registration(this,engine,id).also { registrations[key]=it }
    }
    suspend fun beginHandler(registration: Registration, path: HandlerPath): HandlerLease=lock.withLock {
        check(registration.owner===this && registration.engine in engines && !registration.engine.terminated &&
            registrations[registration.engine to registration.id]===registration && !registration.closing) { "registration_closed" }
        if (path==HandlerPath.HUB) check(resource!=null && closing==null) { "hub_unavailable" }
        HandlerLease(registration,path).also {
            registration.handlers.add(it); registration.engine.handlers.add(it); inFlight.add(it)
            if (path==HandlerPath.HUB) { registration.engine.hubHandlers.add(it); hubInFlight.add(it) }
        }
    }
    private fun completeHandlerLocked(handler: HandlerLease): Boolean {
        if (!inFlight.remove(handler)) return false
        val registration=handler.registration
        val engine=registration.engine
        registration.handlers.remove(handler)
        engine.handlers.remove(handler)
        if (handler.path==HandlerPath.HUB) { engine.hubHandlers.remove(handler); hubInFlight.remove(handler) }
        if (registration.closing && registration.handlers.isEmpty()) {
            registration.terminal=true
            registrations.remove(engine to registration.id)
            registration.drained.complete(StopResult.STOPPED)
        }
        val lease=engineDraining[engine]
        lease?.drainingHandlers?.remove(handler)
        if (lease!=null && lease.drainingHandlers.isEmpty() && closing?.lease !== lease) {
            lease.terminal=StopResult.STILL_IN_USE
            operations[engine to lease.operation]?.state=Resolution.Stopped
            engineDraining.remove(engine)
            lease.drained.complete(StopResult.STILL_IN_USE)
        }
        if (hubInFlight.isEmpty()) closing?.drain?.complete(Unit)
        return true
    }
    suspend fun confirmHandlerCompleted(handler: HandlerLease): Boolean=lock.withLock { completeHandlerLocked(handler) }
    suspend fun confirmEnvironmentTerminated(registration: Registration, proof: Any): Boolean {
        fun eligible(): Boolean = registration.owner===this && registration.engine in engines && !registration.engine.terminated &&
            registrations[registration.engine to registration.id]===registration && registration.handlers.isNotEmpty() &&
            (registration.closing || registration.engine in engineDraining ||
                (closing!=null && registration.handlers.any { it.path==HandlerPath.HUB }))
        if (!lock.withLock { eligible() }) return false
        val confirmed=try { terminationVerifier(registration.engine,proof) } catch (_: Exception) { false }
        if (!confirmed) return false
        return lock.withLock {
            if (!eligible()) return@withLock false
            val engine=registration.engine
            engine.terminated=true
            leases[engine]?.let { owned ->
                operations[engine to owned.operation]?.state=Resolution.Closing
                scope.launch { releaseInternal(owned) }
            }
            operations.filterKeys { it.first === engine }.values.forEach { op ->
                if (op.state==Resolution.Starting) {
                    op.state=Resolution.Aborted
                    op.result.completeExceptionally(IllegalStateException("engine_terminated"))
                }
            }
            registrations.values.filter { it.engine===engine }.toList().forEach { current ->
                current.closing=true
                current.handlers.toList().forEach { completeHandlerLocked(it) }
                if (current.handlers.isEmpty() && !current.terminal) {
                    current.terminal=true
                    registrations.remove(engine to current.id)
                    current.drained.complete(StopResult.STOPPED)
                }
            }
            true
        }
    }

    suspend fun closeRegistration(registration: Registration, waitMillis: Long=2000): StopResult {
        require(waitMillis>0)
        val result=lock.withLock {
            if (registration.owner!==this) return StopResult.STALE
            if (registration.terminal) return StopResult.STOPPED
            if (registrations[registration.engine to registration.id]!==registration) return StopResult.STALE
            registration.closing=true
            if (registration.handlers.isEmpty()) {
                registration.terminal=true
                registrations.remove(registration.engine to registration.id)
                registration.drained.complete(StopResult.STOPPED)
            }
            registration.drained
        }
        return withTimeoutOrNull(waitMillis) { result.await() } ?: StopResult.PENDING
    }
    class CleanupToken internal constructor(internal val owner: SharedStartup) {
        internal val authorized=mutableSetOf<Engine>()
        internal var terminal: StopResult?=null
    }
    class StartIndeterminate(val token:CleanupToken,cause:Throwable):IllegalStateException("factory_ownership_unknown",cause)
    class FactoryCleanFailure(message:String):IllegalStateException(message)
    class StartPending(val token:CleanupToken):IllegalStateException("start_pending")
    class Engine internal constructor() { internal var terminated=false; internal val handlers=mutableSetOf<HandlerLease>(); internal val hubHandlers=mutableSetOf<HandlerLease>() }
    class Lease internal constructor(internal val owner: SharedStartup, internal val engine: Engine, internal val operation: String) {
        internal var terminal: StopResult?=null
        internal var releasing=false
        internal val drainingHandlers=mutableSetOf<HandlerLease>()
        internal val drained=CompletableDeferred<StopResult>()
    }
    sealed interface Resolution {
        data object Aborted: Resolution
        data object Starting: Resolution
        data object Failed: Resolution
        data class Indeterminate(val token:CleanupToken): Resolution
        data object Cleaning: Resolution
        data class PendingCleanup(val token:CleanupToken): Resolution
        data class Cancelled(val token:CleanupToken): Resolution
        data object Closing: Resolution
        data object Stopped: Resolution
        data class Active(val lease: Lease): Resolution
    }
    private class Operation(val config: String?, var state: Resolution, val token: CleanupToken?=null, val result: CompletableDeferred<Lease> = CompletableDeferred())
    private class Pending(val config: String, val token: CleanupToken)
    private class Closing(val resource: Resource, val lease: Lease?, val failedStarts: List<Operation>, val failure: Throwable?, val token: CleanupToken, needsDrain: Boolean=false) {
        val drain=CompletableDeferred<Unit>().apply { if (!needsDrain) complete(Unit) }
        var outcome: CloseOutcome?=null
        var job: Deferred<StopResult>?=null
    }
    private val lock=Mutex()
    private val scope=CoroutineScope(SupervisorJob()+Dispatchers.IO)
    private val engines=mutableSetOf<Engine>()
    private class DetachedRecovery(val token: CleanupToken, var relinquished: Boolean=false)
    private val detachedRecoveries=mutableMapOf<Pair<Engine,String>,DetachedRecovery>()
    private val maxDetachedRecoveries=4096
    private val operations=mutableMapOf<Pair<Engine,String>,Operation>()
    private val leases=mutableMapOf<Engine,Lease>()
    private val engineDraining=mutableMapOf<Engine,Lease>()
    private val registrations=mutableMapOf<Pair<Engine,String>,Registration>()
    private val inFlight=mutableSetOf<HandlerLease>()
    private val hubInFlight=mutableSetOf<HandlerLease>()
    private var pending: Pending?=null
    private var unknownFactory: Pending?=null
    private var resource: Resource?=null
    private var config: String?=null
    private var closing: Closing?=null

    suspend fun cancelPendingToken(engine: Engine, operation: String): CleanupToken?=lock.withLock {
        check(engine in engines && !engine.terminated) { "engine_detached" }
        val op=operations[engine to operation] ?: return@withLock null
        if (op.state!=Resolution.Starting) return@withLock null
        op.state=Resolution.Aborted
        op.result.completeExceptionally(IllegalStateException("operation_aborted"))
        op.token
    }

    suspend fun detachPending(engine: Engine): CleanupToken?=lock.withLock {
        if (engine !in engines || leases.containsKey(engine) || engine in engineDraining || registrations.keys.any { it.first === engine } || closing?.lease?.engine === engine ||
            operations.any { it.key.first === engine && (it.value.state==Resolution.Cleaning || it.value.state==Resolution.Closing || it.value.state is Resolution.Indeterminate) }) return@withLock null
        val entries=operations.filterKeys { it.first === engine }
        val recoverable=entries.filterValues {
            it.state==Resolution.Starting || (it.state==Resolution.Aborted &&
                (it.token===pending?.token || it.token===closing?.token || it.token===unknownFactory?.token) && it.token?.terminal==null)
        }
        val token=recoverable.values.firstOrNull()?.token ?: return@withLock null
        if (detachedRecoveries.size+recoverable.size>maxDetachedRecoveries) return@withLock null
        recoverable.forEach { (key,op) -> detachedRecoveries[key]=DetachedRecovery(checkNotNull(op.token)) }
        entries.values.forEach { if (it.state==Resolution.Starting) { it.state=Resolution.Aborted; it.result.completeExceptionally(IllegalStateException("engine_detached")) } }
        operations.keys.removeAll { it.first === engine }
        engines.remove(engine)
        token
    }

    suspend fun retryCleanupAs(engine: Engine, token: CleanupToken, waitMillis: Long=2000): StopResult {
        val authorized=lock.withLock { token.owner===this && engine in token.authorized && engine in engines && !engine.terminated }
        if (!authorized) return StopResult.STALE
        val result=retryCleanup(token,waitMillis)
        return lock.withLock { if (engine in engines && !engine.terminated) result else StopResult.STALE }
    }

    private suspend fun retryCleanup(token: CleanupToken, waitMillis: Long=2000): StopResult {
        require(waitMillis>0)
        val job=lock.withLock {
            if (token.owner !== this) return StopResult.STALE
            if (pending?.token===token || unknownFactory?.token===token) return StopResult.PENDING
            val record=closing
            if (record?.token!==token) return token.terminal ?: StopResult.STALE
            val previous=checkNotNull(record.job)
            if (!previous.isCompleted || record.outcome!=CloseOutcome.RETRYABLE) previous else startClose(record)
        }
        return withTimeoutOrNull(waitMillis) { job.await() } ?: StopResult.PENDING
    }

    suspend fun attach(): Engine=lock.withLock { Engine().also { engines.add(it) } }

    suspend fun detach(engine: Engine): Boolean=lock.withLock {
        if (engine !in engines || leases.containsKey(engine) || engine in engineDraining || registrations.keys.any { it.first === engine } || closing?.lease?.engine === engine ||
            operations.any { it.key.first === engine && (it.value.state==Resolution.Starting || (it.value.state==Resolution.Aborted && (it.value.token===pending?.token || it.value.token===closing?.token || it.value.token===unknownFactory?.token) && it.value.token?.terminal==null)) } ||
            operations.any { it.key.first === engine && (it.value.state==Resolution.Cleaning || it.value.state==Resolution.Closing || it.value.state is Resolution.Indeterminate) }) return@withLock false
        operations.filterKeys { it.first === engine }.values.forEach {
            if (it.state==Resolution.Starting) {
                it.state=Resolution.Aborted
                it.result.completeExceptionally(IllegalStateException("engine_detached"))
            }
        }
        operations.keys.removeAll { it.first === engine }
        engines.remove(engine)
        true
    }

    suspend fun cancelPending(engine: Engine, operation: String): Boolean = cancelPendingToken(engine,operation)!=null

    suspend fun start(engine: Engine, config: String, operation: String, waitMillis: Long=2000): Lease {
        require(waitMillis>0)
        require(operation.isNotBlank() && operation.length<=128)
        val result=lock.withLock {
            check(engine in engines && !engine.terminated) { "engine_detached" }
            val key=engine to operation
            val prior=operations[key]
            if (prior!=null) {
                require(prior.config==null || prior.config==config) { "operation_config_conflict" }
                when (prior.state) {
                    Resolution.Aborted -> error("operation_aborted")
                    Resolution.Failed -> error("operation_failed")
                    Resolution.Cleaning, Resolution.Closing -> error("operation_cleaning")
                    Resolution.Stopped -> error("operation_stopped")
                    else -> return@withLock prior
                }
            }
            check(unknownFactory==null) { "factory_ownership_unknown" }
            check(closing==null) { "hub_closing" }
            check(operations.none { it.key.first === engine && it.value.state==Resolution.Closing }) { "engine_closing" }
            check(engine !in leases && operations.none { it.key.first === engine && it.value.state == Resolution.Starting }) { "hub_already_started" }
            check(operations.keys.count { it.first === engine }<1024) { "operation_limit" }
            if (resource!=null) {
                require(this.config==config) { "hub_config_conflict" }
                val lease=Lease(this,engine,operation)
                leases[engine]=lease
                val op=Operation(config,Resolution.Active(lease))
                op.result.complete(lease)
                operations[key]=op
                return@withLock op
            }
            val existing=pending
            if (existing!=null) require(existing.config==config) { "hub_config_conflict" }
            val reservation=existing ?: Pending(config,CleanupToken(this)).also { pending=it }
            reservation.token.authorized.add(engine)
            val op=Operation(config,Resolution.Starting,reservation.token)
            operations[key]=op
            if (existing==null) scope.launch { create(reservation) }
            op
        }
        return withTimeoutOrNull(waitMillis) { result.result.await() } ?: throw StartPending(checkNotNull(result.token))
    }

    private fun resolutionLocked(engine: Engine, operation:String, old:Operation): Resolution = when {
        old.state==Resolution.Closing && closing?.lease?.engine===engine && closing?.lease?.operation==operation -> Resolution.PendingCleanup(checkNotNull(closing).token)
        old.state==Resolution.Cleaning && old.token!=null -> Resolution.PendingCleanup(old.token)
        old.state==Resolution.Aborted && old.token!=null -> Resolution.Cancelled(old.token)
        else -> old.state
    }

    suspend fun resolveOrAbort(engine: Engine,operation: String): Resolution=lock.withLock {
        require(operation.isNotBlank() && operation.length<=128)
        check(engine in engines && !engine.terminated) { "engine_detached" }
        val key=engine to operation
        val old=operations[key]
        if (old!=null) return@withLock resolutionLocked(engine,operation,old)
        check(operations.keys.count { it.first === engine }<1024) { "operation_limit" }
        operations[key]=Operation(null,Resolution.Aborted)
        Resolution.Aborted
    }

    private suspend fun create(reservation: Pending) {
        var candidate: Resource?=null
        var error: Throwable?=null
        try {
            candidate=factory()
            val wanted=lock.withLock { pending===reservation && operations.any { it.value.config==reservation.config && it.value.state==Resolution.Starting } }
            if (wanted) candidate.start() else error=IllegalStateException("startup_abandoned")
        } catch (e: Throwable) {
            rethrowUnrecoverable(e)
            error=e
        }
        lock.withLock {
            check(pending===reservation)
            pending=null
            operations.filter { (key,op) -> op.config==reservation.config && op.state==Resolution.Starting && (key.first !in engines || key.first.terminated) }.values.forEach { op ->
                op.state=Resolution.Aborted
                op.result.completeExceptionally(IllegalStateException("engine_terminated"))
            }
            val affected=operations.filter { (key,op) -> op.config==reservation.config && op.state==Resolution.Starting && key.first in engines && !key.first.terminated }
            if (error!=null && candidate==null) {
                if (error is FactoryCleanFailure) {
                    reservation.token.terminal=StopResult.STOPPED
                    affected.values.forEach { it.state=Resolution.Failed; it.result.completeExceptionally(IllegalStateException("hub_start_failed",error)) }
                } else {
                    unknownFactory=reservation
                    affected.values.forEach { it.state=Resolution.Indeterminate(reservation.token); it.result.completeExceptionally(StartIndeterminate(reservation.token,error)) }
                }
                return
            }
            val actual=checkNotNull(candidate)
            resource=actual
            if (error!=null || affected.isEmpty()) {
                affected.values.forEach { it.state=Resolution.Cleaning }
                val record=Closing(actual,null,affected.values.toList(),error,reservation.token)
                closing=record
                startClose(record)
                return
            }
            config=reservation.config
            detachedRecoveries.values.filter { it.token===reservation.token }.forEach { it.relinquished=true }
            affected.forEach { (key,op) ->
                val lease=Lease(this,key.first,key.second)
                leases[key.first]=lease
                op.state=Resolution.Active(lease)
                op.result.complete(lease)
            }
        }
    }

    private fun rethrowUnrecoverable(error: Throwable) {
        if (error is VirtualMachineError || error is ThreadDeath) throw error
    }

    private fun startClose(record: Closing): Deferred<StopResult> = scope.async(start=CoroutineStart.LAZY) {
        record.drain.await()
        val result=try { record.resource.stop() } catch (error: Throwable) { rethrowUnrecoverable(error); CloseOutcome.UNKNOWN }
        lock.withLock {
            if (closing===record) {
                record.outcome=result
                if (result==CloseOutcome.SUCCESS) {
                    resource=null; config=null; closing=null
                    record.token.terminal=StopResult.STOPPED
                    record.lease?.let { lease ->
                        lease.terminal=StopResult.STOPPED
                        engineDraining.remove(lease.engine)
                        operations[lease.engine to lease.operation]?.state=Resolution.Stopped
                    }
                }
                record.failedStarts.forEach {
                    it.state=if (result==CloseOutcome.SUCCESS) Resolution.Failed else Resolution.Cleaning
                    it.result.completeExceptionally(IllegalStateException("hub_start_failed",record.failure))
                }
            }
        }
        if (result==CloseOutcome.SUCCESS) StopResult.STOPPED else StopResult.PENDING
    }.also { record.job=it; it.start() }

    suspend fun releaseAs(actor: Engine,lease: Lease,waitMillis: Long=2000): StopResult = releaseInternal(lease,waitMillis,actor)

    private suspend fun releaseInternal(lease: Lease,waitMillis: Long=2000,actor: Engine?=null): StopResult {
        require(waitMillis>0)
        val job=lock.withLock {
            if (lease.owner !== this || (actor!=null && (actor!==lease.engine || actor !in engines || actor.terminated))) return StopResult.STALE
            val inProgress=closing
            if (inProgress?.lease===lease) return@withLock checkNotNull(inProgress.job)
            lease.terminal?.let { return it }
            if (lease.releasing) return@withLock lease.drained
            if (leases[lease.engine]!==lease) return lease.terminal ?: StopResult.STALE
            lease.releasing=true
            lease.drainingHandlers.addAll(lease.engine.hubHandlers)
            leases.remove(lease.engine)
            engineDraining[lease.engine]=lease
            operations[lease.engine to lease.operation]?.state=Resolution.Closing
            if (leases.isNotEmpty()) {
                if (lease.drainingHandlers.isEmpty()) {
                    lease.terminal=StopResult.STILL_IN_USE
                    engineDraining.remove(lease.engine)
                    operations[lease.engine to lease.operation]?.state=Resolution.Stopped
                    lease.drained.complete(StopResult.STILL_IN_USE)
                }
                return@withLock lease.drained
            }
            val cleanupToken=CleanupToken(this).also { it.authorized.add(lease.engine) }
            val record=Closing(checkNotNull(resource),lease,emptyList(),null,cleanupToken,needsDrain=hubInFlight.isNotEmpty())
            closing=record
            startClose(record)
        }
        val result=withTimeoutOrNull(waitMillis) { job.await() } ?: StopResult.PENDING
        if (actor==null) return result
        return lock.withLock { if (actor in engines && !actor.terminated && actor===lease.engine) result else StopResult.STALE }
    }

    suspend fun retryCloseAs(actor: Engine,lease: Lease,waitMillis: Long=2000): StopResult {
        require(waitMillis>0)
        val job=lock.withLock {
            if (lease.owner !== this || actor!==lease.engine || actor !in engines || actor.terminated) return StopResult.STALE
            val record=closing
            if (record?.lease!==lease) return lease.terminal ?: StopResult.STALE
            val previous=checkNotNull(record.job)
            if (!previous.isCompleted || record.outcome!=CloseOutcome.RETRYABLE) previous else startClose(record)
        }
        val result=withTimeoutOrNull(waitMillis) { job.await() } ?: StopResult.PENDING
        return lock.withLock { if (actor in engines && !actor.terminated && actor===lease.engine) result else StopResult.STALE }
    }
}
