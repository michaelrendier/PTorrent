package com.ptolemy.ptorrent.logic

import java.net.URLDecoder
import java.net.URLEncoder

/** ``2026-12-12T10:11:12Z`` or epoch seconds as ``2026-12-12 10:11``. */
fun fmtTs(t: Any?): String {
    if (t == null || t == org.json.JSONObject.NULL || t.toString().isEmpty()) return ""
    if (t is Number) return java.text.SimpleDateFormat("yyyy-MM-dd HH:mm", java.util.Locale.US).format(java.util.Date((t.toDouble() * 1000).toLong()))
    return t.toString().replace('T', ' ').replace("Z", "").take(16)
}

/** The flag emoji of an ISO 3166-1 alpha-2 code, derived (regional-indicator letters), never stored. */
fun flagOf(code: String?): String =
    if (code != null && code.length == 2 && code.all { it in 'A'..'Z' }) code.map { String(Character.toChars(0x1F1E6 + (it - 'A'))) }.joinToString("") else ""

fun megabytes(n: Number?) = if (n == null) "" else "%.2f MB".format(n.toDouble() / 1e6)

fun enc(s: String): String = URLEncoder.encode(s, "UTF-8")

/** (code, state) from the address ORCID returned the browser to (query or fragment). */
fun parseOrcidReturn(text: String): Pair<String, String> {
    val t = text.trim()
    val i = t.indexOfAny(charArrayOf('?', '#'))
    val params = if (i >= 0) t.substring(i + 1) else ""
    val m = params.split('&', '#', '?').filter { '=' in it }.associate { it.substringBefore('=') to URLDecoder.decode(it.substringAfter('='), "UTF-8") }
    val code = m["code"].orEmpty()
    val state = m["state"].orEmpty()
    require(code.isNotEmpty() && state.isNotEmpty()) { "that address has no code and state in it: copy the whole address the browser shows after you approve" }
    return code to state
}

/** One entry per line (commas also split), blanks dropped, order kept. */
fun lines(text: String): List<String> = text.replace(',', '\n').lines().map { it.trim() }.filter { it.isNotEmpty() }.distinct()

/** The invite a QR code carries: ``<address>#enroll=<code>&daemon=<id>``. */
data class Invite(val base: String, val code: String, val daemon: String)

fun parseInvite(text: String): Invite {
    val t = text.trim()
    val h = t.indexOf("#enroll=")
    require(h > 0) { "that QR code is not a PTorrent invite" }
    val frag = t.substring(h + 1)
    val m = frag.split('&').filter { '=' in it }.associate { it.substringBefore('=') to it.substringAfter('=') }
    val code = m["enroll"].orEmpty()
    require(code.length in 8..64) { "that invite code is not valid" }
    var base = t.substring(0, h)
    val j = base.indexOf("/PTorrent")
    if (j > 0) base = base.substring(0, j)                  // the page address is <daemon>/PTorrent/…; the API is at the daemon's root
    return Invite(base.trimEnd('/'), code, m["daemon"].orEmpty())
}
