package com.ptolemy.ptorrent.windows

import android.content.Context
import android.view.View
import android.widget.CheckBox
import android.widget.LinearLayout
import android.widget.TextView
import com.google.android.material.textfield.TextInputEditText
import com.google.android.material.textfield.TextInputLayout
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.*
import kotlinx.coroutines.Job as CoJob
import kotlinx.coroutines.delay
import org.json.JSONObject

data class EntryRow(val key: String, val name: String, val domain: String, val api: Boolean, val dump: Boolean, val size: String, val verified: String, val status: String, val tlp: String, val raw: String)

/** Phonebook: where datasets live (the Alexandrian library). Search, filter by API and dump, open an entry to verify it or vote. */
class PhonebookFragment : CardListFragment<EntryRow>() {
    override val title get() = "Phonebook"
    override val emptyText get() = "No entries match."
    private lateinit var query: TextInputEditText
    private lateinit var api: CheckBox
    private lateinit var dump: CheckBox
    private lateinit var info: TextView
    private var pending: CoJob? = null

    override fun key(t: EntryRow) = t.key
    override fun bind(h: CardHolder, t: EntryRow) {
        h.title.text = t.name
        h.line1.text = "${t.domain} · ${if (t.api) "API" else "no API"} · ${if (t.dump) "dump" else "no dump"} · ${t.tlp}"
        h.line2.visibility = View.VISIBLE
        h.line2.text = "verified ${t.verified} · ${t.status}${if (t.size != "–") " · ${t.size} GB" else ""}"
        h.card.setOnClickListener { open(t) }
    }

    override fun buildHeader(ctx: Context, box: LinearLayout) {
        query = TextInputEditText(ctx).apply { setSingleLine(); hint = "Search the phonebook…"; addTextChangedListener(object : android.text.TextWatcher {
            override fun afterTextChanged(s: android.text.Editable?) { debounce() }
            override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
        }) }
        box.addView(TextInputLayout(ctx).apply { boxBackgroundMode = TextInputLayout.BOX_BACKGROUND_OUTLINE; addView(query) })
        val row = LinearLayout(ctx).apply { orientation = LinearLayout.HORIZONTAL }
        api = CheckBox(ctx).apply { text = "has API"; setOnCheckedChangeListener { _, _ -> debounce() } }
        dump = CheckBox(ctx).apply { text = "has dump"; setOnCheckedChangeListener { _, _ -> debounce() } }
        row.addView(api); row.addView(dump); row.addView(ctx.button("Verify all") { Repo.act("verify", "verifying all") { it.rpc("phonebook_verify", jsonOf("key" to "all")) } })
        box.addView(row)
        info = ctx.label("", com.google.android.material.R.style.TextAppearance_Material3_BodySmall)
        box.addView(info)
    }

    override fun started() { search() }

    private fun debounce() { pending?.cancel(); pending = load { delay(250); search().join() } }

    fun search() = load {
        val d = Repo.requireDaemon()
        val p = jsonOf("q" to query.text.toString()); if (api.isChecked) p.put("api", true); if (dump.isChecked) p.put("dump", true)
        val rows = d.rpcArr("phonebook_search", p).objects()
        submit(rows.map { e ->
            EntryRow(e.str("key"), e.str("name"), e.arr("domain_tags").strings().joinToString(" "), e.optJSONObject("api")?.length()?.let { it > 0 } ?: false, e.optJSONArray("dumps")?.length()?.let { it > 0 } ?: false,
                if (e.has("size_gb") && !e.isNull("size_gb")) e.str("size_gb") else "–", e.str("last_verified").ifEmpty { "never" }, e.str("verify_status").ifEmpty { "–" }, e.str("tlp").ifEmpty { "CLEAR" }, e.toString())
        })
        val s = d.get("/api/phonebook_schedule")
        info.text = (if (s.bool("enabled")) "auto-verify every ${Math.round(s.long("interval_seconds") / 60.0)} min · ${s.long("due")} due · last pass ${s.str("last_run").ifEmpty { "not yet" }}" else "auto-verify is off") + " · ${rows.size} entr${if (rows.size == 1) "y" else "ies"}"
    }

    fun open(t: EntryRow) {
        val e = JSONObject(t.raw)
        val rows = e.keys().asSequence().sorted().map { it to e.opt(it) }.toList()
        main.push(InfoFragment.of(t.name, kvHtml(rows), listOf(
            "Verify now" to { Repo.act("verify", "verify requested") { it.rpc("phonebook_verify", jsonOf("key" to t.key)) } },
            "▲ vote" to { Repo.act("vote", "voted") { it.rpc("vote", jsonOf("target" to t.key, "value" to "up")) } },
            "▼ vote" to { f -> Dialogs.prompt(f.requireContext(), "Down vote", "Reason (required)") { r -> if (r.isNotBlank()) Repo.act("vote", "voted") { it.rpc("vote", jsonOf("target" to t.key, "value" to "down", "reason" to r)) } } })))
    }
}
