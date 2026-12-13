package com.ptolemy.ptorrent

import com.ptolemy.ptorrent.net.Daemon
import com.ptolemy.ptorrent.net.DaemonException
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.take
import kotlinx.coroutines.flow.toList
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import java.util.concurrent.atomic.AtomicInteger

/** The HTTP client against a fake daemon on loopback: what it sends, how it reads answers and errors, and (graceful stopping) that cancelling really stops the network call. */
class DaemonTest {
    private lateinit var server: FakeServer
    private val base get() = server.base
    private val gone = java.util.concurrent.CountDownLatch(1)

    @org.junit.Before fun up() {
        server = FakeServer { req, out ->
            when {
                req.path == "/api/rpc" -> {
                    val r = JSONObject(String(req.body)); val id = r.getInt("id")
                    when (r.getString("method")) {
                        "ok" -> out.send(200, """{"jsonrpc":"2.0","id":$id,"result":{"x":1}}""")
                        "list" -> out.send(200, """{"jsonrpc":"2.0","id":$id,"result":[{"a":1},{"a":2}]}""")
                        "fail" -> out.send(200, """{"jsonrpc":"2.0","id":$id,"error":{"code":-32001,"message":"E_IDENTITY: vote requires a VERIFIED ORCID identity"}}""")
                        "slow" -> { Thread.sleep(10_000); out.send(200, "{}") }
                        else -> out.send(200, "{}")
                    }
                }
                req.path == "/api/forbidden" -> out.send(403, """{"error":"403 Forbidden","detail":"origin not allowed"}""")
                req.path == "/api/plain" -> out.send(200, """{"ok":true}""")
                req.path.startsWith("/api/events") -> events(req, out)
                else -> out.send(404, "{}")
            }
        }
    }

    private var eventLines: List<String> = emptyList()
    private var hold = false
    private fun events(req: Req, out: Resp) {
        out.head(200, "text/event-stream")
        try {
            for (l in eventLines) out.raw(l + "\n\n")
            while (hold) { out.raw(": heartbeat\n\n"); Thread.sleep(40) }
        } catch (_: java.io.IOException) { gone.countDown() }                                  // a write after the client left throws: it left
    }

    @org.junit.After fun down() { server.close() }

    @Test fun rpc_returns_the_result_and_sends_the_token_and_a_mozilla_user_agent() = runBlocking {
        val r = Daemon(base, "tok123").rpcObj("ok")
        assertEquals(1, r.getInt("x"))
        val last = server.requests.last()
        assertEquals("tok123", last.headers["x-ptorrent-token"]); assertTrue(last.headers["user-agent"]!!.startsWith("Mozilla/5.0"))
        assertEquals(2, Daemon(base, "t").rpcArr("list").length())
    }

    @Test fun a_core_error_keeps_the_cores_own_words_and_code() = runBlocking {
        val e = try { Daemon(base, "t").rpc("fail"); null } catch (e: DaemonException) { e }
        assertEquals("E_IDENTITY: vote requires a VERIFIED ORCID identity", e!!.message); assertEquals(-32001, e.code)
    }

    @Test fun an_http_error_reports_the_daemons_detail() = runBlocking {
        val e = try { Daemon(base, "t").get("/api/forbidden"); null } catch (e: DaemonException) { e }
        assertEquals("origin not allowed", e!!.message); assertEquals(403, e.code)
    }

    @Test fun plain_json_endpoints() = runBlocking { assertTrue(Daemon(base, "t").get("/api/plain").getBoolean("ok")) }

    @Test fun an_unreachable_daemon_is_said_in_words() = runBlocking {
        val port = java.net.ServerSocket(0).use { it.localPort }                         // a port nobody listens on
        val e = try { Daemon("http://127.0.0.1:$port", "t").rpc("ok"); null } catch (e: DaemonException) { e }
        assertTrue(e!!.message!!.contains("not reachable at http://127.0.0.1:$port"))
    }

    @Test fun cancelling_a_call_stops_it_at_once_not_after_the_servers_ten_seconds() = runBlocking {
        val t0 = System.nanoTime()
        val job = launch(Dispatchers.Default) { Daemon(base, "t").rpc("slow") }
        delay(300); job.cancelAndJoin()
        val ms = (System.nanoTime() - t0) / 1_000_000
        assertTrue("cancel took $ms ms: the socket was not disconnected", ms < 2500)
        assertTrue(job.isCancelled)
    }

    @Test fun many_calls_cancelled_together_all_end() = runBlocking {
        val jobs = (1..20).map { launch(Dispatchers.Default) { Daemon(base, "t").rpc("slow") } }
        delay(400); val t0 = System.nanoTime()
        jobs.forEach { it.cancelAndJoin() }
        assertTrue("20 cancels took ${(System.nanoTime() - t0) / 1_000_000} ms", (System.nanoTime() - t0) / 1_000_000 < 4000)
        assertTrue(jobs.all { it.isCancelled })
    }

    @Test fun events_are_read_one_per_data_line_and_a_bad_line_is_skipped() = runBlocking {
        eventLines = listOf("""data: {"seq":1,"kind":"A"}""", "data: {not json", """data: {"seq":2,"kind":"B"}"""); hold = false
        val evs = withTimeout(5000) { Daemon(base, "t").events(0).toList() }                  // the server ends the stream: the flow ends, the caller reconnects
        assertEquals(listOf("A", "B"), evs.map { it.getString("kind") })
    }

    @Test fun cancelling_the_event_stream_disconnects_so_the_reader_thread_ends() = runBlocking {
        eventLines = listOf("""data: {"seq":1}""", """data: {"seq":2}"""); hold = true
        val got = withTimeout(5000) { Daemon(base, "t").events(0).take(2).toList() }          // taking 2 then leaving the collector cancels the stream
        assertEquals(2, got.size)
        assertTrue("the server never saw the client disconnect: the reader is still connected", gone.await(3, java.util.concurrent.TimeUnit.SECONDS))
    }
}
