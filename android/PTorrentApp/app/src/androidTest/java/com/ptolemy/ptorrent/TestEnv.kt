package com.ptolemy.ptorrent

import android.content.Context
import android.view.ViewGroup
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import androidx.test.platform.app.InstrumentationRegistry
import com.ptolemy.ptorrent.data.Prefs
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.ui.DialogsImpl
import com.ptolemy.ptorrent.ui.Dialogs
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue

/** The test daemon (android/tools/test_daemon.py) is on the host; the emulator reaches the host's loopback at 10.0.2.2. */
object UncaughtGuard {
    val errors = java.util.concurrent.CopyOnWriteArrayList<Throwable>()
    private var old: Thread.UncaughtExceptionHandler? = null
    fun install() { errors.clear(); old = Thread.getDefaultUncaughtExceptionHandler(); Thread.setDefaultUncaughtExceptionHandler { t, e -> errors.add(e); old?.uncaughtException(t, e) } }
}

object TestEnv {
    private val args get() = InstrumentationRegistry.getArguments()
    val base: String get() = args.getString("daemon", "http://10.0.2.2:18801")
    val token: String get() = args.getString("token", "")
    val ctx: Context get() = InstrumentationRegistry.getInstrumentation().targetContext

    fun setup(theme: String = "red-blue") {
        Prefs.testing = true
        Prefs.init(ctx, plain = true)
        Prefs.base = base; Prefs.token = token; Prefs.theme = theme
        Repo.configure(base, token)
        Dialogs.impl = Scripted()
    }

    fun scripted(): Scripted = Dialogs.impl as Scripted

    fun waitFor(timeoutMs: Long = 10000, what: String = "condition", cond: () -> Boolean) {
        val end = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < end) { if (cond()) return; Thread.sleep(50) }
        throw AssertionError("timed out waiting for $what")
    }

    fun <T> rpc(method: String, params: org.json.JSONObject = org.json.JSONObject()): T = runBlocking { @Suppress("UNCHECKED_CAST") (Repo.requireDaemon().rpc(method, params) as T) }
}

/** Stands in for the real dialogs: answers are queued per kind; an unscripted question fails the test (nothing waits for a human). */
class Scripted : DialogsImpl {
    val asked = mutableListOf<String>()
    private val q = HashMap<String, ArrayDeque<Any?>>()
    fun will(kind: String, vararg answers: Any?) { q.getOrPut(kind) { ArrayDeque() }.addAll(answers) }
    private fun next(kind: String, what: String): Any? { asked.add("$kind: $what"); val d = q[kind]; if (d == null || d.isEmpty()) throw AssertionError("unscripted dialog: $kind: $what"); return d.removeFirst() }
    override fun confirm(ctx: Context, title: String, message: String, onYes: () -> Unit) { if (next("confirm", title) == true) onYes() }
    override fun message(ctx: Context, title: String, message: String) { next("message", title) }
    override fun prompt(ctx: Context, title: String, hint: String, initial: String, password: Boolean, multiline: Boolean, onText: (String) -> Unit) { (next("prompt", title) as String?)?.let(onText) }
    override fun choose(ctx: Context, title: String, message: String, items: List<String>, onPick: (Int) -> Unit) { (next("choose", title) as Int?)?.let(onPick) }
    @Suppress("UNCHECKED_CAST")
    override fun folder(ctx: Context, title: String, note: String, initial: String, onOk: (String, Boolean) -> Unit) { (next("folder", title) as Pair<String, Boolean>?)?.let { onOk(it.first, it.second) } }
    @Suppress("UNCHECKED_CAST")
    override fun crypt(ctx: Context, encrypt: Boolean, name: String, count: Int, onOk: (String, Boolean) -> Unit) { (next("crypt", name) as Pair<String, Boolean>?)?.let { onOk(it.first, it.second) } }
}

/**
 * The Yoga-nes-viewport acceptance test, for a RecyclerView, on the REAL view (Viewport model: ch × vh × oy; clamp, flush, thumb, sweep).
 * The list must be its own bounded scroll container with a smooth scrollbar: that is what makes the thumb a pure function of the offset.
 */
fun assertRecyclerSound(rv: RecyclerView, label: String) {
    val tag = "[$label] "
    val lm = rv.layoutManager as LinearLayoutManager
    val n = rv.adapter!!.itemCount
    val vh = rv.height - rv.paddingTop - rv.paddingBottom
    assertTrue(tag + "the list has no height: it is not bounded (0dp + weight), so it never scrolls", rv.height > 0)
    assertTrue(tag + "the scrollbar is not enabled", rv.isVerticalScrollBarEnabled)
    // CLAMP
    rv.scrollBy(0, -10_000_000)
    assertTrue(tag + "under-clamp: still able to scroll up at the top", !rv.canScrollVertically(-1))
    fun top(v: android.view.View) = v.top - (v.layoutParams as ViewGroup.MarginLayoutParams).topMargin          // an item's own gutter is not a gap
    fun bottom(v: android.view.View) = v.bottom + (v.layoutParams as ViewGroup.MarginLayoutParams).bottomMargin
    assertEquals(tag + "top not flush: first item (less its own margin) must start at the padding", rv.paddingTop, top(lm.findViewByPosition(0)!!))
    assertEquals(tag + "thumb stuck: offset must be 0 at the top", 0, rv.computeVerticalScrollOffset())
    val scrolls = rv.canScrollVertically(1)
    rv.scrollBy(0, 10_000_000)
    assertTrue(tag + "over-clamp: still able to scroll down at the bottom", !rv.canScrollVertically(1))
    if (!scrolls) { assertEquals(tag + "a short list must not scroll", 0, rv.computeVerticalScrollOffset()); return }
    // FLUSH (the last item's far edge sits on the far edge of the padded viewport: not clipped, no gap under it)
    val last = lm.findViewByPosition(n - 1)
    assertTrue(tag + "bottom: the last item is not on screen after move-to-bottom", last != null)
    assertEquals(tag + "bottom not flush: last item's far edge (plus its own margin) vs the viewport's", rv.height - rv.paddingBottom, bottom(last!!))
    // THUMB (range, extent and offset are what the framework draws the thumb from)
    val range = rv.computeVerticalScrollRange(); val extent = rv.computeVerticalScrollExtent(); val off = rv.computeVerticalScrollOffset()
    assertTrue(tag + "thumb range ($range) is not larger than its extent ($extent)", range > extent)
    assertTrue(tag + "thumb not at the bottom: offset $off + extent $extent vs range $range", Math.abs(off + extent - range) <= last.height + 2)
    // SWEEP
    rv.scrollBy(0, -10_000_000)
    val seen = sortedSetOf<Int>()
    var guard = 0
    while (true) {
        for (p in lm.findFirstVisibleItemPosition()..lm.findLastVisibleItemPosition()) seen.add(p)
        if (!rv.canScrollVertically(1)) break
        val before = rv.computeVerticalScrollOffset()
        rv.scrollBy(0, vh - 8)                                          // one page less a little overlap
        assertTrue(tag + "page down made no progress", rv.computeVerticalScrollOffset() > before || !rv.canScrollVertically(1))
        assertTrue(tag + "sweep did not terminate", ++guard < n + 5)
    }
    for (p in lm.findFirstVisibleItemPosition()..lm.findLastVisibleItemPosition()) seen.add(p)
    val missed = (0 until n).filter { it !in seen }
    assertTrue(tag + "sweep missed items $missed (the page delta skips part of the content)", missed.isEmpty())
    rv.scrollBy(0, -10_000_000)
}

/** A screenshot of what the user would see, taken by the shell into /data/local/tmp (it survives the test app's uninstall); pull it with adb (test evidence for the look of each window). */
object Shots {
    fun take(name: String) {
        val dev = androidx.test.uiautomator.UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
        dev.executeShellCommand("screencap -p /data/local/tmp/ptq-$name.png")
    }
}


/** Scroll accuracy of a NestedScrollView (a window's form/detail box), on the real view: the same clamp / flush / thumb / sweep checks, in pixels. */
fun assertScrollBoxSound(sb: androidx.core.widget.NestedScrollView, label: String) {
    val tag = "[$label] "
    val vh = sb.height; val ch = sb.getChildAt(0).height
    assertTrue(tag + "no height: it is not bounded (0dp + weight), so it can never scroll", vh > 0)
    assertTrue(tag + "scrollbar not enabled", sb.isVerticalScrollBarEnabled)
    val maxOy = Math.max(0, ch - vh)
    sb.scrollTo(0, -10_000_000); assertEquals(tag + "under-clamp", 0, sb.scrollY)
    sb.scrollTo(0, 10_000_000); assertEquals(tag + "over-clamp / max_oy must be max(0, ch - vh) with ch=$ch vh=$vh", maxOy, sb.scrollY)
    if (ch <= vh) return
    assertEquals(tag + "bottom not flush: content's far edge vs the viewport's", vh, sb.getChildAt(0).bottom - sb.scrollY)
    val range = sb.computeVerticalScrollRange(); val extent = sb.computeVerticalScrollExtent(); val off = sb.computeVerticalScrollOffset()
    assertEquals(tag + "thumb range", ch, range); assertEquals(tag + "thumb extent", vh, extent); assertEquals(tag + "thumb offset follows the scroll", sb.scrollY, off)
    sb.scrollTo(0, 0)
    var covered = 0; var guard = 0
    while (true) {
        covered = Math.max(covered, sb.scrollY + vh)
        if (sb.scrollY >= maxOy) break
        val before = sb.scrollY; sb.scrollTo(0, before + vh - 8)
        assertTrue(tag + "page down overshoot", sb.scrollY <= maxOy); assertTrue(tag + "page down made no progress", sb.scrollY > before); assertTrue(tag + "sweep did not terminate", ++guard < ch)
        assertTrue(tag + "the sweep leaves a gap between pages", sb.scrollY <= before + vh)
    }
    assertTrue(tag + "the sweep did not reach the end of the content", covered >= ch)
    sb.scrollTo(0, 0)
}

fun androidx.fragment.app.FragmentActivity.top(): androidx.fragment.app.Fragment = supportFragmentManager.findFragmentById(com.ptolemy.ptorrent.R.id.content)!!

fun viewsOf(root: android.view.View, pred: (android.view.View) -> Boolean): List<android.view.View> {
    val out = mutableListOf<android.view.View>(); fun walk(v: android.view.View) { if (pred(v)) out.add(v); if (v is android.view.ViewGroup) for (i in 0 until v.childCount) walk(v.getChildAt(i)) }; walk(root); return out
}

fun android.view.View.clickText(text: String): Boolean = viewsOf(this) { it is com.google.android.material.button.MaterialButton && it.text.toString() == text }.firstOrNull()?.let { it.performClick() } ?: false
