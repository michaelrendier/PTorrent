package com.ptolemy.ptorrent.ui

import android.os.Bundle
import android.view.View
import androidx.fragment.app.Fragment
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.net.Daemon
import com.ptolemy.ptorrent.net.DaemonException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.launch

/**
 * The base of every window. Its two rules are the app's graceful-stopping rules:
 *  - what FILLS a view runs in the view's own scope ([load], [collect]): the view goes away, the work is cancelled (the socket is disconnected), nothing calls back into it;
 *  - what the USER ASKED FOR runs on the app scope ([act]): it finishes even if the screen is gone, and answers as a message, never into a dead view.
 */
abstract class PFragment : Fragment() {
    open val title: String get() = ""
    val main: MainActivity get() = requireActivity() as MainActivity
    val daemon: Daemon get() = Repo.requireDaemon()

    override fun onResume() { super.onResume(); if (title.isNotEmpty()) main.setScreenTitle(title) }

    fun say(text: String, bad: Boolean = false) = Repo.say(text, bad)

    /** Collect a flow only while the view is on screen (STARTED); stops with it. */
    fun <T> collect(flow: Flow<T>, block: (T) -> Unit): Job = viewLifecycleOwner.lifecycleScope.launch {
        viewLifecycleOwner.repeatOnLifecycle(Lifecycle.State.STARTED) { flow.collect { block(it) } }
    }

    /** A read that fills this view. Errors are reported (in words), cancellation is silent. */
    fun load(onError: (String) -> Unit = { say(it, true) }, block: suspend () -> Unit): Job = viewLifecycleOwner.lifecycleScope.launch {
        try { block() } catch (e: CancellationException) { throw e } catch (e: DaemonException) { onError(e.message ?: "error") } catch (e: Exception) { onError("${e.javaClass.simpleName}: ${e.message}") }
    }

    fun act(label: String, okMsg: String = "", block: suspend (Daemon) -> Unit): Job = Repo.act(label, okMsg, block)

    fun onTop(view: View, block: () -> Unit) { view.post { if (isAdded && view.isAttachedToWindow) block() } }
}
