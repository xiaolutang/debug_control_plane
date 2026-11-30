package com.pantas.debug.controlplane.flutter

import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

internal class SharedHubOwner(private val factory: () -> Resource) {
    interface Resource { fun start(); suspend fun stop() }
    private val lock = Mutex()
    private var resource: Resource? = null
    private var configuration: String? = null
    private var closing = false
    private val engines = mutableSetOf<String>()

    suspend fun start(engine: String, config: String): Resource = lock.withLock {
        check(!closing) { "hub_closing" }
        check(engine !in engines) { "hub_already_started" }
        val existing = resource
        if (existing != null) {
            require(configuration == config) { "hub_config_conflict" }
            engines.add(engine)
            existing
        } else {
            val created = factory()
            try { created.start() } catch (error: Throwable) {
                try { withContext(NonCancellable) { created.stop() } }
                catch (cleanup: Throwable) { error.addSuppressed(cleanup); closing = true; resource = created }
                throw error
            }
            resource = created
            configuration = config
            engines.add(engine)
            created
        }
    }

    suspend fun stop(engine: String) {
        val last = lock.withLock {
            if (!engines.remove(engine) || engines.isNotEmpty()) null
            else { closing = true; resource }
        } ?: return
        last.stop()
        lock.withLock {
            if (resource === last) {
                resource = null
                configuration = null
                closing = false
            }
        }
    }
}
