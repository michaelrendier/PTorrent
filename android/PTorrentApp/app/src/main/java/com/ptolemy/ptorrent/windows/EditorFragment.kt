package com.ptolemy.ptorrent.windows

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.ArrayAdapter
import android.widget.CheckBox
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import androidx.viewpager2.widget.ViewPager2
import com.google.android.material.tabs.TabLayout
import com.google.android.material.tabs.TabLayoutMediator
import com.google.android.material.textfield.TextInputEditText
import com.ptolemy.ptorrent.R
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.*
import org.json.JSONArray
import org.json.JSONObject

data class LibRow(val kind: String, val ref: String, val label: String, val sub: String, val valid: Boolean)

/**
 * Create / edit a .ptorrent: the library, a form per part of the file, the Sanitize step, and a review that asks the CORE.
 * The core derives the security block (ptorrent_build), checks a document (preflight) and is the only judge of whether it can be saved (library_file).
 * Document logic: logic/PtDoc.kt (no Android; unit-tested). Every key of a loaded file that the form does not model is kept as it was.
 */
class EditorFragment : PFragment() {
    override val title get() = "Create / edit"
    private val f = HashMap<String, TextInputEditText>()
    private val hz = LinkedHashMap<String, CheckBox>()
    private val san = LinkedHashMap<String, CheckBox>()
    private lateinit var type: Spinner
    private lateinit var color: Spinner
    private lateinit var mode: Spinner
    private lateinit var listing: Spinner
    private lateinit var l3: CheckBox
    private lateinit var offensive: CheckBox
    private lateinit var keepSec: CheckBox
    private lateinit var check: TextView
    private lateinit var tabs: ViewPager2
    private lateinit var lib: CardAdapter<LibRow>
    private lateinit var libDir: TextView
    var rules: List<PtDoc.Rule> = emptyList()
        private set
    var state = PtDoc.State()
        private set
    var doc = JSONObject()
        private set
    var warnings = mutableListOf<String>()
        private set
    private var libName = ""

    private fun loadRules(): List<PtDoc.Rule> = requireContext().assets.open("sanitizers.json").bufferedReader().use { JSONArray(it.readText()) }.objects().map { r ->
        PtDoc.Rule(r.str("id"), r.str("name"), r.str("kind"), r.str("description"), r.arr("names").strings(), r.arr("regex").strings(), r.arr("actions").strings())
    }

    private fun spinner(items: List<String>) = Spinner(requireContext()).apply { adapter = ArrayAdapter(requireContext(), android.R.layout.simple_spinner_dropdown_item, items) }
    private fun fld(box: ScrollBox, key: String, hint: String, multi: Boolean = false) { val (l, e) = requireContext().input(hint, multiline = multi); f[key] = e; box.add(l, 4) }

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, savedInstanceState: Bundle?): View {
        val c = requireContext(); rules = loadRules()
        val root = LinearLayout(c).apply { orientation = LinearLayout.VERTICAL }
        val tl = TabLayout(c).apply { tabMode = TabLayout.MODE_SCROLLABLE }; root.addView(tl)
        tabs = ViewPager2(c).apply { id = R.id.pager; offscreenPageLimit = 8 }; root.addView(tabs, LinearLayout.LayoutParams(-1, 0, 1f))
        // Library
        lib = CardAdapter({ it.ref }) { h, r ->
            h.title.text = (if (r.valid) "✓ " else "✗ ") + r.label; h.line1.text = r.sub
            h.card.setOnClickListener { open(r) }
        }
        val libPage = LinearLayout(c).apply { orientation = LinearLayout.VERTICAL }
        libDir = c.note(""); libPage.addView(libDir, LinearLayout.LayoutParams(-1, -2).also { it.setMargins(c.dp(12), c.dp(8), c.dp(12), 0) })
        libPage.addView(c.buttonRow(c.button("New") { newDoc() }), LinearLayout.LayoutParams(-1, -2).also { it.setMargins(c.dp(12), 0, c.dp(12), 0) })
        libPage.addView(c.recycler(lib), LinearLayout.LayoutParams(-1, 0, 1f))
        // Basics
        val basics = ScrollBox.create(c)
        type = spinner(PtDoc.TYPES.map { "${it.key}: ${it.value}" }); basics.add(c.note("Type")); basics.add(type)
        fld(basics, "name", "Name"); fld(basics, "desc", "Description", true)
        color = spinner(PtDoc.COLORS); basics.add(c.note("Colour")); basics.add(color)
        fld(basics, "tags", "Primary tags (CAPS, comma-separated)"); fld(basics, "bin", "Bin (the core derives one when empty)"); fld(basics, "reqbin", "Requires bin")
        // Source
        val src = ScrollBox.create(c)
        fld(src, "seeds", "Seeds, one per line:  TAG url", true)
        mode = spinner(listOf("") + PtDoc.SOURCE_MODES); src.add(c.note("Source mode")); src.add(mode)
        for ((k, h) in listOf("endpoint" to "Endpoint", "format" to "Format", "url" to "URL", "valcol" to "Value column")) fld(src, k, h)
        fld(src, "query", "Query", true)
        for (k in listOf("type", "dimensions", "units", "native_format", "access")) fld(src, "dm_$k", "Data model: $k")
        for (k in listOf("dataset_url", "license", "citation", "maintainer", "size_records", "size_gb")) fld(src, "pb_$k", "Phonebook: $k")
        fld(src, "resolution", "Resolution ladder (declared_api, known_api, sitemap, feed, html)"); fld(src, "maxpages", "Max pages"); fld(src, "maxdepth", "Max depth"); fld(src, "delay", "Politeness delay (s)")
        // Evaluation
        val ev = ScrollBox.create(c)
        for ((k, h) in listOf("j_col" to "J column", "j_num_col" to "J numerator column", "j_den_col" to "J denominator column", "j_expr" to "J expression", "fn" to "Function", "prediction" to "Prediction", "methodology" to "Methodology", "max_rows" to "Max rows")) fld(ev, "ev_$k", h)
        fld(ev, "ev_modules", "Modules (JSON list)", true)
        // Security
        val sec = ScrollBox.create(c)
        sec.add(c.note("Does this data or its output… (none ticked: Level 0, TLP:CLEAR, no security block)"))
        PtDoc.HAZARDS.forEach { (k, v) -> sec.add(CheckBox(c).apply { text = v }.also { hz[k] = it }) }
        l3 = CheckBox(c).apply { text = "a competent attacker could build a working exploit from it (Level 3, dual-use, embargo, ORCID acknowledgement)" }; sec.add(l3)
        offensive = CheckBox(c).apply { text = "the poisonable set is an OFFENSIVE sample (unticked: defensive benchmark)"; isChecked = true }; sec.add(offensive)
        for ((k, h) in listOf("embargo" to "Embargo until (YYYY-MM-DD, required for level 3)", "contact" to "Contact ORCID", "cwe" to "CWE (CWE-79, CWE-89)", "cve" to "CVE id", "basis" to "Lawful basis")) fld(sec, "s_$k", h)
        keepSec = CheckBox(c).apply { text = "keep the security block this file already has (do not derive a new one)" }; sec.add(keepSec)
        // Sanitize
        val sz = ScrollBox.create(c)
        sz.add(c.note("Each expression you tick is written into the .ptorrent as name: regex. The engine does not apply them yet."))
        rules.forEach { r -> sz.add(CheckBox(c).apply { text = "${r.name} · ${r.kind}\n${r.description}" }.also { san[r.id] = it }) }
        fld(sz, "san_script", "Custom sanitization code (saved with the file; not run)", true)
        // Distribution
        val dist = ScrollBox.create(c)
        listing = spinner(listOf("off", "opt-in")); dist.add(c.note("Seed listing")); dist.add(listing)
        fld(dist, "trackers", "Trackers, comma-separated"); for (k in listOf("storage_gb", "min_free_storage_gb", "min_ram_gb")) fld(dist, "res_$k", "Resources: $k")
        // Review
        val rev = ScrollBox.create(c)
        check = c.label("", selectable = true); rev.add(check)
        rev.add(c.buttonRow(c.button("Apply JSON to the form") { applyJson() }, c.button("Check with the core") { checkCore() }, c.button("Save .ptorrent") { save(false) }, c.button("Save as…") { save(true) }, c.button("Add as a job (not started)") { addJob() }))
        val json = c.label("", selectable = true).apply { typeface = android.graphics.Typeface.MONOSPACE; textSize = 11f }; jsonView = json; rev.add(json, 8)
        val (jl, je) = c.input("Edit the JSON here, then Apply", multiline = true); f["json"] = je; rev.add(jl, 8)
        val pages = listOf<View>(libPage, basics, src, ev, sec, sz, dist, rev)
        val names = listOf("Library", "Basics", "Source", "Evaluation", "Security", "Sanitize", "Distribution", "Review")
        tabs.adapter = object : RecyclerView.Adapter<RecyclerView.ViewHolder>() {
            override fun getItemCount() = pages.size
            override fun getItemViewType(position: Int) = position
            override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): RecyclerView.ViewHolder { val v = pages[viewType]; v.layoutParams = ViewGroup.LayoutParams(-1, -1); (v.parent as? ViewGroup)?.removeView(v); return object : RecyclerView.ViewHolder(v) {} }
            override fun onBindViewHolder(h: RecyclerView.ViewHolder, position: Int) {}
        }
        TabLayoutMediator(tl, tabs) { t, i -> t.text = names[i] }.attach()
        tabs.registerOnPageChangeCallback(object : ViewPager2.OnPageChangeCallback() { override fun onPageSelected(position: Int) { if (position == 7) rebuild() } })
        return root
    }

    private lateinit var jsonView: TextView

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) { fill(PtDoc.State()); loadLibrary() }

    fun loadLibrary() = load {
        val r = Repo.requireDaemon().get("/api/library_list")
        libDir.text = r.str("directory")
        lib.submitList(r.arr("files").objects().map { LibRow("name", it.str("name"), it.str("name"), it.str("title"), it.bool("valid")) } + r.arr("jobs").objects().map { LibRow("job", it.str("id").ifEmpty { it.str("job") }, "job · ${it.str("name").ifEmpty { it.str("title") }}", "a job's file: saving writes a NEW file in the library", true) })
    }

    // ── form <-> state ──
    private fun t(k: String) = f[k]!!.text.toString()
    private fun sel(sp: Spinner, items: List<String>) = items.getOrElse(sp.selectedItemPosition) { items.first() }

    fun collect(): PtDoc.State {
        val s = PtDoc.State()
        s.type = PtDoc.TYPES.keys.toList()[type.selectedItemPosition]; s.name = t("name").trim(); s.description = t("desc"); s.color = PtDoc.COLORS[color.selectedItemPosition]
        s.tags = t("tags").replace('\n', ',').split(',').map { it.trim().uppercase() }.filter { it.isNotEmpty() }; s.bin = t("bin").trim(); s.requiresBin = t("reqbin").trim()
        s.seeds = PtDoc.parseSeeds(t("seeds"))
        s.source = JSONObject().put("mode", if (mode.selectedItemPosition == 0) "" else PtDoc.SOURCE_MODES[mode.selectedItemPosition - 1]).put("endpoint", t("endpoint").trim()).put("format", t("format").trim()).put("url", t("url").trim()).put("value_col", t("valcol").trim()).put("query", t("query").trim())
        state.source.let { old -> for (k in listOf("pagination", "total_known")) if (old.has(k)) s.source.put(k, old.get(k)) }
        s.dataModel = JSONObject().also { o -> for (k in listOf("type", "dimensions", "units", "native_format", "access")) o.put(k, t("dm_$k").trim()) }
        s.phonebook = JSONObject().also { o -> for (k in listOf("dataset_url", "license", "citation", "maintainer", "size_records", "size_gb")) o.put(k, num(t("pb_$k"))) }
        val crawl = JSONObject(state.crawl.toString())
        if (t("resolution").isNotBlank()) crawl.put("resolution", JSONArray(t("resolution").split(',').map { it.trim() }.filter { it.isNotEmpty() }))
        t("maxpages").toIntOrNull()?.let { crawl.optJSONObject("scope").let { sc -> (sc ?: JSONObject().also { crawl.put("scope", it) }).put("max_pages", it) } }
        t("maxdepth").toIntOrNull()?.let { crawl.optJSONObject("scope").let { sc -> (sc ?: JSONObject().also { crawl.put("scope", it) }).put("max_depth", it) } }
        if (t("delay").isNotBlank()) (crawl.optJSONObject("politeness") ?: JSONObject().also { crawl.put("politeness", it) }).put("default_delay_s", num(t("delay")))
        s.crawl = crawl
        s.evaluation = JSONObject().also { o -> for (k in listOf("j_col", "j_num_col", "j_den_col", "j_expr", "fn", "prediction", "methodology")) o.put(k, t("ev_$k").trim()); t("ev_max_rows").trim().toLongOrNull()?.let { o.put("max_rows", it) }
            val m = t("ev_modules").trim(); if (m.isNotEmpty()) try { o.put("modules", JSONArray(m)) } catch (_: Exception) { badModules = true } }
        s.hazards = hz.filter { it.value.isChecked }.keys.toList(); s.level3 = l3.isChecked; s.atlasOffensive = offensive.isChecked
        s.embargoUntil = t("s_embargo").trim(); s.contactOrcid = t("s_contact").trim(); s.cveId = t("s_cve").trim(); s.lawfulBasis = t("s_basis").trim(); s.cwe = t("s_cwe").split(',').map { it.trim() }.filter { it.isNotEmpty() }
        s.keepSecurity = keepSec.isChecked
        s.seedListing = sel(listing, listOf("off", "opt-in")); s.trackers = t("trackers").split(',').map { it.trim() }.filter { it.isNotEmpty() }
        s.resources = JSONObject().also { o -> for (k in listOf("storage_gb", "min_free_storage_gb", "min_ram_gb")) o.put(k, num(t("res_$k"))) }
        s.sanRules = rules.filter { san[it.id]!!.isChecked }.map { it.id }; s.sanExtra = state.sanExtra; s.sanScript = t("san_script")
        s.raw = state.raw
        return s
    }

    private var badModules = false
    private fun num(x: String): Any = x.trim().let { if (it.isEmpty()) "" else it.toLongOrNull() ?: it.toDoubleOrNull() ?: it }

    fun fill(s: PtDoc.State) {
        state = s
        type.setSelection(PtDoc.TYPES.keys.indexOf(s.type).coerceAtLeast(0)); f["name"]!!.setText(s.name); f["desc"]!!.setText(s.description); color.setSelection(PtDoc.COLORS.indexOf(s.color).coerceAtLeast(0))
        f["tags"]!!.setText(s.tags.joinToString(", ")); f["bin"]!!.setText(s.bin); f["reqbin"]!!.setText(s.requiresBin); f["seeds"]!!.setText(PtDoc.seedsText(s.seeds))
        mode.setSelection(PtDoc.SOURCE_MODES.indexOf(s.source.str("mode")) + 1)
        f["endpoint"]!!.setText(s.source.str("endpoint")); f["format"]!!.setText(s.source.str("format")); f["url"]!!.setText(s.source.str("url")); f["valcol"]!!.setText(s.source.str("value_col")); f["query"]!!.setText(s.source.str("query"))
        for (k in listOf("type", "dimensions", "units", "native_format", "access")) f["dm_$k"]!!.setText(s.dataModel.str(k))
        for (k in listOf("dataset_url", "license", "citation", "maintainer", "size_records", "size_gb")) f["pb_$k"]!!.setText(s.phonebook.str(k))
        f["resolution"]!!.setText(s.crawl.arr("resolution").strings().joinToString(", ")); f["maxpages"]!!.setText(s.crawl.obj("scope").str("max_pages")); f["maxdepth"]!!.setText(s.crawl.obj("scope").str("max_depth")); f["delay"]!!.setText(s.crawl.obj("politeness").str("default_delay_s"))
        for (k in listOf("j_col", "j_num_col", "j_den_col", "j_expr", "fn", "prediction", "methodology", "max_rows")) f["ev_$k"]!!.setText(s.evaluation.str(k))
        f["ev_modules"]!!.setText(if (s.evaluation.has("modules")) s.evaluation.getJSONArray("modules").toString(2) else "")
        hz.forEach { (k, cb) -> cb.isChecked = k in s.hazards }; l3.isChecked = s.level3; offensive.isChecked = s.atlasOffensive
        f["s_embargo"]!!.setText(s.embargoUntil); f["s_contact"]!!.setText(s.contactOrcid); f["s_cve"]!!.setText(s.cveId); f["s_basis"]!!.setText(s.lawfulBasis); f["s_cwe"]!!.setText(s.cwe.joinToString(", ")); keepSec.isChecked = s.keepSecurity
        listing.setSelection(if (s.seedListing == "opt-in") 1 else 0); f["trackers"]!!.setText(s.trackers.joinToString(", "))
        for (k in listOf("storage_gb", "min_free_storage_gb", "min_ram_gb")) f["res_$k"]!!.setText(s.resources.str(k))
        san.forEach { (id, cb) -> cb.isChecked = id in s.sanRules }; f["san_script"]!!.setText(s.sanScript)
    }

    // ── the document ──
    fun rebuild(then: ((JSONObject) -> Unit)? = null) {
        badModules = false
        val s = collect(); state = s
        fun finish(sec: JSONObject?, warns: List<String>) {
            warnings = warns.toMutableList()
            if (badModules) warnings.add("evaluation.modules is not valid JSON: it was left out")
            doc = PtDoc.build(s, rules, sec)
            if (doc.str("type") == "evaluation" && !doc.has("evaluation")) warnings.add("an evaluation declares no J method")
            if (view == null) return
            jsonView.text = doc.toString(2)
            showCheck()
            then?.invoke(doc)
        }
        val raw = s.raw
        when {
            s.keepSecurity && raw != null && raw.has("security") -> finish(JSONObject(raw.getJSONObject("security").toString()), emptyList())
            s.hazards.isNotEmpty() -> load(onError = { m -> finish(null, listOf("the core could not build the security block: $m")) }) {
                val r = Repo.requireDaemon().rpcObj("ptorrent_build", jsonOf("answers" to PtDoc.answersForCore(s)))
                finish(r.optJSONObject("ptorrent")?.optJSONObject("security"), r.arr("warnings").strings())
            }
            else -> finish(null, emptyList())
        }
    }

    fun showCheck(coreMsg: String = "") {
        val errs = if (doc.str("name").trim().isEmpty()) listOf("a name is required") else emptyList()
        var out = errs.joinToString("") { "<p>✗ ${esc(it)}</p>" } + warnings.joinToString("") { "<p>⚠ ${esc(it)}</p>" }
        if (errs.isEmpty() && warnings.isEmpty()) out = "<p>✓ nothing to flag</p>"
        if (view != null) check.text = html(out + (if (coreMsg.isNotEmpty()) "<p><b>${esc(coreMsg)}</b></p>" else "") + "<p><i>The core is the authority: press Check with the core.</i></p>")
    }

    fun applyJson() {
        val d = try { JSONObject(t("json").ifBlank { jsonView.text.toString() }) } catch (e: Exception) { say("the JSON does not parse: ${e.message}", true); return }
        fill(PtDoc.read(d, rules)); say("the form now shows this file")
    }

    fun checkCore() = rebuild { d ->
        load(onError = { m -> showCheck("✗ the core refuses it: $m") }) {
            val p = Repo.requireDaemon().rpcObj("preflight", jsonOf("ptorrent" to d))
            showCheck(if (p.bool("passed")) "✓ the core parses it and the pre-flight check passes on this device" else "The core parses it. Pre-flight on THIS device: " + p.arr("failures").objects().joinToString("; ") { "[${it.str("code").ifEmpty { it.str("name") }}] ${it.str("detail").ifEmpty { it.str("message") }}" })
        }
    }

    fun save(saveAs: Boolean) = rebuild { d ->
        val go = { name: String ->
            val n = if (name.endsWith(".ptorrent")) name else "$name.ptorrent"
            val exists = lib.currentList.any { it.kind == "name" && it.ref == n }
            val doSave = { Repo.act("save", "saved $n") { dm -> dm.post("/api/library_file", jsonOf("name" to n, "doc" to d, "overwrite" to exists)); libName = n; loadLibrary() } }
            if (exists && (saveAs || n != libName)) Dialogs.confirm(requireContext(), "Overwrite", "$n already exists. Overwrite it? (the previous version is kept in the history folder)") { doSave() } else doSave()
        }
        if (saveAs || libName.isEmpty()) Dialogs.prompt(requireContext(), "Save .ptorrent", "File name (ends in .ptorrent)", libName.ifEmpty { "${PtDoc.slug(d.str("name"))}.ptorrent" }) { if (it.isNotBlank()) go(it) } else go(libName)
    }

    fun addJob() = rebuild { d -> act("add", "added ${d.str("name")} (not started)") { it.rpc("add", jsonOf("ptorrent" to d, "start" to false)) } }

    fun newDoc() { libName = ""; fill(PtDoc.State()); tabs.currentItem = 1 }

    fun open(r: LibRow) = load {
        val x = Repo.requireDaemon().get("/api/library_file?${r.kind}=${enc(r.ref)}")
        libName = if (r.kind == "name") r.ref else ""
        fill(PtDoc.read(x.optJSONObject("doc") ?: x, rules))
        say("opened ${r.ref}" + if (r.kind == "name") "" else " (a job's file: saving writes a NEW file in the library)")
        tabs.currentItem = 1
    }
}
