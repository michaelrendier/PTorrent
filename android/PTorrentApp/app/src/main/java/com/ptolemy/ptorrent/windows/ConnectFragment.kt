package com.ptolemy.ptorrent.windows

import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import com.google.android.material.textfield.TextInputEditText
import com.google.android.material.textfield.TextInputLayout
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import com.ptolemy.ptorrent.data.Prefs
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.net.Daemon
import com.ptolemy.ptorrent.net.DaemonException
import com.ptolemy.ptorrent.ui.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.Job as CoJob

/**
 * First run: where is the daemon, and who is this phone. Two ways in, as the web page has: type the daemon's address and its token, or scan the QR code a trusted device shows
 * (Users ▸ New device QR). A scanned phone asks to be enrolled (kind "phone"), then waits until a trusted device approves it; its own credential is kept encrypted.
 */
class ConnectFragment : PFragment() {
    override val title get() = "Connect to your daemon"
    private lateinit var addr: TextInputEditText
    private lateinit var tok: TextInputEditText
    private lateinit var invite: TextInputEditText
    private lateinit var msg: TextView
    private var waiting: CoJob? = null

    private val scan = registerForActivityResult(ScanContract()) { r -> r.contents?.let { join(it) } }

    private fun field(hint: String, password: Boolean = false): Pair<TextInputLayout, TextInputEditText> {
        val ctx = requireContext()
        val e = TextInputEditText(ctx).apply { setSingleLine(); if (password) inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD else inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI }
        return TextInputLayout(ctx).apply { this.hint = hint; boxBackgroundMode = TextInputLayout.BOX_BACKGROUND_OUTLINE; addView(e) } to e
    }

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, state: Bundle?): View {
        val ctx = requireContext()
        val box = ScrollBox.create(ctx)
        box.add(ctx.label("Connect to your daemon", com.google.android.material.R.style.TextAppearance_Material3_HeadlineSmall))
        box.add(ctx.label("This app is only the window. Your data and your daemon (ptorrentd) stay on your own computer. Say where it is."), 8)
        val (al, ae) = field("Daemon address (100.64.0.5:8801 or https://my-machine.example.ts.net)"); addr = ae; ae.setText(Prefs.base)
        val (tl, te) = field("Session token", password = true); tok = te
        box.add(al, 12); box.add(tl)
        box.add(ctx.button("Connect") { connect() }, 8)
        box.add(ctx.label("— or join with a QR code —", com.google.android.material.R.style.TextAppearance_Material3_LabelLarge), 20)
        box.add(ctx.label("On a trusted device open Users ▸ New device QR. Scan it here; the trusted device then approves this phone. The QR holds a one-time code (ten minutes), never a password."))
        box.add(ctx.button("Scan the QR code…") { scan.launch(ScanOptions().setDesiredBarcodeFormats(ScanOptions.QR_CODE).setPrompt("Scan the invite QR code").setBeepEnabled(false).setOrientationLocked(false)) }, 8)
        val (il, ie) = field("…or paste the invite link"); invite = ie
        box.add(il, 8); box.add(ctx.button("Join with this link") { join(invite.text.toString()) })
        msg = ctx.label("", com.google.android.material.R.style.TextAppearance_Material3_BodyMedium, selectable = true)
        box.add(msg, 16)
        box.add(ctx.label("The token of a daemon is in ~/.config/ptorrent/ptorrentd.token on the machine that runs it. From a phone use the daemon's Tailscale address (100.x.y.z:8801): turn on “Also listen on the Tailscale address” in Friends or the setup wizard first."), 8)
        return box
    }

    private fun say2(t: String, bad: Boolean = false) { if (view != null) msg.text = t; if (bad) Repo.say(t, true) }

    private fun connect() {
        val base = try { Daemon.normalize(addr.text.toString()) } catch (e: Exception) { say2(e.message ?: "that address does not look right", true); return }
        val token = tok.text.toString().trim()
        if (token.isEmpty()) { say2("the session token is needed", true); return }
        say2("connecting…")
        load(onError = { say2(it, true) }) {
            Daemon(base, token).rpc("snapshot")                                    // any cheap call that needs the token
            finish(base, token, "")
        }
    }

    private fun finish(base: String, token: String, deviceId: String) {
        Prefs.base = base; Prefs.token = token; Prefs.deviceId = deviceId
        Repo.configure(base, token); Repo.resume()
        main.showRoot(Win.JOBS)
    }

    fun join(text: String) {
        val inv = try { parseInvite(text) } catch (e: Exception) { say2(e.message ?: "that is not an invite", true); return }
        waiting?.cancel()
        say2("asking ${inv.base} to enrol this phone…")
        waiting = load(onError = { say2(it, true) }) {
            val d = Daemon(inv.base, "")
            val r = d.post("/api/device_enroll", jsonOf("code" to inv.code, "name" to "${Build.MANUFACTURER} ${Build.MODEL}".trim(), "kind" to "phone"))
            val id = r.str("device_id"); val token = r.str("token")
            say2("Waiting for a trusted device to approve this phone ($id)…")
            val own = Daemon(inv.base, token)
            while (true) {
                val s = d.post("/api/device_enroll_status", jsonOf("id" to id, "token" to token))
                when (s.str("status")) {
                    "active" -> { own.rpc("snapshot"); finish(inv.base, token, id); return@load }
                    "revoked" -> throw DaemonException("the request was denied on the trusted device")
                }
                delay(2000)
            }
        }
    }

    override fun onDestroyView() { waiting?.cancel(); waiting = null; super.onDestroyView() }
}
