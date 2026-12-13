package com.ptolemy.ptorrent.windows

import android.content.Context
import android.view.View
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.*
import org.json.JSONObject

data class ArtRow(val hash: String, val name: String, val kind: String, val size: String, val tlp: String, val retained: Boolean, val seeders: Long, val held: String, val raw: String)

/**
 * Seeding: the artifacts this device holds and who may see them. The core has artifact(hash) but no list of artifacts, so (as the web page's API-GAP note says) this window
 * finds only artifacts that a job's progress names. A seed held for responsible disclosure is released three ways (a CVE id, a rejection, or the public record).
 */
class SeedingFragment : CardListFragment<ArtRow>() {
    override val title get() = "Seeding"
    override val emptyText get() = "Nothing to seed yet: an artifact appears when a job produces one."
    private var known = emptySet<String>()

    override fun key(t: ArtRow) = t.hash
    override fun bind(h: CardHolder, t: ArtRow) {
        h.title.text = t.name
        h.line1.text = "${t.kind} · ${t.size} · ${t.tlp} · ${if (t.retained) "retained" else "not retained"} · ${t.seeders} seeders"
        if (t.held.isNotEmpty()) { h.line2.visibility = View.VISIBLE; h.line2.text = t.held }
        h.card.setOnClickListener { open(t) }
    }

    override fun started() {
        collect(Repo.snapshot) { s ->
            val hashes = s?.jobs.orEmpty().map { it.artifact }.filter { it.isNotEmpty() }.toSet()
            if (hashes != known) { known = hashes; reload(hashes) }
        }
    }

    fun reload(hashes: Set<String> = known) = load { 
        val d = Repo.requireDaemon()
        submit(hashes.sorted().mapNotNull { h -> try { d.rpcObj("artifact", jsonOf("file_hash" to h)) } catch (e: com.ptolemy.ptorrent.net.DaemonException) { null } }.map { a ->
            val ds = a.obj("disclosure")
            ArtRow(a.str("file_hash"), a.str("file_name"), a.str("kind"), megabytes(a.opt("size") as? Number), a.str("tlp"), a.bool("retained"), a.long("seeders"),
                if (ds.bool("held")) "HELD · ${ds.str("cve_id").ifEmpty { "no CVE id yet" }}" else if (ds.str("status") == "in_progress") "released · ${ds.str("match")}" else "", a.toString())
        })
    }

    fun open(t: ArtRow) {
        val a = JSONObject(t.raw)
        val held = a.obj("disclosure").bool("held")
        val acts: List<Pair<String, (InfoFragment) -> Unit>> = if (held) listOf("Release…" to { _ -> release(requireContext(), a) })
        else listOf(
            "Seed (off)" to { _ -> seed(a, "off") }, "Seed (anon)" to { _ -> seed(a, "anon") }, "Seed (identified)" to { _ -> seed(a, "identified") },
            "Unseed" to { _ -> Repo.act("unseed", "unseeded") { it.rpc("unseed", jsonOf("file_hash" to t.hash)) }; Unit })
        val rows = a.keys().asSequence().filter { it != "labels" }.map { it to a.opt(it) }.toList()
        main.push(InfoFragment.of(t.name, kvHtml(rows), acts))
    }

    private fun seed(a: JSONObject, mode: String) = Repo.act("seed", "seeding ($mode)") { it.rpc("seed", jsonOf("file_hash" to a.str("file_hash"), "list_mode" to mode)) }

    fun release(ctx: Context, a: JSONObject) {
        val cve = a.obj("disclosure").str("cve_id")
        Dialogs.choose(ctx, "Release this seed", "Held: a responsible disclosure is in progress${if (cve.isNotEmpty()) " ($cve)" else ""}. The request you are following is to wait until a CVE is assigned. There is no date.",
            listOf("A CVE ID was assigned…", "The request was rejected or refused…", "Check the public CVE record")) { i ->
            when (i) {
                0 -> Dialogs.prompt(ctx, "CVE ID", "CVE-2026-12345", cve) { id ->
                    val v = id.trim().uppercase(); if (v.isNotEmpty()) Repo.act("attest", "released on your attestation of $v") { it.rpc("disclosure_attest", jsonOf("file_hash" to a.str("file_hash"), "cve_id" to v)) }
                }
                1 -> Dialogs.confirm(ctx, "Rejected or refused", "Release this seed because the CVE request was REJECTED or REFUSED?\n\nThere is then nothing left to wait for. This is recorded on your word (not verified).") {
                    Dialogs.prompt(ctx, "Note", "A request or reference number, or a note (optional)") { note ->
                        Repo.act("release", "released: the request was rejected or refused") { it.rpc("disclosure_attest", jsonOf("file_hash" to a.str("file_hash"), "outcome" to "rejected", "note" to note.trim())) }
                    }
                }
                2 -> Repo.act("CVE check") { d ->
                    val r = d.rpcObj("disclosure_check", jsonOf("file_hash" to a.str("file_hash"), "name" to ""))
                    Repo.say((if (r.bool("released")) "Verified and released" else if (r.bool("held")) "Still held" else "Not verified (the release by attestation stands)") + ": " + r.str("reason"), !r.bool("released"))
                }
            }
        }
    }
}
