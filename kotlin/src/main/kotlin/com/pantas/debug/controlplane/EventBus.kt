package com.pantas.debug.controlplane

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Job
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.flow.buffer
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.launch

/**
 * SharedFlow event bus — Kotlin counterpart of the Dart plane's broadcast
 * `StreamController<DebugEvent>` (decision D5, PROTOCOL.md §3.1).
 *
 * Semantics aligned with Dart broadcast semantics:
 *  - `replay = 0`: a new subscriber never sees events emitted before it
 *    subscribed (Dart broadcast streams are likewise no-replay).
 *  - `extraBufferCapacity = 64` + `DROP_OLDEST`: slow subscribers never
 *    block the producer (`emit` is non-suspending, best-effort) — matches
 *    Dart's unbounded broadcast controller where emitters never await.
 *  - Multiple independent collectors: every active subscriber receives every
 *    event (fan-out), cancelling one does not affect the others.
 *
 * The [CoroutineScope] is injected by the caller (FF002-2's Service carrier
 * owns the lifecycle); the bus never creates its own scope.
 *
 * D2 note: this class is the *consumer side* of hot sources —
 * [ControlPlane.register] collects each capability's `events()` flow into
 * the bus. FF001's BridgeCapability is the *producer side* (callbackFlow /
 * single-subscription contract lives there).
 */
/** A hub subscriber overflowed; buffered events must not be reported as complete. */
class HubEventOverflow : IllegalStateException("subscription_overflow")

class HubEventSubscription internal constructor(
    internal val channel: Channel<DebugEvent>,
    internal val types: Set<String>,
    private val remove: (HubEventSubscription) -> Unit,
) : AutoCloseable {
    internal val overflow = AtomicBoolean(false)
    private val collected = AtomicBoolean(false)
    val isOverflowed: Boolean get() = overflow.get()
    val events: Flow<DebugEvent> = flow {
        check(collected.compareAndSet(false, true)) { "subscription_already_collected" }
        try {
            for (event in channel) {
                if (overflow.get()) throw HubEventOverflow()
                emit(event)
            }
            if (overflow.get()) throw HubEventOverflow()
        } finally { close() }
    }.flowOn(Dispatchers.Default).buffer(0)
    override fun close() { remove(this); channel.close() }
}

class EventBus {

    private val _flow = MutableSharedFlow<DebugEvent>(
        replay = 0,
        extraBufferCapacity = DEFAULT_BUFFER_CAPACITY,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )

    private val subscriberLock = Any()
    private val hubSubscribers = mutableSetOf<HubEventSubscription>()
    private val failedSources = mutableSetOf<Any>()

    /** Bounded, per-subscriber hub stream. An empty filter accepts every event. */
    fun subscribeHub(capacity: Int = DEFAULT_BUFFER_CAPACITY, eventTypes: Set<String> = emptySet()): HubEventSubscription {
        require(capacity > 0)
        val subscription = HubEventSubscription(Channel(capacity), eventTypes.toSet()) { sub ->
            synchronized(subscriberLock) { hubSubscribers.remove(sub) }
        }
        synchronized(subscriberLock) {
            if (failedSources.isNotEmpty()) { subscription.overflow.set(true); subscription.channel.close() }
            else hubSubscribers.add(subscription)
        }
        return subscription
    }

    fun failHubSource(source: Any) = synchronized(subscriberLock) {
        failedSources.add(source)
        hubSubscribers.forEach { it.overflow.set(true); it.channel.close() }
        hubSubscribers.clear()
    }

    fun clearHubSource(source: Any) = synchronized(subscriberLock) { failedSources.remove(source); Unit }

    /** Read-only hot stream for transports / introspection. */
    val shared: SharedFlow<DebugEvent> = _flow.asSharedFlow()

    /** Non-suspending, best-effort emit (never blocks the caller). */
    fun emit(event: DebugEvent) {
        _flow.tryEmit(event)
        synchronized(subscriberLock) {
            val it = hubSubscribers.iterator()
            while (it.hasNext()) {
                val sub = it.next()
                if (sub.types.isNotEmpty() && event.type !in sub.types) continue
                if (sub.channel.trySend(event).isFailure) {
                    sub.overflow.set(true)
                    it.remove()
                    sub.channel.close()
                }
            }
        }
    }

    /**
     * Bridge the bus onto a transport: collect [shared] once and forward to
     * [transport.broadcast]. Returns the collector [Job] so the owner scope
     * can cancel it (transport close path).
     */
    fun pipeTo(scope: CoroutineScope, transport: Transport): Job =
        // The bus has no replay. Install the subscriber before the host can emit.
        scope.launch(start = CoroutineStart.UNDISPATCHED) {
            shared.collect { transport.broadcast(it) }
        }

    companion object {
        const val DEFAULT_BUFFER_CAPACITY = 64
    }
}
