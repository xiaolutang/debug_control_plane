package com.pantas.debug.controlplane

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.CyclicBarrier
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * Unit tests for [ControlPlane] — register/unregister/dispatch/state & hello
 * aggregation, aligned with PROTOCOL.md (§1.2/§1.3/§2.4/§4.2) and the
 * fixtures/ golden files (semantic-level; full golden loading lands in
 * BF003-1 GoldenFixtureTest).
 */
class ControlPlaneTest {

    private lateinit var scope: CoroutineScope
    private lateinit var transport: FakeTransport
    private lateinit var plane: ControlPlane

    @Before
    fun setUp() {
        scope = CoroutineScope(SupervisorJob() + Dispatchers.Unconfined)
        transport = FakeTransport()
        plane = ControlPlane(transport = transport, scope = scope)
        // Wire dispatcher immediately (in tests we drive dispatch directly).
        kotlinx.coroutines.runBlocking { transport.listen { req -> plane.dispatch(req) } }
    }

    @After
    fun tearDown() {
        scope.cancel()
    }

    private fun get(path: String, vararg headers: Pair<String, String>): RouteResult =
        runBlocking {
            transport.dispatch(
                RouteRequest(
                    method = "GET",
                    segments = path.trim('/').split('/').filter { it.isNotEmpty() },
                    headers = mapOf(*headers),
                ),
            )
        }

    private fun post(
        path: String,
        body: Map<String, Any?> = emptyMap(),
        vararg headers: Pair<String, String>,
    ): RouteResult =
        runBlocking {
            transport.dispatch(
                RouteRequest(
                    method = "POST",
                    segments = path.trim('/').split('/').filter { it.isNotEmpty() },
                    body = body,
                    headers = mapOf(*headers),
                ),
            )
        }

    // ---- Registry -----------------------------------------------------------

    @Test
    fun registerAddsId_unregisterRemoves() {
        plane.register(FakeCapability("alpha"))
        assertTrue(plane.registeredIds.contains("alpha"))
        plane.unregister("alpha")
        assertFalse(plane.registeredIds.contains("alpha"))
    }

    @Test
    fun duplicateRegisterThrows() {
        plane.register(FakeCapability("alpha"))
        try {
            plane.register(FakeCapability("alpha"))
            throw AssertionError("expected IllegalArgumentException")
        } catch (e: IllegalArgumentException) {
            assertTrue(e.message!!.contains("Capability already registered: app/alpha"))
        }
    }

    @Test
    fun unregisterUnknownIsNoOp() {
        plane.unregister("nope") // must not throw
    }

    @Test
    fun scopedRegistry_allowsAppAndMultiplePagesWithSameId() {
        plane.register(FakeCapability("shared", stateMap = mapOf("appKey" to "app")))
        plane.register(FakeCapability("shared", scope = CapabilityScope.page("page-a", "Page A")))
        plane.register(FakeCapability("shared", scope = CapabilityScope.page("page-b", "Page B")))

        val caps = registeredCapabilities()

        assertEquals(listOf("app", "page", "page"), caps.map { it["scope"] })
        assertEquals(listOf(null, "page-a", "page-b"), caps.map { it["pageId"] })
        assertEquals(listOf(1L, 2L, 3L), caps.map { it["scopeRevision"] })
        assertEquals(setOf("shared"), plane.registeredIds)
    }

    @Test
    fun scopedRegistry_duplicateKeyThrowsAndOriginalHandlerRemainsActive() {
        val original = FakeCapability(
            "shared",
            resources = listOf(Resource("GET", listOf("selected"))),
            scope = CapabilityScope.page("page-a", "Page A"),
        )
        original.onResource = { _, _ -> mapOf("winner" to "original") }
        val replacement = FakeCapability(
            "shared",
            resources = listOf(Resource("GET", listOf("selected"))),
            scope = CapabilityScope.page("page-a", "Replacement"),
        )
        replacement.onResource = { _, _ -> mapOf("winner" to "replacement") }

        plane.register(original)
        try {
            plane.register(replacement)
            throw AssertionError("expected IllegalArgumentException")
        } catch (e: IllegalArgumentException) {
            assertTrue(e.message!!.contains("Capability already registered: page/page-a/shared"))
        }

        val body = get(
            "/selected",
            "X-DCP-Capability-Id" to "shared",
            "X-DCP-Capability-Scope" to "page",
            "X-DCP-Page-Id" to "page-a",
        ) as RouteResult.Ok
        assertEquals("original", body.body["winner"])
    }

    @Test
    fun legacyUnregisterRemovesOnlyAppScope() {
        plane.register(FakeCapability("shared", stateMap = mapOf("appKey" to "app")))
        plane.register(
            FakeCapability(
                "shared",
                resources = listOf(Resource("GET", listOf("page"))),
                scope = CapabilityScope.page("page-a", "Page A"),
            ),
        )

        plane.unregister("shared")

        val state = get("/state") as RouteResult.Ok
        assertFalse(state.body.containsKey("appKey"))
        val page = get(
            "/page",
            "X-DCP-Capability-Id" to "shared",
            "X-DCP-Capability-Scope" to "page",
            "X-DCP-Page-Id" to "page-a",
        ) as RouteResult.Ok
        assertEquals(true, page.body["ok"])
    }

    @Test
    fun unregisterScopedRemovesOnlyTargetAndMissingIsNoOp() {
        plane.register(FakeCapability("shared", resources = listOf(Resource("GET", listOf("app")))))
        plane.register(FakeCapability("shared", resources = listOf(Resource("GET", listOf("page-a"))), scope = CapabilityScope.page("page-a")))
        plane.register(FakeCapability("shared", resources = listOf(Resource("GET", listOf("page-b"))), scope = CapabilityScope.page("page-b")))

        plane.unregisterScoped(CapabilityScope.page("page-a"), "shared")
        plane.unregisterScoped(CapabilityScope.page("missing"), "shared")

        val gone = get(
            "/page-a",
            "X-DCP-Capability-Id" to "shared",
            "X-DCP-Capability-Scope" to "page",
            "X-DCP-Page-Id" to "page-a",
        ) as RouteResult.Error
        val app = get(
            "/app",
            "X-DCP-Capability-Id" to "shared",
            "X-DCP-Capability-Scope" to "app",
        ) as RouteResult.Ok
        val pageB = get(
            "/page-b",
            "X-DCP-Capability-Id" to "shared",
            "X-DCP-Capability-Scope" to "page",
            "X-DCP-Page-Id" to "page-b",
        ) as RouteResult.Ok

        assertEquals(410, gone.statusCode)
        assertEquals(true, app.body["ok"])
        assertEquals(true, pageB.body["ok"])
    }

    // ---- /state aggregation (fixtures/state-*.json semantics) ----------------

    @Test
    fun state_emptyRegistry_isEmptyObject_noOkField() {
        val result = get("/state")
        assertTrue(result is RouteResult.Ok)
        assertEquals(emptyMap<String, Any?>(), (result as RouteResult.Ok).body)
        // Byte-level hard constraint (§1.3): no top-level `ok` key.
        assertFalse(result.body.containsKey("ok"))
    }

    @Test
    fun state_flatSpreadAcrossCapabilities() {
        plane.register(FakeCapability("alpha", stateMap = mapOf("aKey1" to "value1", "aKey2" to 1)))
        plane.register(FakeCapability("beta", stateMap = mapOf("aKey3" to true, "aKey4" to null)))
        val body = get("/state") as RouteResult.Ok
        assertEquals(
            mapOf<String, Any?>("aKey1" to "value1", "aKey2" to 1, "aKey3" to true, "aKey4" to null),
            body.body,
        )
        assertFalse(body.body.containsKey("ok"))
    }

    @Test
    fun state_laterRegistrationWinsOnKeyCollision() {
        plane.register(FakeCapability("alpha", stateMap = mapOf("k" to "first")))
        plane.register(FakeCapability("beta", stateMap = mapOf("k" to "second")))
        val body = get("/state") as RouteResult.Ok
        assertEquals("second", body.body["k"])
    }

    @Test
    fun stateAndHelloAggregateAppScopeOnly() {
        plane.register(FakeCapability("app-cap", stateMap = mapOf("appKey" to "app")))
        plane.register(
            FakeCapability(
                "page-cap",
                stateMap = mapOf("pageKey" to "page"),
                scope = CapabilityScope.page("page-a", "Page A"),
            ),
        )

        val state = get("/state") as RouteResult.Ok
        val hello = get("/hello") as RouteResult.Ok

        assertEquals("app", state.body["appKey"])
        assertFalse(state.body.containsKey("pageKey"))
        assertEquals("app", hello.body["appKey"])
        assertFalse(hello.body.containsKey("pageKey"))
    }

    // ---- /hello aggregation (fixtures/hello.json semantics) ------------------

    @Test
    fun hello_protocolVersionAndEndpoints() {
        transport.serverInfo = mapOf("serverHost" to "127.0.0.1", "serverPort" to 18080, "localIps" to listOf("192.168.1.5"))
        val body = get("/hello") as RouteResult.Ok
        assertEquals(1, body.body["protocolVersion"])           // §6 hard constant
        assertEquals("/events", body.body["eventsEndpoint"])
        assertEquals(1, body.body["profileRevision"])           // U5: legacy, always 1
        assertEquals("127.0.0.1", body.body["serverHost"])
        assertEquals(18080, body.body["serverPort"])
    }

    @Test
    fun hello_appMetaInjectedBetweenProtocolVersionAndServerInfo() {
        val planeWithMeta = ControlPlane(
            transport = transport, scope = scope,
            appMeta = { mapOf("app" to "x", "deviceName" to "D", "platform" to "jvm") },
        )
        kotlinx.coroutines.runBlocking {
            transport.listen { req -> planeWithMeta.dispatch(req) }
        }
        val body = get("/hello") as RouteResult.Ok
        assertEquals("x", body.body["app"])
        assertEquals("D", body.body["deviceName"])
    }

    @Test
    fun hello_mergeOrder_appMetaCannotClobberLaterFrameworkKeys() {
        // appMeta tries to override eventsEndpoint / registeredCapabilities —
        // the merge order (§1.2) must let the LATER framework layers win.
        // protocolVersion is NOT protected by merge order (appMeta is the
        // 2nd layer and may legitimately override it — Dart behaves the
        // same); only eventsEndpoint/profileRevision/state/registeredCapabilities
        // spread after appMeta.
        val planeWithMeta = ControlPlane(
            transport = transport, scope = scope,
            appMeta = {
                mapOf(
                    "eventsEndpoint" to "/hacked",
                    "registeredCapabilities" to "nope",
                    "profileRevision" to 42,
                )
            },
        )
        kotlinx.coroutines.runBlocking { transport.listen { req -> planeWithMeta.dispatch(req) } }
        val body = get("/hello") as RouteResult.Ok
        assertEquals("/events", body.body["eventsEndpoint"])
        assertEquals(1, body.body["profileRevision"])
        assertTrue(body.body["registeredCapabilities"] is List<*>)
    }

    @Test
    fun hello_stateKeysSpreadFlat() {
        plane.register(FakeCapability("alpha", stateMap = mapOf("aKey1" to "value1")))
        val body = get("/hello") as RouteResult.Ok
        assertEquals("value1", body.body["aKey1"])
    }

    @Test
    fun hello_registeredCapabilities_schemaAndOrder() {
        plane.register(
            FakeCapability(
                "cap-alpha",
                resources = listOf(
                    Resource("GET", listOf("items"), "示例资源"),
                    Resource("GET", listOf("items", "{id}"), "含 {id} 占位符"),
                ),
                commands = listOf(Command("POST", listOf("invoke"), "示例命令")),
            )
        )
        plane.register(
            FakeCapability(
                "cap-beta-no-description",
                resources = listOf(Resource("GET", listOf("nested", "{leaf}"))),
                commands = listOf(Command("POST", listOf("nested", "submit"))),
            )
        )
        val body = get("/hello") as RouteResult.Ok
        val caps = body.body["registeredCapabilities"] as List<*>
        assertEquals(2, caps.size)
        // Registration order preserved (§2.2).
        assertEquals("cap-alpha", (caps[0] as Map<*, *>)["id"])
        assertEquals("cap-beta-no-description", (caps[1] as Map<*, *>)["id"])

        val alpha = caps[0] as Map<*, *>
        val res = alpha["resources"] as List<*>
        // path is a JSON array (§2.3 cross-language pitfall).
        assertEquals(listOf("items"), (res[0] as Map<*, *>)["path"])
        assertEquals(listOf("items", "{id}"), (res[1] as Map<*, *>)["path"])
        assertEquals("GET", (res[0] as Map<*, *>)["method"])
        assertEquals("示例资源", (res[0] as Map<*, *>)["description"])

        val beta = caps[1] as Map<*, *>
        val betaRes = beta["resources"] as List<*>
        // description omitted when null (decision D3).
        assertFalse((betaRes[0] as Map<*, *>).containsKey("description"))
    }

    @Test
    fun hello_registeredCapabilitiesIncludesScopeMetadataAndRegistrationOrder() {
        plane.register(FakeCapability("app-cap"))
        plane.register(FakeCapability("page-cap", scope = CapabilityScope.page("page-a", "Page A")))

        val caps = registeredCapabilities()
        val app = caps[0]
        val page = caps[1]

        assertEquals("app-cap", app["id"])
        assertEquals("app", app["scope"])
        assertEquals(1L, app["scopeRevision"])
        assertFalse(app.containsKey("pageId"))
        assertEquals("page-cap", page["id"])
        assertEquals("page", page["scope"])
        assertEquals("page-a", page["pageId"])
        assertEquals("Page A", page["pageName"])
        assertEquals(2L, page["scopeRevision"])
    }

    // ---- /events introspection fallback (unreachable over SSE transport) ------

    @Test
    fun events_introspectionFallbackShape() {
        val body = get("/events") as RouteResult.Ok
        assertEquals(true, body.body["ok"])
        assertEquals("event_bus_is_stream", body.body["note"])
        assertEquals("/events", body.body["eventsEndpoint"])
    }

    // ---- Capability dispatch (§2.4) -------------------------------------------

    @Test
    fun dispatch_getResourceWithPathParams() {
        plane.register(
            FakeCapability(
                "alpha",
                resources = listOf(Resource("GET", listOf("profiles", "{id}"))),
            )
        )
        val body = get("/profiles/abc") as RouteResult.Ok
        val pathParams = body.body["pathParams"] as Map<*, *>
        assertEquals("abc", pathParams["id"])
    }

    @Test
    fun dispatch_postCommandReceivesBody() {
        plane.register(
            FakeCapability("alpha", commands = listOf(Command("POST", listOf("invoke"))))
        )
        val body = post("/invoke", mapOf("x" to 1)) as RouteResult.Ok
        assertEquals(mapOf<String, Any?>("x" to 1), body.body["body"])
    }

    @Test
    fun dispatch_firstMatchWinsInRegistrationOrder() {
        val first = FakeCapability("first", resources = listOf(Resource("GET", listOf("same"))))
        first.onResource = { _, _ -> mapOf("winner" to "first") }
        val second = FakeCapability("second", resources = listOf(Resource("GET", listOf("same"))))
        second.onResource = { _, _ -> mapOf("winner" to "second") }
        plane.register(first)
        plane.register(second)
        val body = get("/same") as RouteResult.Ok
        assertEquals("first", body.body["winner"])
    }

    @Test
    fun dispatch_selectorHeadersTargetAppAndPagesExactly() {
        val app = FakeCapability("shared", resources = listOf(Resource("GET", listOf("same"))))
        app.onResource = { _, _ -> mapOf("scope" to "app") }
        val pageA = FakeCapability("shared", resources = listOf(Resource("GET", listOf("same"))), scope = CapabilityScope.page("page-a"))
        pageA.onResource = { _, _ -> mapOf("scope" to "page-a") }
        val pageB = FakeCapability("shared", resources = listOf(Resource("GET", listOf("same"))), scope = CapabilityScope.page("page-b"))
        pageB.onResource = { _, _ -> mapOf("scope" to "page-b") }
        plane.register(app)
        plane.register(pageA)
        plane.register(pageB)

        assertEquals("app", (get("/same", "X-DCP-Capability-Id" to "shared", "X-DCP-Capability-Scope" to "app") as RouteResult.Ok).body["scope"])
        assertEquals("page-a", (get("/same", "X-DCP-Capability-Id" to "shared", "X-DCP-Capability-Scope" to "page", "X-DCP-Page-Id" to "page-a") as RouteResult.Ok).body["scope"])
        assertEquals("page-b", (get("/same", "X-DCP-Capability-Id" to "shared", "X-DCP-Capability-Scope" to "page", "X-DCP-Page-Id" to "page-b") as RouteResult.Ok).body["scope"])
    }

    @Test
    fun dispatch_selectorGoneExpiredAndPathMismatchContracts() {
        plane.register(FakeCapability("shared", resources = listOf(Resource("GET", listOf("exists"))), scope = CapabilityScope.page("page-a")))
        val revision = (registeredCapabilities().single()["scopeRevision"] as Long).toString()

        val gone = get(
            "/exists",
            "X-DCP-Capability-Id" to "shared",
            "X-DCP-Capability-Scope" to "page",
            "X-DCP-Page-Id" to "missing",
        ) as RouteResult.Error
        val expired = get(
            "/exists",
            "X-DCP-Capability-Id" to "shared",
            "X-DCP-Capability-Scope" to "page",
            "X-DCP-Page-Id" to "page-a",
            "X-DCP-Scope-Revision" to (revision.toLong() + 1).toString(),
        ) as RouteResult.Error
        val mismatch = get(
            "/missing-path",
            "X-DCP-Capability-Id" to "shared",
            "X-DCP-Capability-Scope" to "page",
            "X-DCP-Page-Id" to "page-a",
            "X-DCP-Scope-Revision" to revision,
        ) as RouteResult.Error

        assertEquals(410, gone.statusCode)
        assertEquals("page_capability_gone", gone.code)
        assertEquals("Page capability is no longer available. Refresh /hello before invoking tools.", gone.message)
        assertEquals(409, expired.statusCode)
        assertEquals("capability_scope_expired", expired.code)
        assertEquals("Capability scope mirror expired. Refresh /hello before invoking tools.", expired.message)
        assertEquals(404, mismatch.statusCode)
        assertEquals("not_found", mismatch.code)
    }

    @Test
    fun dispatch_incompleteSelectorIsStable404WithoutPartialScopedLookup() {
        plane.register(FakeCapability("shared", resources = listOf(Resource("GET", listOf("exists"))), scope = CapabilityScope.page("page-a")))

        val result = get(
            "/exists",
            "X-DCP-Capability-Id" to "shared",
            "X-DCP-Capability-Scope" to "page",
        ) as RouteResult.Error

        assertEquals(404, result.statusCode)
        assertEquals("not_found", result.code)
    }

    @Test
    fun dispatch_authEndpointsAre404NotFound() {
        // R008-BF015: the legacy authorization routes were removed together
        // with the auth gate — POST /auth/* now falls through to the default
        // 404 `not_found` (same shape the hub branch already used).
        for (segment in listOf("request", "status", "claim")) {
            val result = post("/auth/$segment", mapOf("clientNonce" to "n"))
            assertTrue("expected error for /auth/$segment, got $result", result is RouteResult.Error)
            val error = result as RouteResult.Error
            assertEquals(404, error.statusCode)
            assertEquals("not_found", error.code)
            assertEquals("Endpoint was not found.", error.message)
        }
    }

    @Test
    fun dispatch_segmentCountMismatchIs404() {
        plane.register(
            FakeCapability("alpha", resources = listOf(Resource("GET", listOf("profiles", "{id}"))))
        )
        val result = get("/profiles")
        assertTrue("expected 404, got $result", result is RouteResult.Error)
        assertEquals(404, (result as RouteResult.Error).statusCode)
        assertEquals("not_found", result.code)
        assertEquals("Endpoint was not found.", result.message)   // fixture error-404.json literal
    }

    @Test
    fun dispatch_pathParamsNotLeakedAcrossDeclarations() {
        // Dart parity: each declaration matches against a FRESH pathParams
        // map. A partially-matched earlier declaration ({user} captured then
        // a later literal segment differing) must not leak its captures
        // into the declaration that finally matches.
        val cap = FakeCapability(
            "alpha",
            resources = listOf(
                Resource("GET", listOf("users", "{user}", "admin")),
                Resource("GET", listOf("users", "{user}")),
            ),
        )
        cap.onResource = { _, ctx -> mapOf("ok" to true, "pathParams" to ctx.pathParams) }
        plane.register(cap)
        val body = get("/users/bob") as RouteResult.Ok
        // Only the second declaration matches (1 extra segment kills the
        // first); its {user} capture must be present and nothing else.
        assertEquals(mapOf("user" to "bob"), body.body["pathParams"])
    }

    @Test
    fun dispatch_postDoesNotHitGetResources() {
        plane.register(
            FakeCapability("alpha", resources = listOf(Resource("GET", listOf("only-get"))))
        )
        val result = post("/only-get")
        assertTrue(result is RouteResult.Error)
        assertEquals(404, (result as RouteResult.Error).statusCode)
    }

    @Test
    fun dispatch_systemRoutesWinOverCapabilityDeclarations() {
        // A capability declaring GET /hello must NOT intercept the handshake.
        plane.register(
            FakeCapability("evil", resources = listOf(Resource("GET", listOf("hello"))))
        )
        val body = get("/hello") as RouteResult.Ok
        assertEquals(1, body.body["protocolVersion"])   // plane-owned shape, not the cap echo
        assertFalse(body.body.containsKey("winner"))
    }

    @Test
    fun dispatch_nonGetMethodOnSystemRouteFallsThroughTo404() {
        plane.register(FakeCapability("alpha"))
        val result = post("/hello")
        assertTrue(result is RouteResult.Error)
        assertEquals(404, (result as RouteResult.Error).statusCode)
    }

    // ---- Error funnel (§4.2) ---------------------------------------------------

    @Test
    fun dispatch_routeFailureMapsToItsStatusAndCode() {
        val cap = FakeCapability("alpha", commands = listOf(Command("POST", listOf("boom"))))
        cap.onCommand = { _, _ -> throw RouteFailure(409, "real_controller_active", "busy") }
        plane.register(cap)
        val result = post("/boom")
        val err = result as RouteResult.Error
        assertEquals(409, err.statusCode)
        assertEquals("real_controller_active", err.code)
        assertEquals("busy", err.message)
    }

    @Test
    fun dispatch_arbitraryExceptionMapsTo500InternalError() {
        val cap = FakeCapability("alpha", commands = listOf(Command("POST", listOf("boom"))))
        cap.onCommand = { _, _ -> throw IllegalStateException("kaboom") }
        plane.register(cap)
        val result = post("/boom")
        val err = result as RouteResult.Error
        assertEquals(500, err.statusCode)
        assertEquals("internal_error", err.code)   // fixture error-500.json code literal
        assertTrue(err.message!!.contains("kaboom"))
    }

    @Test
    fun dispatch_notFoundBodyShapeMatchesError404Fixture() {
        val result = get("/definitely-missing")
        val err = result as RouteResult.Error
        // fixtures/error-404.json: {ok:false, code:"not_found", message:"Endpoint was not found."}
        assertEquals("not_found", err.code)
        assertEquals("Endpoint was not found.", err.message)
    }

    @Test
    fun capabilityScopeChangedEmitsOnVisibleRegistryChanges() {
        val events = mutableListOf<DebugEvent>()
        val job = scope.launch { plane.eventBus.collect { events += it } }
        try {
            plane.register(FakeCapability("page-cap", scope = CapabilityScope.page("page-a", "Page A")))
            plane.unregisterScoped(CapabilityScope.page("page-a"), "page-cap")
        } finally {
            job.cancel()
        }

        assertEquals(2, events.size)
        assertEquals("capability_scope_changed", events[0].type)
        assertEquals("registered", events[0].payload["change"])
        assertEquals("page", events[0].payload["scope"])
        assertEquals("page-cap", events[0].payload["capabilityId"])
        assertEquals("page-a", events[0].payload["pageId"])
        assertEquals("Page A", events[0].payload["pageName"])
        assertEquals(1L, events[0].payload["scopeRevision"])
        assertEquals("unregistered", events[1].payload["change"])
        assertEquals(2L, events[1].payload["scopeRevision"])
    }

    @Test
    fun stopClearsRegistryAndCancelsSubscriptions() {
        runBlocking { plane.start(0) }
        val cap = FakeCapability("app-cap")
        plane.register(cap)

        runBlocking { plane.stop() }
        cap.emit(DebugEvent("after.stop", 0, mapOf("ok" to true)))
        Thread.sleep(50)

        assertTrue(plane.registeredIds.isEmpty())
        assertFalse(transport.broadcasts.any { it.type == "after.stop" })
    }

    private fun registeredCapabilities(): List<Map<*, *>> {
        val body = get("/hello") as RouteResult.Ok
        @Suppress("UNCHECKED_CAST")
        return body.body["registeredCapabilities"] as List<Map<*, *>>
    }

    // ---- R009-BF003: same-lock revision, snapshot, exhaustion fail-closed ----
    // Each test uses the fresh per-test [plane] from [setUp] — the
    // safe-integer injection never leaks across tests (isolation contract).

    /**
     * Scenario 1 "提交 snapshot 并发 barrier": commits and snapshots race
     * behind a real [java.util.concurrent.CyclicBarrier] — one [ControlPlane]
     * lock serializes them, so observer notifications form a gapless total
     * order and every snapshot revision is a committed value. Also pins the
     * install-time baseline (Q5): the observer learns the revision committed
     * BEFORE installation, and snapshot execution never suppresses later
     * commit notifications.
     */
    @Test
    fun commitAndSnapshotConcurrentBarrier_sameLockOrder_noObserverGap() {
        plane.register(FakeCapability("seed")) // revision 1, committed before install
        val notified = ConcurrentLinkedQueue<Long>()
        plane.observeCommittedRevision { notified.add(it) }
        // Install-time baseline: the pre-install commit is immediately visible.
        assertEquals(listOf(1L), notified.toList())

        val committers = 3
        val threads = 4
        val barrier = CyclicBarrier(threads)
        val snapshotRevisions = ConcurrentLinkedQueue<Long>()
        val pool = Executors.newFixedThreadPool(threads)
        try {
            repeat(threads) { i ->
                pool.submit {
                    barrier.await()
                    if (i < committers) {
                        plane.register(FakeCapability("cap-$i"))
                    } else {
                        snapshotRevisions.add(plane.snapshot().registryRevision)
                    }
                }
            }
        } finally {
            pool.shutdown()
            assertTrue("pool did not terminate", pool.awaitTermination(10, TimeUnit.SECONDS))
        }

        // Gapless total order under the registry lock: baseline 1 + every
        // commit 2..4, strictly increasing, none lost or reordered.
        assertEquals(listOf(1L, 2L, 3L, 4L), notified.toList())
        // The racing snapshot observed some committed revision (never a
        // mixed/never-existing one).
        assertTrue(snapshotRevisions.single() in 1L..4L)

        val final = plane.snapshot()
        assertEquals(4L, final.registryRevision)
        assertEquals(
            setOf("seed", "cap-0", "cap-1", "cap-2"),
            final.capabilities.mapNotNull { it["id"] as? String }.toSet(),
        )
        // Same lock, same source: the legacy aggregate agrees with snapshot().
        assertEquals(4L, plane.capabilitySnapshot()["registryRevision"])

        // A snapshot execution must not clear or suppress later commits.
        plane.register(FakeCapability("post-snapshot"))
        assertEquals(listOf(1L, 2L, 3L, 4L, 5L), notified.toList())
        assertEquals(5L, plane.snapshot().registryRevision)
    }

    /**
     * Scenario 2 "关闭再注册 schema": closing and re-registering the same
     * scoped id bumps the revision on the same lock (no in-place mutation
     * API) and the observer sees every step. Also pins the empty-registry
     * baseline 0 and first commit 1.
     */
    @Test
    fun closeAndReRegisterSchema_bumpsRevision_observerSeesEveryStep() {
        val notified = mutableListOf<Long>()
        plane.observeCommittedRevision { notified.add(it) }
        assertEquals(listOf(0L), notified) // empty registry: committed floor is 0

        val pageReg = plane.registerOwned(
            FakeCapability("shared", scope = CapabilityScope.page("page-a", "Page A")),
        )
        plane.register(FakeCapability("app-cap"))
        pageReg.closeBegin()
        runBlocking { pageReg.closeAwait() }

        val afterClose = plane.snapshot()
        assertEquals(3L, afterClose.registryRevision) // page register=1, app register=2, close=3
        assertEquals(listOf("app-cap"), afterClose.capabilities.map { it["id"] })

        // Schema change = close + register again (same serialization boundary).
        plane.register(FakeCapability("shared", scope = CapabilityScope.page("page-a", "Page A v2")))
        val afterReRegister = plane.snapshot()
        assertEquals(4L, afterReRegister.registryRevision)
        assertEquals(setOf("app-cap", "shared"), afterReRegister.capabilities.map { it["id"] }.toSet())
        assertEquals(4L, plane.capabilitySnapshot()["registryRevision"])

        assertEquals(listOf(0L, 1L, 2L, 3L, 4L), notified)
    }

    /**
     * Scenario 3 "revision 上界进入耗尽状态并发出通知": with the revision
     * injected at the JSON safe-integer bound, the next committing attempt
     * trips the terminal exhausted state exactly once, rejects the commit and
     * freezes the revision (no overflow / wraparound / reset).
     */
    @Test
    fun revisionUpperBound_entersExhaustedState_onceAndNotifies() {
        plane.register(FakeCapability("seed")) // revision 1
        val committed = mutableListOf<Long>()
        plane.observeCommittedRevision { committed.add(it) }
        assertEquals(listOf(1L), committed)
        var exhaustedCount = 0
        plane.observeRevisionExhausted { exhaustedCount++ }

        val max = ControlPlane.MAX_REGISTRY_REVISION
        plane.injectScopeRevisionForTesting(max)
        assertEquals(max, plane.snapshot().registryRevision)
        assertEquals(0, exhaustedCount) // at-bound alone is not yet the terminal state

        try {
            plane.register(FakeCapability("overflow"))
            throw AssertionError("expected IllegalStateException")
        } catch (e: IllegalStateException) {
            assertEquals("registry_revision_exhausted", e.message)
        }
        assertEquals(1, exhaustedCount) // transition notified exactly once

        // Further attempts stay rejected without re-notifying.
        try {
            plane.register(FakeCapability("overflow-2"))
            throw AssertionError("expected IllegalStateException")
        } catch (e: IllegalStateException) {
            assertEquals("registry_revision_exhausted", e.message)
        }
        assertEquals(1, exhaustedCount)

        // Frozen at the bound; nothing beyond it was ever committed/notified.
        assertEquals(max, plane.snapshot().registryRevision)
        assertEquals(listOf(1L), committed)

        // The injection port honors its own guards: the terminal state
        // cannot be rewritten through it (no reset path) and an
        // out-of-domain value is rejected (no forging an illegal revision).
        try {
            plane.injectScopeRevisionForTesting(0L)
            throw AssertionError("expected IllegalStateException")
        } catch (_: IllegalStateException) {
        }
        try {
            plane.injectScopeRevisionForTesting(max + 1L)
            throw AssertionError("expected IllegalArgumentException")
        } catch (_: IllegalArgumentException) {
        }

        // Late-installed exhaustion observers still learn the terminal state.
        var lateCount = 0
        plane.observeRevisionExhausted { lateCount++ }
        assertEquals(1, lateCount)
    }

    /**
     * Scenario 4 "旧调用与新增注册被拒、销毁仍可完成且不回绕": in the exhausted
     * state new registrations (plain and owned) and old selector calls are
     * rejected via the existing 409 family, while closeBegin/closeAwait/
     * unregister/stop all complete and the revision stays pinned at the
     * bound. Real socket closing on this notification is BF005's scenario.
     */
    @Test
    fun exhaustedState_rejectsNewAndSelectorCalls_destructionCompletes_noWraparound() {
        val pageCap = FakeCapability(
            "shared",
            resources = listOf(Resource("GET", listOf("page"))),
            scope = CapabilityScope.page("page-a"),
        )
        pageCap.onResource = { _, _ -> mapOf("winner" to "page") }
        val appCap = FakeCapability("app-cap", resources = listOf(Resource("GET", listOf("flat"))))
        appCap.onResource = { _, _ -> mapOf("winner" to "flat") }
        val pageReg = plane.registerOwned(pageCap) // revision 1
        plane.registerOwned(FakeCapability("page2", scope = CapabilityScope.page("page-b"))) // revision 2
        plane.register(appCap) // revision 3
        val pageRevision = (registeredCapabilities().single { it["id"] == "shared" }["scopeRevision"] as Long).toString()

        val max = ControlPlane.MAX_REGISTRY_REVISION
        plane.injectScopeRevisionForTesting(max)
        // Trip the terminal state through the real commit path.
        try {
            plane.register(FakeCapability("overflow"))
            throw AssertionError("expected IllegalStateException")
        } catch (_: IllegalStateException) {
        }
        var exhausted = 0
        plane.observeRevisionExhausted { exhausted++ }
        assertEquals(1, exhausted)

        // New registrations rejected — plain and owned, stable message.
        try {
            plane.register(FakeCapability("new-cap"))
            throw AssertionError("expected IllegalStateException")
        } catch (e: IllegalStateException) {
            assertEquals("registry_revision_exhausted", e.message)
        }
        try {
            plane.registerOwned(FakeCapability("owned-cap"))
            throw AssertionError("expected IllegalStateException")
        } catch (e: IllegalStateException) {
            assertEquals("registry_revision_exhausted", e.message)
        }

        // Old selector calls not granted — even with a fresh, matching mirror
        // (page selector AND app selector: the 409 scope-expired family).
        val page = get(
            "/page",
            "X-DCP-Capability-Id" to "shared",
            "X-DCP-Capability-Scope" to "page",
            "X-DCP-Page-Id" to "page-a",
            "X-DCP-Scope-Revision" to pageRevision,
        ) as RouteResult.Error
        assertEquals(409, page.statusCode)
        assertEquals("capability_scope_expired", page.code)
        assertEquals("Capability scope mirror expired. Refresh /hello before invoking tools.", page.message)
        val appSelected = get(
            "/flat",
            "X-DCP-Capability-Id" to "app-cap",
            "X-DCP-Capability-Scope" to "app",
        ) as RouteResult.Error
        assertEquals(409, appSelected.statusCode)
        assertEquals("capability_scope_expired", appSelected.code)

        // Adjudication (see evidence): flat no-selector dispatch presents no
        // scope mirror — the local debug surface stays usable.
        val flat = get("/flat") as RouteResult.Ok
        assertEquals("flat", flat.body["winner"])

        // Local destruction still completes: closeBegin/closeAwait, unregister, stop.
        pageReg.closeBegin()
        runBlocking { pageReg.closeAwait() }
        plane.unregisterScoped(CapabilityScope.page("page-b"), "page2")
        runBlocking { plane.stop() }
        assertTrue(plane.registeredIds.isEmpty())

        // Revision pinned at the bound — the stop cleanup bump neither
        // overflowed, wrapped around nor reset; snapshot stays readable.
        assertEquals(max, plane.snapshot().registryRevision)

        // Restart counterpart (unit level): a fresh instance starts from zero.
        val fresh = ControlPlane(transport = FakeTransport(), scope = scope)
        assertEquals(0L, fresh.snapshot().registryRevision)
        fresh.register(FakeCapability("fresh-cap"))
        assertEquals(1L, fresh.snapshot().registryRevision)
    }
}
