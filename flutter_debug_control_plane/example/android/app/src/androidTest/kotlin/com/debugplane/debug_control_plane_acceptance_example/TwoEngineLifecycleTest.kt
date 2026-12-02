package com.debugplane.debug_control_plane_acceptance_example

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.After
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * R008-BF025 double-engine lifecycle instrumentation (contract scenario map):
 *
 *  - [aDetachThenBCallsAndReceivesEvents]: same-config join on the shared
 *    plane's single service-owned connection, register-before-start on
 *    engine B, hub_already_started on a repeated start of the same engine,
 *    then A detach — B keeps its hub state, dispatch on the shared plane
 *    succeeds and B's event emission lands (scenario 6 + 9 first half).
 *  - [configConflictRejectedByNegativeMatrix]: a different config joining
 *    the shared plane is rejected with hub_config_conflict (negative
 *    matrix).
 *  - [staleOperationAndEpochRejected]: after stopHub invalidates the
 *    operation, a late hubState with the old operationId is rejected, and so
 *    is an emission with a stale epoch (scenario 9 second half).
 *  - [lastReferenceClosingBarrierUntilConfirmed]: with an in-flight
 *    (lease-acquired, paused) handler and a committed-but-unconfirmed
 *    registration — the indeterminate-committed combination of the confirmed
 *    risk R1 — releasing the LAST reference keeps the plane closing
 *    (hub_closing rejects new joins) until the trusted host confirms engine
 *    termination; only then does the confirmation barrier complete and a new
 *    engine join succeed (scenario 7 + R1).
 *  - [selfCloseInsideInvocationIsReentrant]: closing from inside the handler
 *    invocation context returns scope_close_reentrant without deadlocking;
 *    after the handler actually terminates the outer closeAwait completes
 *    (scenario 4 core-side mirror).
 */
@RunWith(AndroidJUnit4::class)
class TwoEngineLifecycleTest {

    private val instrumentation get() = InstrumentationRegistry.getInstrumentation()

    @Before
    fun setUp() {
        val ready = CountDownLatch(1)
        instrumentation.runOnMainSync {
            TwoEngineTestHost.ensureStarted(instrumentation.targetContext)
            ready.countDown()
        }
        assertTrue("host start timed out", ready.await(30, TimeUnit.SECONDS))
        val pong = TwoEngineTestHost.call("ping")
        assertTrue("control channel ping failed: $pong", pong["ok"] == true)
        @Suppress("UNCHECKED_CAST")
        val engineList = pong["engines"] as? List<String> ?: emptyList()
        assertTrue("engines A/B missing: $pong",
            engineList.containsAll(listOf("A", "B")))
    }

    @After
    fun tearDown() {
        runCatching { TwoEngineTestHost.call("teardown") }
        // The host defers destruction past the reply; give it a beat before
        // the next test's ensureStarted re-enters a fresh process state.
        Thread.sleep(500)
    }

    // -------------------------------------------------------------------------
    // Scenarios
    // -------------------------------------------------------------------------

    @Test
    fun aDetachThenBCallsAndReceivesEvents() {
        val config = sharedConfig()

        // A starts the shared plane's connection (service-owned by the host).
        val startA = call("start", mapOf("engine" to "A", "config" to config))
        assertTrue("start A failed: $startA", startA["ok"] == true)
        val stateA = valueOf(startA)
        val epochA = longOf(stateA["engineEpoch"])
        val opA = stringOf(stateA["operationId"])

        // Negative: the same engine starting again does not double-count.
        val again = call("start", mapOf("engine" to "A", "config" to config))
        assertTrue("repeat start must fail: $again", again["ok"] == false)
        assertTrue("expected hub_already_started: $again",
            again["code"] == "hub_already_started")

        // Register BEFORE start on engine B (scenario 9 first half).
        val epochB = describeEpoch("B")
        val regId = hexId("b001")
        val register = call("register", mapOf(
            "engine" to "B", "capId" to CAP, "pageId" to PAGE,
            "registrationId" to regId, "engineEpoch" to epochB))
        assertTrue("register before start failed: $register", register["ok"] == true)
        assertTrue(
            "register before start not committed: $register",
            stringOf(valueOf(register)["status"]) == "committed")

        // B joins the SAME connection with the SAME config.
        val startB = call("start", mapOf("engine" to "B", "config" to config))
        assertTrue("start B join failed: $startB", startB["ok"] == true)
        val opB = stringOf(valueOf(startB)["operationId"])
        val epochBJoined = longOf(valueOf(startB)["engineEpoch"])
        assertTrue("join must preserve the engine epoch (A=$epochA B=$epochB joined=$epochBJoined)",
            epochBJoined == epochB && epochB != epochA)

        // Baseline AFTER B's registration: the shared registry already carries
        // B's declaration (register-before-start committed on the shared plane).
        val snapshotBeforeHost = valueOf(call("snapshot"))
        val revisionBeforeHost = longOf(snapshotBeforeHost["registryRevision"])
        @Suppress("UNCHECKED_CAST")
        val capsBeforeHost = snapshotBeforeHost["capabilities"] as List<Map<String, Any?>>
        assertTrue("B's declaration missing before host registration: $capsBeforeHost",
            capsBeforeHost.any { it["id"] == CAP && it["pageId"] == PAGE })

        // A real dispatchable handler on the shared plane.
        val hostReg = call("registerHostCap", mapOf("capId" to HOST_CAP, "pageId" to HOST_PAGE))
        assertTrue("host capability registration failed: $hostReg", hostReg["ok"] == true)
        val revisionWithHost = longOf(valueOf(hostReg)["registryRevision"])
        assertTrue("host registration must advance the revision " +
            "($revisionBeforeHost -> $revisionWithHost)",
            revisionWithHost > revisionBeforeHost)

        // A detach: reference decrement, the connection survives for B.
        val detachA = call("detach", mapOf("engine" to "A"))
        assertTrue("detach A failed: $detachA", detachA["ok"] == true)

        // B's hub state is still queryable under its own operation.
        val stateB = call("hubState", mapOf(
            "engine" to "B", "engineEpoch" to epochB, "operationId" to opB))
        assertTrue("hubState after A detach failed: $stateB", stateB["ok"] == true)
        assertTrue(
            "operation identity must survive A detach: $stateB",
            stringOf(valueOf(stateB)["operationId"]) == opB)

        // Calls still succeed on the shared plane (A is gone).
        val dispatch = call("dispatch", mapOf(
            "method" to "POST", "segments" to listOf("pages", HOST_PAGE),
            "body" to mapOf<String, Any?>("op" to "after-detach-a")))
        assertTrue("dispatch failed: $dispatch", dispatch["ok"] == true)
        @Suppress("UNCHECKED_CAST")
        val dispatchResult = dispatch["result"] as Map<String, Any?>
        assertTrue("dispatch not 200 after A detach: $dispatch",
            intOf(dispatchResult["statusCode"]) == 200)
        @Suppress("UNCHECKED_CAST")
        val body = dispatchResult["body"] as Map<String, Any?>
        assertTrue("handler did not run: $body", body["handled"] == true)

        // B's events still flow (registered under B's epoch/token).
        val eventsBefore = intOf(valueOf(call("events"))["count"])
        val emit = call("emit", mapOf(
            "engine" to "B", "capId" to CAP, "pageId" to PAGE,
            "registrationId" to regId, "engineEpoch" to epochB,
            "type" to "after-detach-a"))
        assertTrue("emit after A detach failed: $emit", emit["ok"] == true)
        assertTrue(
            "event not observed on the shared plane",
            awaitEventCount(eventsBefore + 1, 10))

        // The registry snapshot still carries B's declaration and the host
        // capability. No registry change happened since the host registration,
        // so the revision holds steady at that value (spurious revision
        // movement would mean phantom register/close churn).
        val snapshot = valueOf(call("snapshot"))
        val revisionNow = longOf(snapshot["registryRevision"])
        assertTrue("registry revision must hold after host registration " +
            "($revisionWithHost -> $revisionNow)",
            revisionNow == revisionWithHost)
        @Suppress("UNCHECKED_CAST")
        val caps = snapshot["capabilities"] as List<Map<String, Any?>>
        assertTrue(
            "B's declaration missing after A detach: $caps",
            caps.any { it["id"] == CAP && it["pageId"] == PAGE })
        assertTrue(
            "host capability missing: $caps",
            caps.any { it["id"] == HOST_CAP && it["pageId"] == HOST_PAGE })
    }

    @Test
    fun configConflictRejectedByNegativeMatrix() {
        val startA = call("start", mapOf("engine" to "A", "config" to sharedConfig()))
        assertTrue("start A failed: $startA", startA["ok"] == true)

        val newEngine = call("newEngine", mapOf("tag" to "C"))
        assertTrue("newEngine failed: $newEngine", newEngine["ok"] == true)
        val conflict = call("start", mapOf("engine" to "C", "config" to conflictConfig()))
        assertTrue("conflicting config must fail: $conflict", conflict["ok"] == false)
        assertTrue(
            "expected hub_config_conflict: $conflict",
            conflict["code"] == "hub_config_conflict")

        // The conflicting engine's failed start leaves no residue: it can be
        // detached and the shared connection keeps serving A.
        call("detach", mapOf("engine" to "C"))
        val stateA = call("hubState", mapOf(
            "engine" to "A",
            "engineEpoch" to longOf(valueOf(startA)["engineEpoch"]),
            "operationId" to stringOf(valueOf(startA)["operationId"])))
        assertTrue("hubState after conflict must still work: $stateA",
            stateA["ok"] == true)
    }

    @Test
    fun staleOperationAndEpochRejected() {
        val startA = call("start", mapOf("engine" to "A", "config" to sharedConfig()))
        assertTrue("start A failed: $startA", startA["ok"] == true)
        val stateA = valueOf(startA)
        val epochA = longOf(stateA["engineEpoch"])
        val opA = stringOf(stateA["operationId"])

        val epochB = describeEpoch("B")
        val regId = hexId("s001")
        val register = call("register", mapOf(
            "engine" to "B", "capId" to CAP, "pageId" to PAGE,
            "registrationId" to regId, "engineEpoch" to epochB))
        assertTrue("register failed: $register", register["ok"] == true)

        // An unknown (stale-for-this-engine) epoch is rejected outright. The
        // plugin-level precondition gate (requireEpoch) answers invalid_request
        // for any epoch != the engine's current one; the ledger's
        // stale_engine_epoch is the inner race guard, not reachable over the
        // plugin channel — the production code is the assertion's oracle.
        val staleEpoch = call("register", mapOf(
            "engine" to "B", "capId" to "$CAP-2", "pageId" to "$PAGE-2",
            "registrationId" to hexId("s002"), "engineEpoch" to epochB + 424242))
        assertTrue("stale epoch register must fail: $staleEpoch", staleEpoch["ok"] == false)
        assertTrue("expected invalid_request (plugin epoch gate): $staleEpoch",
            staleEpoch["code"] == "invalid_request")

        // stopHub invalidates the operation id.
        val stop = call("stopHub", mapOf(
            "engine" to "A", "engineEpoch" to epochA, "operationId" to opA))
        assertTrue("stopHub failed: $stop", stop["ok"] == true)

        // A late query carrying the old operation id is rejected.
        val staleOp = call("hubState", mapOf(
            "engine" to "A", "engineEpoch" to epochA, "operationId" to opA))
        assertTrue("stale operation must fail: $staleOp", staleOp["ok"] == false)
        assertTrue("expected stale_operation: $staleOp",
            staleOp["code"] == "stale_operation")

        // A late emission with a stale epoch is rejected.
        val staleEmit = call("emit", mapOf(
            "engine" to "B", "capId" to CAP, "pageId" to PAGE,
            "registrationId" to regId, "engineEpoch" to epochB + 1,
            "type" to "stale-epoch"))
        assertTrue("stale epoch emit must fail: $staleEmit", staleEmit["ok"] == false)
    }

    @Test
    fun lastReferenceClosingBarrierUntilConfirmed() {
        val config = sharedConfig()
        val startA = call("start", mapOf("engine" to "A", "config" to config))
        assertTrue("start A failed: $startA", startA["ok"] == true)

        val epochB = describeEpoch("B")
        val regId = hexId("c001")
        val register = call("register", mapOf(
            "engine" to "B", "capId" to CAP, "pageId" to PAGE,
            "registrationId" to regId, "engineEpoch" to epochB))
        assertTrue("register failed: $register", register["ok"] == true)
        val startB = call("start", mapOf("engine" to "B", "config" to config))
        assertTrue("start B join failed: $startB", startB["ok"] == true)
        val opB = stringOf(valueOf(startB)["operationId"])

        // A second, committed-but-unconfirmed registration on B — the R1
        // "indeterminate registration actually committed" combination. The
        // native commit completes while the caller never observes the reply.
        val unconfirmed = call("register", mapOf(
            "engine" to "B", "capId" to "$CAP-2", "pageId" to "$PAGE-2",
            "registrationId" to hexId("c002"), "engineEpoch" to epochB,
            "unconfirmed" to true))
        assertTrue("unconfirmed register dispatch failed: $unconfirmed",
            unconfirmed["ok"] == true)

        // A dispatchable host handler on the shared plane, paused under an
        // acquired lease (the unconfirmed in-flight handler).
        val hostReg = call("registerHostCap", mapOf("capId" to HOST_CAP, "pageId" to HOST_PAGE))
        assertTrue("host capability registration failed: $hostReg", hostReg["ok"] == true)
        val hang = call("hang")
        assertTrue("hang failed: $hang", hang["ok"] == true)
        val hangDispatch = call("dispatch", mapOf(
            "method" to "POST", "segments" to listOf("pages", HOST_PAGE),
            "body" to mapOf<String, Any?>("op" to "barrier"), "hang" to true))
        assertTrue("hanging dispatch failed: $hangDispatch", hangDispatch["ok"] == true)

        // An engine-side in-flight invocation on B's own registration (the
        // reverse invoke into the absent Dart isolate stays unconfirmed —
        // exactly the calls the last-reference barrier fences).
        val engineCall = call("dispatch", mapOf(
            "method" to "GET", "segments" to listOf("pages", PAGE),
            "body" to mapOf<String, Any?>(), "hang" to true))
        assertTrue("engine-side dispatch failed: $engineCall", engineCall["ok"] == true)

        // Let both calls actually enter their leases.
        Thread.sleep(800)

        // A first, B last: releasing the LAST reference enters closing.
        call("detach", mapOf("engine" to "A"))
        val stopB = call("stopHub", mapOf(
            "engine" to "B", "engineEpoch" to epochB, "operationId" to opB))
        assertTrue("stopHub B failed: $stopB", stopB["ok"] == true)
        @Suppress("UNCHECKED_CAST")
        val stopValue = stopB["value"] as? Map<String, Any?>
        assertTrue(
            "unconfirmed handlers must keep the stop pending: $stopB",
            stopValue != null && stopValue["pendingCleanup"] == true)

        // Closing is observable: a new engine cannot join while the barrier
        // waits for confirmation.
        val newEngine = call("newEngine", mapOf("tag" to "C"))
        assertTrue("newEngine failed: $newEngine", newEngine["ok"] == true)
        val duringClosing = call("start", mapOf("engine" to "C", "config" to config))
        assertTrue("start during closing must fail: $duringClosing",
            duringClosing["ok"] == false)
        assertTrue("expected hub_closing: $duringClosing",
            duringClosing["code"] == "hub_closing")

        // The plugin detaches (the engine reference is physically gone).
        call("detach", mapOf("engine" to "B"))

        // Positive termination evidence completes the confirmation barrier.
        val confirm = call("confirmTerminated", mapOf("engine" to "B", "engineEpoch" to epochB))
        assertTrue("confirmTerminated failed: $confirm", confirm["ok"] == true)

        // Only after the barrier completes can a new engine join the service
        // connection again.
        assertTrue(
            "new engine must join after the barrier completed",
            awaitTrue(15) {
                val startC = call("start", mapOf("engine" to "C", "config" to config))
                startC["ok"] == true || startC["code"] == "hub_already_started"
            })

        // Release the paused handler and close the host capability cleanly.
        val releaseHang = call("releaseHang")
        assertTrue("releaseHang failed: $releaseHang", releaseHang["ok"] == true)
        assertTrue(
            "hanging dispatch must complete after release (lastDispatch=" +
                "${call("dispatchResult")})",
            awaitTrue(10) {
                val last = valueOf(call("dispatchResult"))
                last["ok"] == true
            })
        val release = call("releaseHostCap")
        assertTrue("releaseHostCap failed: $release", release["ok"] == true)

        // The committed-but-unconfirmed registration is gone once the
        // barrier released it (no orphan native registration).
        @Suppress("UNCHECKED_CAST")
        val caps = valueOf(call("snapshot"))["capabilities"] as List<Map<String, Any?>>
        assertTrue(
            "unconfirmed registration must not survive the barrier: $caps",
            caps.none { it["id"] == "$CAP-2" })
    }

    @Test
    fun selfCloseInsideInvocationIsReentrant() {
        val startA = call("start", mapOf("engine" to "A", "config" to sharedConfig()))
        assertTrue("start A failed: $startA", startA["ok"] == true)

        val hostReg = call("registerHostCap", mapOf("capId" to HOST_CAP, "pageId" to HOST_PAGE))
        assertTrue("host capability registration failed: $hostReg", hostReg["ok"] == true)

        // Dispatch with selfClose: inside the invocation context the handler
        // calls closeBegin + closeAwait — the core answers
        // scope_close_reentrant instead of deadlocking on itself.
        val dispatch = call("dispatch", mapOf(
            "method" to "POST", "segments" to listOf("pages", HOST_PAGE),
            "body" to mapOf<String, Any?>("op" to "self-close"), "selfClose" to true))
        assertTrue("self-close dispatch failed: $dispatch", dispatch["ok"] == true)
        @Suppress("UNCHECKED_CAST")
        val result = dispatch["result"] as Map<String, Any?>
        assertTrue("dispatch not 200: $dispatch", intOf(result["statusCode"]) == 200)
        @Suppress("UNCHECKED_CAST")
        val body = result["body"] as Map<String, Any?>
        assertTrue(
            "closeAwait inside the invocation must observe scope_close_reentrant: $body",
            body["selfCloseReentrant"] == true)

        // Core semantics (ControlPlane.closeBegin/closeAwait): closeBegin
        // inside the invocation REMOVED the registration right away and the
        // reentrant closeAwait threw scope_close_reentrant instead of
        // deadlocking; once the handler terminated the drain completed. The
        // outer await reuses the handler's closeId (no invocation context) and
        // returns — after which the capability is gone without a second close.
        val outerAwait = call("awaitSelfClose")
        assertTrue("outer closeAwait on the self-close id failed: $outerAwait",
            outerAwait["ok"] == true)
        @Suppress("UNCHECKED_CAST")
        val caps = valueOf(call("snapshot"))["capabilities"] as List<Map<String, Any?>>
        assertTrue("host capability must be closed: $caps",
            caps.none { it["id"] == HOST_CAP })
    }

    // -------------------------------------------------------------------------
    // R009-BF009: real-hub, coordinator-driven A stop → B page commit
    // -------------------------------------------------------------------------

    /**
     * Real-hub leg of R009-BF009 (AC2). Requires the `hubUrl` instrumentation
     * arg — placeholder-config runs (the five legacy tests, and any manual
     * `connectedHubalphaDebugAndroidTest` without args) SKIP this test via an
     * assumption instead of failing on a hub that is not theirs to dial.
     *
     * Division of labor (contract risk R3, option (a) — recorded in evidence):
     * this test is the DEVICE-SIDE fixture — it starts the loopback
     * coordinator control server FIRST (port passed in as an arg, so the
     * coordinator never depends on instrumentation stdout for the port),
     * brings up the real shared connection (A starts, both engines join with
     * one config = one hub instance), registers A's and B's initial pages,
     * then holds a BOUNDED window while the host-side Python coordinator
     * drives A's stopHub and B's new page commit through the control plane
     * (anchoring the 3s list_changed bound at the coordinator) and finally
     * signals `coordinatorDone` with the ids it committed.
     *
     * The post-conditions below are the device-side oracle, all queried over
     * the real plugin channel: A's operation really died (stale_operation),
     * the SHARED connection survived A's stop for B (BF006 semantics on a
     * real hub), and the native registry advanced past the baseline carrying
     * exactly the coordinator's commit (A's page hidden, B's new page in).
     */
    @Test
    fun coordinatorDrivenRealHubAStopThenBCommit() {
        val args = InstrumentationRegistry.getArguments()
        val hubUrl = args.getString("hubUrl")?.trim().orEmpty()
        assumeTrue(
            "real-hub leg requires the hubUrl instrumentation arg " +
                "(placeholder-config runs skip this test)",
            hubUrl.isNotEmpty())
        val controlPort = args.getString("controlPort")?.toIntOrNull() ?: 0
        val scenarioTimeout = args.getString("scenarioTimeoutSeconds")?.toIntOrNull() ?: 600
        val config = mapOf(
            "url" to hubUrl,
            "deviceId" to (args.getString("deviceId") ?: "r009-two-engine-host"),
            "deviceName" to (args.getString("deviceName")
                ?: "R009 TwoEngine real-hub fixture"),
            "appId" to (args.getString("appId") ?: "r009.flutter.twoengine"),
            "appName" to (args.getString("appName") ?: "R009 BF009 real-hub host"),
        )

        // 1) Coordinator control plane first: the port listens BEFORE any hub
        //    dial, so the host-side driver never races the fixture.
        val boundPort = TwoEngineTestHost.startControlServer(controlPort)
        android.util.Log.i("TwoEngineLifecycleTest",
            "R009-BF009 control server on 127.0.0.1:$boundPort (requested $controlPort)")

        // 2) Real shared connection: A starts (service-owned dial), A's page
        //    registers, B's initial page registers, B joins the same config.
        val startA = call("start", mapOf("engine" to "A", "config" to config))
        assertTrue("start A failed: $startA", startA["ok"] == true)
        val epochA = longOf(valueOf(startA)["engineEpoch"])
        val opA = stringOf(valueOf(startA)["operationId"])
        val regA = call("register", mapOf(
            "engine" to "A", "capId" to REAL_CAP_A, "pageId" to REAL_PAGE_A,
            "registrationId" to hexId("a9f1"), "engineEpoch" to epochA))
        assertTrue("register A page failed: $regA", regA["ok"] == true)

        val epochB = describeEpoch("B")
        val regB = call("register", mapOf(
            "engine" to "B", "capId" to REAL_CAP_B, "pageId" to REAL_PAGE_B,
            "registrationId" to hexId("b9f1"), "engineEpoch" to epochB))
        assertTrue("register B initial page failed: $regB", regB["ok"] == true)
        val startB = call("start", mapOf("engine" to "B", "config" to config))
        assertTrue("start B join failed: $startB", startB["ok"] == true)
        val opB = stringOf(valueOf(startB)["operationId"])

        // 3) Baseline before handing the window over.
        val baseline = valueOf(call("snapshot"))
        val baselineRevision = longOf(baseline["registryRevision"])

        // 4) Bounded coordinator window (explicit timeout; gradle owns the
        //    outer run). The coordinator signals done with its commit ids.
        val payload = TwoEngineTestHost.awaitCoordinator(scenarioTimeout)
        assertTrue(
            "coordinator window timed out after ${scenarioTimeout}s " +
                "(control port $boundPort)",
            payload != null)

        // 5) Device-side post-conditions over the real channel.
        // A's operation really died with the coordinator's stopHub.
        val staleA = call("hubState", mapOf(
            "engine" to "A", "engineEpoch" to epochA, "operationId" to opA))
        assertTrue("A hubState after coordinator stop must fail: $staleA",
            staleA["ok"] == false)
        assertTrue("expected stale_operation: $staleA",
            staleA["code"] == "stale_operation")

        // The shared connection SURVIVED A's stop: B still answers under its
        // own operation identity (BF006 shared-lifetime on a real hub).
        val stateB = call("hubState", mapOf(
            "engine" to "B", "engineEpoch" to epochB, "operationId" to opB))
        assertTrue("B hubState after A stop failed: $stateB", stateB["ok"] == true)
        assertTrue("B operation identity must survive A stop: $stateB",
            stringOf(valueOf(stateB)["operationId"]) == opB)

        // The registry advanced past the baseline over the window.
        val after = valueOf(call("snapshot"))
        val afterRevision = longOf(after["registryRevision"])
        assertTrue(
            "registry revision must advance over the coordinator window " +
                "($baselineRevision -> $afterRevision)",
            afterRevision > baselineRevision)

        // Exactly the coordinator's commits: B's new page in, A's page hidden
        // by the stop. The commit takes the register form (contract allows
        // register/close+register), so B's initial page legitimately REMAINS —
        // the change is additive and both ids must be observable.
        val newCapId = stringOf(payload?.get("newCapId")
            ?: error("coordinator payload missing newCapId"))
        val newPageId = stringOf(payload?.get("newPageId")
            ?: error("coordinator payload missing newPageId"))
        @Suppress("UNCHECKED_CAST")
        val caps = after["capabilities"] as List<Map<String, Any?>>
        assertTrue(
            "coordinator's new page ($newCapId/$newPageId) missing: $caps",
            caps.any { it["id"] == newCapId && it["pageId"] == newPageId })
        assertTrue(
            "A's page ($REAL_CAP_A) must be hidden by the coordinator stop: $caps",
            caps.none { it["id"] == REAL_CAP_A })
        assertTrue(
            "B's initial page ($REAL_CAP_B) must survive the additive commit: $caps",
            caps.any { it["id"] == REAL_CAP_B })
    }

    // -------------------------------------------------------------------------
    // Helpers
    // -------------------------------------------------------------------------

    private fun call(method: String, args: Map<String, Any?> = emptyMap()): Map<String, Any?> =
        TwoEngineTestHost.call(method, args)

    private fun describeEpoch(engine: String): Long {
        val describe = call("describe", mapOf("engine" to engine))
        assertTrue("describe $engine failed: $describe", describe["ok"] == true)
        return longOf(valueOf(describe)["engineEpoch"])
    }

    private fun valueOf(reply: Map<String, Any?>): Map<String, Any?> {
        @Suppress("UNCHECKED_CAST")
        return reply["value"] as? Map<String, Any?> ?: emptyMap()
    }

    private fun longOf(value: Any?): Long = (value as? Number)?.toLong()
        ?: error("not a number: $value")

    private fun intOf(value: Any?): Int = (value as? Number)?.toInt()
        ?: error("not a number: $value")

    private fun stringOf(value: Any?): String = value as? String
        ?: error("not a string: $value")

    private fun awaitEventCount(target: Int, seconds: Int): Boolean = awaitTrue(seconds) {
        intOf(valueOf(call("events"))["count"]) >= target
    }

    private inline fun awaitTrue(seconds: Int, crossinline probe: () -> Boolean): Boolean {
        val deadline = System.currentTimeMillis() + seconds * 1000L
        while (System.currentTimeMillis() < deadline) {
            if (runCatching { probe() }.getOrDefault(false)) return true
            Thread.sleep(150)
        }
        return runCatching { probe() }.getOrDefault(false)
    }

    private fun sharedConfig(): Map<String, String> = mapOf(
        "url" to "ws://127.0.0.1:9/app",
        "deviceId" to "two-engine-host",
        "deviceName" to "TwoEngine Lifecycle fixture",
        "appId" to "debugplane.two-engine.test",
        "appName" to "TwoEngine Lifecycle Test",
    )

    private fun conflictConfig(): Map<String, String> =
        sharedConfig() + ("url" to "ws://127.0.0.1:10/app")

    private fun hexId(prefix: String): String {
        val head = prefix.take(4).padEnd(4, '0')
        return head + "0123456789abcdef0123456789abcdef".take(28)
    }

    private companion object {
        const val CAP = "two.engine.page"
        const val PAGE = "two-engine-page"
        const val HOST_CAP = "two.engine.hostpage"
        const val HOST_PAGE = "two-engine-hostpage"

        // R009-BF009 real-hub leg: engine-scoped page caps (A's page hides on
        // A's stop; B's page is the one the coordinator swaps).
        const val REAL_CAP_A = "bf009.page.ax"
        const val REAL_PAGE_A = "bf009-page-a"
        const val REAL_CAP_B = "bf009.page.one"
        const val REAL_PAGE_B = "bf009-page-1"
    }
}
