package com.pantas.debug.controlplane

import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test

class ControlPlaneLeaseTest {
    @Test fun externalContextInvocationTokenPreventsSelfWait() = runBlocking {
        val scope=CoroutineScope(SupervisorJob()+Dispatchers.Default)
        try {
            val plane=ControlPlane(FakeTransport(),scope)
            val seen=CompletableDeferred<Pair<String,String>>(); val release=CompletableDeferred<Unit>()
            val cap=FakeCapability("page",resources=listOf(Resource("GET",listOf("page"))),scope=CapabilityScope.page("p"))
            cap.onResource={ _,_ ->
                val id=plane.currentPageInvocationId() ?: error("missing invocation")
                val close=plane.closeBegin(CapabilityScope.page("p"),"page",id)
                seen.complete(close to id); release.await(); emptyMap()
            }
            plane.register(cap)
            val call=async { plane.dispatch(RouteRequest("GET",listOf("page"))) }
            val (close,id)=seen.await()
            val outside=scope.async { try { plane.closeAwait(close,id); "accepted" } catch(e: IllegalStateException) { e.message } }
            assertEquals("scope_close_reentrant",withTimeout(1000) { outside.await() })
            release.complete(Unit); call.await(); plane.closeAwait(close)
        } finally { scope.cancel() }
    }
    @Test fun snapshotAndCloseWaitForAdmittedPageCall() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val plane = ControlPlane(FakeTransport(), scope)
            val entered = CompletableDeferred<Unit>(); val release = CompletableDeferred<Unit>()
            val cap = FakeCapability("page", resources = listOf(Resource("GET", listOf("page"))), scope = CapabilityScope.page("p"))
            cap.onResource = { _, _ -> entered.complete(Unit); release.await(); mapOf("ok" to true) }
            plane.register(cap)
            val snapshot = plane.capabilitySnapshot()
            assertEquals(1L, snapshot["registryRevision"])
            val request = RouteRequest("GET", listOf("page"), headers=mapOf("X-DCP-Capability-Id" to "page", "X-DCP-Capability-Scope" to "page", "X-DCP-Page-Id" to "p"))
            val call = async { plane.dispatch(request) }; entered.await()
            val close = plane.closeBegin(CapabilityScope.page("p"), "page")
            val waiting = async { plane.closeAwait(close) }; yield(); assertFalse(waiting.isCompleted)
            assertEquals(410, (plane.dispatch(request) as RouteResult.Error).statusCode)
            release.complete(Unit); call.await(); withTimeout(1000) { waiting.await() }
        } finally { scope.cancel() }
    }

    @Test fun reentrantCloseAndCancellationReleaseLease() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val plane = ControlPlane(FakeTransport(), scope)
            val entered = CompletableDeferred<Unit>(); val block = CompletableDeferred<Unit>()
            var closeId = ""
            val cap = FakeCapability("page", resources=listOf(Resource("GET",listOf("page"))), scope=CapabilityScope.page("p"))
            cap.onResource = { _, _ ->
                closeId = plane.closeBegin(CapabilityScope.page("p"), "page")
                try { plane.closeAwait(closeId); fail("self wait must fail") }
                catch (e: IllegalStateException) { assertEquals("scope_close_reentrant",e.message) }
                entered.complete(Unit); block.await(); emptyMap()
            }
            plane.register(cap)
            val call = launch { plane.dispatch(RouteRequest("GET",listOf("page"))) }
            entered.await(); val waiting=async { plane.closeAwait(closeId) }; yield(); assertFalse(waiting.isCompleted)
            call.cancelAndJoin(); withTimeout(1000) { waiting.await() }
        } finally { scope.cancel() }
    }

    @Test fun stopWaitsForPageLease() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val plane = ControlPlane(FakeTransport(), scope)
            val entered=CompletableDeferred<Unit>(); val release=CompletableDeferred<Unit>()
            val cap=FakeCapability("page", resources=listOf(Resource("GET",listOf("page"))), scope=CapabilityScope.page("p"))
            cap.onResource = { _, _ -> entered.complete(Unit); release.await(); emptyMap() }
            plane.register(cap)
            val call=async { plane.dispatch(RouteRequest("GET",listOf("page"))) }; entered.await()
            val stop=async { plane.stop() }; yield(); assertFalse(stop.isCompleted)
            val anotherStop=async { plane.stop() }; yield(); assertFalse(anotherStop.isCompleted)
            release.complete(Unit); call.await(); withTimeout(1000) { stop.await(); anotherStop.await() }
        } finally { scope.cancel() }
    }

    @Test fun snapshotFreezesRegistrationDeclarations() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val plane=ControlPlane(FakeTransport(),scope)
            val path=mutableListOf("page")
            plane.register(FakeCapability("page",resources=listOf(Resource("GET",path)),scope=CapabilityScope.page("p")))
            path.add("mutated")
            val caps=plane.capabilitySnapshot()["capabilities"] as List<*>
            val cap=caps.single() as Map<*,*>
            val routes=cap["resources"] as List<*>
            assertEquals(listOf("page"),(routes.single() as Map<*,*>)["path"])
        } finally { scope.cancel() }
    }
    @Test fun stopFailureStillDrainsLease() = runBlocking {
        val scope=CoroutineScope(SupervisorJob()+Dispatchers.Default)
        try {
            val transport=object: Transport by FakeTransport() { override suspend fun close() { throw IllegalStateException("close_failed") } }
            val plane=ControlPlane(transport,scope); val entered=CompletableDeferred<Unit>(); val release=CompletableDeferred<Unit>()
            val cap=FakeCapability("page",resources=listOf(Resource("GET",listOf("page"))),scope=CapabilityScope.page("p"))
            cap.onResource={_,_->entered.complete(Unit);release.await();emptyMap()}; plane.register(cap)
            val call=async { plane.dispatch(RouteRequest("GET",listOf("page"))) }; entered.await()
            val stop=async { runCatching { plane.stop() } }; yield(); delay(20); assertFalse(stop.isCompleted)
            release.complete(Unit); call.await(); assertEquals("close_failed",stop.await().exceptionOrNull()?.message)
        } finally { scope.cancel() }
    }
    @Test fun legacyUnregisterThenStopStillDrainsLease() = runBlocking {
        val scope=CoroutineScope(SupervisorJob()+Dispatchers.Default)
        try {
            val plane=ControlPlane(FakeTransport(),scope)
            val entered=CompletableDeferred<Unit>(); val release=CompletableDeferred<Unit>()
            val cap=FakeCapability("page",resources=listOf(Resource("GET",listOf("page"))),scope=CapabilityScope.page("p"))
            cap.onResource={_,_->entered.complete(Unit);release.await();emptyMap()}; plane.register(cap)
            val call=async { plane.dispatch(RouteRequest("GET",listOf("page"))) }; entered.await()
            plane.unregisterScoped(CapabilityScope.page("p"),"page")
            val stop=async { plane.stop() }; yield(); delay(20); assertFalse(stop.isCompleted)
            release.complete(Unit); call.await(); stop.await()
        } finally { scope.cancel() }
    }
    @Test fun closeAwaitWaitsForCollectorCleanup() = runBlocking {
        val scope=CoroutineScope(SupervisorJob()+Dispatchers.Default)
        try {
            val plane=ControlPlane(FakeTransport(),scope)
            val started=CompletableDeferred<Unit>(); val cleanup=CompletableDeferred<Unit>()
            val cap=object: FakeCapability("page",scope=CapabilityScope.page("p")) {
                override fun events()=kotlinx.coroutines.flow.flow<DebugEvent> {
                    try { started.complete(Unit); awaitCancellation() }
                    finally { withContext(NonCancellable) { cleanup.await() } }
                }
            }
            plane.register(cap); started.await(); val id=plane.closeBegin(CapabilityScope.page("p"),"page")
            val waiting=async { plane.closeAwait(id) }; yield(); delay(20); assertFalse(waiting.isCompleted)
            cleanup.complete(Unit); waiting.await()
        } finally { scope.cancel() }
    }
    @Test fun cancelledStopStillDrainsLease() = runBlocking {
        val scope=CoroutineScope(SupervisorJob()+Dispatchers.Default)
        try {
            val plane=ControlPlane(FakeTransport(),scope)
            val entered=CompletableDeferred<Unit>(); val release=CompletableDeferred<Unit>()
            val cap=FakeCapability("page",resources=listOf(Resource("GET",listOf("page"))),scope=CapabilityScope.page("p"))
            cap.onResource={_,_->entered.complete(Unit);release.await();emptyMap()}; plane.register(cap)
            val call=async { plane.dispatch(RouteRequest("GET",listOf("page"))) }; entered.await()
            val stop=launch { plane.stop() }; yield(); stop.cancel(); delay(20); assertFalse(stop.isCompleted)
            release.complete(Unit); call.await(); stop.join()
        } finally { scope.cancel() }
    }
    @Test fun closeBeginRejectsUnknownAndAlreadyClosedCapability() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val plane = ControlPlane(FakeTransport(), scope)
            try { plane.closeBegin(CapabilityScope.page("p"), "missing"); fail("unknown capability must throw") }
            catch (e: IllegalStateException) { assertEquals("capability_not_found", e.message) }
            val cap = FakeCapability("page", resources = listOf(Resource("GET", listOf("page"))), scope = CapabilityScope.page("p"))
            plane.register(cap)
            assertEquals(setOf("page"), plane.registeredIds)
            val close = plane.closeBegin(CapabilityScope.page("p"), "page")
            try { plane.closeBegin(CapabilityScope.page("p"), "page"); fail("double close must throw") }
            catch (e: IllegalStateException) { assertEquals("capability_not_found", e.message) }
            plane.unregisterScoped(CapabilityScope.page("p"), "page") // already closed → legacy no-op
            plane.closeAwait(close)
            assertTrue(plane.registeredIds.isEmpty())
        } finally { scope.cancel() }
    }

    @Test fun closeAwaitIsNonIdempotentAfterCompletion() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val plane = ControlPlane(FakeTransport(), scope)
            plane.register(FakeCapability("page", resources = listOf(Resource("GET", listOf("page"))), scope = CapabilityScope.page("p")))
            val close = plane.closeBegin(CapabilityScope.page("p"), "page")
            plane.closeAwait(close)
            try { plane.closeAwait(close); fail("completed close must not be re-awaitable") }
            catch (e: IllegalStateException) { assertEquals("unknown_close_id", e.message) }
            try { plane.closeAwait("close-9999"); fail("unknown close id must throw") }
            catch (e: IllegalStateException) { assertEquals("unknown_close_id", e.message) }
        } finally { scope.cancel() }
    }

    @Test fun unknownInvocationTokensAreRejected() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val plane = ControlPlane(FakeTransport(), scope)
            plane.register(FakeCapability("page", resources = listOf(Resource("GET", listOf("page"))), scope = CapabilityScope.page("p")))
            try { plane.closeBegin(CapabilityScope.page("p"), "page", "invocation-9999"); fail("unknown invocation token must throw") }
            catch (e: IllegalStateException) { assertEquals("unknown_invocation_id", e.message) }
            assertEquals(setOf("page"), plane.registeredIds) // rejected close must not remove the entry
            val close = plane.closeBegin(CapabilityScope.page("p"), "page")
            try { plane.closeAwait(close, "invocation-9999"); fail("unknown invocation token must throw") }
            catch (e: IllegalStateException) { assertEquals("unknown_invocation_id", e.message) }
            plane.closeAwait(close) // entry survives the rejected attempt; plain await completes
        } finally { scope.cancel() }
    }

    @Test fun mismatchedInvocationIdentityIsRejected() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val plane = ControlPlane(FakeTransport(), scope)
            val entered1 = CompletableDeferred<Unit>(); val go = CompletableDeferred<Unit>(); val block1 = CompletableDeferred<Unit>()
            val entered2 = CompletableDeferred<Unit>(); val block2 = CompletableDeferred<Unit>()
            val token2 = CompletableDeferred<String>(); val close2 = CompletableDeferred<String>(); val verdict = CompletableDeferred<String>()
            val cap1 = FakeCapability("one", resources = listOf(Resource("GET", listOf("one"))), scope = CapabilityScope.page("p1"))
            cap1.onResource = { _, _ ->
                entered1.complete(Unit); go.await()
                verdict.complete(try { plane.closeAwait(close2.await(), token2.await()); "accepted" } catch (e: IllegalStateException) { e.message ?: "null" })
                block1.await(); emptyMap()
            }
            val cap2 = FakeCapability("two", resources = listOf(Resource("GET", listOf("two"))), scope = CapabilityScope.page("p2"))
            cap2.onResource = { _, _ -> token2.complete(plane.currentPageInvocationId() ?: "none"); entered2.complete(Unit); block2.await(); emptyMap() }
            plane.register(cap1); plane.register(cap2)
            val call1 = async { plane.dispatch(RouteRequest("GET", listOf("one"))) }
            val call2 = async { plane.dispatch(RouteRequest("GET", listOf("two"))) }
            entered1.await(); entered2.await()
            close2.complete(plane.closeBegin(CapabilityScope.page("p2"), "two"))
            go.complete(Unit)
            assertEquals("invocation_identity_mismatch", withTimeout(1000) { verdict.await() })
            block1.complete(Unit); block2.complete(Unit); call1.await(); call2.await()
            withTimeout(1000) { plane.closeAwait(close2.await()) }
        } finally { scope.cancel() }
    }

    @Test fun stopInsidePageHandlerIsRejectedWithoutDeadlock() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val plane = ControlPlane(FakeTransport(), scope)
            val entered = CompletableDeferred<Unit>(); val verdict = CompletableDeferred<String>(); val release = CompletableDeferred<Unit>()
            val cap = FakeCapability("page", resources = listOf(Resource("GET", listOf("page"))), scope = CapabilityScope.page("p"))
            cap.onResource = { _, _ ->
                entered.complete(Unit)
                verdict.complete(try { plane.stop(); "accepted" } catch (e: IllegalStateException) { e.message ?: "null" })
                release.await(); emptyMap()
            }
            plane.register(cap)
            val call = async { plane.dispatch(RouteRequest("GET", listOf("page"))) }; entered.await()
            assertEquals("scope_close_reentrant", withTimeout(1000) { verdict.await() })
            release.complete(Unit)
            assertEquals(200, (call.await() as RouteResult.Ok).status)
            withTimeout(1000) { plane.stop() }
        } finally { scope.cancel() }
    }

    @Test fun registerDuringStopDrainIsRejectedThenRecovers() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val plane = ControlPlane(FakeTransport(), scope)
            val entered = CompletableDeferred<Unit>(); val release = CompletableDeferred<Unit>()
            val cap = FakeCapability("page", resources = listOf(Resource("GET", listOf("page"))), scope = CapabilityScope.page("p"))
            cap.onResource = { _, _ -> entered.complete(Unit); release.await(); emptyMap() }
            plane.register(cap)
            val call = async { plane.dispatch(RouteRequest("GET", listOf("page"))) }; entered.await()
            // UNDISPATCHED: stop()'s locked drain section runs inline before
            // control returns, so stoppingRegistry is deterministically set.
            val stop = scope.async(start = CoroutineStart.UNDISPATCHED) { plane.stop() }
            try { plane.register(FakeCapability("late")); fail("register during stop drain must throw") }
            catch (e: IllegalStateException) { assertEquals("plane_stopping", e.message) }
            release.complete(Unit); call.await(); withTimeout(1000) { stop.await() }
            plane.register(FakeCapability("late"))
            assertEquals(setOf("late"), plane.registeredIds)
        } finally { scope.cancel() }
    }

    @Test fun snapshotIsIdempotentWithoutRegistryChange() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val plane = ControlPlane(FakeTransport(), scope)
            plane.register(FakeCapability("app", resources = listOf(Resource("GET", listOf("app"))), commands = listOf(Command("POST", listOf("app", "run")))))
            plane.register(FakeCapability("page", resources = listOf(Resource("GET", listOf("page"))), commands = listOf(Command("POST", listOf("page", "act"))), scope = CapabilityScope.page("p", pageName = "Profile")))
            val first = plane.capabilitySnapshot(); val second = plane.capabilitySnapshot()
            assertEquals(first, second)
            assertEquals(2L, first["registryRevision"])
            val caps = first["capabilities"] as List<*>
            assertEquals(listOf("app", "page"), caps.map { (it as Map<*, *>)["id"] })
            val page = caps[1] as Map<*, *>
            assertEquals("Profile", page["pageName"]); assertEquals(2L, page["scopeRevision"])
            assertEquals(listOf("page", "act"), ((page["commands"] as List<*>).single() as Map<*, *>)["path"])
        } finally { scope.cancel() }
    }

    @Test fun snapshotInvariantsHoldUnderConcurrentRegistryChurn() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val plane = ControlPlane(FakeTransport(), scope)
            val start = CompletableDeferred<Unit>()
            val churn = (0 until 4).map { worker ->
                scope.async {
                    start.await()
                    repeat(40) {
                        val pageScope = CapabilityScope.page("p$worker")
                        plane.register(FakeCapability("cap$worker", resources = listOf(Resource("GET", listOf("cap$worker"))), scope = pageScope))
                        plane.closeAwait(plane.closeBegin(pageScope, "cap$worker"))
                    }
                }
            }
            val snapshots = scope.async {
                start.await()
                repeat(120) {
                    val snap = plane.capabilitySnapshot()
                    val revision = snap["registryRevision"] as Long
                    val seen = HashSet<Triple<Any?, Any?, Any?>>()
                    for (raw in snap["capabilities"] as List<*>) {
                        val declaration = raw as Map<*, *>
                        val entryRevision = declaration["scopeRevision"] as Long
                        assertTrue("entry scopeRevision $entryRevision exceeds registryRevision $revision", entryRevision <= revision)
                        assertTrue("duplicate scoped key", seen.add(Triple(declaration["scope"], declaration["pageId"], declaration["id"])))
                    }
                }
            }
            start.complete(Unit)
            withTimeout(20000) { churn.forEach { it.await() }; snapshots.await() }
        } finally { scope.cancel() }
    }

    @Test fun closedCapabilityDisappearsFromSnapshotWithRevisionBump() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        try {
            val plane = ControlPlane(FakeTransport(), scope)
            plane.register(FakeCapability("page", resources = listOf(Resource("GET", listOf("page"))), scope = CapabilityScope.page("p")))
            plane.register(FakeCapability("app", resources = listOf(Resource("GET", listOf("app")))))
            val before = plane.capabilitySnapshot()
            val close = plane.closeBegin(CapabilityScope.page("p"), "page")
            plane.closeAwait(close)
            val after = plane.capabilitySnapshot()
            assertEquals(listOf("app"), (after["capabilities"] as List<*>).map { (it as Map<*, *>)["id"] })
            assertTrue((after["registryRevision"] as Long) > (before["registryRevision"] as Long))
        } finally { scope.cancel() }
    }

    @Test fun stopWaitsForBroadcastPipeToFinish() = runBlocking {
        val scope=CoroutineScope(SupervisorJob()+Dispatchers.Default)
        val entered=java.util.concurrent.CountDownLatch(1); val release=java.util.concurrent.CountDownLatch(1)
        val transport=object: Transport by FakeTransport() {
            override fun broadcast(event: DebugEvent) { entered.countDown(); release.await() }
        }
        val plane=ControlPlane(transport,scope)
        try {
            plane.start(0)
            val cap=FakeCapability("source"); plane.register(cap)
            assertTrue(entered.await(2,java.util.concurrent.TimeUnit.SECONDS))
            val stop=async { plane.stop() }; delay(40); assertFalse(stop.isCompleted)
            release.countDown(); withTimeout(2000) { stop.await() }
        } finally { release.countDown(); scope.cancel() }
    }
}
