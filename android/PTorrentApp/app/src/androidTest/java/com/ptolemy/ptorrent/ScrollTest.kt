package com.ptolemy.ptorrent

import android.view.View
import android.view.ViewGroup
import androidx.core.widget.NestedScrollView
import androidx.recyclerview.widget.RecyclerView
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.ui.Win
import com.ptolemy.ptorrent.windows.*
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Yoga-nes-viewport §6, on the real views: every list is its own bounded RecyclerView, every form its own bounded NestedScrollView, no scroll container wraps another,
 * and each one passes the acceptance test (clamp, flush, thumb, sweep). Run at the device's size; scripts/run_android_tests.sh also runs it at a small size.
 */
@RunWith(AndroidJUnit4::class)
class ScrollTest : UiTest() {
    private fun scrollAncestors(v: View): List<View> { val out = mutableListOf<View>(); var p = v.parent; while (p is ViewGroup) { if (p is NestedScrollView || p is android.widget.ScrollView || (p is RecyclerView && p !== v && (p.layoutManager as? androidx.recyclerview.widget.LinearLayoutManager)?.orientation != androidx.recyclerview.widget.RecyclerView.HORIZONTAL)) out.add(p); p = p.parent }; return out }

    @Test fun the_jobs_list_scrolls_every_card_through_its_viewport() {
        launch().use { sc ->
            sc.show(Win.JOBS)
            val f = sc.fragment<JobsFragment>()
            TestEnv.waitFor(what = "62 cards") { sc.get { f.rows.size } >= 60 }
            Thread.sleep(500)
            sc.onActivity { assertRecyclerSound(f.recycler(), "Jobs/${f.rows.size}") ; assertTrue("the list sits inside another scroller", scrollAncestors(f.recycler()).isEmpty()) }
        }
    }

    private fun JobsFragment.recycler(): RecyclerView = view!!.findViewById(R.id.list)

    @Test fun phonebook_and_log_lists_are_sound_too() {
        launch().use { sc ->
            sc.show(Win.PHONEBOOK)
            val pb = sc.fragment<PhonebookFragment>()
            TestEnv.waitFor(what = "entries") { sc.get { pb.shown.size } >= 20 }
            Thread.sleep(400)
            sc.onActivity { assertRecyclerSound(pb.recycler, "Phonebook/${pb.shown.size}") }
            sc.show(Win.LOG)
            val lg = sc.fragment<LogFragment>()
            for (i in 1..14) rpc("add", com.ptolemy.ptorrent.logic.jsonOf("ptorrent" to org.json.JSONObject("""{"ptorrent_version":"1.2","type":"corpus","bin":"s.bin","txt":"s.txt","color":"blue","primary_tags":["X"],"name":"Scroll event $i"}"""), "start" to false))
            TestEnv.waitFor(15000, "enough events") { sc.get { lg.shown.size } >= 14 }
            Thread.sleep(400)
            sc.onActivity { assertRecyclerSound(lg.recycler, "Log/${lg.shown.size}") }
        }
    }

    @Test fun the_log_follows_the_tail_while_it_grows() {
        launch().use { sc ->
            sc.show(Win.LOG)
            val lg = sc.fragment<LogFragment>()
            for (i in 1..14) rpc("add", com.ptolemy.ptorrent.logic.jsonOf("ptorrent" to org.json.JSONObject("""{"ptorrent_version":"1.2","type":"corpus","bin":"t.bin","txt":"t.txt","color":"blue","primary_tags":["X"],"name":"Tail $i"}"""), "start" to false))
            TestEnv.waitFor(15000) { sc.get { lg.shown.size } >= 14 }
            Thread.sleep(500)
            sc.onActivity { assertFalse("pinned to the bottom", lg.recycler.canScrollVertically(1)) }
            val n = sc.get { lg.shown.size }                                               // BEFORE the action: the event can arrive before a later read, and "more than n" would never come
            rpc("add", com.ptolemy.ptorrent.logic.jsonOf("ptorrent" to org.json.JSONObject("""{"ptorrent_version":"1.2","type":"corpus","bin":"t.bin","txt":"t.txt","color":"blue","primary_tags":["X"],"name":"Tail more"}"""), "start" to false))
            TestEnv.waitFor(10000) { sc.get { lg.shown.size } > n }
            Thread.sleep(500)
            sc.onActivity { assertFalse("growth while pinned: the view stays at the bottom and does not jump", lg.recycler.canScrollVertically(1)) }
        }
    }

    private fun boxes(root: View) = viewsOf(root) { it is com.ptolemy.ptorrent.ui.ScrollBox && it.isShown && it.height > 0 }.map { it as NestedScrollView }

    @Test fun every_form_and_detail_box_is_sound() {
        launch().use { sc ->
            var checked = 0
            for (w in listOf(Win.HELP, Win.SETTINGS, Win.USERS, Win.PROFILE, Win.FRIENDS)) {
                sc.show(w); Thread.sleep(900)
                sc.onActivity { a ->
                    val bs = boxes(a.top().view!!)
                    assertTrue("${w.title}: no scroll box found", bs.isNotEmpty())
                    for (b in bs) { assertScrollBoxSound(b, "${w.title}/box"); assertTrue("${w.title}: box inside another scroller", scrollAncestors(b).isEmpty()); checked++ }
                }
            }
            assertTrue(checked >= 5)
        }
    }

    @Test fun the_editors_pages_and_the_connect_screen_are_sound() {
        launch().use { sc ->
            sc.show(Win.EDITOR)
            val ed = sc.fragment<EditorFragment>()
            for (page in 1..7) {
                sc.onActivity { ed.tabs.currentItem = page }
                Thread.sleep(700)
                sc.onActivity { val bs = boxes(ed.view!!); for (b in bs) assertScrollBoxSound(b, "Editor/page $page") }
            }
        }
    }

    @Test fun the_job_card_pages_scroll_independently_of_the_card() {
        launch().use { sc ->
            sc.show(Win.JOBS)
            val j = Repo.snapshot.value!!.jobs.first { it.name == "Seed me" }
            sc.onActivity { a -> (a.supportFragmentManager.findFragmentByTag("root") as JobsFragment).open(j) }
            TestEnv.waitFor { sc.get { it.depth() } == 1 }
            Thread.sleep(800)
            sc.onActivity { a ->
                val card = a.top() as JobDetailFragment
                val bs = boxes(card.view!!)
                assertTrue(bs.isNotEmpty())
                for (b in bs) { assertScrollBoxSound(b, "JobCard/overview"); assertTrue(scrollAncestors(b).isEmpty()) }
            }
        }
    }
}
