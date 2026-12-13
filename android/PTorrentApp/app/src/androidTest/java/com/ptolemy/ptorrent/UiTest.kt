package com.ptolemy.ptorrent

import androidx.fragment.app.Fragment
import androidx.test.core.app.ActivityScenario
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.ui.MainActivity
import com.ptolemy.ptorrent.ui.Win
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import org.junit.After
import org.junit.Assert.assertTrue
import org.junit.Before
import org.json.JSONObject

/** Base of the window tests: a configured app, scripted dialogs, a guard that fails the test on any uncaught exception, and a few helpers. */
abstract class UiTest {
    protected val messages = java.util.concurrent.CopyOnWriteArrayList<String>()
    private var collector: kotlinx.coroutines.Job? = null

    @Before fun baseSetup() {
        UncaughtGuard.install(); TestEnv.setup()
        collector = CoroutineScope(Dispatchers.Main.immediate).launch { Repo.messages.collect { messages.add((if (it.bad) "⚠ " else "") + it.text) } }
    }

    @After fun baseTeardown() {
        collector?.cancel(); Repo.pauseNow()
        assertTrue("an exception was thrown off the main thread: ${UncaughtGuard.errors.joinToString { it.toString() }}", UncaughtGuard.errors.isEmpty())
    }

    protected fun launch(): ActivityScenario<MainActivity> { val sc = ActivityScenario.launch(MainActivity::class.java); Repo.resume(); TestEnv.waitFor(15000, "the snapshot") { Repo.snapshot.value != null }; return sc }

    protected fun <T> ActivityScenario<MainActivity>.get(f: (MainActivity) -> T): T { var r: T? = null; onActivity { r = f(it) }; @Suppress("UNCHECKED_CAST") return r as T }

    protected fun ActivityScenario<MainActivity>.show(win: Win) { onActivity { it.showRoot(win) }; TestEnv.waitFor(what = "the ${win.title} window") { get { a -> a.toolbar.title.toString() } == win.title } }

    @Suppress("UNCHECKED_CAST")
    protected fun <T : Fragment> ActivityScenario<MainActivity>.fragment(): T = get { it.top() as T }

    protected fun ActivityScenario<MainActivity>.title() = get { it.toolbar.title.toString() }

    protected fun lastMessageContains(s: String) = messages.any { s in it }

    protected fun rpc(method: String, params: JSONObject = JSONObject()): Any? = kotlinx.coroutines.runBlocking { Repo.requireDaemon().rpc(method, params) }

    protected fun jobStatus(name: String): String = (rpc("snapshot") as JSONObject).getJSONArray("jobs").let { a -> (0 until a.length()).map { a.getJSONObject(it) }.first { it.getString("name") == name }.getString("status") }
}
