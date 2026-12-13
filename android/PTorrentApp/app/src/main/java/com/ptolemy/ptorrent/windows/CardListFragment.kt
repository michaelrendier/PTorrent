package com.ptolemy.ptorrent.windows

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.ptolemy.ptorrent.ui.*

/**
 * A window that is a list of cards: an optional header (search, chips, buttons), then ONE RecyclerView in its own bounded box (0dp + weight), and an empty-state line.
 * Seeding, Phonebook, Custody, Requests and Log are this. Rows are data classes, so an unchanged row is not redrawn.
 */
abstract class CardListFragment<T : Any> : PFragment() {
    lateinit var recycler: RecyclerView
        protected set
    lateinit var adapter: CardAdapter<T>
        protected set
    lateinit var emptyView: TextView
        protected set
    protected lateinit var header: LinearLayout
    var shown: List<T> = emptyList()
        private set

    abstract fun key(t: T): Any
    abstract fun bind(h: CardHolder, t: T)
    open val emptyText: String get() = "Nothing here."
    open fun buildHeader(ctx: android.content.Context, box: LinearLayout) {}
    /** Called once the view exists: start collecting and loading. */
    abstract fun started()

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, state: Bundle?): View {
        val ctx = requireContext()
        val root = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }
        header = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL; setPadding(ctx.dp(8), ctx.dp(4), ctx.dp(8), ctx.dp(4)) }
        buildHeader(ctx, header)
        if (header.childCount > 0) root.addView(header, LinearLayout.LayoutParams(-1, -2))
        adapter = CardAdapter(::key, ::bind)
        recycler = ctx.recycler(adapter)
        val frame = FrameLayout(ctx)
        frame.addView(recycler, FrameLayout.LayoutParams(-1, -1))
        emptyView = TextView(ctx).apply { gravity = android.view.Gravity.CENTER; setPadding(ctx.dp(24), ctx.dp(24), ctx.dp(24), ctx.dp(24)); text = emptyText; visibility = View.GONE }
        frame.addView(emptyView, FrameLayout.LayoutParams(-1, -1))
        root.addView(frame, LinearLayout.LayoutParams(-1, 0, 1f))                          // bounded
        return root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) { started() }

    fun submit(list: List<T>, then: (() -> Unit)? = null) {
        if (view == null) return
        shown = list
        adapter.submitList(list, then)
        emptyView.visibility = if (list.isEmpty()) View.VISIBLE else View.GONE
    }
}
