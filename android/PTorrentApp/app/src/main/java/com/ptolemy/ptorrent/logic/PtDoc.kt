package com.ptolemy.ptorrent.logic

import org.json.JSONArray
import org.json.JSONObject

/**
 * The .ptorrent editor's document logic, no Android: a port of the desktop face's ptdoc.py (itself after the web editor).
 * The CORE is the authority: it derives the security block (ptorrent_build), checks a document (preflight) and decides whether it can be saved (library_file).
 * What is added here is the merge: any key in a loaded file that the form does not model is KEPT as it was (spec §0).
 */
object PtDoc {
    val TYPES = linkedMapOf(
        "corpus" to "A list of web pages to read and study into a bin (a checkpoint file).", "dataset" to "Structured data pulled from an API or archive.",
        "transfer" to "Carry on learning from an earlier bin (transfer-learning chain).", "evaluation" to "How to measure a dataset: your J-ratio and σ-face method, run where the data lives.",
        "phonebook" to "A catalogue entry that points to a dataset.")
    val COLORS = listOf("gold", "blue", "red", "green", "purple", "cyan", "orange", "silver")
    val SOURCE_MODES = listOf("rest", "tap_adql", "file_list", "zip", "stream", "s3_fits", "fits", "fits_table", "hdf5", "votable", "mrt", "github_repo")
    val HAZARDS = linkedMapOf(
        "crypto_exploitable" to "reveals exploitable structure in a deployed crypto system", "exploit_code" to "contains exploit code / malware / attack tooling",
        "credentials" to "contains credentials, keys, or breach data", "poisonable" to "poisonable training/eval set, or a known-poisoned / adversarial dataset",
        "side_channel" to "side-channel / HSM / hardware-attack measurements", "prepub_vuln" to "pre-publication vulnerability research")
    val SIGMA_TABLE = linkedMapOf("½" to "causality", "1" to "Yang-Mills", "2" to "gravity", "∞" to "BH interior")
    private val TOP = setOf("ptorrent_version", "type", "name", "description", "color", "bin", "requires_bin", "primary_tags", "source", "crawl", "distribution", "security", "resources", "evaluation", "phonebook", "data_model", "sanitize")
    private val MODELLED = mapOf(
        "source" to setOf("mode", "endpoint", "format", "query", "url", "value_col", "pagination", "total_known"), "data_model" to setOf("type", "dimensions", "units", "native_format", "access"),
        "evaluation" to setOf("methodology", "j_col", "j_num_col", "j_den_col", "j_expr", "j_expr_cols", "fn", "fn_params", "prediction", "J_ambient", "max_rows", "σ_table", "modules", "auto"),
        "phonebook" to setOf("dataset_url", "license", "citation", "maintainer", "size_records", "size_gb"), "distribution" to setOf("seed_listing", "trackers"))

    fun slug(text: String, n: Int = 48): String = text.lowercase().replace(Regex("[^a-z0-9]+"), "-").trim('-').take(n).ifEmpty { "untitled" }

    /** Drop empty text, null, NaN, empty lists and objects; keep false and 0. Returns null when nothing is left. */
    fun clean(v: Any?): Any? = when (v) {
        null, JSONObject.NULL -> null
        is String -> v.ifEmpty { null }
        is Double -> if (v.isNaN()) null else v
        is JSONArray -> JSONArray().also { a -> for (i in 0 until v.length()) clean(v.get(i))?.let { a.put(it) } }
        is JSONObject -> JSONObject().also { o -> for (k in v.keys()) clean(v.get(k))?.let { o.put(k, it) } }
        else -> v
    }.let { if (it is JSONArray && it.length() == 0) null else if (it is JSONObject && it.length() == 0) null else it }

    /** ``TAG url`` per line (or just a url) → [{tag, url}]. */
    fun parseSeeds(text: String): List<Pair<String, String>> = text.lines().map { it.trim() }.filter { it.isNotEmpty() }.map { l ->
        val parts = l.split(Regex("\\s+"), 2)
        if (parts.size == 1) "" to parts[0] else if (parts[0].startsWith("http")) "" to l else parts[0] to parts[1].trim()
    }

    fun seedsText(seeds: List<Pair<String, String>>) = seeds.joinToString("\n") { "${it.first} ${it.second}".trim() }

    /** The form state. Mutable and plain: the editor fills it from the widgets and [build] turns it into a document. */
    class State(
        var type: String = "corpus", var name: String = "", var description: String = "", var color: String = "gold", var tags: List<String> = emptyList(),
        var bin: String = "", var requiresBin: String = "", var seeds: List<Pair<String, String>> = emptyList(), var source: JSONObject = JSONObject(),
        var dataModel: JSONObject = JSONObject(), var evaluation: JSONObject = JSONObject(), var phonebook: JSONObject = JSONObject(), var hazards: List<String> = emptyList(),
        var level3: Boolean = false, var atlasOffensive: Boolean = true, var embargoUntil: String = "", var contactOrcid: String = "", var cwe: List<String> = emptyList(),
        var cveId: String = "", var lawfulBasis: String = "", var seedListing: String = "off", var trackers: List<String> = emptyList(), var resources: JSONObject = JSONObject(),
        var crawl: JSONObject = JSONObject(), var sanRules: List<String> = emptyList(), var sanExtra: Map<String, Pair<String, String>> = emptyMap(), var sanScript: String = "",
        var raw: JSONObject? = null, var keepSecurity: Boolean = false,
    )

    /** One catalogue sanitizer: id, name, the named expressions and their actions. */
    class Rule(val id: String, val name: String, val kind: String, val description: String, val names: List<String>, val regex: List<String>, val actions: List<String>)

    fun sanitizeBlock(s: State, rules: List<Rule>): JSONObject? {
        val regex = linkedMapOf<String, String>()
        val action = linkedMapOf<String, String>()
        for (r in rules) if (r.id in s.sanRules) r.regex.forEachIndexed { i, rx -> regex[r.names[i]] = rx; action[r.names[i]] = r.actions[i] }
        for ((n, x) in s.sanExtra) if (n !in regex) { regex[n] = x.first; if (x.second.isNotEmpty()) action[n] = x.second }
        val out = JSONObject()
        if (regex.isNotEmpty()) out.put("dialect", "python-re").put("regex", JSONObject(regex as Map<*, *>)).put("action", JSONObject(action as Map<*, *>))
        if (s.sanScript.isNotBlank()) out.put("script", s.sanScript)
        return if (out.length() == 0) null else out
    }

    fun build(s: State, rules: List<Rule> = emptyList(), security: JSONObject? = null): JSONObject {
        val name = s.name.trim()
        val doc = JSONObject().put("ptorrent_version", "1.2").put("type", s.type).put("name", name).put("description", s.description.trim()).put("color", s.color)
            .put("primary_tags", JSONArray(s.tags))
        if (s.type == "corpus" || s.type == "transfer") doc.put("bin", s.bin.trim().ifEmpty { "monad_${slug(name, 32)}.bin" })
        if (s.requiresBin.isNotBlank()) doc.put("requires_bin", s.requiresBin.trim())
        val crawl = JSONObject(s.crawl.toString())
        val seeds = s.seeds.filter { it.second.isNotBlank() }
        if (seeds.isNotEmpty()) crawl.put("seeds", JSONArray().also { a -> seeds.forEach { a.put(JSONObject().put("tag", it.first).put("url", it.second.trim())) } }) else crawl.remove("seeds")
        if (crawl.length() > 0) doc.put("crawl", crawl)
        (clean(s.source) as? JSONObject)?.let { doc.put("source", it) }
        (clean(s.dataModel) as? JSONObject)?.let { doc.put("data_model", it) }
        if (s.type == "evaluation") {
            val ev = (clean(s.evaluation) as? JSONObject) ?: JSONObject()
            ev.put("σ_table", JSONObject(SIGMA_TABLE as Map<*, *>))
            doc.put("evaluation", ev)
        }
        if (s.type == "phonebook") (clean(s.phonebook) as? JSONObject)?.let { doc.put("phonebook", it) }
        if (security != null) doc.put("security", security)
        if (s.type in setOf("corpus", "dataset", "transfer")) sanitizeBlock(s, rules)?.let { doc.put("sanitize", it) }
        var listing = s.seedListing.ifEmpty { "off" }
        if (doc.optJSONObject("security")?.optJSONObject("labels")?.optString("tlp", "CLEAR").let { it != null && it != "CLEAR" && it.isNotEmpty() }) listing = "off"
        doc.put("distribution", JSONObject().put("seed_listing", listing).put("trackers", JSONArray(s.trackers)))
        (clean(s.resources) as? JSONObject)?.let { doc.put("resources", it) }
        return retain(s.raw, doc)
    }

    /** Keys the form does not model survive from the file that was loaded. */
    fun retain(raw: JSONObject?, doc: JSONObject): JSONObject {
        if (raw == null) return doc
        for (k in raw.keys()) if (k !in TOP && !doc.has(k)) doc.put(k, raw.get(k))
        for ((blk, keys) in MODELLED) {
            val r = raw.optJSONObject(blk) ?: continue
            val d = doc.optJSONObject(blk) ?: continue
            for (k in r.keys()) if (k !in keys && !d.has(k)) d.put(k, r.get(k))
        }
        return doc
    }

    fun read(doc: JSONObject, rules: List<Rule> = emptyList()): State {
        val d = JSONObject(doc.toString())
        val ev = JSONObject(d.optJSONObject("evaluation")?.toString() ?: "{}").also { it.remove("σ_table") }
        val crawl = JSONObject(d.optJSONObject("crawl")?.toString() ?: "{}")
        val seeds = crawl.optJSONArray("seeds")?.objects()?.map { it.str("tag") to it.str("url") } ?: emptyList()
        crawl.remove("seeds")
        val dist = d.obj("distribution")
        val san = d.obj("sanitize")
        val regex = san.obj("regex")
        val ids = mutableListOf<String>()
        val used = mutableSetOf<String>()
        for (r in rules) if (r.names.isNotEmpty() && r.names.withIndex().all { (i, n) -> regex.optString(n, "\u0000") == r.regex[i] }) { ids += r.id; used += r.names }
        val extra = regex.keys().asSequence().filter { it !in used }.associateWith { regex.optString(it) to san.obj("action").optString(it) }
        return State(type = d.str("type", "corpus"), name = d.str("name"), description = d.str("description"), color = d.str("color", "gold"), tags = d.arr("primary_tags").strings(),
            bin = d.str("bin"), requiresBin = d.str("requires_bin"), seeds = seeds, source = d.obj("source"), dataModel = d.obj("data_model"), evaluation = ev, phonebook = d.obj("phonebook"),
            resources = d.obj("resources"), crawl = crawl, seedListing = dist.str("seed_listing", "off"), trackers = dist.arr("trackers").strings(), sanRules = ids, sanExtra = extra,
            sanScript = san.str("script"), raw = d, keepSecurity = d.has("security"))
    }

    /** What ``ptorrent_build`` (wizard.build) needs to derive the security block: the real file's pages and source too, so the core judges the real file, not a stub. */
    fun answersForCore(s: State): JSONObject {
        val a = JSONObject().put("type", s.type).put("name", s.name.ifEmpty { "untitled" }).put("color", s.color).put("description", s.description)
            .put("primary_tags", JSONArray(s.tags)).put("bin", s.bin).put("hazards", JSONArray(s.hazards)).put("atlas_offensive", s.atlasOffensive)
            .put("embargo_until", s.embargoUntil).put("contact_orcid", s.contactOrcid).put("lawful_basis", s.lawfulBasis)
        a.put("seeds", JSONArray().also { arr -> s.seeds.filter { it.second.isNotBlank() }.forEach { arr.put(JSONObject().put("tag", it.first).put("url", it.second)) } })
        (clean(s.source) as? JSONObject)?.let { a.put("source", it) }
        if (s.level3) a.put("level3_test", true)
        if (s.cwe.isNotEmpty()) a.put("cwe", JSONArray(s.cwe))
        if (s.cveId.isNotEmpty()) a.put("cve_id", s.cveId)
        if (s.type == "evaluation") a.put("evaluation", JSONObject(s.evaluation.toString()))
        return a
    }
}
