package com.ptolemy.ptorrent.windows

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import androidx.core.os.bundleOf
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import androidx.viewpager2.widget.ViewPager2
import com.google.android.material.button.MaterialButton
import com.google.android.material.progressindicator.LinearProgressIndicator
import com.google.android.material.tabs.TabLayout
import com.google.android.material.tabs.TabLayoutMediator
import com.ptolemy.ptorrent.R
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.*
import org.json.JSONObject
import java.util.Locale

data class ItemRow(val idx: Long, val icon: String, val tag: String, val status: String, val via: String, val robots: String, val url: String, val detail: String)
data class TxRow(val block: Long, val type: String, val time: String, val actor: String, val obj: String, val note: String, val raw: String)

/**
 * One job as a card on top of the list: header (status, progress, the job's actions), then tabs as in LibreTorrent's details screen and the desktop face's inspector:
 * Overview, Items, Evaluation, Custody, Security. It stays live (the snapshot) and goes back by itself, saying so, if the job is removed.
 */
class JobDetailFragment : PFragment() {
    override val title get() = job?.name ?: "Job"
    val jobId get() = requireArguments().getString("id").orEmpty()
    var job: Job? = null
        private set
    private lateinit var status: TextView
    private lateinit var bar: LinearProgressIndicator
    private lateinit var ptext: TextView
    private lateinit var actionsRow: LinearLayout
    lateinit var pager: ViewPager2
        private set
    private lateinit var overview: TextView
    private lateinit var items: CardAdapter<ItemRow>
    private lateinit var itemsList: RecyclerView
    private lateinit var custody: CardAdapter<TxRow>
    private lateinit var custodyList: RecyclerView
    private lateinit var evalText: TextView
    private lateinit var evalLocal: MaterialButton
    private lateinit var evalSitu: MaterialButton
    private lateinit var secInfo: TextView
    private lateinit var decision: TextView
    private lateinit var country: Spinner
    private val codes = Locale.getISOCountries().sortedBy { Locale("", it).displayCountry }

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, state: Bundle?): View {
        val ctx = requireContext()
        val root = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }
        status = ctx.label("", com.google.android.material.R.style.TextAppearance_Material3_TitleMedium)
        bar = LinearProgressIndicator(ctx).apply { max = 1000 }
        ptext = ctx.label("", com.google.android.material.R.style.TextAppearance_Material3_BodySmall)
        actionsRow = LinearLayout(ctx).apply { orientation = LinearLayout.HORIZONTAL }
        val head = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL; setPadding(ctx.dp(12), ctx.dp(8), ctx.dp(12), 0) }
        head.addView(status); head.addView(bar, LinearLayout.LayoutParams(-1, -2).also { it.topMargin = ctx.dp(6) }); head.addView(ptext)
        head.addView(HorizontalScrollView(ctx).apply { isHorizontalScrollBarEnabled = false; addView(actionsRow) })
        root.addView(head)
        val tabs = TabLayout(ctx).apply { tabMode = TabLayout.MODE_SCROLLABLE }
        root.addView(tabs)
        pager = ViewPager2(ctx).apply { id = R.id.pager; offscreenPageLimit = 4 }
        root.addView(pager, LinearLayout.LayoutParams(-1, 0, 1f))                          // bounded: 0dp + weight
        // pages
        val ov = ScrollBox.create(ctx); overview = ctx.label("", selectable = true); ov.add(overview)
        items = CardAdapter({ it.idx }) { h, r -> h.title.text = "${r.icon} ${r.url}"; h.line1.text = "#${r.idx} · ${r.tag} · ${r.status} · ${r.via} · robots ${r.robots}"; if (r.detail.isNotEmpty()) { h.line2.visibility = View.VISIBLE; h.line2.text = r.detail } }
        itemsList = recycler(ctx, items)
        val ev = ScrollBox.create(ctx); evalText = ctx.label("", selectable = true)
        val er = LinearLayout(ctx).apply { orientation = LinearLayout.HORIZONTAL }
        evalLocal = ctx.button("Evaluate here (keeps the data)") { runEval("local") }; evalSitu = ctx.button("Evaluate in situ (discards each piece)") { runEval("in_situ") }
        er.addView(evalLocal); er.addView(evalSitu)
        ev.add(HorizontalScrollView(ctx).apply { addView(er) }); ev.add(evalText)
        custody = CardAdapter({ it.raw }) { h, r -> h.title.text = "Block ${r.block} · ${r.type}"; h.line1.text = "${r.time} · ${r.actor}"; h.line2.visibility = View.VISIBLE; h.line2.text = "${r.obj} ${r.note}".trim()
            h.card.setOnClickListener { main.push(InfoFragment.of("Block ${r.block} · ${r.type}", "<pre>${esc(JSONObject(r.raw).toString(2))}</pre>")) } }
        custodyList = recycler(ctx, custody)
        val sec = ScrollBox.create(ctx)
        secInfo = ctx.label("", selectable = true); decision = ctx.label("", selectable = true)
        country = Spinner(ctx).apply { adapter = ArrayAdapter(ctx, android.R.layout.simple_spinner_dropdown_item, listOf("— the recipient's country —") + codes.map { "${flagOf(it)}  ${Locale("", it).displayCountry}" }) }
        sec.add(ctx.label("Where can this go? Judged on both ends and the road between: where this machine is (Settings ▸ Jurisdiction) and where the recipient is.")); sec.add(country); sec.add(decision); sec.add(secInfo, 16)
        country.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(p: AdapterView<*>?, v: View?, pos: Int, id: Long) { if (pos > 0) checkJurisdiction(codes[pos - 1]) }
            override fun onNothingSelected(p: AdapterView<*>?) {}
        }
        val pages = listOf<View>(ov, itemsList, ev, custodyList, sec)
        val names = listOf("Overview", "Items", "Evaluation", "Custody", "Security")
        pager.adapter = object : RecyclerView.Adapter<RecyclerView.ViewHolder>() {
            override fun getItemCount() = pages.size
            override fun getItemViewType(position: Int) = position
            override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): RecyclerView.ViewHolder {
                val v = pages[viewType]; v.layoutParams = ViewGroup.LayoutParams(-1, -1)
                (v.parent as? ViewGroup)?.removeView(v)
                return object : RecyclerView.ViewHolder(v) {}
            }
            override fun onBindViewHolder(h: RecyclerView.ViewHolder, position: Int) {}
        }
        TabLayoutMediator(tabs, pager) { t, i -> t.text = names[i] }.attach()
        pager.registerOnPageChangeCallback(object : ViewPager2.OnPageChangeCallback() { override fun onPageSelected(position: Int) { loadTab(position) } })
        return root
    }

    private fun recycler(ctx: android.content.Context, a: RecyclerView.Adapter<*>) = ctx.recycler(a)

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        collect(Repo.snapshot) { s ->
            val j = s?.jobs?.firstOrNull { it.id == jobId }
            if (s != null && j == null) { say("“${job?.name ?: "the job"}” is no longer in the queue", true); parentFragmentManager.popBackStack(); return@collect }
            if (j != null && j != job) { job = j; draw() }
        }
        collect(Repo.downloads) { if (job != null) draw() }
    }

    fun draw() {
        val j = job ?: return
        val p = jobProgress(j)
        status.text = "${j.name}\n${j.status} · ${j.type}"
        bar.setProgressCompat((p.frac * 1000).toInt(), true)
        ptext.text = p.text
        main.setScreenTitle(j.name)
        actionsRow.removeAllViews()
        val ctx = requireContext()
        jobActions(j, JobOps.dl(j.id)).forEach { (label, on) ->
            actionsRow.addView(ctx.button(label) { JobOps.run(ctx, label, j) }.apply { isEnabled = on }, LinearLayout.LayoutParams(-2, -2).also { it.marginEnd = ctx.dp(8) })
        }
        val d = JobOps.dl(j.id)
        val files = d?.arr("files")?.objects().orEmpty().joinToString("  ") { "${if (it.bool("present")) "✓" else "✗"} ${it.str("name")}" }
        val fstate = when { d == null -> "–"; d.str("state") == "ok" -> "all there"; d.str("state") == "locked" -> "encrypted (locked)"; d.str("state") == "none" -> "none expected"; d.str("problem").isNotEmpty() -> "MISSING"; else -> "not downloaded yet" }
        overview.text = html(kvHtml(listOf("Name" to j.name, "Id" to j.id, "Type" to j.type, "Status" to j.status, "Colour" to j.color, "Files" to "$fstate  $files", "Saved in" to (d?.str("location") ?: "–"),
            "Progress" to p.text, "Error" to j.error.ifEmpty { "–" }, "Raw progress" to j.raw.obj("progress").toString())))
        secInfo.text = html(kvHtml(listOf("TLP" to j.tlp, "Level" to j.raw.obj("security").str("level"), "Classification" to j.raw.obj("security").str("classification"), "Embargo until" to j.raw.obj("security").str("embargo_until").ifEmpty { "–" })))
        country.isEnabled = j.artifact.isNotEmpty()
        if (!country.isEnabled) decision.text = "No seed yet: once this job has produced a seed, check here where it may be sent."
    }

    private fun loadTab(i: Int) {
        val j = job ?: return
        when (i) {
            1 -> load { items.submitList(Repo.requireDaemon().rpcArr("items", jsonOf("job_id" to j.id, "offset" to 0, "limit" to 100000)).objects().map {
                ItemRow(it.long("idx"), when (it.str("status")) { "OK", "OK_UNCHANGED" -> "✓"; "SKIPPED", "ERROR", "MALFORMED" -> "✗"; "ROBOTS_DENIED" -> "⊘"; "ACTIVE" -> "▶"; "DEFERRED" -> "…"; else -> "○" },
                    it.str("tag"), it.str("status"), it.str("resolved_via"), it.str("robots_state"), it.str("url"), it.str("detail")) }) }
            2 -> loadEval()
            3 -> load {
                val ce = Repo.requireDaemon().rpcObj("chain_export", jsonOf("fmt" to "native"))
                val txs = ce.arr("blocks").objects().flatMap { b -> b.arr("transactions").objects().map { t -> t.put("block", b.optLong("index")) } }.filter { it.toString().contains(j.id) || it.toString().contains(j.name) }
                custody.submitList(txs.map { TxRow(it.long("block"), it.str("type"), fmtTs(it.opt("timestamp")), it.str("actor"), it.str("object_hash").take(16), it.str("note"), it.toString()) })
            }
        }
    }

    private fun loadEval() {
        val j = job ?: return
        load {
            val st = Repo.requireDaemon().get("/api/evaluate_api?job=${enc(j.id)}")
            val sb = StringBuilder()
            val decl = st.arr("declared").objects()
            if (decl.isEmpty()) sb.append("<p>This .ptorrent declares no evaluation modules.</p>") else {
                sb.append("<h3>Evaluation modules</h3><p>Data: <b>${esc(st.str("data_state").ifEmpty { "not downloaded here" })}</b> ${esc(st.str("detail"))}</p>")
                sb.append(kvHtml(decl.map { it.str("name") to "${it.str("language")}, ${it.str("mode")} mode, sha256 ${it.str("sha256").take(16)}…" }))
                st.arr("runs").objects().takeLast(12).forEach { r -> sb.append("<br>${esc(r.str("engine"))} · ${esc(r.str("module"))} · <b>${esc(r.str("status"))}</b> · input ${esc(r.str("input_sha256").take(12))}…") }
            }
            j.raw.obj("progress").optJSONObject("tally")?.let { t -> sb.append("<h3>σ-face tally</h3>").append(kvHtml(t.keys().asSequence().map { it to t.opt(it) }.toList())) }
            evalText.text = html(sb.toString())
            val busy = st.long("running") > 0 || st.bool("running")
            evalLocal.isEnabled = st.bool("can_local") && !busy
            evalSitu.isEnabled = st.bool("can_in_situ") && !busy
        }
    }

    private fun runEval(which: String) {
        val j = job ?: return
        act("evaluate", "${if (which == "local") "local" else "in situ"} evaluation started") { it.post("/api/evaluate_api", jsonOf("job" to j.id, "which" to which)) }
    }

    private fun checkJurisdiction(code: String) {
        val j = job ?: return
        if (j.artifact.isEmpty()) return
        load { decision.text = html(decisionHtml(Repo.requireDaemon().rpcObj("jurisdiction_check", jsonOf("file_hash" to j.artifact, "to_country" to code)))) }
    }

    companion object { fun of(id: String) = JobDetailFragment().apply { arguments = bundleOf("id" to id) } }
}
