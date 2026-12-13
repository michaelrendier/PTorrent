package com.ptolemy.ptorrent.net

import com.ptolemy.ptorrent.logic.jsonOf
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.channels.trySendBlocking
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.buffer
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.suspendCancellableCoroutine
import java.util.concurrent.Executors
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL

class DaemonException(message: String, val code: Int = 0) : Exception(message)

/**
 * The daemon's HTTP API (releases/web/ptorrentd): JSON-RPC at /api/rpc, plain JSON at /api/<name>, server-sent events at /api/events.
 * Every request carries the session token (or this device's credential) in X-PTorrent-Token.
 *
 * Cancellation is real: cancelling the coroutine disconnects the socket, so a screen that goes away stops its network call at once
 * (graceful stopping: nothing keeps running for a view that is gone, and nothing calls back into one).
 */
class Daemon(base: String, private val token: String) {
    val base: String = base.trimEnd('/')
    private var nextId = 0

    private data class Reply(val status: Int, val body: ByteArray)

    /**
     * The blocking call runs on its own worker thread and the coroutine suspends. Cancelling the coroutine disconnects the socket, which makes the blocked read throw at once and the
     * worker end; the answer of a cancelled call is dropped. (HttpURLConnection is not interruptible: disconnect() is how a blocked call is stopped.)
     */
    private suspend fun <T> blocking(conn: HttpURLConnection, work: () -> T): T = suspendCancellableCoroutine { cont ->
        cont.invokeOnCancellation { conn.disconnect() }
        IO.execute {
            try { cont.resume(work()) } catch (e: Throwable) { if (cont.isActive) cont.resumeWithException(if (e is IOException) DaemonException(unreachable(e)) else e) }
        }
    }

    private suspend fun request(method: String, path: String, body: ByteArray? = null, ctype: String = "application/json", timeoutMs: Int = 20000): Reply {
        val conn = (URL(base + path).openConnection() as HttpURLConnection)
        return try {
            blocking(conn) {
                conn.requestMethod = method
                conn.connectTimeout = 8000
                conn.readTimeout = timeoutMs
                conn.setRequestProperty("X-PTorrent-Token", token)
                conn.setRequestProperty("User-Agent", UA)
                conn.setRequestProperty("Accept", "application/json")
                if (body != null) {
                    conn.doOutput = true
                    conn.setRequestProperty("Content-Type", ctype)
                    conn.outputStream.use { it.write(body) }
                }
                val status = conn.responseCode
                val stream = if (status in 200..399) conn.inputStream else (conn.errorStream ?: conn.inputStream)
                Reply(status, stream.use { it.readBytes() })
            }
        } finally { conn.disconnect() }
    }

    private fun unreachable(e: IOException) = "daemon not reachable at $base: ${e.message ?: e.javaClass.simpleName}"

    private fun detail(r: Reply): String = try {
        JSONObject(String(r.body)).let { it.optString("detail").ifEmpty { it.optString("error") } }.ifEmpty { "HTTP ${r.status}" }
    } catch (_: Exception) { "HTTP ${r.status}" }

    private fun checked(r: Reply): Reply {
        if (r.status !in 200..299) throw DaemonException(detail(r), r.status)
        return r
    }

    /** One engine verb through JSON-RPC. Returns the result (JSONObject, JSONArray or a primitive) or throws [DaemonException] with the core's own words. */
    suspend fun rpc(method: String, params: JSONObject = JSONObject()): Any? {
        val req = jsonOf("jsonrpc" to "2.0", "id" to ++nextId, "method" to method, "params" to params)
        val r = checked(request("POST", "/api/rpc", req.toString().toByteArray()))
        val out = JSONObject(String(r.body))
        if (out.has("error")) {
            val e = out.getJSONObject("error")
            throw DaemonException(e.optString("message", "error"), e.optInt("code"))
        }
        return out.opt("result")
    }

    suspend fun rpcObj(method: String, params: JSONObject = JSONObject()): JSONObject = (rpc(method, params) as? JSONObject) ?: JSONObject()
    suspend fun rpcArr(method: String, params: JSONObject = JSONObject()): JSONArray = (rpc(method, params) as? JSONArray) ?: JSONArray()

    suspend fun get(path: String): JSONObject = JSONObject(String(checked(request("GET", path)).body))
    suspend fun getArr(path: String): JSONArray = JSONArray(String(checked(request("GET", path)).body))
    suspend fun getBytes(path: String): ByteArray = checked(request("GET", path)).body
    suspend fun post(path: String, body: JSONObject, timeoutMs: Int = 30000): JSONObject =
        JSONObject(String(checked(request("POST", path, body.toString().toByteArray(), timeoutMs = timeoutMs)).body).ifBlank { "{}" })
    suspend fun delete(path: String): JSONObject = JSONObject(String(checked(request("DELETE", path)).body).ifBlank { "{}" })
    suspend fun postRaw(path: String, bytes: ByteArray, ctype: String): JSONObject =
        JSONObject(String(checked(request("POST", path, bytes, ctype, 60000)).body).ifBlank { "{}" })

    /**
     * The event stream: one JSONObject per `data:` line, starting after [since]. Ends (closes with an error) when the connection breaks; the caller reconnects.
     * Cancelling the collector disconnects the socket, so the blocking read ends at once and the reader thread with it.
     */
    fun events(since: Long): Flow<JSONObject> = callbackFlow {
        val conn = (URL("$base/api/events?since=$since&named=0").openConnection() as HttpURLConnection)
        IO.execute {
            try {
                conn.connectTimeout = 8000
                conn.readTimeout = 45000                                        // the daemon sends a heartbeat comment well inside this
                conn.setRequestProperty("X-PTorrent-Token", token)
                conn.setRequestProperty("User-Agent", UA)
                if (conn.responseCode != 200) { close(DaemonException("events: HTTP ${conn.responseCode}", conn.responseCode)); return@execute }
                conn.inputStream.bufferedReader().use { r ->
                    while (true) {
                        val line = r.readLine() ?: break
                        if (line.startsWith("data:")) {
                            val o = try { JSONObject(line.substring(5)) } catch (_: org.json.JSONException) { continue }     // a malformed line is skipped
                            if (trySendBlocking(o).isFailure) return@use                                                  // the collector is gone
                        }
                    }
                }
                close()
            } catch (e: SocketTimeoutException) {
                close()                                                         // a quiet stream: the caller reconnects
            } catch (e: IOException) {
                close(DaemonException(unreachable(e)))
            }
        }
        awaitClose { conn.disconnect() }
    }.buffer(256)

    companion object {
        const val UA = "Mozilla/5.0 (Linux; Android) PTorrent-App/0.5"
        private val IO = Executors.newCachedThreadPool { r -> Thread(r, "ptorrent-io").apply { isDaemon = true } }

        /** An address as the daemon wants it: scheme added when missing (http for an ip:port, https for a name), trailing slash removed. */
        fun normalize(raw: String): String {
            var t = raw.trim().trimEnd('/')
            require(t.isNotEmpty()) { "an address is needed, like 100.64.0.5:8801 or https://my-machine.example.ts.net" }
            if (!t.contains("://")) t = (if (Regex("^[0-9.]+(:\\d+)?$|^\\[.*]").containsMatchIn(t) || t.startsWith("localhost")) "http://" else "https://") + t
            URL(t)
            return t
        }
    }
}
