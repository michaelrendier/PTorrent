package com.ptolemy.ptorrent.windows

import android.content.Context
import android.view.View
import android.widget.LinearLayout
import com.google.android.material.chip.Chip
import com.google.android.material.chip.ChipGroup
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.*
import org.json.JSONObject

data class ReqRow(val id: String, val state: String, val target: String, val who: String, val country: String, val decision: String, val message: String, val raw: String)

/** Access requests: who may have restricted data. request → clarify ↔ respond → grant / deny, with the jurisdiction decision beside each. */
class RequestsFragment : CardListFragment<ReqRow>() {
    override val title get() = "Requests"
    override val emptyText get() = "No ${dir} requests."
    private var dir = "incoming"

    override fun key(t: ReqRow) = t.id
    override fun bind(h: CardHolder, t: ReqRow) {
        h.title.text = "Request ${t.id} · ${t.state}"
        h.line1.text = "${t.who.ifEmpty { "–" }} · ${t.country} · ${t.decision} · ${t.target}"
        if (t.message.isNotEmpty()) { h.line2.visibility = View.VISIBLE; h.line2.text = t.message }
        h.card.setOnClickListener { open(t) }
    }

    override fun buildHeader(ctx: Context, box: LinearLayout) {
        box.addView(ctx.label("Access requests: a grant delivers its secret only to the caller over this live transport; the chain records sha256(secret).", com.google.android.material.R.style.TextAppearance_Material3_BodySmall))
        val g = ChipGroup(ctx).apply { isSingleSelection = true; isSelectionRequired = true }
        listOf("incoming", "outgoing").forEach { d -> g.addView(Chip(ctx).apply { text = d; isCheckable = true; isChecked = d == dir; id = View.generateViewId(); setOnClickListener { dir = d; emptyView.text = emptyText; reload() } }) }
        box.addView(g)
    }

    override fun started() { reload() }

    fun reload() = load {
        val rows = Repo.requireDaemon().rpcArr("requests", jsonOf("direction" to dir)).objects()
        submit(rows.map { r ->
            val j = r.optJSONObject("jurisdiction"); val c = r.str("requester_country")
            ReqRow(r.str("id").ifEmpty { r.str("request_id") }, r.str("state"), r.str("target").take(16), r.str("requester_orcid").ifEmpty { r.str("owner_orcid") }, if (c.isEmpty()) "–" else "${flagOf(c)} $c",
                decisionLabel(j), r.str("message").ifEmpty { r.arr("thread").objects().firstOrNull()?.str("text").orEmpty() }, r.toString())
        })
    }

    fun open(t: ReqRow) {
        val r = JSONObject(t.raw); val d = r.optJSONObject("jurisdiction")
        val openIn = dir == "incoming" && (t.state == "OPEN" || t.state == "CLARIFY")
        val acts = mutableListOf<Pair<String, (InfoFragment) -> Unit>>()
        if (openIn && d != null && d.bool("needs_ack")) acts += "Acknowledge…" to { f ->
            val pre = (if (d.arr("conditions").length() > 0) "Conditions: ${d.arr("conditions").strings().joinToString("; ")}\nWrite “conditions met” and what you did.\n\n" else "") + "Your note for the record (it goes on the custody chain as a hash):"
            Dialogs.prompt(f.requireContext(), "Acknowledge", pre, multiline = true) { n -> Repo.act("acknowledge", "acknowledged and recorded") { it.rpc("jurisdiction_ack", jsonOf("request_id" to t.id, "note" to n)) } }
        }
        if (openIn && (d == null || d.bool("can_grant"))) acts += "Grant…" to { f ->
            Dialogs.prompt(f.requireContext(), "Grant", "The key or secret to deliver to the requester (passed personally)", password = true) { s -> if (s.isNotEmpty()) Repo.act("grant", "granted") { it.rpc("grant_access", jsonOf("request_id" to t.id, "secret" to s)) } }
        }
        if (openIn) acts += "Deny…" to { f ->
            Dialogs.prompt(f.requireContext(), "Deny", "Reason") { why -> Repo.act("deny", "denied") { it.rpc("deny_access", jsonOf("request_id" to t.id, "reason" to why)) } }
        }
        val c = r.str("requester_country")
        main.push(InfoFragment.of("Request ${t.id}", "<b>Request ${esc(t.id)}</b> · ${esc(t.state)} · from ${esc(r.str("requester_orcid"))} · recipient country ${if (c.isEmpty()) "not stated" else "${flagOf(c)} $c"}" + decisionHtml(d), acts))
    }
}
