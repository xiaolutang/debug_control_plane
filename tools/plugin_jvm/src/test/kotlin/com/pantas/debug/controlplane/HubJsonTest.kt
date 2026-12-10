package com.pantas.debug.controlplane
import org.junit.Assert.*
import org.junit.Test

class HubJsonTest {
    @Test fun strictRejectsMalformedAndUnicode() {
        val invalid=listOf("{'x':1}","{\"x\":1} trailing","{\"x\":1,\"x\":2}","{\"x\":NaN}","{\"x\":1e999}","{\"x\":\"\\uD800\"}","{\"x\":\""+"x".repeat(1024*1024)+"\"}")
        for (raw in invalid) {
            try { HubJson.parse(raw); fail("accepted invalid JSON") } catch (_: IllegalArgumentException) {} catch (_: com.google.gson.stream.MalformedJsonException) {}
        }
        assertEquals("🙂",HubJson.parse("{\"x\":\"\\uD83D\\uDE42\"}")["x"])
    }
}
