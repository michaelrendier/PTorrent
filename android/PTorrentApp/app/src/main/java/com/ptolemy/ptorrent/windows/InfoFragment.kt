package com.ptolemy.ptorrent.windows

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import androidx.core.os.bundleOf
import com.ptolemy.ptorrent.ui.*

/**
 * A card with information and buttons, laid on top of a window (an artifact, a phonebook entry, a request, a transaction, an event). Back returns.
 * The buttons' actions cannot live in the saved arguments, so they are held by token while the card exists; a card recreated after the process died shows its text without them.
 */
class InfoFragment : PFragment() {
    override val title get() = requireArguments().getString("title").orEmpty()
    private val token get() = requireArguments().getInt("token")

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, state: Bundle?): View {
        val ctx = requireContext()
        val box = ScrollBox.create(ctx)
        val acts = actions[token].orEmpty()
        if (acts.isNotEmpty()) {
            val row = LinearLayout(ctx).apply { orientation = LinearLayout.HORIZONTAL }
            acts.forEach { (label, fn) -> row.addView(ctx.button(label) { fn(this) }, LinearLayout.LayoutParams(-2, -2).also { it.marginEnd = ctx.dp(8) }) }
            box.add(HorizontalScrollView(ctx).apply { isHorizontalScrollBarEnabled = false; addView(row) })
        }
        box.add(ctx.label(html(requireArguments().getString("html").orEmpty()), selectable = true), 12)
        return box
    }

    override fun onDestroyView() { super.onDestroyView(); if (requireActivity().isFinishing || isRemoving) actions.remove(token) }

    companion object {
        private val actions = HashMap<Int, List<Pair<String, (InfoFragment) -> Unit>>>()
        private var next = 1
        fun of(title: String, html: String, acts: List<Pair<String, (InfoFragment) -> Unit>> = emptyList()): InfoFragment {
            val t = next++
            if (acts.isNotEmpty()) actions[t] = acts
            return InfoFragment().apply { arguments = bundleOf("title" to title, "html" to html, "token" to t) }
        }
    }
}
