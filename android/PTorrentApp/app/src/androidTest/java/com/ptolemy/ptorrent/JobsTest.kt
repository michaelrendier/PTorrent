package com.ptolemy.ptorrent

import android.view.View
import androidx.recyclerview.widget.RecyclerView
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.ui.MainActivity
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class JobsTest {
    @Before fun setup() { TestEnv.setup() }
    @After fun done() { Repo.pauseNow() }

    private fun <T> ActivityScenario<MainActivity>.get(f: (MainActivity) -> T): T { var r: T? = null; onActivity { r = f(it) }; @Suppress("UNCHECKED_CAST") return r as T }

    @Test fun the_jobs_window_lists_the_daemons_jobs_as_cards() {
        ActivityScenario.launch(MainActivity::class.java).use { sc ->
            Repo.resume()
            TestEnv.waitFor(15000, "the snapshot") { Repo.snapshot.value != null }
            TestEnv.waitFor(what = "cards drawn") { sc.get { a -> a.findViewById<RecyclerView>(com.ptolemy.ptorrent.R.id.list)?.adapter?.itemCount ?: 0 } >= 3 }
            val names = Repo.snapshot.value!!.jobs.map { it.name }
            assertTrue(names.containsAll(listOf("Seed me", "Queued one")))
            assertEquals("Jobs", sc.get { it.toolbar.title.toString() })
            Thread.sleep(600); Shots.take("jobs")
        }
    }

    @Test fun tapping_a_card_opens_the_job_card_and_back_returns() {
        ActivityScenario.launch(MainActivity::class.java).use { sc ->
            Repo.resume()
            TestEnv.waitFor(15000, "cards") { sc.get { a -> a.findViewById<RecyclerView>(com.ptolemy.ptorrent.R.id.list)?.adapter?.itemCount ?: 0 } >= 3 }
            val first = Repo.snapshot.value!!.jobs.first { it.name == "Seed me" }
            sc.onActivity { a -> (a.supportFragmentManager.findFragmentByTag("root") as com.ptolemy.ptorrent.windows.JobsFragment).open(first) }
            TestEnv.waitFor(what = "the job card") { sc.get { it.depth() } == 1 && sc.get { it.toolbar.title.toString() } == "Seed me" }
            Thread.sleep(800); Shots.take("jobcard")
            sc.onActivity { it.onBackPressedDispatcher.onBackPressed() }
            TestEnv.waitFor(what = "back to the list") { sc.get { it.depth() } == 0 && sc.get { it.toolbar.title.toString() } == "Jobs" }
        }
    }
}
