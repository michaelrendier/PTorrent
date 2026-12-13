package com.ptolemy.ptorrent.windows

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.CheckBox
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.os.bundleOf
import com.google.android.material.textfield.TextInputEditText
import com.google.android.material.textfield.TextInputLayout
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.*
import kotlinx.coroutines.delay
import org.json.JSONObject

/**
 * Friends: researchers you know. A friend request must be approved by the other person; messages go straight from your daemon to theirs, end-to-end encrypted.
 * The rules (who is a friend, what is shared, what is encrypted) live in ptorrentd/peers.py; this window draws and calls. A chat opens as a card on top of it.
 */
class FriendsFragment : PFragment() {
    override val title get() = "Friends"
    private lateinit var addr: TextInputEditText
    private lateinit var problem: TextView
    private lateinit var listBox: LinearLayout
    private lateinit var tsRow: LinearLayout
    private val f = HashMap<String, TextInputEditText>()
    var friends: List<JSONObject> = emptyList()
        private set
    private var ts: JSONObject? = null

    private fun input(ctx: android.content.Context, hint: String): Pair<TextInputLayout, TextInputEditText> {
        val e = TextInputEditText(ctx).apply { setSingleLine() }
        return TextInputLayout(ctx).apply { this.hint = hint; boxBackgroundMode = TextInputLayout.BOX_BACKGROUND_OUTLINE; addView(e) } to e
    }

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, state: Bundle?): View {
        val ctx = requireContext()
        val box = ScrollBox.create(ctx)
        box.add(ctx.label("Researchers you know. A friend request must be approved by the other person. Messages go straight from your daemon to theirs, end-to-end encrypted: there is no server in the middle."))
        box.add(ctx.label("My address", com.google.android.material.R.style.TextAppearance_Material3_TitleMedium), 12)
        problem = ctx.label("", com.google.android.material.R.style.TextAppearance_Material3_BodySmall); box.add(problem)
        val (al, ae) = input(ctx, "100.64.0.5:8801 or https://my-machine.example.ts.net"); addr = ae
        box.add(al); box.add(ctx.button("Save my address") { saveAddr() })
        tsRow = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }; box.add(tsRow)
        box.add(ctx.label("Add a friend", com.google.android.material.R.style.TextAppearance_Material3_TitleMedium), 16)
        box.add(ctx.label("Their email identifies them; an ORCID iD is optional and only a claim; you need the address of their daemon."))
        for ((k, h) in listOf("email" to "name@university.edu", "orcid" to "ORCID iD (optional)", "name" to "their name (optional)", "addr" to "their address: ip:port or https://…")) {
            val (l, e) = input(ctx, h); f[k] = e; box.add(l)
        }
        box.add(ctx.button("Send friend request") { add() })
        listBox = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }; box.add(listBox, 16)
        return box
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        load { draw(Repo.requireDaemon().post("/api/friends_api", jsonOf("action" to "presence"))) }
        load { val w = Repo.requireDaemon().get("/api/wizard_api"); ts = w.obj("tailscale").takeIf { it.bool("running") && it.obj("self").str("ip4").isNotEmpty() }; drawTs(w) }
        load { while (true) { delay(15000); draw(Repo.requireDaemon().get("/api/friends_api")) } }       // a poll that ends with the view
    }

    private fun drawTs(w: JSONObject) {
        tsRow.removeAllViews(); val t = ts ?: return; val ctx = requireContext()
        tsRow.addView(ctx.button("Use my Tailscale address ${t.obj("self").str("ip4")}:8801") { addr.setText("${t.obj("self").str("ip4")}:8801"); saveAddr() })
        if (!w.obj("network").bool("listen_tailscale")) tsRow.addView(ctx.button("Also listen on the Tailscale address") { act("listen", "saved: restart ptorrentd (systemctl --user restart ptorrentd) and it will listen on the Tailscale address") { it.post("/api/wizard_api", jsonOf("action" to "listen", "enable" to true)) } })
    }

    fun draw(data: JSONObject) {
        if (view == null) return
        val me = data.obj("me")
        if (!addr.hasFocus()) addr.setText(me.str("address"))
        problem.text = me.str("problem")
        friends = data.arr("friends").objects()
        val ctx = requireContext()
        listBox.removeAllViews()
        fun head(t: String) = listBox.addView(ctx.label(t, com.google.android.material.R.style.TextAppearance_Material3_TitleMedium).apply { setPadding(0, ctx.dp(12), 0, ctx.dp(4)) })
        fun who(x: JSONObject) = "${x.str("name").ifEmpty { x.str("email") }}${if (x.str("name").isNotEmpty()) " <${x.str("email")}>" else ""}${if (x.str("orcid").isNotEmpty()) " · ORCID ${x.str("orcid")} (a typed claim)" else ""}"
        fun by(vararg st: String) = friends.filter { it.str("state") in st }
        val inc = by("incoming")
        if (inc.isNotEmpty()) { head("Waiting for your answer (${inc.size})"); inc.forEach { x -> row(who(x) + "\ntheir daemon: ${x.str("address")}", listOf("Approve" to { act("approve", "approved: you are friends") { d -> d.post("/api/friends_api", jsonOf("action" to "approve", "id" to x.str("id"))) } }, "Decline" to { act("decline", "declined") { d -> d.post("/api/friends_api", jsonOf("action" to "decline", "id" to x.str("id"))) } })) } }
        val fr = by("friends")
        head("Friends (${fr.size})")
        if (fr.isEmpty()) listBox.addView(ctx.label("No friends yet. Add one above: you need their email and the address of their daemon."))
        for (x in fr) {
            val p = x.optJSONObject("presence")
            val dot = when (p?.str("color")) { "green" -> "🟢"; "yellow" -> "🟡"; else -> "🔴" }
            row("$dot ${p?.str("label") ?: "…"}  ${who(x)}${if (x.long("queued") > 0) "\n${x.long("queued")} message(s) waiting until they are reachable" else ""}",
                listOf((if (x.long("unread") > 0) "Chat (${x.long("unread")} new)" else "Chat") to { chat(x) }, "Their info" to { info(x) },
                    "Safety code" to { Dialogs.message(ctx, "Safety code", "${x.str("safety_code")}\n\nCompare this code with your friend's, by voice or in person: if it is the same on both sides, nobody swapped a key.") },
                    "Remove" to { Dialogs.confirm(ctx, "Remove", "Remove ${x.str("name").ifEmpty { x.str("email") }} from your friends? Chat with them stops.") { act("remove", "removed") { d -> d.post("/api/friends_api", jsonOf("action" to "remove", "id" to x.str("id"))) } } }),
                extra = CheckBox(ctx).apply { text = "Share my contact info"; isChecked = x.bool("share"); setOnCheckedChangeListener { _, on -> act("share", if (on) "contact info shared" else "contact info no longer shared") { d -> d.post("/api/friends_api", jsonOf("action" to "share", "id" to x.str("id"), "share" to on)) } } })
        }
        val out = by("outgoing")
        if (out.isNotEmpty()) { head("Requests you sent"); out.forEach { x -> row(who(x) + "\n" + (if (x.str("last_error").isNotEmpty()) "not delivered: ${x.str("last_error")}" else "waiting for them to approve"), listOf("Send again" to { act("resend", "sent again") { d -> d.post("/api/friends_api", jsonOf("action" to "resend", "id" to x.str("id"))) } }, "Cancel" to { act("cancel", "cancelled") { d -> d.post("/api/friends_api", jsonOf("action" to "remove", "id" to x.str("id"))) } })) } }
        val past = by("declined", "removed")
        if (past.isNotEmpty()) listBox.addView(ctx.label("Declined or removed (${past.size}): kept on record: " + past.joinToString("; ") { "${x(it)}: ${it.str("state")}" }))
    }

    private fun x(o: JSONObject) = o.str("name").ifEmpty { o.str("email") }

    private fun row(text: String, buttons: List<Pair<String, () -> Unit>>, extra: View? = null) {
        val ctx = requireContext()
        val card = com.google.android.material.card.MaterialCardView(ctx, null, com.google.android.material.R.attr.materialCardViewOutlinedStyle)
        val col = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL; setPadding(ctx.dp(12), ctx.dp(8), ctx.dp(12), ctx.dp(8)) }
        col.addView(ctx.label(text))
        val r = LinearLayout(ctx).apply { orientation = LinearLayout.HORIZONTAL }
        buttons.forEach { (l, fn) -> r.addView(ctx.button(l) { fn() }, LinearLayout.LayoutParams(-2, -2).also { it.marginEnd = ctx.dp(6) }) }
        col.addView(android.widget.HorizontalScrollView(ctx).apply { addView(r) })
        extra?.let { col.addView(it) }
        card.addView(col)
        listBox.addView(card, LinearLayout.LayoutParams(-1, -2).also { it.topMargin = ctx.dp(6) })
    }

    private fun saveAddr() { val a = addr.text.toString().trim(); act("address", if (a.isEmpty()) "address cleared" else "address saved: friends' daemons will use it to reach yours") { it.post("/api/settings_file", jsonOf("my_address" to a)) } }

    private fun add() {
        val v = f.mapValues { it.value.text.toString().trim() }
        act("add friend") { d ->
            val r = d.post("/api/friends_api", jsonOf("action" to "add", "email" to v["email"], "orcid" to v["orcid"], "name" to v["name"], "address" to v["addr"]))
            Repo.say(if (r.bool("delivered")) "friend request sent: they must approve it" else "request saved but not delivered: ${r.str("error")}", !r.bool("delivered"))
        }
    }

    fun chat(x: JSONObject) { main.push(ChatFragment.of(x)) }

    fun info(x: JSONObject) = act("their info") { d ->
        val r = d.post("/api/friends_api", jsonOf("action" to "contact", "id" to x.str("id")))
        val p = r.obj("profile"); val verified = r.arr("verified_emails").strings().toSet()
        val rows = p.keys().asSequence().filter { k -> val v = p.opt(k); v != null && v != JSONObject.NULL && v.toString().isNotEmpty() && v.toString() != "[]" }.map { k ->
            val v = p.opt(k); k.replace('_', ' ') to if (v is org.json.JSONArray) v.strings().joinToString(", ") { it + if (it.lowercase() in verified) " ✔" else "" } else v }.toList()
        val head = if (r.bool("shared")) "They ticked Share for you: this is their contact information." else "They have NOT shared their contact details with you: this is only their public profile."
        main.push(InfoFragment.of("${x(x)}: what they let you see", "<p>${esc(head)}</p>" + if (rows.isEmpty()) "<p>Nothing there yet.</p>" else kvHtml(rows)))
    }
}

/** A chat with one friend, as a card: text only, end-to-end encrypted, polled every 3 s while it is on screen (the poll ends with the view). */
class ChatFragment : PFragment() {
    override val title get() = requireArguments().getString("name").orEmpty().let { "Chat: $it" }
    private val friend get() = JSONObject(requireArguments().getString("friend").orEmpty())
    private lateinit var log: TextView
    private lateinit var scroll: ScrollBox
    private lateinit var note: TextView
    private lateinit var box: TextInputEditText

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, state: Bundle?): View {
        val ctx = requireContext()
        val col = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }
        note = ctx.label("End-to-end encrypted between your daemon and theirs. Safety code ${friend.str("safety_code")}: if you read it aloud and it matches theirs, nobody swapped a key.", com.google.android.material.R.style.TextAppearance_Material3_BodySmall)
        col.addView(note, LinearLayout.LayoutParams(-1, -2).also { it.setMargins(ctx.dp(12), ctx.dp(8), ctx.dp(12), 0) })
        scroll = ScrollBox.create(ctx); log = ctx.label("", selectable = true); scroll.add(log)
        col.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))                                  // bounded: the message log is its own scroll container
        box = TextInputEditText(ctx).apply { hint = "Write a message"; maxLines = 4 }
        val row = LinearLayout(ctx).apply { orientation = LinearLayout.HORIZONTAL; setPadding(ctx.dp(8), ctx.dp(4), ctx.dp(8), ctx.dp(8)) }
        row.addView(TextInputLayout(ctx).apply { boxBackgroundMode = TextInputLayout.BOX_BACKGROUND_OUTLINE; addView(box) }, LinearLayout.LayoutParams(0, -2, 1f))
        row.addView(ctx.button("Send") { send() })
        col.addView(row)
        return col
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) { load { while (true) { pull(); delay(3000) } } }

    private suspend fun pull() {
        val r = Repo.requireDaemon().get("/api/chat_api?friend=${enc(friend.str("id"))}&since=0&read=1")
        val nearEnd = scroll.scrollY + scroll.height >= scroll.getChildAt(0).height - 60
        draw(r.arr("messages").objects())
        if (nearEnd) scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
    }

    fun draw(msgs: List<JSONObject>) {
        val name = friend.str("name").ifEmpty { friend.str("email") }
        log.text = html(msgs.joinToString("") { m ->
            val out = m.str("dir") == "out"
            val st = if (!out) "" else when (m.str("state")) { "delivered" -> " · delivered"; "expired" -> " · EXPIRED: not delivered in 14 days"; else -> " · waiting: they are not reachable, it will be sent when they are" }
            "<p><b>${esc(if (out) "me" else name)}</b> <small>${esc(m.str("ts").replace("T", " ").take(16))}$st</small><br>${esc(m.str("text"))}</p>"
        })
    }

    private fun send() {
        val text = box.text.toString().trim(); if (text.isEmpty()) return
        box.setText("")
        val fid = friend.str("id")
        act("send") { d -> d.post("/api/chat_api", jsonOf("friend" to fid, "text" to text)) }
        load { pull() }
    }

    companion object {
        fun of(x: JSONObject) = ChatFragment().apply { arguments = bundleOf("friend" to x.toString(), "name" to x.str("name").ifEmpty { x.str("email") }) }
    }
}
