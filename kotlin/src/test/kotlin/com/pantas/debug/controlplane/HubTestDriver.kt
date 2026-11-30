package com.pantas.debug.controlplane

import com.google.gson.GsonBuilder
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference
import kotlin.system.exitProcess
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout

/** Test JVM only. Each input line is {id,op,args}. setPage takes {pageId: string|null}. */
object HubTestDriver {
    private val json = GsonBuilder().serializeNulls().create()

    @JvmStatic fun main(args: Array<String>) {
        val status = try {
            val label = requireNotNull(System.getenv("HUB_INSTANCE_LABEL"))
            require(label.isNotBlank() && label.length <= 128 && label.none(Char::isISOControl)) { "invalid_label" }
            val config = HubConfig(requireNotNull(System.getenv("HUB_URL")), "jvm-fixture", "JVM fixture",
                "com.pantas.fixture", label)
            config.validate()
            runBlocking { DriverFixture(config).run() }
            0
        } catch (failure: Exception) {
            System.err.println("Hub test driver: ${failure.message ?: failure.javaClass.simpleName}")
            1
        }
        // This standalone JVM owns the OkHttp executor; its idle keep-alive can outlive stop().
        exitProcess(status)
    }

    private fun write(fields: Map<String, Any?>) {
        System.out.println(json.toJson(fields))
        System.out.flush()
        check(!System.out.checkError()) { "stdout_closed" }
    }

    private class DriverFixture(config: HubConfig) {
        private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        private val plane = ControlPlane(FakeTransport(), scope)
        private val client = HubClient(config, plane)
        private val paused = AtomicReference<CompletableDeferred<Unit>?>(null)
        private val waiting = AtomicInteger()
        private val events = Channel<DebugEvent>(Channel.BUFFERED)
        private var page: CapabilityScope? = null
        private val app = object : FakeCapability(
            "fixture", resources = listOf(Resource(path = listOf("fixture"))),
            commands = listOf(Command(path = listOf("fixture"))),
        ) {
            override fun events() = this@DriverFixture.events.receiveAsFlow()
            override suspend fun state(): Map<String, Any?> {
                paused.get()?.let { gate ->
                    waiting.incrementAndGet()
                    try { gate.await() } finally { waiting.decrementAndGet() }
                }
                return mapOf("fixtureLabel" to config.appName)
            }
        }.apply {
            onResource = { _, _ -> state() }
            onCommand = { _, _ -> state() }
        }

        suspend fun run() {
            try {
                plane.register(app)
                client.start()
                withTimeout(10_000) { client.state.first { it.phase == HubConnectionPhase.CONNECTED } }
                write(mapOf("type" to "ready", "instanceId" to client.instanceId))
                val input = System.`in`.bufferedReader(Charsets.UTF_8)
                while (true) {
                    val line = input.readLine() ?: break
                    if (handle(line)) break
                }
            } finally {
                resume()
                try {
                    client.stop()
                } finally {
                    try { plane.stop() } finally { events.close(); scope.cancel() }
                }
            }
        }

        private suspend fun handle(line: String): Boolean {
            var id: Any? = null
            var exit = false
            val response = try {
                val frame = HubJson.parse(line)
                id = frame["id"]
                require(id is String || id is Long) { "invalid_id" }
                require(frame.keys == setOf("id", "op", "args")) { "invalid_request" }
                val op = frame["op"] as? String ?: error("invalid_op")
                val args = frame["args"] as? Map<*, *> ?: error("invalid_args")
                require(args.keys == (if (op == "setPage") setOf("pageId") else emptySet<String>())) { "invalid_args" }
                val result = when (op) {
                    "snapshot" -> plane.capabilitySnapshot() + ("waitingHandlers" to waiting.get())
                    "setPage" -> setPage(args["pageId"])
                    "emit" -> plane.subscribeHubEvents(setOf("fixture_event")).use { observed ->
                        events.send(DebugEvent("fixture_event"))
                        withTimeout(3000) { observed.events.first().toJson() }
                    }
                    "pause" -> {
                        paused.compareAndSet(null, CompletableDeferred())
                        mapOf("paused" to true)
                    }
                    "resume" -> {
                        resume()
                        mapOf("paused" to false)
                    }
                    "disconnect" -> {
                        client.stop()
                        mapOf("phase" to client.state.value.phase.name)
                    }
                    "exit" -> {
                        exit = true
                        mapOf("exiting" to true)
                    }
                    else -> error("unsupported_op")
                }
                mapOf("id" to id, "result" to result)
            } catch (error: Exception) {
                val reason = error.message ?: "invalid_request"
                System.err.println("Hub test driver rejected control: $reason")
                mapOf("id" to id, "error" to reason)
            }
            write(response)
            return exit
        }

        private fun resume() { paused.getAndSet(null)?.complete(Unit) }

        private fun setPage(value: Any?): Map<String, Any?> {
            require(value == null || value is String && value.isNotBlank() &&
                value.length <= 128 && value.none(Char::isISOControl)) { "invalid_page_id" }
            val next = (value as String?)?.let { CapabilityScope.page(it) }
            if (page != next) {
                page?.let { plane.unregisterScoped(it, "fixture-page") }
                next?.let {
                    plane.register(FakeCapability("fixture-page", resources = listOf(Resource(path = listOf("page"))),
                        commands = listOf(Command(path = listOf("page"))), scope = it).apply {
                        onResource = { _, _ -> app.state() + ("pageId" to it.pageId) }
                        onCommand = { _, _ -> app.state() + ("pageId" to it.pageId) }
                    })
                }
                page = next
            }
            return plane.capabilitySnapshot()
        }
    }
}
