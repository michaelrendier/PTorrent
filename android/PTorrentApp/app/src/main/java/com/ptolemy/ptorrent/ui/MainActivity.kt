package com.ptolemy.ptorrent.ui

import android.os.Bundle
import android.view.MenuItem
import android.view.View
import android.widget.TextView
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AppCompatActivity
import androidx.drawerlayout.widget.DrawerLayout
import androidx.fragment.app.Fragment
import androidx.fragment.app.FragmentManager
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.google.android.material.appbar.MaterialToolbar
import com.google.android.material.navigation.NavigationView
import com.google.android.material.snackbar.Snackbar
import com.ptolemy.ptorrent.R
import com.ptolemy.ptorrent.data.Link
import com.ptolemy.ptorrent.data.Prefs
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.str
import com.ptolemy.ptorrent.windows.*
import kotlinx.coroutines.launch

/** The windows of the app, as in the web page's sidebar: each is a root card; a detail is pushed on top of it and Back returns. */
enum class Win(val menuId: Int, val title: String, val make: () -> Fragment) {
    JOBS(R.id.nav_jobs, "Jobs", { JobsFragment() }),
    SEEDING(R.id.nav_seeding, "Seeding", { SeedingFragment() }),
    PHONEBOOK(R.id.nav_phonebook, "Phonebook", { PhonebookFragment() }),
    CUSTODY(R.id.nav_custody, "Custody", { CustodyFragment() }),
    REQUESTS(R.id.nav_requests, "Requests", { RequestsFragment() }),
    FRIENDS(R.id.nav_friends, "Friends", { FriendsFragment() }),
    USERS(R.id.nav_users, "Users", { UsersFragment() }),
    PROFILE(R.id.nav_profile, "Profile", { ProfileFragment() }),
    EDITOR(R.id.nav_editor, "Create / edit", { EditorFragment() }),
    SETTINGS(R.id.nav_settings, "Settings", { SettingsFragment() }),
    LOG(R.id.nav_log, "Log", { LogFragment() }),
    HELP(R.id.nav_help, "Help", { HelpFragment() });
}

fun themeRes(name: String): Int = when (name) {
    "darker-blue" -> R.style.Theme_PTorrent_DarkerBlue; "darker-red" -> R.style.Theme_PTorrent_DarkerRed; "light" -> R.style.Theme_PTorrent_Light; else -> R.style.Theme_PTorrent_RedBlue
}

class MainActivity : AppCompatActivity() {
    lateinit var drawer: DrawerLayout
    lateinit var toolbar: MaterialToolbar
    private lateinit var nav: NavigationView
    var current: Win = Win.JOBS
        private set

    override fun onCreate(savedInstanceState: Bundle?) {
        setTheme(themeRes(Prefs.theme))
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        drawer = findViewById(R.id.drawer)
        toolbar = findViewById(R.id.toolbar)
        nav = findViewById(R.id.nav)
        drawer.setStatusBarBackgroundColor(colorOf(this, com.google.android.material.R.attr.colorSurface))     // Android 35 draws this behind the status bar, not the theme's statusBarColor
        toolbar.setNavigationOnClickListener { if (supportFragmentManager.backStackEntryCount > 0) onBackPressedDispatcher.onBackPressed() else drawer.open() }
        updateNavIcon()
        supportFragmentManager.addOnBackStackChangedListener { updateNavIcon() }
        nav.setNavigationItemSelectedListener { item -> Win.values().firstOrNull { it.menuId == item.itemId }?.let { showRoot(it); drawer.close(); true } ?: false }
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                when {
                    drawer.isOpen -> drawer.close()
                    supportFragmentManager.backStackEntryCount > 0 -> supportFragmentManager.popBackStack()
                    else -> { isEnabled = false; onBackPressedDispatcher.onBackPressed() }       // leaving the app: the daemon keeps running (it is not ours to stop)
                }
            }
        })
        if (savedInstanceState == null) {
            if (Prefs.configured) showRoot(Win.JOBS) else showConnect()
        }
        watch()
    }

    private fun watch() {
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                launch { Repo.messages.collect { m -> Snackbar.make(findViewById(R.id.content), m.text, if (m.bad) Snackbar.LENGTH_LONG else Snackbar.LENGTH_SHORT).show() } }
                launch {
                    Repo.link.collect { l ->
                        val t = when (l) { is Link.Ok -> "● ${l.base}"; is Link.Down -> "○ ${l.why}"; Link.Connecting -> "… connecting"; Link.Idle -> "not connected" }
                        nav.getHeaderView(0).findViewById<TextView>(R.id.nav_link).text = t
                    }
                }
                launch { Repo.presence.collect { p -> nav.getHeaderView(0).findViewById<TextView>(R.id.nav_presence).text = p.str("label") } }
                launch {
                    Repo.snapshot.collect { s ->
                        val running = s?.jobs?.count { it.running } ?: 0
                        nav.menu.findItem(R.id.nav_jobs).title = if (s == null) "Jobs" else "Jobs (${s.jobs.size}${if (running > 0) ", $running running" else ""})"
                    }
                }
            }
        }
    }

    override fun onUserInteraction() { super.onUserInteraction(); Repo.touch() }

    fun setScreenTitle(t: String) { toolbar.title = t }

    private fun updateNavIcon() {
        toolbar.setNavigationIcon(if (supportFragmentManager.backStackEntryCount > 0) R.drawable.ic_arrow_back else R.drawable.ic_menu)
        toolbar.setNavigationContentDescription(if (supportFragmentManager.backStackEntryCount > 0) "Back" else "Menu")
    }

    /** A sidebar window: a fresh stack starting at that window (the cards laid on the old one are closed). */
    fun showRoot(win: Win) {
        supportFragmentManager.popBackStack(null, FragmentManager.POP_BACK_STACK_INCLUSIVE)
        supportFragmentManager.beginTransaction().replace(R.id.content, win.make(), "root").commit()
        current = win
        nav.setCheckedItem(win.menuId)
        drawer.setDrawerLockMode(DrawerLayout.LOCK_MODE_UNLOCKED)
    }

    fun showConnect() {
        supportFragmentManager.popBackStack(null, FragmentManager.POP_BACK_STACK_INCLUSIVE)
        supportFragmentManager.beginTransaction().replace(R.id.content, ConnectFragment(), "root").commit()
        drawer.setDrawerLockMode(DrawerLayout.LOCK_MODE_LOCKED_CLOSED)
    }

    /** Lay a detail card on top of the current window: Back (the toolbar arrow, the system back) returns to what was under it. */
    fun push(f: Fragment) {
        supportFragmentManager.beginTransaction().replace(R.id.content, f).addToBackStack(null).commit()
    }

    fun depth(): Int = supportFragmentManager.backStackEntryCount
}
