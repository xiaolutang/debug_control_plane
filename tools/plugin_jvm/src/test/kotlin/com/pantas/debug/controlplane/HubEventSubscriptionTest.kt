package com.pantas.debug.controlplane

import kotlinx.coroutines.*
import kotlinx.coroutines.flow.toList
import org.junit.Assert.*
import org.junit.Test

class HubEventSubscriptionTest {
    @Test fun overflowIsExplicitAndIsolated() = runBlocking {
        val bus=EventBus(); val slow=bus.subscribeHub(1); val fast=bus.subscribeHub(4)
        bus.emit(DebugEvent("one",1)); bus.emit(DebugEvent("two",2))
        assertTrue(slow.isOverflowed); assertFalse(fast.isOverflowed)
        try { slow.events.toList(); fail("overflow must throw") } catch (_: HubEventOverflow) {}
        fast.close(); assertEquals(listOf("one","two"),fast.events.toList().map { it.type })
    }
    @Test fun filterCancellationAndNonBlockingProducer() = runBlocking {
        val bus=EventBus(); val filtered=bus.subscribeHub(1,setOf("wanted"))
        repeat(10000) { bus.emit(DebugEvent("other",it.toLong())) }
        assertFalse(filtered.isOverflowed); bus.emit(DebugEvent("wanted",10000)); filtered.close()
        assertEquals(listOf("wanted"),filtered.events.toList().map { it.type })
        val cancelled=bus.subscribeHub(1); val job=launch { cancelled.events.collect {} }; yield(); job.cancelAndJoin()
        repeat(100) { bus.emit(DebugEvent("other",it.toLong())) }
        assertFalse(cancelled.isOverflowed)
    }
}
