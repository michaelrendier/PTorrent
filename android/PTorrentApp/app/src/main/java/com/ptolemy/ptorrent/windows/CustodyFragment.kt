package com.ptolemy.ptorrent.windows

import android.content.Context
import android.content.Intent
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.*
import org.json.JSONObject

/** Custody chain: the tamper-evident record. Verify, list every transaction (newest at the bottom), open one, export in four formats. */
class CustodyFragment : CardListFragment<TxRow>() {
    override val title get() = "Custody"
    override val emptyText get() = "Empty chain."
    private lateinit var head: TextView
    private var exportFmt = "native"

    private val saver = registerForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        if (uri == null) return@registerForActivityResult
        val fmt = exportFmt
        Repo.act("export", "exported the chain ($fmt)") { d ->
            val doc = d.rpcObj("chain_export", jsonOf("fmt" to fmt))
            requireContext().contentResolver.openOutputStream(uri)!!.use { it.write(doc.toString(2).toByteArray()) }
        }
    }

    override fun key(t: TxRow) = t.raw
    override fun bind(h: CardHolder, t: TxRow) {
        h.title.text = "Block ${t.block} · ${t.type}"
        h.line1.text = "${t.time} · ${t.actor}"
        if (t.obj.isNotEmpty() || t.note.isNotEmpty()) { h.line2.visibility = android.view.View.VISIBLE; h.line2.text = "${t.obj} ${t.note}".trim() }
        h.card.setOnClickListener { main.push(InfoFragment.of("Block ${t.block} · ${t.type}", "<pre>${esc(JSONObject(t.raw).toString(2))}</pre>")) }
    }

    override fun buildHeader(ctx: Context, box: LinearLayout) {
        head = ctx.label("Custody chain", com.google.android.material.R.style.TextAppearance_Material3_TitleMedium, selectable = true)
        box.addView(head)
        val row = LinearLayout(ctx).apply { orientation = LinearLayout.HORIZONTAL }
        listOf("native", "case", "stix", "aff4").forEach { f -> row.addView(ctx.button(f) { exportFmt = f; saver.launch("ptorrent_chain_$f.json") }) }
        box.addView(android.widget.HorizontalScrollView(ctx).apply { addView(row) })
    }

    override fun started() = load {
        val d = Repo.requireDaemon()
        val v = d.rpcObj("chain_verify")
        val ce = d.rpcObj("chain_export", jsonOf("fmt" to "native"))
        val txs = ce.arr("blocks").objects().flatMap { b -> b.arr("transactions").objects().map { t -> t.put("block", b.optLong("index")) } }
        head.text = "Custody chain · height ${v.long("height")} · ${if (v.bool("valid")) "✓ valid" else "✗ INVALID"}\ntip ${v.str("tip_hash")}\n${txs.size} transactions"
        submit(txs.map { TxRow(it.long("block"), it.str("type"), fmtTs(it.opt("timestamp")), it.str("actor"), it.str("object_hash").take(16), it.str("note"), it.toString()) }) {
            recycler.scrollToPosition(maxOf(0, txs.size - 1))                       // newest at the bottom: open pinned there
        }
    }.let { }
}
