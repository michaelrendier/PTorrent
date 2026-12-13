package com.ptolemy.ptorrent

import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.ptolemy.ptorrent.data.Link
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.jsonOf
import com.ptolemy.ptorrent.ui.Win
import com.ptolemy.ptorrent.windows.JobsFragment
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.json.JSONObject

/** Graceful stopping (Cody 2026-12-12): nothing keeps running for a view that is gone, nothing calls back into one, and a user's request still finishes. */
@RunWith(AndroidJUnit4::class)
class LifecycleTest : UiTest() {

    @Test fun pausing_the_stream_ends_it_for_real_and_resuming_brings_it_back() {
        launch().use { _ ->
            TestEnv.waitFor(10000, "the link") { Repo.link.value is Link.Ok }
            val t0 = System.nanoTime()
            runBlocking { Repo.pause() }                                                  // cancelAndJoin: returns only when the stream (and its socket) has really ended
            assertTrue("pause took ${(System.nanoTime() - t0) / 1_000_000} ms", (System.nanoTime() - t0) / 1_000_000 < 3000)
            assertTrue(Repo.link.value is Link.Idle)
            val live = Thread.getAllStackTraces().keys.count { it.name == "ptorrent-io" && it.state == Thread.State.RUNNABLE && it.stackTrace.any { s -> s.methodName.contains("read") || s.className.contains("SocketInputStream") } }
            assertEquals("a reader is still blocked on the socket after pause", 0, live)
            Repo.resume()
            TestEnv.waitFor(10000, "reconnected") { Repo.link.value is Link.Ok }
        }
    }

    @Test fun the_app_in_the_background_is_disconnected_and_comes_back_on_return() {
        launch().use { sc ->
            TestEnv.waitFor(10000) { Repo.link.value is Link.Ok }
            sc.moveToState(Lifecycle.State.CREATED)                                       // onStop: the process goes to the background
            TestEnv.waitFor(8000, "the stream stops in the background") { Repo.link.value is Link.Idle }
            sc.moveToState(Lifecycle.State.RESUMED)
            TestEnv.waitFor(10000, "the stream returns") { Repo.link.value is Link.Ok }
        }
    }

    @Test fun a_read_that_fills_a_view_is_cancelled_with_the_view() {
        launch().use { sc ->
            sc.show(Win.JOBS)
            val f = sc.fragment<JobsFragment>()
            var cancelled = false
            sc.onActivity { f.load { try { delay(60_000) } catch (e: CancellationException) { cancelled = true; throw e } } }
            sc.onActivity { it.showRoot(Win.CUSTODY) }                                    // the Jobs view is destroyed
            TestEnv.waitFor(5000, "the read was cancelled with its view") { cancelled }
        }
    }

    @Test fun what_the_user_asked_for_finishes_even_if_the_screen_is_gone_and_answers_as_a_message() {
        rpc("add", jsonOf("ptorrent" to JSONObject("""{"ptorrent_version":"1.2","type":"corpus","bin":"a.bin","txt":"a.txt","color":"blue","primary_tags":["X"],"name":"Act survives"}"""), "start" to false))
        launch().use { sc ->
            sc.show(Win.JOBS)
            TestEnv.waitFor { Repo.snapshot.value!!.jobs.any { it.name == "Act survives" } }
            val j = Repo.snapshot.value!!.jobs.first { it.name == "Act survives" }
            TestEnv.scripted().will("confirm", true)
            sc.onActivity { com.ptolemy.ptorrent.windows.JobOps.remove(it, j) }
            sc.onActivity { it.showRoot(Win.HELP) }                                       // leave the screen at once
            TestEnv.waitFor(10000, "the removal happened anyway") { Repo.snapshot.value!!.jobs.none { it.name == "Act survives" } }
            TestEnv.waitFor(5000, "its answer arrived as a message") { lastMessageContains("removed Act survives") }
        }
    }

    @Test fun opening_and_closing_cards_in_a_rush_does_not_crash_or_leak_work() {
        launch().use { sc ->
            sc.show(Win.JOBS)
            TestEnv.waitFor { Repo.snapshot.value!!.jobs.size >= 3 }
            val jobs = Repo.snapshot.value!!.jobs
            repeat(40) { i ->
                sc.onActivity { a -> (a.supportFragmentManager.findFragmentByTag("root") as JobsFragment).open(jobs[i % jobs.size]) }
                if (i % 3 == 0) Thread.sleep(20)
                sc.onActivity { a -> if (a.depth() > 0) a.onBackPressedDispatcher.onBackPressed() }
            }
            sc.onActivity { it.supportFragmentManager.executePendingTransactions() }
            TestEnv.waitFor(5000) { sc.get { it.depth() } == 0 }
            assertTrue("the stream must still be alive after the rush", Repo.link.value is Link.Ok)
        }
    }

    @Test fun rotating_keeps_the_stack_and_the_data() {
        launch().use { sc ->
            sc.show(Win.JOBS)
            TestEnv.waitFor { Repo.snapshot.value!!.jobs.isNotEmpty() }
            sc.onActivity { a -> (a.supportFragmentManager.findFragmentByTag("root") as JobsFragment).open(Repo.snapshot.value!!.jobs.first()) }
            TestEnv.waitFor { sc.get { it.depth() } == 1 }
            sc.recreate()
            TestEnv.waitFor(8000, "the card is back after recreation") { sc.get { it.depth() } == 1 }
            sc.onActivity { it.onBackPressedDispatcher.onBackPressed() }
            TestEnv.waitFor { sc.get { it.depth() } == 0 }
        }
    }

    @Test fun a_daemon_that_goes_away_is_reported_and_the_app_reconnects_when_it_returns() {
        launch().use { _ ->
            TestEnv.waitFor(10000) { Repo.link.value is Link.Ok }
            Repo.configure("http://10.0.2.2:1", TestEnv.token); Repo.pauseNow(); Repo.resume()
            TestEnv.waitFor(15000, "down is said in words") { (Repo.link.value as? Link.Down)?.why?.contains("not reachable") == true }
            Repo.pauseNow(); Repo.configure(TestEnv.base, TestEnv.token); Repo.resume()
            TestEnv.waitFor(15000, "back") { Repo.link.value is Link.Ok }
        }
    }
}
