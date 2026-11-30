package com.pantas.debug.controlplane

import com.google.gson.Strictness
import com.google.gson.stream.JsonReader
import com.google.gson.stream.JsonToken
import java.io.StringReader

/** Strict bounded JSON reader for hub frames. */
internal object HubJson {
    private fun scalar(value: String): String {
        var i=0
        while (i<value.length) {
            val c=value[i++]
            if (c.isHighSurrogate()) { require(i<value.length && value[i].isLowSurrogate()); i++ }
            else require(!c.isLowSurrogate())
        }
        return value
    }
    fun parse(raw: String): Map<String, Any?> {
        require(raw.toByteArray(Charsets.UTF_8).size <= 1024*1024)
        val reader=JsonReader(StringReader(raw)).apply { strictness=Strictness.STRICT }
        fun read(depth: Int): Any? {
            require(depth < 128)
            return when(reader.peek()) {
                JsonToken.BEGIN_OBJECT -> {
                    reader.beginObject(); val result=linkedMapOf<String,Any?>()
                    while(reader.hasNext()) { val key=scalar(reader.nextName()); require(!result.containsKey(key)); result[key]=read(depth+1) }
                    reader.endObject(); result
                }
                JsonToken.BEGIN_ARRAY -> {
                    reader.beginArray(); val result=mutableListOf<Any?>()
                    while(reader.hasNext()) result.add(read(depth+1))
                    reader.endArray(); result
                }
                JsonToken.STRING -> scalar(reader.nextString())
                JsonToken.NUMBER -> {
                    val text=reader.nextString()
                    text.toLongOrNull() ?: text.toDoubleOrNull()?.also { require(it.isFinite()) } ?: throw IllegalArgumentException("invalid_number")
                }
                JsonToken.BOOLEAN -> reader.nextBoolean()
                JsonToken.NULL -> { reader.nextNull(); null }
                else -> throw IllegalArgumentException("invalid_json")
            }
        }
        val result=read(0); require(reader.peek()==JsonToken.END_DOCUMENT)
        require(result is Map<*, *>); @Suppress("UNCHECKED_CAST") return result as Map<String,Any?>
    }
}
