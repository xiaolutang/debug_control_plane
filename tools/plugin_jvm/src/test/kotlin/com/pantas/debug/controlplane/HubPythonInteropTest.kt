package com.pantas.debug.controlplane

import java.io.File
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.*
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

/** Real Python hub + OkHttp clients; not a Flutter/Android device test. */
class HubPythonInteropTest {
    private fun root(): File = generateSequence(File(System.getProperty("user.dir")).absoluteFile) { it.parentFile }
        .first { File(it, "python/tests/hub_dart_peer.py").isFile }
    private suspend fun until(check: () -> Boolean) { withTimeout(5000) { while (!check()) delay(10) } }
    private class Peer(root: File) {
        private val python = System.getenv("HUB_TEST_PYTHON") ?: System.getProperty("hubTestPython") ?: File(root, "python/.venv/bin/python").path
        val process = ProcessBuilder(python, File(root, "python/tests/hub_dart_peer.py").path).directory(root)
            .apply { environment()["PYTHONPATH"] = File(root,"python").path }.start()
        private val input = process.outputStream.bufferedWriter()
        private val output = process.inputStream.bufferedReader()
        private val errors = StringBuilder()
        private val errorThread = Thread { process.errorStream.bufferedReader().forEachLine { errors.appendLine(it) } }.apply { isDaemon = true; start() }
        val port: Int = JSONObject(output.readLine() ?: error("peer exited: $errors")).getInt("port")
        fun call(frame: JSONObject): JSONObject {
            input.write(frame.toString()); input.newLine(); input.flush()
            val result=JSONObject(output.readLine() ?: error("peer closed: $errors"))
            check(!result.has("error")) { result.toString() }
            val value=result.get("result")
            return if (value is JSONObject) value else JSONObject().put("value",value)
        }
        fun stop() {
            input.close()
            if (!process.waitFor(5,TimeUnit.SECONDS)) { process.destroyForcibly(); process.waitFor(); error("peer did not exit: $errors") }
            errorThread.join(1000)
            check(process.exitValue()==0) { "peer exited ${process.exitValue()}: $errors" }
        }
    }
    private fun command(op:String,id:String) = JSONObject().put("op",op).put("instance",id)
    private fun config(port:Int, app:String)=HubConfig("ws://127.0.0.1:$port/app","device","Device",app,app)
    @Test fun actualPythonHubRoutesTwoAppsAndRejectsStalePage() = runBlocking {
        val peer=Peer(root()); val planeScope=CoroutineScope(SupervisorJob()+Dispatchers.Default)
        var a: HubClient?=null; var b: HubClient?=null
        try {
            val pa=ControlPlane(FakeTransport(),planeScope); val pb=ControlPlane(FakeTransport(),planeScope)
            val cap=FakeCapability("profile",resources=listOf(Resource("GET",listOf("page"))),commands=listOf(Command("POST",listOf("page"))),scope=CapabilityScope.page("p"))
            cap.onResource={_,_->mapOf("target" to "old")}; cap.onCommand={_,ctx->mapOf("target" to "old", "received" to ctx.body)}
            pa.register(cap); pb.register(FakeCapability("project-b",stateMap=mapOf("target" to "project-b")))
            val aid="aa".repeat(16); val bid="bb".repeat(16)
            a=HubClient(config(peer.port,"project-a"),OkHttpHubDialer(),aid,40,2000,pa)
            b=HubClient(config(peer.port,"project-b"),OkHttpHubDialer(),bid,40,2000,pb)
            a.start(); b.start(); until { a.state.value.phase==HubConnectionPhase.CONNECTED && b.state.value.phase==HubConnectionPhase.CONNECTED }
            val snapshot=peer.call(command("snapshot",aid)); val page=snapshot.getJSONArray("capabilities").getJSONObject(0)
            assertEquals("page",page.getString("scope")); assertEquals("p",page.getString("pageId")); val revision=page.getLong("scopeRevision")
            val list=peer.call(JSONObject().put("op","list")); assertEquals("project-a",list.getJSONObject(aid).getString("appId")); assertEquals("project-b",list.getJSONObject(bid).getString("appId"))
            fun request(method:String, rev:Long, body:Any?=JSONObject.NULL): JSONObject = peer.call(command("request",aid).put("method",method).put("segments",listOf("page")).put("headers",mapOf("X-DCP-Capability-Id" to "profile","X-DCP-Capability-Scope" to "page","X-DCP-Page-Id" to "p","X-DCP-Scope-Revision" to rev.toString())).put("body",body))
            assertEquals("old",request("GET",revision).getJSONObject("body").getString("target"))
            assertEquals("old",request("POST",revision,mapOf("value" to 7)).getJSONObject("body").getString("target"))
            val close=pa.closeBegin(CapabilityScope.page("p"),"profile"); pa.closeAwait(close)
            assertEquals(410,request("GET",revision).getInt("status"))
            val fresh=FakeCapability("profile",resources=listOf(Resource("GET",listOf("page"))),scope=CapabilityScope.page("p")); fresh.onResource={_,_->mapOf("target" to "new")}; pa.register(fresh)
            assertEquals(409,request("GET",revision).getInt("status"))
            val newRevision=peer.call(command("snapshot",aid)).getJSONArray("capabilities").getJSONObject(0).getLong("scopeRevision")
            assertEquals("new",request("GET",newRevision).getJSONObject("body").getString("target"))
            val old=a.state.value.generation; peer.call(command("disconnect",aid)); until { a.state.value.phase==HubConnectionPhase.CONNECTED && a.state.value.generation!=old }
            assertEquals("project-b",peer.call(command("request",bid)).getJSONObject("body").getString("target"))
            assertEquals(newRevision,peer.call(command("snapshot",aid)).getJSONArray("capabilities").getJSONObject(0).getLong("scopeRevision"))
        } finally { a?.stop(); b?.stop(); planeScope.cancel(); peer.stop() }
    }
    @Test fun actualPythonSubscriptionFiltersAndCleansOnDisconnect() = runBlocking {
        val peer=Peer(root()); val planeScope=CoroutineScope(SupervisorJob()+Dispatchers.Default)
        val plane=ControlPlane(FakeTransport(),planeScope); val cap=FakeCapability("events")
        plane.register(cap); val id="dd".repeat(16)
        val client=HubClient(config(peer.port,"events"),OkHttpHubDialer(),id,40,2000,plane)
        try {
            client.start(); until { client.state.value.phase==HubConnectionPhase.CONNECTED }
            peer.call(command("subscribe_start",id).put("id","first").put("types",listOf("wanted")).put("max_events",1))
            until { peer.call(JSONObject().put("op","subscribe_state").put("id","first")).optBoolean("ack") }
            cap.emit(DebugEvent("ignored")); delay(50)
            assertFalse(peer.call(JSONObject().put("op","subscribe_state").put("id","first")).getBoolean("done"))
            repeat(10) { cap.emit(DebugEvent("wanted")); delay(10) }
            var state=peer.call(JSONObject().put("op","subscribe_state").put("id","first"))
            until { state.getBoolean("done").also { if (!it) state=peer.call(JSONObject().put("op","subscribe_state").put("id","first")) } }
            assertEquals("wanted",state.getJSONArray("events").getJSONObject(0).getString("type"))
            assertEquals(0,state.getInt("active"))
            peer.call(command("subscribe_start",id).put("id","second").put("window",3))
            until { peer.call(JSONObject().put("op","subscribe_state").put("id","second")).optBoolean("ack") }
            peer.call(command("disconnect",id))
            var ended=peer.call(JSONObject().put("op","subscribe_state").put("id","second"))
            until { ended.getBoolean("done").also { if (!it) ended=peer.call(JSONObject().put("op","subscribe_state").put("id","second")) } }
            assertEquals("connection_lost",ended.getString("error")); assertEquals(0,ended.getInt("active"))
        } finally { client.stop(); planeScope.cancel(); peer.stop() }
    }
    @Test fun nonObjectPostReturns400WithoutDisconnecting() = runBlocking {
        val peer=Peer(root()); val planeScope=CoroutineScope(SupervisorJob()+Dispatchers.Default)
        val id="cc".repeat(16); val plane=ControlPlane(FakeTransport(),planeScope)
        val client=HubClient(config(peer.port,"body-test"),OkHttpHubDialer(),id,40,2000,plane)
        try {
            client.start(); until { client.state.value.phase==HubConnectionPhase.CONNECTED }
            val response=peer.call(command("request",id).put("method","POST").put("segments",listOf("page")).put("body",listOf(1)))
            assertEquals(400,response.getInt("status")); assertEquals("invalid_request",response.getJSONObject("body").getString("code"))
            assertEquals(HubConnectionPhase.CONNECTED,client.state.value.phase)
        } finally { client.stop(); planeScope.cancel(); peer.stop() }
    }
}
