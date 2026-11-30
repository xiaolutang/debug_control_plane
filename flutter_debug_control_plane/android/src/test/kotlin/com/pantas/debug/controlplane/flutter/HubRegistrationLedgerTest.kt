package com.pantas.debug.controlplane.flutter

import org.junit.Assert.*
import org.junit.Test

class HubRegistrationLedgerTest {
    @Test fun commitRetriesAndTombstonesAreStable() {
        val ledger=EngineRegistrationLedger(7, 2)
        val identity=BridgeCapabilityIdentity.app("a")
        val decl=CapabilityDecl(emptyList(),emptyList())
        var commits=0
        assertEquals("committed",ledger.register(7,"r1",identity,decl) { commits++ })
        assertEquals("committed",ledger.register(7,"r1",identity,decl) { commits++ })
        assertEquals(1,commits)
        assertEquals("aborted",ledger.resolveOrAbort(7,"r2"))
        assertEquals("aborted",ledger.resolveOrAbort(7,"r2"))
        assertEquals("indeterminate",ledger.resolveOrAbort(7,"r3"))
        try { ledger.register(7,"r2",BridgeCapabilityIdentity.app("b"),decl) {}; fail("aborted id accepted") }
        catch (_: IllegalStateException) {}
    }
    @Test fun epochAndConflictingPayloadAreRejected() {
        val ledger=EngineRegistrationLedger(2)
        val identity=BridgeCapabilityIdentity.app("a")
        val decl=CapabilityDecl(emptyList(),emptyList())
        ledger.register(2,"r",identity,decl) {}
        try { ledger.register(1,"r",identity,decl) {}; fail("old epoch accepted") }
        catch (_: IllegalArgumentException) {}
        try { ledger.register(2,"r",BridgeCapabilityIdentity.app("b"),decl) {}; fail("conflict accepted") }
        catch (_: IllegalArgumentException) {}
    }
    @Test fun retryRejectsMutatedDeclaration() {
        val ledger=EngineRegistrationLedger(1)
        val identity=BridgeCapabilityIdentity.app("a")
        val path=mutableListOf("first")
        val decl=CapabilityDecl(listOf(com.pantas.debug.controlplane.Resource(path=path)),emptyList())
        ledger.register(1,"r",identity,decl) {}
        path.add("changed")
        try { ledger.register(1,"r",identity,decl) {}; fail("mutation accepted") }
        catch (_: IllegalArgumentException) {}
    }
    @Test fun resolveAndRegisterAreSerialized() {
        val ledger=EngineRegistrationLedger(1)
        val identity=BridgeCapabilityIdentity.app("a")
        val decl=CapabilityDecl(emptyList(),emptyList())
        val entered=java.util.concurrent.CountDownLatch(1); val release=java.util.concurrent.CountDownLatch(1)
        val pool=java.util.concurrent.Executors.newFixedThreadPool(2)
        try {
            val register=pool.submit<String> { ledger.register(1,"r",identity,decl) { entered.countDown(); release.await() } }
            assertTrue(entered.await(1,java.util.concurrent.TimeUnit.SECONDS))
            val resolve=pool.submit<String> { ledger.resolveOrAbort(1,"r") }
            assertFalse(resolve.isDone)
            release.countDown()
            assertEquals("committed",register.get(1,java.util.concurrent.TimeUnit.SECONDS))
            assertEquals("committed",resolve.get(1,java.util.concurrent.TimeUnit.SECONDS))
        } finally { release.countDown(); pool.shutdownNow() }
    }
    @Test fun closedRegistrationCannotBeReactivatedByLateRetry() {
        val ledger = EngineRegistrationLedger(1)
        val identity = BridgeCapabilityIdentity.app("a")
        val decl = CapabilityDecl(emptyList(), emptyList())
        ledger.register(1, "old", identity, decl) {}
        ledger.release(identity)
        try { ledger.register(1, "old", identity, decl) {}; fail("closed id accepted") }
        catch (_: IllegalStateException) {}
        try { ledger.resolveOrAbort(1, "old"); fail("closed id reported committed") }
        catch (_: IllegalStateException) {}
        assertEquals("committed", ledger.register(1, "new", identity, decl) {})
    }

}
