package com.ptolemy.ptorrent.windows

import android.content.Context
import android.view.View
import android.widget.CheckBox
import android.widget.LinearLayout
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.*
import org.json.JSONObject

data class EvRow(val seq: Long, val ts: String, val kind: String, val job: String, val payload: String, val raw: String)

/** Event log: everything the engine did, newest at the bottom, with follow-tail (pinned to the bottom while it grows; unpinned the position is the reader's). */
class LogFragment : CardListFragment<EvRow>() {
    override val title get() = "Log"
    override val emptyText get() = "No events yet."
    private lateinit var follow: CheckBox

    override fun key(t: EvRow) = t.seq
    override fun bind(h: CardHolder, t: EvRow) {
        h.title.text = "${t.seq} · ${t.kind}"
        h.line1.text = "${t.ts}${if (t.job.isNotEmpty()) " · ${t.job}" else ""}"
        h.line2.visibility = View.VISIBLE; h.line2.text = t.payload
        h.card.setOnClickListener { main.push(InfoFragment.of("Event ${t.seq} · ${t.kind}", "<pre>${esc(JSONObject(t.raw).toString(2))}</pre>")) }
    }

    override fun buildHeader(ctx: Context, box: LinearLayout) {
        follow = CheckBox(ctx).apply { text = "follow tail (live from /api/events)"; isChecked = true }
        box.addView(follow)
    }

    override fun started() { collect(Repo.logTick) { redraw() } }

    fun redraw() {
        val rows = Repo.eventsCopy().map { e -> EvRow(e.optLong("seq"), fmtTs(e.opt("ts")), e.str("kind"), e.str("job_id"), e.obj("payload").toString().take(300), e.toString()) }
        submit(rows) { if (follow.isChecked && rows.isNotEmpty()) recycler.scrollToPosition(rows.size - 1) }
    }
}
