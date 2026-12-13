package com.ptolemy.ptorrent.logic

import org.json.JSONArray
import org.json.JSONObject

/** Small, null-safe readers over org.json (the daemon speaks JSON; keys are read, never assumed). */
fun JSONObject.str(key: String, default: String = ""): String =
    if (!has(key) || isNull(key)) default else opt(key).let { if (it is String) it else it.toString() }

fun JSONObject.obj(key: String): JSONObject = optJSONObject(key) ?: JSONObject()
fun JSONObject.arr(key: String): JSONArray = optJSONArray(key) ?: JSONArray()
fun JSONObject.bool(key: String, default: Boolean = false): Boolean = if (has(key) && !isNull(key)) optBoolean(key, default) else default
fun JSONObject.long(key: String, default: Long = 0): Long = if (has(key) && !isNull(key)) optLong(key, default) else default
fun JSONObject.dbl(key: String): Double? = if (has(key) && !isNull(key)) optDouble(key).takeIf { !it.isNaN() } else null

fun JSONArray.objects(): List<JSONObject> = (0 until length()).mapNotNull { optJSONObject(it) }
fun JSONArray.strings(): List<String> = (0 until length()).map { opt(it)?.toString() ?: "" }

fun jsonOf(vararg pairs: Pair<String, Any?>): JSONObject = JSONObject().also { o -> pairs.forEach { (k, v) -> o.put(k, v ?: JSONObject.NULL) } }
fun jsonArrayOf(items: Iterable<Any?>): JSONArray = JSONArray().also { a -> items.forEach { a.put(it) } }
