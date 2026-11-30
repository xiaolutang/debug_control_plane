package com.pantas.debug.controlplane

import java.io.File
import java.io.InputStream
import java.util.concurrent.CompletableFuture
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

    private fun driver(url: String) = Child(ProcessBuilder(
        File(System.getProperty("java.home"), "bin/java").path, "-cp",
        System.getProperty("hubTestClasspath", System.getProperty("java.class.path")),
        "com.pantas.debug.controlplane.HubTestDriver",
    ).apply {
        environment()["HUB_URL"] = url
        environment()["HUB_INSTANCE_LABEL"] = "test-jvm"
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
}
