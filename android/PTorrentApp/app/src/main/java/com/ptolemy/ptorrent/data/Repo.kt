package com.ptolemy.ptorrent.data

import com.ptolemy.ptorrent.logic.Job
import com.ptolemy.ptorrent.logic.arr
import com.ptolemy.ptorrent.logic.jsonOf
import com.ptolemy.ptorrent.logic.objects
import com.ptolemy.ptorrent.logic.str
import com.ptolemy.ptorrent.net.Daemon
import com.ptolemy.ptorrent.net.DaemonException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job as CoJob
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONObject

sealed class Link {
    object Idle : Link()
    object Connecting : Link()
    data class Ok(val base: String) : Link()
    data class Down(val why: String) : Link()
}

data class Snap(val jobs: List<Job>, val identity: JSONObject, val seq: Long)
data class Msg(val text: String, val bad: Boolean = false)

/**
 * The app's one picture of the daemon: a snapshot, the event stream folded in by seq, the downloads status, the link state.
 * Views only READ it (StateFlow); they never open a connection themselves.
 *
 * Graceful stopping: the stream runs only while the app is in the foreground ([resume]/[pause], driven by the process lifecycle), and [pause] cancels it and waits
 * for it to end (the socket is disconnected, so the blocking read ends at once). Actions go through [act] on the app scope, so a screen that goes away
 * mid-call neither cancels the user's request nor is called back: the answer arrives as a [Msg].
 */
object Repo {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    var daemon: Daemon? = null
        private set
    private var stream: CoJob? = null
    @Volatile var lastInput = System.currentTimeMillis()

    val link = MutableStateFlow<Link>(Link.Idle)
    val snapshot = MutableStateFlow<Snap?>(null)
    val downloads = MutableStateFlow(JSONObject())
    val log = ArrayList<JSONObject>()                      // newest last; capped
    val logTick = MutableStateFlow(0)
    val presence = MutableStateFlow(JSONObject())
    private val _messages = MutableSharedFlow<Msg>(extraBufferCapacity = 32)
    val messages: SharedFlow<Msg> = _messages

    const val LOG_KEEP = 5000
    var heartbeatMs = 30_000L
    var downloadsMs = 30_000L

    fun configure(base: String, token: String) {
        daemon = Daemon(base, token)
        snapshot.value = null
        link.value = Link.Idle
    }

    fun say(text: String, bad: Boolean = false) { _messages.tryEmit(Msg(text, bad)) }
    fun touch() { lastInput = System.currentTimeMillis() }
    fun requireDaemon(): Daemon = daemon ?: throw DaemonException("not connected to a daemon yet")

    /** Run a daemon action on the app scope and report in words (never into a view). */
    fun act(label: String, okMsg: String = "", block: suspend (Daemon) -> Unit): CoJob = scope.launch {
        try {
            block(requireDaemon())
            if (okMsg.isNotEmpty()) say(okMsg)
            refreshNow()
        } catch (e: CancellationException) {
            throw e
        } catch (e: DaemonException) {
            say("$label: ${e.message}", true)
        } catch (e: Exception) {
            say("$label: ${e.javaClass.simpleName}: ${e.message}", true)
        }
    }

    fun resume() {
        val d = daemon ?: return
        if (stream?.isActive == true) return
        stream = scope.launch { run(d) }
    }

    /** Stop the stream and wait until it has really ended. */
    suspend fun pause() {
        stream?.cancelAndJoin()
        stream = null
        if (link.value !is Link.Down) link.value = Link.Idle
    }

    fun pauseNow() { stream?.cancel(); stream = null; if (link.value !is Link.Down) link.value = Link.Idle }

    private var refreshing = false
    fun refreshNow() { val d = daemon ?: return; scope.launch { try { fetchSnapshot(d) } catch (_: Exception) { } } }

    private suspend fun fetchSnapshot(d: Daemon): Long {
        val s = d.rpcObj("snapshot")
        val jobs = s.arr("jobs").objects().map { Job.from(it) }
        val seq = s.optLong("events_seq", 0)
        snapshot.value = Snap(jobs, s.optJSONObject("identity") ?: JSONObject(), seq)
        return seq
    }

    suspend fun refreshDownloads(d: Daemon = requireDaemon()) { downloads.value = d.get("/api/downloads_status") }

    private suspend fun run(d: Daemon) {
        val side = scope.launch {                                  // downloads and presence beat beside the stream; both end when the stream does
            while (isActive) {
                try { refreshDownloads(d) } catch (e: CancellationException) { throw e } catch (_: Exception) { }
                delay(downloadsMs)
            }
        }
        val beat = scope.launch {
            while (isActive) {
                try {
                    presence.value = d.post("/api/presence_api", jsonOf("action" to "heartbeat", "focused" to true, "idle_s" to ((System.currentTimeMillis() - lastInput) / 1000)))
                } catch (e: CancellationException) { throw e } catch (_: Exception) { }
                delay(heartbeatMs)
            }
        }
        try {
            while (currentCoroutineContext().isActive) {
                try {
                    link.value = Link.Connecting
                    var seq = fetchSnapshot(d)
                    link.value = Link.Ok(d.base)
                    var last = System.currentTimeMillis()
                    d.events(seq).collect { ev ->
                        ev.optLong("seq", -1).takeIf { it >= 0 }?.let { seq = maxOf(seq, it); synchronized(log) { log.add(ev); if (log.size > LOG_KEEP) log.subList(0, log.size - LOG_KEEP).clear() }; logTick.value++ }
                        if (System.currentTimeMillis() - last >= 300) { fetchSnapshot(d); last = System.currentTimeMillis() }
                    }
                    delay(200)                                      // the stream ended quietly: reconnect
                } catch (e: CancellationException) {
                    throw e
                } catch (e: DaemonException) {
                    link.value = Link.Down(e.message ?: "daemon not reachable")
                    delay(2000)
                }
            }
        } finally {
            side.cancel(); beat.cancel()                             // nothing outlives the stream
        }
    }

    fun eventsCopy(): List<JSONObject> = synchronized(log) { ArrayList(log) }
}
