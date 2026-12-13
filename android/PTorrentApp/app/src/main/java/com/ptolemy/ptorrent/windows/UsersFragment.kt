package com.ptolemy.ptorrent.windows

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import com.google.android.material.textfield.TextInputEditText
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.*
import kotlinx.coroutines.delay
import org.json.JSONObject

/**
 * Users & identity: ORCID sign-in, the engine's identity, devices (one account, many devices) and the six-digit authenticator.
 * ORCID returns the browser to the redirect address registered for the client (a web address), never to this app: so the flow is: open the authorize address in the
 * browser, then paste the address the browser ends on; its code and state finish the sign-in.
 */
class UsersFragment : PFragment() {
    override val title get() = "Users"
    private lateinit var orcidView: TextView
    private lateinit var idView: TextView
    private lateinit var devBox: LinearLayout
    private lateinit var qrImage: ImageView
    private lateinit var qrText: TextView
    private lateinit var totpNote: TextView
    private lateinit var totpQr: ImageView
    private lateinit var totpSecret: TextView
    private lateinit var recovery: TextView
    private lateinit var ret: TextInputEditText
    private lateinit var orcidIn: TextInputEditText
    private lateinit var advIn: TextInputEditText
    private lateinit var nameIn: TextInputEditText
    private lateinit var codeIn: TextInputEditText
    private lateinit var net: TextView
    private var signinReady = false

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, state: Bundle?): View {
        val c = requireContext(); val box = ScrollBox.create(c)
        box.add(c.heading("Sign in with ORCID"))
        orcidView = c.label("", selectable = true); box.add(orcidView)
        box.add(c.buttonRow(c.button("Sign in with ORCID") { signin() }, c.button("Remove the verified identity") { act("ORCID", "verified identity removed from this device") { it.post("/api/orcid_forget", JSONObject()) }; refresh() }))
        val (rl, re) = c.input("after you approve: paste the address your browser ends on"); ret = re
        box.add(rl, 8); box.add(c.button("Finish sign-in") { finish() })
        box.add(c.note("ORCID signs a token naming your iD; PTorrent checks that signature and that your record has a verified email."))
        box.add(c.heading("Identity (the engine's)"), 20)
        idView = c.label("", selectable = true); box.add(idView)
        val (ol, oe) = c.input("0000-0002-1825-0097"); orcidIn = oe
        box.add(ol, 8)
        box.add(c.buttonRow(c.button("Set ORCID") { act("identity", "ORCID set (ISO 7064 checked by the core)") { it.rpc("identity_set", jsonOf("orcid" to orcidIn.text.toString().trim())) }; refresh() }, c.button("Clear") { act("identity", "identity cleared") { it.rpc("identity_clear") }; refresh() }))
        box.add(c.note("A typed iD is only a claim; only the sign-in above proves control of it. Votes need a VERIFIED identity (no self-votes, a down vote needs a reason)."))
        box.add(c.heading("Devices (one account, many devices)"), 20)
        box.add(c.note("Each device has its own long-lived credential and its own QR code. A new device scans a QR from a trusted device, then a trusted device approves it here. The QR holds a one-time code (ten minutes), never a password."))
        devBox = LinearLayout(c).apply { orientation = LinearLayout.VERTICAL }; box.add(devBox)
        val (al, ae) = c.input("https://<address>/PTorrent/ (the address devices use)"); advIn = ae
        box.add(al, 8)
        net = c.note(""); box.add(c.buttonRow(c.button("Save address") { act("address", "address saved") { it.post("/api/devices_api", jsonOf("action" to "advertise", "url" to advIn.text.toString().trim())) }; refresh() }, c.button("Find my addresses") { find() })); box.add(net)
        val (nl, ne) = c.input("name for the new device"); nameIn = ne
        box.add(nl, 8); box.add(c.button("New device QR") { invite() })
        qrImage = ImageView(c).apply { adjustViewBounds = true; maxHeight = c.dp(300) }; box.add(qrImage)
        qrText = c.label("", selectable = true); box.add(qrText)
        box.add(c.heading("Six-digit code (2FA)"), 20)
        totpNote = c.label(""); box.add(totpNote)
        totpQr = ImageView(c).apply { adjustViewBounds = true; maxHeight = c.dp(240) }; box.add(totpQr)
        totpSecret = c.label("", selectable = true); box.add(totpSecret)
        val (cl, ce) = c.input("6 digits (or a recovery code to turn off)"); codeIn = ce
        box.add(cl, 8)
        box.add(c.buttonRow(c.button("Set up an authenticator…") { totpBegin() }, c.button("Turn on") { totpConfirm() }, c.button("Turn off") { act("authenticator", "authenticator turned off") { it.post("/api/totp_api", jsonOf("action" to "disable", "code" to codeIn.text.toString().trim())) }; refresh() }))
        recovery = c.label("", selectable = true); box.add(recovery)
        return box
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        refresh()
        load { while (true) { delay(5000); devices() } }
    }

    fun refresh() { load {
        val d = Repo.requireDaemon()
        val oi = try { d.get("/api/orcid_status") } catch (_: Exception) { JSONObject().put("state", "NONE") }
        val os = try { d.get("/api/orcid_settings") } catch (_: Exception) { JSONObject() }
        signinReady = os.str("client_id").isNotEmpty() && os.bool("secret_set") && os.str("redirect_uri").isNotEmpty()
        val prof = oi.str("profile_orcid")
        orcidView.text = html(kvHtml(listOf("Status" to if (oi.str("state") == "VERIFIED") "VERIFIED by ORCID on ${oi.str("verified_at")}" else if (signinReady) "not signed in" else "not signed in (Settings ▸ ORCID needs your own ORCID API client first)",
            "ORCID iD" to oi.str("orcid"), "Name at ORCID" to oi.str("name"), "Profile iD" to if (prof.isEmpty()) "" else if (oi.str("state") != "VERIFIED") prof else if (oi.bool("matches_profile")) "$prof (matches)" else "$prof  DIFFERENT from the verified iD")))
        val ident = Repo.snapshot.value?.identity ?: d.rpcObj("snapshot").obj("identity")
        idView.text = html(kvHtml(listOf("State" to ident.str("state"), "ORCID" to ident.str("orcid"), "Name" to ident.str("name"), "Verified at" to ident.str("verified_at"), "Method" to ident.str("method"))))
        val t = d.get("/api/totp_api")
        totpNote.text = if (t.bool("enabled")) "ON · a new device must give the six-digit code. ${t.long("recovery_left")} recovery codes left." else "Not set up. Turn it on and a new device must also give the current six digits from your authenticator app."
        devices()
    } }

    private suspend fun devices() {
        val st = Repo.requireDaemon().get("/api/devices_api")
        if (view == null) return
        val c = requireContext()
        val devs = st.arr("devices").objects(); val names = devs.associate { it.str("id") to it.str("name") }
        if (!advIn.hasFocus()) advIn.setText(st.str("advertise").ifEmpty { advIn.text.toString() })
        devBox.removeAllViews()
        for (d in devs) {
            val id = d.str("id"); val status = d.str("status")
            val card = com.google.android.material.card.MaterialCardView(c, null, com.google.android.material.R.attr.materialCardViewOutlinedStyle)
            val col = LinearLayout(c).apply { orientation = LinearLayout.VERTICAL; setPadding(c.dp(12), c.dp(8), c.dp(12), c.dp(8)) }
            col.addView(c.label("${d.str("name")}${if (id == st.str("you")) " (this device)" else ""}${if (id == st.str("primary")) " ★ PRIMARY" else ""}\n${d.str("kind")} · ${status.uppercase()}\nintroduced by ${names[d.str("introduced_by")] ?: d.str("introduced_by").ifEmpty { "–" }}${if (d.str("approved_by").isNotEmpty()) ", approved by ${names[d.str("approved_by")] ?: d.str("approved_by")}" else ""} · last seen ${fmtTs(d.str("last_seen"))}"))
            val b = mutableListOf<View>()
            val post = { a: String, okm: String, extra: JSONObject -> act("devices", okm) { it.post("/api/devices_api", extra.put("action", a).put("id", id)) }; Unit }
            if (status == "pending") { b += c.button("Approve") { post("approve", "approved", JSONObject()) }; b += c.button("Deny") { post("deny", "denied", JSONObject()) } }
            if (status == "active" && id != "host") b += c.button("Revoke") { Dialogs.confirm(c, "Revoke", "Revoke “${d.str("name")}”? Its credential stops working at once.") { post("revoke", "revoked", JSONObject()) } }
            if (status != "revoked") b += c.button("Rename") { Dialogs.prompt(c, "Rename", "Device name", d.str("name")) { n -> if (n.isNotBlank()) post("rename", "renamed", jsonOf("name" to n)) } }
            if (status == "active" && id != st.str("primary")) b += c.button("Make primary") { post("primary", "${d.str("name")} is now your primary machine", JSONObject()) }
            if (b.isNotEmpty()) col.addView(c.buttonRow(*b.toTypedArray()))
            card.addView(col); devBox.addView(card, LinearLayout.LayoutParams(-1, -2).also { it.topMargin = c.dp(6) })
        }
    }

    private fun signin() = act("ORCID sign-in") { d ->
        val r = d.post("/api/orcid_begin", JSONObject())
        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(r.str("authorize_url"))))
        Repo.say("the ORCID sign-in page is open in your browser; paste the address it ends on")
    }

    private fun finish() {
        val (code, state) = try { parseOrcidReturn(ret.text.toString()) } catch (e: IllegalArgumentException) { say(e.message ?: "bad address", true); return }
        act("ORCID", "signed in with ORCID") { it.post("/api/orcid_complete", jsonOf("code" to code, "state" to state)) }
        ret.setText(""); refresh()
    }

    private fun find() = act("addresses") { d ->
        val n = d.post("/api/network_status", jsonOf("detect" to true))
        Repo.say("LAN ${n.str("lan").ifEmpty { "–" }} · public ${n.str("public").ifEmpty { "–" }} · " + n.arr("suggestions").strings().joinToString("  "))
    }

    private fun invite() = load {
        val r = Repo.requireDaemon().post("/api/devices_api", jsonOf("action" to "invite", "base" to advIn.text.toString().trim().ifEmpty { "https://127.0.0.1/PTorrent/" }, "name" to nameIn.text.toString().trim()))
        qrImage.setImageBitmap(bitmapFromDataUrl(r.str("png")))
        qrText.text = "${r.str("url")}\nvalid ${r.long("expires_in") / 60} minutes, once. A picture of this code can be sent by a messenger."
    }

    private fun totpBegin() = load {
        val r = Repo.requireDaemon().post("/api/totp_api", jsonOf("action" to "begin"))
        totpQr.setImageBitmap(bitmapFromDataUrl(r.str("png")))
        totpSecret.text = "1. Add it to your authenticator (+ ▸ Scan a QR code), or type this key: ${r.str("secret")}\n2. Type the six digits it shows now and press Turn on."
    }

    private fun totpConfirm() = load {
        val c = Repo.requireDaemon().post("/api/totp_api", jsonOf("action" to "confirm", "code" to codeIn.text.toString().trim()))
        recovery.text = "Saved. Keep these recovery codes somewhere safe: each works once if you lose the phone. They are not shown again.\n\n" + c.arr("recovery_codes").strings().joinToString("\n")
        totpQr.setImageDrawable(null); totpSecret.text = ""; codeIn.setText(""); refresh()
    }
}
