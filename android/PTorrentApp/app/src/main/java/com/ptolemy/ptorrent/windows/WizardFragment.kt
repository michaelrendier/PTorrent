package com.ptolemy.ptorrent.windows

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.CheckBox
import android.widget.RadioButton
import android.widget.RadioGroup
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.*
import org.json.JSONObject

/** True when the setup wizard should open: it was neither finished nor skipped (the daemon keeps the answer in ~/.ptorrent/profile/wizard.json). */
fun needsWizard(info: JSONObject): Boolean = info.obj("state").let { !(it.bool("completed") || it.bool("skipped")) }

/** First-run setup (a client of the daemon's wizard_api): this machine's role, the network (read-only Tailscale status: installing it is a system change, so commands are shown, never run), the folders. */
class WizardFragment : PFragment() {
    override val title get() = "Setup"
    private lateinit var primary: RadioButton
    private lateinit var secondary: RadioButton
    private lateinit var address: com.google.android.material.textfield.TextInputEditText
    private lateinit var listen: CheckBox
    private var info = JSONObject()

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, state: Bundle?): View {
        val c = requireContext(); val box = ScrollBox.create(c)
        box.add(c.label("Welcome", com.google.android.material.R.style.TextAppearance_Material3_HeadlineSmall))
        val sys = info.obj("system")
        box.add(c.label("The daemon's machine: ${sys.str("hostname")} (${sys.str("distro").ifEmpty { sys.str("os") }}).\nIs this your main setup, or a second device that works with one you already have?"), 8)
        val g = RadioGroup(c)
        primary = RadioButton(c).apply { text = "This is my primary machine"; isChecked = true; id = View.generateViewId() }
        secondary = RadioButton(c).apply { text = "I already have a primary machine (this is a secondary)"; id = View.generateViewId() }
        g.addView(primary); g.addView(secondary); box.add(g)
        val (al, ae) = c.input("address of the primary, e.g. yoga.tailnet-name.ts.net:8801"); address = ae; box.add(al)
        box.add(c.heading("Network"), 16)
        val ts = info.obj("tailscale")
        box.add(c.label(when { ts.bool("installed") && ts.bool("running") -> "Tailscale is running. The daemon's machine: ${ts.obj("self").str("name")} (${ts.obj("self").str("ip4")})."; ts.bool("installed") -> "Tailscale is installed but is ${ts.str("state").ifEmpty { "not running" }}."; else -> "Tailscale is not installed." }))
        box.add(c.note("Tailscale joins your devices (phone, laptop) into one private network, so a secondary device can reach the primary machine. It is optional. To install it on Linux (run these yourself; PTorrent never runs them):\n  curl -fsSL https://tailscale.com/install.sh | sh\n  sudo tailscale up"))
        listen = CheckBox(c).apply { text = "Also answer on the daemon machine's Tailscale address (needs a daemon restart)"; isChecked = info.obj("network").bool("listen_tailscale"); isEnabled = ts.bool("running") }; box.add(listen)
        box.add(c.heading("Folders"), 16)
        box.add(c.label("Engine and database: ${info.str("engine_dir")}\nThe installer made the download folders; change a job's folder later from its menu."))
        box.add(c.buttonRow(c.button("Finish") { finish(false) }, c.button("Skip") { finish(true) }), 16)
        return box
    }

    fun withInfo(i: JSONObject): WizardFragment { info = i; return this }

    private fun finish(skipped: Boolean) {
        val role = if (secondary.isChecked) "secondary" else "primary"; val addr = address.text.toString().trim(); val lis = listen.isChecked && listen.isEnabled
        act("setup", if (skipped) "setup skipped" else "setup finished") { d ->
            if (!skipped && listen.isEnabled) d.post("/api/wizard_api", jsonOf("action" to "listen", "enable" to lis))
            d.post("/api/wizard_api", jsonOf("action" to "finish", "role" to role, "primary_address" to if (role == "secondary") addr else "", "skipped" to skipped))
        }
        parentFragmentManager.popBackStack()
    }
}
