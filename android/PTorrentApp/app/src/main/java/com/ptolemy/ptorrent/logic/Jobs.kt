package com.ptolemy.ptorrent.logic

import org.json.JSONObject

/** One job as the daemon's snapshot reports it. Equality is by value so a list diff redraws only what changed. */
data class Job(
    val id: String, val name: String, val type: String, val status: String, val error: String, val color: String,
    val progress: String, val tlp: String, val raw: JSONObject,
) {
    val artifact: String get() = raw.obj("progress").str("artifact")
    val running get() = status == "RUNNING" || status == "PREFLIGHT"
    val paused get() = status == "PAUSED"

    override fun equals(other: Any?) = other is Job && id == other.id && name == other.name && type == other.type && status == other.status && error == other.error &&
        progress == other.progress && tlp == other.tlp
    override fun hashCode() = id.hashCode() * 31 + status.hashCode()

    companion object {
        fun from(o: JSONObject) = Job(o.str("id"), o.str("name"), o.str("type"), o.str("status"), o.str("error"), o.str("color"),
            o.obj("progress").toString(), o.obj("security").str("tlp", "CLEAR").ifEmpty { "CLEAR" }, o)
    }
}

data class Progress(val frac: Double, val text: String)

/** The web page's `jobProgress`, rule for rule (site/js/app.js). */
fun jobProgress(j: Job): Progress {
    val p = j.raw.obj("progress")
    val items = p.optJSONObject("items")
    if (items != null) {
        var total = 0L
        for (k in items.keys()) total += items.optLong(k)
        val done = p.long("studied") + p.long("skipped")
        val note = if (p.str("seed_note").isNotEmpty()) "  · ${p.str("seed_note")}" else ""
        return Progress(if (total > 0) done.toDouble() / total else 0.0, "$done/$total  ✓${p.long("studied")}  ✗${p.long("skipped")}$note")
    }
    if (p.str("tap_phase").isNotEmpty() && !p.has("row_count") && j.status == "RUNNING") {
        val w = if (p.long("waited_s") > 0) " (${Math.round(p.long("waited_s") / 60.0)} min)" else ""
        return Progress(0.0, "waiting for the TAP service: ${p.str("tap_phase")}$w")
    }
    if (p.has("row_count") && !p.isNull("row_count")) return Progress(if (j.status == "DONE" || j.status == "SEEDING") 1.0 else 0.0, "${p.long("row_count")} rows")
    if (j.error.isNotEmpty()) return Progress(0.0, j.error.replace("PRE-FLIGHT FAILED:", "").trim().lines().first().trim())
    return Progress(if (j.status == "DONE" || j.status == "SEEDING") 1.0 else 0.0, if (j.status == "QUEUED") "Waiting…" else "")
}

fun sigmaHalf(j: Job): String {
    val t = j.raw.obj("progress").optJSONObject("tally") ?: return "–"
    val f = t.dbl("sigma_half_frac") ?: return "–"
    return "½ ${Math.round(f * 100)}%"
}

enum class Tint { RUN, DONE, MISSING, NONE }

/** Row colour: files missing (red) beats running (pink) beats finished (blue). [dl] is the job's downloads_status entry, if any. */
fun tintOf(j: Job, dl: JSONObject?): Tint = when {
    dl != null && dl.str("problem").isNotEmpty() && !dl.bool("ignored") && j.status != "RUNNING" -> Tint.MISSING
    j.status == "RUNNING" -> Tint.RUN
    j.status == "DONE" || j.status == "SEEDING" -> Tint.DONE
    else -> Tint.NONE
}

class JobFilter(val label: String, val statuses: Set<String>?) {
    fun matches(j: Job) = statuses == null || j.status in statuses
}

val JOB_FILTERS = listOf(
    JobFilter("All", null), JobFilter("Running", setOf("RUNNING", "PREFLIGHT")), JobFilter("Queued", setOf("QUEUED")), JobFilter("Paused", setOf("PAUSED")),
    JobFilter("Done", setOf("DONE")), JobFilter("Seeding", setOf("SEEDING")), JobFilter("Error", setOf("ERROR", "BLOCKED")),
)

/** Filter + search + type + TLP, in that order, as the web and desktop faces do. */
fun visibleJobs(jobs: List<Job>, filter: JobFilter, query: String = "", type: String = "", tlp: String = ""): List<Job> {
    val q = query.trim().lowercase()
    return jobs.filter { filter.matches(it) && (type.isEmpty() || it.type == type) && (tlp.isEmpty() || it.tlp == tlp) && (q.isEmpty() || q in it.name.lowercase()) }
}

/** What the job's menu offers, as (label, enabled). Order and rules are the desktop right-click menu's. */
fun jobActions(j: Job, files: JSONObject?): List<Pair<String, Boolean>> {
    val art = j.artifact.isNotEmpty()
    val fl = files?.arr("files")?.objects() ?: emptyList()
    val plain = fl.any { it.bool("present") }
    val locked = fl.any { it.bool("encrypted") }
    val seeding = j.status == "SEEDING"
    return listOf(
        "Start" to !j.running,
        (if (j.paused) "Resume" else "Pause") to (j.running || j.paused),
        "Stop" to (j.running || j.paused),
        (if (seeding) "Stop seeding" else "Seed") to (art && (seeding || j.status == "DONE")),
        "Encrypt seed" to plain,
        "Decrypt seed" to locked,
        "Move seed" to ((plain || locked) && !j.running),
        "Set location" to true,
        "Remove from queue" to true,
    )
}
