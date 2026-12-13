package com.ptolemy.ptorrent.windows

import android.content.Context
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.Job
import com.ptolemy.ptorrent.logic.arr
import com.ptolemy.ptorrent.logic.bool
import com.ptolemy.ptorrent.logic.enc
import com.ptolemy.ptorrent.logic.jsonOf
import com.ptolemy.ptorrent.logic.objects
import com.ptolemy.ptorrent.logic.str
import com.ptolemy.ptorrent.ui.Dialogs
import kotlinx.coroutines.delay
import org.json.JSONObject

/**
 * What a job's menu does, shared by the list card, its long-press menu and the job's own card. Every action goes through [Repo.act] (the app scope): it finishes even
 * if the screen that asked has gone, and answers as a message, never into a dead view. The questions are the web page's and the desktop face's.
 */
object JobOps {
    fun dl(id: String): JSONObject? = Repo.downloads.value.optJSONObject("jobs")?.optJSONObject(id)

    private fun filesText(d: JSONObject?): String {
        val files = d?.arr("files")?.objects().orEmpty()
        return files.take(8).joinToString("\n") { "  ${if (it.bool("present")) "✓" else "✗"} ${it.str("name")}" }.ifEmpty { d?.arr("on_disk")?.objects().orEmpty().take(8).joinToString("\n") { "  ${it.str("path")}" } }
    }

    fun start(ctx: Context, j: Job) {
        val d = dl(j.id)
        if (d?.bool("complete") == true) {
            Dialogs.message(ctx, "Already downloaded", "Every file “${j.name}” names is already in ${d.str("location")}.\nNothing is started, so nothing is fetched again.")
            return
        }
        val go = {
            Dialogs.folder(ctx, "Start", "Where “${j.name}” is saved.", d?.str("location").orEmpty()) { loc, create ->
                Repo.act("start", "started ${j.name}") { dm ->
                    if (loc.isNotEmpty() && loc != d?.str("location")) dm.post("/api/downloads_status", jsonOf("job" to j.id, "location" to loc, "create" to create))
                    if (j.status == "DONE") dm.rpc("requeue", jsonOf("job_id" to j.id, "reason" to "fetch again from the Start dialog"))
                    dm.rpc("start", jsonOf("job_id" to j.id))
                }
            }
        }
        if (d != null && d.arr("on_disk").length() > 0 && j.status == "QUEUED") Dialogs.confirm(ctx, "Download again?", "“${j.name}” already has these on this machine:\n\n${filesText(d)}\n\nDownload it again?") { go() } else go()
    }

    fun pauseResume(j: Job) { Repo.act(if (j.paused) "resume" else "pause", if (j.paused) "resumed" else "paused") { it.rpc(if (j.paused) "resume" else "pause", jsonOf("job_id" to j.id)) } }
    fun abort(j: Job) { Repo.act("abort", "aborted") { it.rpc("abort", jsonOf("job_id" to j.id)) } }

    fun seedToggle(j: Job) {
        val art = j.artifact
        if (art.isEmpty()) { Repo.say("this job has no artifact to seed", true); return }
        if (j.status == "SEEDING") Repo.act("unseed", "stopped seeding: back to DONE") { it.rpc("unseed", jsonOf("file_hash" to art)) }
        else Repo.act("seed", "seeding (unlisted)") { it.rpc("seed", jsonOf("file_hash" to art, "list_mode" to "off")) }
    }

    fun remove(ctx: Context, j: Job, ask: Boolean = true) {
        val go = { Repo.act("remove", "removed ${j.name} from the queue") { it.post("/api/downloads_status", jsonOf("remove" to j.id)) }; Unit }
        if (ask) Dialogs.confirm(ctx, "Remove from queue", "Remove “${j.name}” from the queue?\n\nNo file on disk is touched. The .ptorrent file stays where it is.") { go() } else go()
    }

    fun setLocation(ctx: Context, j: Job) {
        val d = dl(j.id)
        Dialogs.folder(ctx, "Set location", "Where the files of “${j.name}” are. Point it at the folder they are in now.", d?.str("location").orEmpty()) { loc, create ->
            Repo.act("location", "location set: $loc") { it.post("/api/downloads_status", jsonOf("job" to j.id, "location" to loc, "create" to create)) }
        }
    }

    fun crypt(ctx: Context, j: Job, encrypt: Boolean) {
        Repo.act(if (encrypt) "encrypt" else "decrypt") { dm ->
            val st = dm.get("/api/seed_crypt?job=${enc(j.id)}")
            val n = st.arr("files").objects().count { if (encrypt) it.bool("plain") else it.bool("encrypted") }
            if (n == 0) { Repo.say(if (encrypt) "none of this job's seed files is present to encrypt" else "none of this job's seed files is encrypted", true); return@act }
            Dialogs.crypt(ctx, encrypt, j.name, n) { pw, rm ->                 // act() runs on the app's main scope: the dialog belongs to the window that asked
                Repo.act(if (encrypt) "encrypt" else "decrypt", if (encrypt) "encrypted" else "decrypted") { d2 ->
                    d2.post("/api/seed_crypt", jsonOf("job" to j.id, "action" to if (encrypt) "encrypt" else "decrypt", "passphrase" to pw, "remove_plain" to rm))
                    Repo.refreshDownloads(d2)
                }
            }
        }
    }

    fun move(ctx: Context, j: Job) {
        val d = dl(j.id)
        val has = d?.arr("files")?.objects().orEmpty().any { it.bool("present") || it.bool("encrypted") }
        if (!has) { Repo.say("this job has no seed files in its folder to move (if they are somewhere else, use Set location)", true); return }
        if (j.running) { Repo.say("the job is running: pause or abort it first", true); return }
        Dialogs.folder(ctx, "Move seed", "Move the seed files of “${j.name}” to another folder. Another drive: copied, sha256-verified, then the original removed.", d?.str("location").orEmpty()) { dest, create ->
            Repo.act("move") { dm ->
                dm.post("/api/seed_move", jsonOf("job" to j.id, "dest" to dest, "create" to create))
                Repo.say("moving the seed…")
                while (true) {
                    delay(1000)
                    val s = dm.get("/api/seed_move?job=${enc(j.id)}")
                    if (s.str("state") != "running") {
                        Repo.say(if (s.str("state") == "done") "moved ${s.arr("files").length()} file(s) to ${s.str("to")}" else "move: ${s.str("state")} ${s.str("error")}", s.str("state") != "done")
                        break
                    }
                }
                Repo.refreshDownloads(dm)
            }
        }
    }

    /** The job menu as (label, action) in the desktop face's order; [jobActions] decides which are enabled. */
    fun run(ctx: Context, label: String, j: Job) {
        when (label) {
            "Start" -> start(ctx, j); "Pause", "Resume" -> pauseResume(j); "Stop" -> abort(j); "Seed", "Stop seeding" -> seedToggle(j)
            "Encrypt seed" -> crypt(ctx, j, true); "Decrypt seed" -> crypt(ctx, j, false); "Move seed" -> move(ctx, j)
            "Set location" -> setLocation(ctx, j); "Remove from queue" -> remove(ctx, j)
        }
    }
}
