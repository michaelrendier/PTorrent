package com.ptolemy.ptorrent.logic

import org.json.JSONObject

private val DECISION = mapOf("allow" to "ALLOW", "conditional" to "CONDITIONAL", "hold" to "HOLD", "refuse" to "REFUSE")

fun decisionLabel(d: JSONObject?): String = d?.let { DECISION[it.str("decision")] ?: it.str("decision") } ?: "–"

/** The jurisdiction decision in words, as the web page and the desktop face word it (rules are data; a refusal cannot be overridden; not legal advice). Returns HTML. */
fun decisionHtml(d: JSONObject?): String {
    if (d == null) return "<i>no decision</i>"
    fun ctry(c: String) = if (c.isEmpty()) "unknown" else "${flagOf(c)} $c"
    val e = { s: String -> android.text.TextUtils.htmlEncode(s) }
    val out = StringBuilder("<p><b>${e(decisionLabel(d))}</b> &nbsp; ${e(ctry(d.str("from")))} → ${e(ctry(d.str("to")))}")
    val classes = d.arr("classes").strings()
    if (classes.isNotEmpty()) out.append(" &nbsp; ${e(classes.joinToString(", "))}")
    if (d.bool("unreviewed")) out.append(" (rules not yet reviewed)")
    out.append("</p>")
    for (x in d.arr("reasons").objects()) {
        val cite = if (x.str("citation").isNotEmpty()) "<br><i>${e(x.str("citation"))}</i>" else ""
        val rev = if (x.str("status") == "reviewed") "" else " · unreviewed"
        out.append("<p><tt>${e(x.str("side"))} · ${e(x.str("rule"))} · ${e(x.str("effect").uppercase())}$rev</tt> ${e(x.str("text"))}$cite</p>")
    }
    val cond = d.arr("conditions").strings()
    if (cond.isNotEmpty()) out.append("<p><b>Conditions:</b> ${e(cond.joinToString("; "))}</p>")
    out.append("<p><i>rules pack ${e(d.str("pack_version"))}. A refusal cannot be overridden; a hold or condition needs a recorded acknowledgement. Not legal advice.</i></p>")
    return out.toString()
}
