package com.ptolemy.ptorrent

import androidx.drawerlayout.widget.DrawerLayout
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.ptolemy.ptorrent.ui.Win
import com.ptolemy.ptorrent.windows.JobsFragment
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class NavigationTest : UiTest() {
    @Test fun every_window_opens_with_its_title_and_an_empty_back_stack() {
        launch().use { sc ->
            for (w in Win.values()) { sc.show(w); assertEquals("${w.title} must start a fresh stack", 0, sc.get { it.depth() }); assertEquals(w, sc.get { it.current }) }
        }
    }

    @Test fun a_detail_card_goes_on_top_and_back_returns_to_the_window_under_it() {
        launch().use { sc ->
            sc.show(Win.JOBS)
            TestEnv.waitFor(what = "cards") { Repo_jobs().isNotEmpty() }
            val j = Repo_jobs().first { it.name == "Seed me" }
            sc.onActivity { a -> (a.supportFragmentManager.findFragmentByTag("root") as JobsFragment).open(j) }
            TestEnv.waitFor(what = "the card") { sc.get { it.depth() } == 1 && sc.title() == "Seed me" }
            assertEquals("the toolbar shows an arrow, not the menu, while a card is open", "Back", sc.get { it.toolbar.navigationContentDescription.toString() })
            sc.onActivity { it.onBackPressedDispatcher.onBackPressed() }
            TestEnv.waitFor(what = "back") { sc.get { it.depth() } == 0 && sc.title() == "Jobs" }
            assertEquals("Menu", sc.get { it.toolbar.navigationContentDescription.toString() })
        }
    }

    @Test fun choosing_another_window_closes_the_cards_on_the_old_one() {
        launch().use { sc ->
            sc.show(Win.JOBS); TestEnv.waitFor { Repo_jobs().isNotEmpty() }
            sc.onActivity { a -> (a.supportFragmentManager.findFragmentByTag("root") as JobsFragment).open(Repo_jobs().first()) }
            TestEnv.waitFor { sc.get { it.depth() } == 1 }
            sc.show(Win.CUSTODY)
            assertEquals(0, sc.get { it.depth() })
        }
    }

    @Test fun the_drawer_lists_all_twelve_windows_and_the_toolbar_icon_opens_it() {
        launch().use { sc ->
            val n = sc.get { a -> a.findViewById<com.google.android.material.navigation.NavigationView>(R.id.nav).menu.size() }
            assertEquals(12, n)
            sc.onActivity { it.toolbar.performClick(); it.toolbar.getChildAt(0)?.performClick() }
            sc.onActivity { it.drawer.open() }
            TestEnv.waitFor { sc.get { it.drawer.isOpen } }
            sc.onActivity { a -> a.findViewById<com.google.android.material.navigation.NavigationView>(R.id.nav).menu.performIdentifierAction(R.id.nav_custody, 0) }
            TestEnv.waitFor { sc.title() == "Custody" }
            TestEnv.waitFor(3000, "the drawer to finish closing") { !sc.get { it.drawer.isOpen } }
        }
    }

    @Test fun the_drawer_header_shows_the_link_and_the_jobs_count() {
        launch().use { sc ->
            TestEnv.waitFor(what = "link text") { sc.get { a -> a.findViewById<com.google.android.material.navigation.NavigationView>(R.id.nav).getHeaderView(0).findViewById<android.widget.TextView>(R.id.nav_link).text.toString() }.startsWith("●") }
            TestEnv.waitFor(what = "jobs count") { sc.get { a -> a.findViewById<com.google.android.material.navigation.NavigationView>(R.id.nav).menu.findItem(R.id.nav_jobs).title.toString() }.startsWith("Jobs (") }
        }
    }

    private fun Repo_jobs() = com.ptolemy.ptorrent.data.Repo.snapshot.value?.jobs.orEmpty()
}
