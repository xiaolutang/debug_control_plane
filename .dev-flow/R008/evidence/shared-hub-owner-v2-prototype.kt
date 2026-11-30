package com.pantas.debug.controlplane.flutter

import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

internal class SharedHubOwnerV2(private val factory: () -> Resource) {
    interface Resource { val safeRetryAfterFailure: Boolean get() = false; fun start(); suspend fun stop() }
    class Engine internal constructor(internal val id: String)
    companion object {
        private var processEpoch = 0L
        @Synchronized private fun nextEngineId(): String {
            check(processEpoch < 9007199254740991L) { "engine_epoch_exhausted" }
            return "epoch:${++processEpoch}"
        }
    }
    private val engines = mutableSetOf<Engine>()
    suspend fun attachEngine(): Engine = lock.withLock {
        Engine(nextEngineId()).also { engines.add(it) }
    }
    suspend fun retireEngine(engine: Engine): Boolean = lock.withLock {
        if (engine !in engines) return@withLock false
        if (leases.containsKey(engine.id) || closing?.lease?.engine == engine.id) return@withLock false
        operations.keys.removeAll { it.first == engine.id }
        engines.remove(engine)
        true
    }
    suspend fun startOperation(engine: Engine, config: String, operation: String): Lease =
        startImpl(engine.id, config, operation, engine)
    suspend fun resolveOrAbort(engine: Engine, operation: String): Resolution =
        resolveImpl(engine.id, operation, engine)
    class CleanupToken
    class StartFailure(val token: CleanupToken, cause: Throwable) : IllegalStateException("start failed", cause)
    class Lease internal constructor(internal val engine: String) { internal var terminal: StopResult? = null }
    sealed interface Resolution {
        data class Active(val lease: Lease) : Resolution
        data class Cleaning(val token: CleanupToken) : Resolution
        data object Closing : Resolution
        data object Stopped : Resolution
        data object Aborted : Resolution
        data object Failed : Resolution
    }
    enum class StopResult { STOPPED, STILL_IN_USE, PENDING, STALE }
    private class Closing(val lease: Lease, val resource: Resource, var job: Deferred<StopResult>? = null) { val token = CleanupToken() }
    private val lock = Mutex()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val leases = mutableMapOf<String, Lease>()
    private var resource: Resource? = null
    private var configuration: String? = null
    private var closing: Closing? = null

    private class Operation(val config: String?, val lease: Lease?, val cleanupToken: CleanupToken? = null)
    private val operations = mutableMapOf<Pair<String, String>, Operation>()
    private val maxOperations = 1024

    private suspend fun resolveImpl(engine: String, operation: String, identity: Engine): Resolution = lock.withLock {
        check(identity in engines) { "engine_detached" }
        val key = engine to operation
        val current = operations[key]
        if (current == null) {
            check(operations.keys.count { it.first == engine } < maxOperations) { "operation_limit" }
            operations[key] = Operation(null, null)
            return@withLock Resolution.Aborted
        }
        val lease = current.lease
        if (lease != null) {
            if (closing?.lease === lease) return@withLock Resolution.Closing
            if (lease.terminal != null) return@withLock Resolution.Stopped
            return@withLock Resolution.Active(lease)
        }
        val token = current.cleanupToken ?: return@withLock Resolution.Aborted
        if (closing?.token === token) Resolution.Cleaning(token) else Resolution.Failed
    }

    private class StartOutcome(val lease: Lease?, val error: Throwable?, val cleanup: Deferred<StopResult>?, val token: CleanupToken?)

    private suspend fun startImpl(engine: String, config: String, operation: String, identity: Engine): Lease {
        val outcome = lock.withLock {
            check(identity in engines) { "engine_detached" }
            val key = engine to operation
            if (key != null) {
                val old = operations[key]
                if (old != null) {
                    if (old.config != null) require(old.config == config) { "operation_config_conflict" }
                    val oldLease = old.lease
                    if (oldLease == null) {
                        val token = old.cleanupToken
                        if (token != null) {
                            check(closing?.token !== token) { "operation_cleaning" }
                            error("operation_failed")
                        }
                        error("operation_aborted")
                    }
                    check(closing?.lease !== oldLease) { "operation_closing" }
                    check(oldLease.terminal == null) { "operation_completed" }
                    return@withLock StartOutcome(oldLease, null, null, null)
                }
                check(operations.keys.count { it.first == engine } < maxOperations) { "operation_limit" }
            }
            check(closing == null) { "hub_closing" }
            check(engine !in leases) { "hub_already_started" }
            if (resource == null) {
                val created = factory()
                try { created.start() } catch (error: Throwable) {
                    resource = created
                    val record = Closing(Lease(engine), created).also { closing = it }
                    if (key != null) operations[key] = Operation(config, null, record.token)
                    return@withLock StartOutcome(null, error, startClose(record), record.token)
                }
                resource = created
                configuration = config
            } else require(configuration == config) { "hub_config_conflict" }
            val lease = Lease(engine).also { leases[engine] = it }
            if (key != null) operations[key] = Operation(config, lease)
            StartOutcome(lease, null, null, null)
        }
        if (outcome.error != null) {
            withTimeoutOrNull(2000) { outcome.cleanup?.await() }
            throw StartFailure(checkNotNull(outcome.token), outcome.error)
        }
        return checkNotNull(outcome.lease)
    }

    private fun startClose(record: Closing): Deferred<StopResult> = scope.async(start = CoroutineStart.LAZY) {
        try {
            record.resource.stop()
            lock.withLock {
                if (closing === record) { resource = null; configuration = null; record.lease.terminal = StopResult.STOPPED; closing = null }
            }
            StopResult.STOPPED
        } catch (_: Exception) { StopResult.PENDING }
    }.also { record.job = it; it.start() }

    suspend fun retryCleanup(token: CleanupToken, timeoutMillis: Long = 2000): StopResult {
        val job = lock.withLock {
            val record = closing ?: return StopResult.STALE
            if (record.token !== token) return StopResult.STALE
            val previous = record.job
            if (previous != null && (!previous.isCompleted || !record.resource.safeRetryAfterFailure)) previous else startClose(record)
        }
        return withTimeoutOrNull(timeoutMillis) { job.await() } ?: StopResult.PENDING
    }

    suspend fun stop(lease: Lease, timeoutMillis: Long = 2000): StopResult {
        val job = lock.withLock {
            var current = closing
            if (current == null || current.lease !== lease) {
                if (leases[lease.engine] !== lease) return lease.terminal ?: StopResult.STALE
                leases.remove(lease.engine)
                if (leases.isNotEmpty()) { lease.terminal = StopResult.STILL_IN_USE; return StopResult.STILL_IN_USE }
                current = Closing(lease, checkNotNull(resource)).also { closing = it }
            }
            val previous = current.job
            if (previous != null && (!previous.isCompleted || !current.resource.safeRetryAfterFailure)) return@withLock previous
            val record = current
            startClose(record)

        }
        return withTimeoutOrNull(timeoutMillis) { job.await() } ?: StopResult.PENDING
    }
}
