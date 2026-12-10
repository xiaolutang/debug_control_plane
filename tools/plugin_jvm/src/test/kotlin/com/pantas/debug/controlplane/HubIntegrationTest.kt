package com.pantas.debug.controlplane

import java.io.File
import java.io.InputStream
import java.util.concurrent.CompletableFuture
import java.util.concurrent.CopyOnWriteArrayList
import java.util.Optional
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class HubIntegrationTest {
    private val root = generateSequence(File(System.getProperty("user.dir")).absoluteFile) { it.parentFile }
        .first { File(it, "python/debug_control_plane/hub/server.py").isFile }
    private val python = System.getenv("HUB_TEST_PYTHON") ?: System.getProperty("hubTestPython")
        ?: File(root, "python/.venv/bin/python").path

    private class Lines(stream: InputStream) {
        private val queue = LinkedBlockingQueue<Optional<String>>()
        init {
            thread(isDaemon = true) {
                try {
                    stream.bufferedReader(Charsets.UTF_8).useLines { lines ->
                        lines.forEach { queue.add(Optional.of(it)) }
                    }
                } finally {
                    queue.add(Optional.empty())
                }
            }
        }
        fun next(): String? = (queue.poll(12, TimeUnit.SECONDS) ?: error("Timed out waiting for output")).orElse(null)

        /** R009-BF010: non-throwing bounded poll for the notification router thread. */
        fun poll(duration: Long, unit: TimeUnit): String? {
            val item = queue.poll(duration, unit) ?: return null
            return item.orElse(null)
        }
    }

    private class Child(builder: ProcessBuilder) : AutoCloseable {
        val process = builder.start()
        val input = process.outputStream.bufferedWriter(Charsets.UTF_8)
        val stdout = Lines(process.inputStream)
        val stderr = Lines(process.errorStream)
        fun send(frame: JSONObject) {
            input.write(frame.toString())
            input.newLine()
            input.flush()
        }
        fun reply() = JSONObject(stdout.next() ?: error("Process closed stdout early"))
        fun finish() {
            assertTrue("Process did not finish", process.waitFor(12, TimeUnit.SECONDS))
            assertEquals(0, process.exitValue())
            assertNull("Unexpected trailing stdout", stdout.next())
        }
        override fun close() {
            try {
                input.close()
            } finally {
                process.destroy()
                if (!process.waitFor(2, TimeUnit.SECONDS)) {
                    process.destroyForcibly()
                    check(process.waitFor(5, TimeUnit.SECONDS)) { "Could not reap owned process" }
                }
            }
        }
    }

    private fun pythonProcess(module: String, vararg args: String) =
        Child(ProcessBuilder(listOf(python, "-m", "debug_control_plane.hub.$module") + args)
            .directory(root).apply { environment()["PYTHONPATH"] = File(root, "python").path })

    private fun withHub(test: (String) -> Unit) {
        pythonProcess("server", "--host", "127.0.0.1", "--port", "0").use { hub ->
            val marker = Regex("HUB_READY 127\\.0\\.0\\.1 (\\d+)")
            val port = generateSequence { hub.stderr.next() }.mapNotNull(marker::matchEntire)
                .first().groupValues[1].toInt()
            test("ws://127.0.0.1:$port")
        }
    }

    /**
     * R009-BF010: dynamic hub — the plain `python -m …server` entry assembles the
     * standard MCP tools but no capability-mirror provider, so its tools/list is
     * static and cannot reflect page changes. The JVM scenarios assert the
     * re-list methodology ("重列以实时 tools/list 断言"), so the hub here is the
     * R009-BF010 coordinator's --serve entry (same write set) with the test-owned
     * provider that mirrors one tool per JVM driver capability.
     */
    private fun withDynamicHub(test: (String) -> Unit) {
        Child(ProcessBuilder(
            python, File(root, "python/tests/test_r009_dynamic_e2e.py").path,
            "--serve", "--host", "127.0.0.1", "--port", "0",
        ).directory(root).apply { environment()["PYTHONPATH"] = File(root, "python").path })
            .use { hub ->
                val marker = Regex("HUB_READY 127\\.0\\.0\\.1 (\\d+)")
                val lines = generateSequence { hub.stderr.next() }
                val port = lines.onEach { System.err.println("[dynamic-hub] $it") }
                    .mapNotNull(marker::matchEntire).firstOrNull()
                if (port == null) {
                    error("dynamic hub never became ready (stderr above; exit=${hub.process.exitValue()})")
                }
                test("ws://127.0.0.1:${port.groupValues[1].toInt()}")
            }
    }

    private fun driver(url: String, label: String = "test-jvm") = Child(ProcessBuilder(
        File(System.getProperty("java.home"), "bin/java").path, "-cp",
        System.getProperty("hubTestClasspath", System.getProperty("java.class.path")),
        "com.pantas.debug.controlplane.HubTestDriver",
    ).apply {
        environment()["HUB_URL"] = url
        environment()["HUB_INSTANCE_LABEL"] = label
    })

    private fun Child.control(id: Any, op: String, args: JSONObject = JSONObject()): JSONObject {
        send(JSONObject().put("id", id).put("op", op).put("args", args))
        val response = reply()
        assertEquals(id, response.get("id"))
        return response
    }

    private class Observer(private val bridge: Child) {
        private var serial = 0
        private fun request(method: String, params: JSONObject): Int {
            bridge.send(JSONObject().put("jsonrpc", "2.0").put("id", ++serial)
                .put("method", method).put("params", params))
            return serial
        }
        private fun result(id: Int): JSONObject {
            while (true) {
                val frame = bridge.reply()
                if (!frame.has("id") && frame.has("method")) continue
                assertEquals(id, frame.getInt("id"))
                return frame.getJSONObject("result")
            }
        }
        init {
            result(request("initialize", JSONObject().put("protocolVersion", "2024-11-05")
                .put("capabilities", JSONObject()).put("clientInfo", JSONObject().put("name", "test").put("version", "1"))))
            bridge.send(JSONObject().put("jsonrpc", "2.0").put("method", "notifications/initialized"))
        }
        fun call(name: String, args: JSONObject = JSONObject()) =
            request("tools/call", JSONObject().put("name", name).put("arguments", args))
        fun content(id: Int): String {
            val response = result(id)
            assertFalse(response.toString(), response.optBoolean("isError"))
            return response.getJSONArray("content").getJSONObject(0).getString("text")
        }
        fun instance(id: String): JSONObject {
            val rows = JSONArray(content(call("list_instances")))
            return (0 until rows.length()).map(rows::getJSONObject).single { it.getString("instance_id") == id }
        }
    }

    private fun until(check: () -> Boolean) {
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
        while (!check()) {
            check(System.nanoTime() < deadline) { "Timed out waiting for observed state" }
            Thread.sleep(15)
        }
    }

    /**
     * R009-BF010: JSON-RPC MCP observer with notification recording. One daemon
     * router thread owns the bridge stdout: id-bearing responses land in a
     * queue consumed by [contentOf]/[errorPayload]; tools/list_changed
     * notifications are stamped with System.nanoTime for the ≤3s upper-bound
     * assertions (BF008 口径——latency > bound 即失败，无观察窗余量).
     */
    private class McpObserver(private val bridge: Child) {
        private var serial = 0
        private val responses = LinkedBlockingQueue<JSONObject>()
        private val listChangedStamps = CopyOnWriteArrayList<Long>()

        init {
            thread(isDaemon = true) {
                while (true) {
                    val line = bridge.stdout.poll(200, TimeUnit.MILLISECONDS) ?: continue
                    val frame = try { JSONObject(line) } catch (_: Exception) { continue }
                    if (frame.has("id")) {
                        responses.add(frame)
                    } else if (frame.optString("method") == "notifications/tools/list_changed") {
                        listChangedStamps.add(System.nanoTime())
                    }
                }
            }
            resultOf(request("initialize", JSONObject().put("protocolVersion", "2024-11-05")
                .put("capabilities", JSONObject()).put("clientInfo", JSONObject().put("name", "bf010").put("version", "1"))))
            bridge.send(JSONObject().put("jsonrpc", "2.0").put("method", "notifications/initialized"))
        }

        private fun request(method: String, params: JSONObject): Int {
            val id = ++serial
            bridge.send(JSONObject().put("jsonrpc", "2.0").put("id", id)
                .put("method", method).put("params", params))
            return id
        }

        private fun awaitResponse(id: Int, timeoutSeconds: Long): JSONObject {
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(timeoutSeconds)
            while (System.nanoTime() < deadline) {
                val frame = responses.poll(200, TimeUnit.MILLISECONDS) ?: continue
                if (frame.getInt("id") != id) continue
                return frame
            }
            error("MCP response $id not observed within ${timeoutSeconds}s")
        }

        private fun resultOf(id: Int, timeoutSeconds: Long = 20): JSONObject {
            val frame = awaitResponse(id, timeoutSeconds)
            if (frame.has("error")) {
                error("MCP request $id failed: ${frame.getJSONObject("error")}")
            }
            val result = frame.getJSONObject("result")
            assertFalse("MCP request $id returned isError: $result", result.optBoolean("isError"))
            return result
        }

        private fun textOf(id: Int, timeoutSeconds: Long = 20): String =
            resultOf(id, timeoutSeconds).getJSONArray("content").getJSONObject(0).getString("text")

        fun contentOf(id: Int, timeoutSeconds: Long = 20): JSONObject = JSONObject(textOf(id, timeoutSeconds))

        /** tools/call 的错误面在 result 内（isError=true + error payload 文本）。 */
        fun errorPayload(id: Int, timeoutSeconds: Long = 20): JSONObject {
            val frame = awaitResponse(id, timeoutSeconds)
            if (frame.has("error")) {
                val protocol = frame.getJSONObject("error")
                return JSONObject().put("error", protocol.optString("message", "protocol_error"))
            }
            val result = frame.getJSONObject("result")
            assertTrue("expected an error result: $result", result.optBoolean("isError"))
            return JSONObject(result.getJSONArray("content").getJSONObject(0).getString("text"))
        }

        fun callTool(name: String, args: JSONObject = JSONObject()): Int = request(
            "tools/call", JSONObject().put("name", name).put("arguments", args))

        fun select(instance: String): Int = contentOf(callTool(
            "select_instance", JSONObject().put("instance_id", instance))).getInt("binding_epoch")

        fun listInstancesOnline(instance: String): Boolean? {
            val rows = JSONArray(textOf(callTool("list_instances")))
            val row = (0 until rows.length()).map(rows::getJSONObject)
                .singleOrNull { it.getString("instance_id") == instance } ?: return null
            return row.optBoolean("online")
        }

        fun listTools(): Map<String, JSONObject> {
            val result = resultOf(request("tools/list", JSONObject()))
            val tools = result.getJSONArray("tools")
            return (0 until tools.length()).associate { tools.getJSONObject(it).getString("name") to tools.getJSONObject(it).getJSONObject("inputSchema") }
        }

        fun listCapabilities(epoch: Int): JSONObject =
            contentOf(callTool("list_capabilities", JSONObject().put("binding_epoch", epoch)))

        fun countSince(anchorNanos: Long): Int = listChangedStamps.count { it > anchorNanos }

        /** First list_changed after [anchorNanos]; fails if none arrives within [boundMillis]. */
        fun awaitListChangedAfter(anchorNanos: Long, boundMillis: Long = 3000): Long {
            val deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(boundMillis + 1500)
            while (System.nanoTime() < deadline) {
                val stamp = listChangedStamps.firstOrNull { it > anchorNanos }
                if (stamp != null) {
                    val latencyMillis = TimeUnit.NANOSECONDS.toMillis(stamp - anchorNanos)
                    // BF009 裁决 e 改进义务：latency > bound 即失败——等待余量
                    // 只用于收帧，不进入断言值。
                    assertTrue(
                        "tools/list_changed latency ${latencyMillis}ms exceeds the ${boundMillis}ms bound",
                        latencyMillis <= boundMillis,
                    )
                    return latencyMillis
                }
                Thread.sleep(10)
            }
            error("no tools/list_changed within ${boundMillis}ms of the event (recorded=$listChangedStamps)")
        }
    }

    @Test fun connectsAndHandlesSnapshot() = withHub { base ->
        driver("$base/app").use { app ->
            val ready = app.reply()
            assertEquals("ready", ready.getString("type"))
            val id = ready.getString("instanceId")
            pythonProcess("stdio_bridge", "--hub-uri", "$base/mcp").use { bridge ->
                val observer = Observer(bridge)
                val row = observer.instance(id)
                assertTrue(row.getBoolean("online"))
                assertEquals("test-jvm", row.getString("app_name"))
                observer.content(observer.call("select_instance", JSONObject().put("instance_id", id)))
                val before = app.control(1, "snapshot").getJSONObject("result")
                app.control("page", "setPage", JSONObject().put("pageId", "details")).getJSONObject("result")
                val after = app.control(2, "snapshot").getJSONObject("result")
                assertTrue(after.getLong("registryRevision") > before.getLong("registryRevision"))
                assertEquals("details", after.getJSONArray("capabilities").getJSONObject(1).getString("pageId"))
                app.control("clear", "setPage", JSONObject().put("pageId", JSONObject.NULL))
                assertEquals(1, app.control("empty", "snapshot").getJSONObject("result").getJSONArray("capabilities").length())

                val event = app.control(3, "emit").getJSONObject("result")
                assertEquals("fixture_event", event.getString("type"))
                val subscription = observer.call("subscribe_events", JSONObject().put("binding_epoch", 1)
                    .put("device_id", row.getString("device_id")).put("event_types", JSONArray(listOf("fixture_event"))))
                val received = CompletableFuture.supplyAsync { JSONObject(observer.content(subscription)).getJSONArray("result") }
                until {
                    val emitted = app.control(4, "emit").getJSONObject("result")
                    assertTrue(emitted.getLong("sequence") > event.getLong("sequence"))
                    received.isDone
                }
                val batch = received.get(2, TimeUnit.SECONDS)
                assertTrue("Hub must observe the fixture event", batch.length() > 0)
                assertEquals("fixture_event", batch.getJSONObject(0).getString("type"))
                assertTrue(app.control(5, "unexpected").has("error"))
                assertTrue(app.stderr.next()!!.contains("unsupported_op"))
                app.control(6, "pause")
                val call = observer.call("get_state", JSONObject().put("binding_epoch", 1)
                    .put("device_id", row.getString("device_id")))
                until { app.control("waiting", "snapshot").getJSONObject("result").getInt("waitingHandlers") == 1 }
                app.control(7, "resume")
                assertEquals("test-jvm", JSONObject(observer.content(call)).getJSONObject("result").getString("fixtureLabel"))
                app.control(8, "disconnect")
                until { !observer.instance(id).getBoolean("online") }
                app.control(9, "exit").getJSONObject("result")
                app.finish()
            }
        }
    }

    @Test fun eofReleasesRegisteredInstance() = withHub { base ->
        driver("$base/app").use { app ->
            val id = app.reply().getString("instanceId")
            pythonProcess("stdio_bridge", "--hub-uri", "$base/mcp").use { bridge ->
                val observer = Observer(bridge)
                assertTrue(observer.instance(id).getBoolean("online"))
                app.input.close()
                app.finish()
                until { !observer.instance(id).getBoolean("online") }
            }
        }
    }

    @Test fun rejectsNonLoopbackBeforeReady() {
        driver("ws://192.0.2.1:9999/app").use { app ->
            assertTrue(app.process.waitFor(12, TimeUnit.SECONDS))
            assertNotEquals(0, app.process.exitValue())
            assertNull(app.stdout.next())
            assertTrue(generateSequence { app.stderr.next() }.any { it.contains("hub_requires_loopback") })
        }
    }

    // -------------------------------------------------------------------------
    // R009-BF010 JVM 面：多会话通知/快照抢先/隔离（场景 1 + 2a）。
    // 事件锚＝控制回复被测试读到的时刻（BF009 R7 认可口径）；断言口径为
    // latency > 3000ms 即失败（BF008 上界，无观察窗余量）。
    // -------------------------------------------------------------------------

    @Test fun twoSessionsBothNotifiedWithSnapshotPreemptAndIsolation() = withDynamicHub { base ->
        driver("$base/app", "bf010-jvm-a").use { app ->
            driver("$base/app", "bf010-jvm-other").use { other ->
                val id = app.reply().getString("instanceId")
                val otherId = other.reply().getString("instanceId")
                pythonProcess("stdio_bridge", "--hub-uri", "$base/mcp").use { bridge1 ->
                    pythonProcess("stdio_bridge", "--hub-uri", "$base/mcp").use { bridge2 ->
                        pythonProcess("stdio_bridge", "--hub-uri", "$base/mcp").use { bridge3 ->
                            val s1 = McpObserver(bridge1)
                            val s2 = McpObserver(bridge2)
                            val s3 = McpObserver(bridge3)
                            val epoch1 = s1.select(id)
                            val epoch2 = s2.select(id)
                            val epoch3 = s3.select(otherId)
                            // 让三条 select 自身触发的 best-effort 提示先落盘（基线起点）。
                            Thread.sleep(500)
                            val baseline1 = s1.countSince(0)
                            val baseline3 = s3.countSince(0)
                            assertEquals(1, baseline1)
                            assertEquals(1, baseline3)

                            // 基线工具面：无页面（fixture 仅 app 能力）。
                            assertTrue("page tool before setPage: ${s1.listTools().keys}",
                                s1.listTools().keys.none { it.startsWith("kotlin_page_") })

                            // 2a 快照抢先：会话 s1 在变化信号前主动 tools/list
                            //（触发 hub→App snapshot 全量取），不清待发信号。
                            s1.listTools()

                            // 提交变化；锚＝控制回复时刻。
                            app.control("p1", "setPage", JSONObject().put("pageId", "details"))
                            val t0 = System.nanoTime()
                            // 各会话独立硬断言 ≤3s（每会话水位；BF009 裁决 e：
                            // latency > bound 即失败，无观察窗余量）。
                            s1.awaitListChangedAfter(t0)
                            s2.awaitListChangedAfter(t0)
                            // 重列（实时 tools/list，非旧缓存）反映新页面。
                            val relist1 = s1.listTools().keys
                            assertTrue("relist missing new page tool: $relist1", "kotlin_page_details_state" in relist1)
                            // 快照抢先的另一面：s1 的下一次主动查询见最新。
                            val relist2 = s2.listTools().keys
                            assertTrue("s2 relist missing new page tool: $relist2", "kotlin_page_details_state" in relist2)

                            // 隔离：s3（他实例）零收到本实例通知，视图零泄漏。
                            assertEquals("other-instance session received notifications", 0, s3.countSince(t0))
                            val otherView = s3.listTools().keys
                            assertTrue("other-instance view leaked pages: $otherView",
                                otherView.none { it.startsWith("kotlin_page_") })
                            assertTrue("other-instance view missing fixture tool: $otherView",
                                "kotlin_fixture_state" in otherView)

                            // s2 的绑定视图（同实例第二会话）能力面也反映新页。
                            val caps = s2.listCapabilities(epoch2)
                            val pages = caps.getJSONArray("capabilities").let { array ->
                                (0 until array.length())
                                    .map { array.getJSONObject(it).optString("pageId") }
                                    .filter { it.isNotBlank() }
                            }
                            assertTrue("bound view missing the new page: $pages", "details" in pages)
                            check(epoch1 >= 1 && epoch3 >= 1)
                            app.control("x1", "exit").getJSONObject("result")
                            app.finish()
                            other.control("x2", "exit").getJSONObject("result")
                            other.finish()
                        }
                    }
                }
            }
        }
    }

    // -------------------------------------------------------------------------
    // R009-BF010 JVM 面：epoch 切换——已排队旧实例通知丢弃 + 旧 epoch 视图
    // 调用被明确拒绝（场景 2c）。合并窗 200ms：提交后立即 re-select 抢进
    // 窗口；若通知已在切换前送达（竞速失败）则整个序列重试（有界 3 次）。
    // -------------------------------------------------------------------------

    @Test fun epochSwitchDropsQueuedOldNotificationAndRejectsOldView() = withDynamicHub { base ->
        driver("$base/app", "bf010-jvm-epoch-a").use { app ->
            driver("$base/app", "bf010-jvm-epoch-b").use { other ->
                val id = app.reply().getString("instanceId")
                val otherId = other.reply().getString("instanceId")
                pythonProcess("stdio_bridge", "--hub-uri", "$base/mcp").use { bridge ->
                    val s1 = McpObserver(bridge)
                    var epoch = s1.select(id)
                    var boundIsApp = true
                    var captured = false
                    for (attempt in 1..3) {
                        val boundDriver = if (boundIsApp) app else other
                        // 提交变化后立即 re-select（抢进 200ms 合并窗）。
                        boundDriver.control("e$attempt", "setPage", JSONObject().put("pageId", "ep$attempt"))
                        val t0 = System.nanoTime()
                        val oldEpoch = epoch
                        epoch = s1.select(if (boundIsApp) otherId else id)
                        boundIsApp = !boundIsApp
                        // 覆盖合并窗 + 余量：窗口内只允许 select 自身提示这一条。
                        Thread.sleep(1200)
                        val delivered = s1.countSince(t0)
                        if (delivered > 1) {
                            // 切换前已送达（竞速失败）：旧绑定下的合法投递，重试。
                            continue
                        }
                        captured = true
                        // 旧 epoch 视图调用被明确拒绝（binding epoch 失配错误码）。
                        val rejected = s1.errorPayload(s1.callTool(
                            "list_capabilities", JSONObject().put("binding_epoch", oldEpoch)))
                        assertEquals("binding_changed", rejected.getString("error"))
                        // 新绑定工作正常。
                        val fresh = s1.listCapabilities(epoch)
                        assertTrue(fresh.has("registryRevision"))
                        break
                    }
                    assertTrue("merge-window race not captured within 3 attempts", captured)
                    app.control("x1", "exit").getJSONObject("result")
                    app.finish()
                    other.control("x2", "exit").getJSONObject("result")
                    other.finish()
                }
            }
        }
    }

    // -------------------------------------------------------------------------
    // R009-BF010 JVM 面：pause/resume 故障注入 barrier——挂起已获准 handler
    //（waitingHandlers 可观察）→ 调用显式超时（request_timeout/outcome_unknown，
    // 不自动重发）→ resume 排空 → 新调用正确（迟到响应被中心丢弃）。
    // -------------------------------------------------------------------------

    @Test fun pausedHandlerCallExpiresExplicitlyWithoutReplay() = withDynamicHub { base ->
        driver("$base/app", "bf010-jvm-barrier").use { app ->
            val id = app.reply().getString("instanceId")
            pythonProcess("stdio_bridge", "--hub-uri", "$base/mcp").use { bridge ->
                val s1 = McpObserver(bridge)
                val epoch = s1.select(id)
                Thread.sleep(400)
                // 挂起已获准 handler：先 pause，再发起 provider 调用。
                app.control("pause1", "pause")
                val stalled = CompletableFuture.supplyAsync {
                    s1.errorPayload(s1.callTool(
                        "kotlin_fixture_state", JSONObject().put("binding_epoch", epoch)), 25)
                }
                until { app.control("w1", "snapshot").getJSONObject("result").getInt("waitingHandlers") == 1 }
                // 无重发：挂起期间 waitingHandlers 恒为 1（中心不自动重复执行）。
                Thread.sleep(1000)
                assertEquals(
                    1, app.control("w2", "snapshot").getJSONObject("result").getInt("waitingHandlers"))
                // 中心 10s request timeout：显式过期（非静默）。
                val timedOut = stalled.get(30, TimeUnit.SECONDS)
                assertEquals("request_timeout", timedOut.getString("error"))
                assertEquals(true, timedOut.getBoolean("outcome_unknown"))
                app.control("r1", "resume")
                until { app.control("w3", "snapshot").getJSONObject("result").getInt("waitingHandlers") == 0 }
                // resume 后新调用正确（新 requestId；迟到响应已丢弃）。
                val fresh = s1.contentOf(s1.callTool(
                    "kotlin_fixture_state", JSONObject().put("binding_epoch", epoch)))
                assertEquals(id, fresh.getString("instance_id"))
                assertEquals("bf010-jvm-barrier", fresh.getJSONObject("result").getString("fixtureLabel"))
                app.control("x1", "exit").getJSONObject("result")
                app.finish()
            }
        }
    }

    // -------------------------------------------------------------------------
    // R009-BF010 JVM 面：driver 进程重启（EOF）——绑定该实例的会话得到明确
    // 不可用（target_offline，不返回旧值）；新进程（同 appId 新 instanceId）
    // 出现后绑定不自动迁移，需显式 re-select（场景 3 进程重启面）。
    // -------------------------------------------------------------------------

    @Test fun driverProcessExitKeepsBindingExplicitWithoutAutoMigration() = withDynamicHub { base ->
        driver("$base/app", "bf010-jvm-restart-first").use { app ->
            val id = app.reply().getString("instanceId")
            pythonProcess("stdio_bridge", "--hub-uri", "$base/mcp").use { bridge ->
                val s1 = McpObserver(bridge)
                val epoch = s1.select(id)
                Thread.sleep(400)
                until { s1.listInstancesOnline(id) == true }

                // 进程退出（EOF）：实例明确不可用。
                app.input.close()
                app.finish()
                until { s1.listInstancesOnline(id) != true }

                // 绑定会话的视图调用：明确 target_offline（不返回旧值）。
                val dead = s1.errorPayload(s1.callTool(
                    "list_capabilities", JSONObject().put("binding_epoch", epoch)))
                assertEquals("target_offline", dead.getString("error"))

                // 同 appId 新进程出现：绑定不自动迁移（仍 target_offline），
                // 直至显式 re-select。
                driver("$base/app", "bf010-jvm-restart-second").use { successor ->
                    val successorId = successor.reply().getString("instanceId")
                    assertNotEquals(id, successorId)
                    until { s1.listInstancesOnline(successorId) == true }
                    val stillDead = s1.errorPayload(s1.callTool(
                        "list_capabilities", JSONObject().put("binding_epoch", epoch)))
                    assertEquals("no auto migration expected target_offline: $stillDead",
                        "target_offline", stillDead.getString("error"))
                    // 显式 re-select 后恢复。
                    val newEpoch = s1.select(successorId)
                    val fresh = s1.listCapabilities(newEpoch)
                    assertTrue(fresh.has("registryRevision"))
                    successor.control("x", "exit").getJSONObject("result")
                    successor.finish()
                }
            }
        }
    }
}
