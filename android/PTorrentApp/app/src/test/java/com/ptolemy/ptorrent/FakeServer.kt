package com.ptolemy.ptorrent

import java.io.InputStream
import java.io.OutputStream
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors

class Req(val method: String, val path: String, val headers: Map<String, String>, val body: ByteArray)

/** Writes one HTTP response by hand (so a test can stream, stall, or notice the client leaving: a write after disconnect throws). */
class Resp(private val out: OutputStream) {
    private var sent = false
    fun head(status: Int, type: String = "application/json", length: Int? = null) {
        sent = true
        out.write(("HTTP/1.1 $status X\r\nContent-Type: $type\r\nConnection: close\r\n" + (if (length != null) "Content-Length: $length\r\n" else "") + "\r\n").toByteArray()); out.flush()
    }
    fun send(status: Int, body: String, type: String = "application/json") { val b = body.toByteArray(); head(status, type, b.size); out.write(b); out.flush() }
    fun raw(text: String) { if (!sent) head(200, "text/event-stream"); out.write(text.toByteArray()); out.flush() }
}

/** A tiny loopback HTTP server for client tests: [handler] sees every request. Connections are closed after one response. */
class FakeServer(private val handler: (Req, Resp) -> Unit) : AutoCloseable {
    private val ss = ServerSocket(0, 50, java.net.InetAddress.getByName("127.0.0.1"))
    private val pool = Executors.newCachedThreadPool { Thread(it, "fake-server").apply { isDaemon = true } }
    val port get() = ss.localPort
    val base get() = "http://127.0.0.1:$port"
    val requests = CopyOnWriteArrayList<Req>()
    @Volatile private var open = true

    init { pool.execute { while (open) { try { val s = ss.accept(); pool.execute { serve(s) } } catch (_: Exception) { } } } }

    private fun readLine(i: InputStream): String? { val sb = StringBuilder(); while (true) { val c = i.read(); if (c < 0) return if (sb.isEmpty()) null else sb.toString(); if (c == '\n'.code) return sb.toString().trimEnd('\r'); sb.append(c.toChar()) } }

    private fun serve(s: Socket) {
        s.use {
            try {
                val i = s.getInputStream(); val o = s.getOutputStream()
                val first = readLine(i) ?: return
                val (method, path) = first.split(' ').let { it[0] to it[1] }
                val headers = HashMap<String, String>()
                while (true) { val l = readLine(i) ?: break; if (l.isEmpty()) break; headers[l.substringBefore(':').lowercase()] = l.substringAfter(':').trim() }
                val body = ByteArray(headers["content-length"]?.toIntOrNull() ?: 0).also { var n = 0; while (n < it.size) { val r = i.read(it, n, it.size - n); if (r < 0) break; n += r } }
                val req = Req(method, path, headers, body); requests.add(req)
                handler(req, Resp(o))
            } catch (_: java.io.IOException) { /* the client left */ }
        }
    }

    override fun close() { open = false; try { ss.close() } catch (_: Exception) { }; pool.shutdownNow() }
}
