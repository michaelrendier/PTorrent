package com.ptolemy.ptorrent.windows

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.ArrayAdapter
import android.widget.CheckBox
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import com.google.android.material.textfield.TextInputEditText
import com.ptolemy.ptorrent.data.Prefs
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.*
import org.json.JSONObject
import java.util.Locale

/**
 * Settings: display (themes), presence, seeding, Google/ORCID/Wikimedia keys, folders, jurisdiction, mail readiness, engine config, and this device's connection.
 * Secrets are write-only: the daemon says only whether one is set; an empty box keeps the stored one. Display and presence live in the daemon's ~/.ptorrent/ptorrent.settings.
 */
class SettingsFragment : PFragment() {
    override val title get() = "Settings"
    private val f = HashMap<String, TextInputEditText>()
    private lateinit var theme: Spinner
    private lateinit var auto: CheckBox
    private lateinit var wmOn: CheckBox
    private lateinit var wmMethod: Spinner
    private lateinit var wmText: TextView
    private lateinit var jr: TextView
    private lateinit var mail: TextView
    private lateinit var country: Spinner
    private val codes = Locale.getISOCountries().sortedBy { Locale("", it).displayCountry }
    private val themes = listOf("red-blue" to "Red & Blue", "darker-blue" to "Darker Blue", "darker-red" to "Darker Red", "light" to "Light")
    var loaded = false
        private set
    private var dl = JSONObject()

    private fun field(box: ScrollBox, key: String, hint: String, secret: Boolean = false, multiline: Boolean = false) {
        val (l, e) = requireContext().input(hint, password = secret, multiline = multiline); f[key] = e; box.add(l, 4)
    }

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, state: Bundle?): View {
        val c = requireContext(); val box = ScrollBox.create(c)
        box.add(c.heading("Display"))
        theme = Spinner(c).apply { adapter = ArrayAdapter(c, android.R.layout.simple_spinner_dropdown_item, themes.map { it.second }) }
        box.add(theme)
        theme.onItemSelectedListener = object : android.widget.AdapterView.OnItemSelectedListener {
            override fun onItemSelected(p: android.widget.AdapterView<*>?, v: View?, pos: Int, id: Long) { if (loaded && themes[pos].first != Prefs.theme) setTheme(themes[pos].first) }
            override fun onNothingSelected(p: android.widget.AdapterView<*>?) {}
        }
        box.add(c.note("Kept in the daemon's ~/.ptorrent/ptorrent.settings, with a default copy beside it that is restored if the file is deleted or damaged."))
        box.add(c.button("Reset settings to the defaults") { Dialogs.confirm(c, "Reset", "Reset the display and presence settings to the defaults?") { act("settings", "settings reset to the defaults") { d -> d.post("/api/settings_file", jsonOf("reset" to true)) }; reload() } })
        box.add(c.heading("Presence and seeding"), 20)
        field(box, "passive", "Passive after (minutes)"); field(box, "offline", "Offline after (minutes)")
        box.add(c.button("Save presence times") {
            val pa = f["passive"]!!.text.toString().toDoubleOrNull(); val of = f["offline"]!!.text.toString().toDoubleOrNull()
            if (pa == null || of == null) say("minutes are numbers", true) else act("presence", "presence times saved") { it.post("/api/settings_file", jsonOf("presence_passive_after_s" to Math.round(pa * 60), "presence_offline_after_s" to Math.round(of * 60))) }
        })
        auto = CheckBox(c).apply { text = "Auto-seed: a job that finishes with an artifact starts SEEDING at once (unchecked: seed by hand)" }
        box.add(auto); auto.setOnClickListener { val on = auto.isChecked; act("seeding", if (on) "auto-seed on: a job that finishes starts SEEDING" else "manual seed: use a finished job's menu ▸ Seed") { it.post("/api/settings_file", jsonOf("auto_seed" to on)) } }
        box.add(c.note("A file marked TLP:RED, held for responsible disclosure, or needing a verified identity is refused: the job stays DONE and says why."))
        box.add(c.heading("Google (verify your email)"), 20)
        field(box, "g_id", "Client id"); field(box, "g_secret", "Client secret", secret = true)
        box.add(c.button("Save Google settings") { saveSecret("/api/google_settings", jsonOf("client_id" to f["g_id"]!!.text.toString().trim(), "client_secret" to f["g_secret"]!!.text.toString().trim()), "g_secret", "Google settings saved") })
        box.add(c.heading("ORCID (your own ORCID API client)"), 20)
        field(box, "o_id", "Client id"); field(box, "o_secret", "Client secret", secret = true); field(box, "o_red", "Redirect address")
        box.add(c.button("Save ORCID settings") { saveSecret("/api/orcid_settings", jsonOf("client_id" to f["o_id"]!!.text.toString().trim(), "client_secret" to f["o_secret"]!!.text.toString().trim(), "redirect_uri" to f["o_red"]!!.text.toString().trim()), "o_secret", "ORCID settings saved on the daemon's machine") })
        box.add(c.note("Register a free Public API client at orcid.org ▸ Developer tools, with the redirect address typed exactly as above. The secret is stored only on the daemon's machine (mode 600), never shown again, never sent to peers."))
        box.add(c.heading("Wikimedia login (a higher rate limit for Wikipedia downloads)"), 20)
        wmText = c.note(""); box.add(wmText)
        wmOn = CheckBox(c).apply { text = "Sign in to Wikipedia" }; box.add(wmOn)
        wmMethod = Spinner(c).apply { adapter = ArrayAdapter(c, android.R.layout.simple_spinner_dropdown_item, listOf("OAuth 2 (recommended)", "Bot password")) }; box.add(wmMethod)
        field(box, "wm_proj", "Applicable project"); field(box, "wm_cid", "OAuth client id"); field(box, "wm_sec", "OAuth client secret", secret = true); field(box, "wm_bu", "Bot user"); field(box, "wm_bp", "Bot password", secret = true)
        box.add(c.buttonRow(c.button("Save Wikimedia login") { saveWm() }, c.button("Test it now") { act("Wikimedia") { d -> val r = d.post("/api/wikimedia_login_test", JSONObject()); Repo.say("Wikimedia: ${if (r.bool("ok")) r.str("note") else r.str("error")}", !r.bool("ok")) } },
            c.button("Forget it") { act("Wikimedia", "Wikimedia login forgotten") { it.delete("/api/wikimedia_login") }; reload() }))
        box.add(c.heading("Folders (on the daemon's machine)"), 20)
        field(box, "fd_pt", ".ptorrent files"); field(box, "fd_seeds", "Seeds")
        val mk = CheckBox(c).apply { text = "create a folder that does not exist" }; box.add(mk)
        box.add(c.button("Save folders") { saveFolders(mk.isChecked) })
        box.add(c.heading("Jurisdiction (where the daemon's machine is, and the rules for crossing borders)"), 20)
        country = Spinner(c).apply { adapter = ArrayAdapter(c, android.R.layout.simple_spinner_dropdown_item, listOf("— unknown (restricted seeds are held for review) —") + codes.map { "${flagOf(it)}  ${Locale("", it).displayCountry}" }) }
        box.add(country)
        country.onItemSelectedListener = object : android.widget.AdapterView.OnItemSelectedListener {
            override fun onItemSelected(p: android.widget.AdapterView<*>?, v: View?, pos: Int, id: Long) { if (loaded) { val code = codes.getOrNull(pos - 1) ?: ""; act("location", if (code.isEmpty()) "location cleared" else "this machine is in $code") { it.rpc("config_set", jsonOf("patch" to jsonOf("node.country" to code))) } } }
            override fun onNothingSelected(p: android.widget.AdapterView<*>?) {}
        }
        jr = c.label("", selectable = true); box.add(jr)
        field(box, "pack", "Paste a jurisdiction rules pack (JSON)", multiline = true)
        box.add(c.button("Import and activate") { val p = try { JSONObject(f["pack"]!!.text.toString()) } catch (e: Exception) { say("not JSON: ${e.message}", true); null }; if (p != null) act("jurisdiction", "rules pack imported and active") { it.rpc("jurisdiction_import", jsonOf("pack" to p, "activate" to true)) } })
        box.add(c.note("Only a REVIEWED rule (a named reviewer and a date) can allow anything; an unreviewed rule can only hold or refuse. A pack is never overwritten: a changed pack needs a new version."))
        box.add(c.heading("Mail (introductions and email verification)"), 20)
        mail = c.label("", selectable = true); box.add(mail)
        box.add(c.heading("Engine config (config / config_set)"), 20)
        field(box, "cfg", "config JSON", multiline = true)
        box.add(c.button("Apply (config_set)") { val p = try { JSONObject(f["cfg"]!!.text.toString()) } catch (e: Exception) { say("not JSON: ${e.message}", true); null }; if (p != null) act("config", "config applied") { it.rpc("config_set", jsonOf("patch" to p)) } })
        box.add(c.heading("This device"), 20)
        box.add(c.label("Connected to ${Prefs.base}"))
        box.add(c.button("Forget this daemon and disconnect") { Dialogs.confirm(c, "Disconnect", "Forget the daemon's address and this device's credential? Your data stays on the daemon.") { Repo.pauseNow(); Prefs.forget(); main.showConnect() } })
        return box
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) { reload() }

    fun reload() = load {
        val d = Repo.requireDaemon()
        val stg = d.get("/api/settings_file")
        val google = try { d.get("/api/google_settings") } catch (_: Exception) { JSONObject() }
        val orcid = try { d.get("/api/orcid_settings") } catch (_: Exception) { JSONObject() }
        val wm = try { d.get("/api/wikimedia_login") } catch (_: Exception) { JSONObject() }
        dl = try { d.get("/api/downloads_status") } catch (_: Exception) { JSONObject() }
        val jur = try { d.rpcObj("jurisdiction_rules") } catch (_: Exception) { JSONObject() }
        val intro = try { d.get("/api/introductions_api") } catch (_: Exception) { JSONObject() }
        val cfg = try { d.rpcObj("config") } catch (_: Exception) { JSONObject() }
        if (view == null) return@load
        loaded = false
        theme.setSelection(maxOf(0, themes.indexOfFirst { it.first == stg.str("theme", "red-blue") }))
        f["passive"]!!.setText("${Math.round(stg.long("presence_passive_after_s", 300) / 60.0)}"); f["offline"]!!.setText("${Math.round(stg.long("presence_offline_after_s", 300) / 60.0)}")
        auto.isChecked = stg.bool("auto_seed")
        f["g_id"]!!.setText(google.str("client_id")); f["g_secret"]!!.hint = if (google.bool("secret_set")) "set (leave blank to keep)" else "Client secret"
        f["o_id"]!!.setText(orcid.str("client_id")); f["o_secret"]!!.hint = if (orcid.bool("secret_set")) "set (leave blank to keep)" else "Client secret"; f["o_red"]!!.setText(orcid.str("redirect_uri"))
        val x = wm.obj("explanation"); wmText.text = listOf("why", "scope", "which", "account").map { x.str(it) }.filter { it.isNotEmpty() }.joinToString(" ")
        wmOn.isChecked = wm.bool("enabled"); wmMethod.setSelection(if (wm.str("method") == "bot_password") 1 else 0)
        f["wm_proj"]!!.setText(wm.str("project").ifEmpty { "en.wikipedia.org" }); f["wm_cid"]!!.setText(wm.str("client_id")); f["wm_bu"]!!.setText(wm.str("bot_user"))
        f["wm_sec"]!!.hint = if (wm.bool("secret_set")) "set (leave blank to keep)" else "OAuth client secret"; f["wm_bp"]!!.hint = if (wm.bool("bot_password_set")) "set (leave blank to keep)" else "Bot password"
        f["fd_pt"]!!.setText(dl.str("default")); f["fd_seeds"]!!.setText(dl.str("seeds"))
        country.setSelection(codes.indexOf(jur.str("node_country")) + 1)
        val a = jur.obj("active")
        jr.text = html(kvHtml(listOf("Rules pack" to a.str("version"), "Rules" to "${a.long("rules")} (${a.long("reviewed_rules")} reviewed, ${a.long("unreviewed_rules")} not yet)", "Maintainer" to a.str("maintainer"), "Updated" to a.str("updated"))))
        val m = intro.obj("mail")
        mail.text = html(kvHtml(listOf("Mailer ready" to if (m.bool("ready")) "yes" else "NO", "PHP" to m.str("php"), "sendmail" to m.str("sendmail"), "From address set" to if (m.bool("from_set")) "yes" else "no (PTOL_MAIL_FROM)", "Problems" to m.arr("problems").strings().joinToString("; ").ifEmpty { "none" })))
        f["cfg"]!!.setText(cfg.toString(2))
        loaded = true
    }

    fun setTheme(name: String) {
        Prefs.theme = name
        act("theme", "theme: ${themes.firstOrNull { it.first == name }?.second ?: name}") { it.post("/api/settings_file", jsonOf("theme" to name)) }
        requireActivity().recreate()                                                    // a theme is applied before the activity's views exist
    }

    private fun saveSecret(path: String, body: JSONObject, secretKey: String, ok: String) { act("save", ok) { it.post(path, body) }; f[secretKey]!!.setText(""); reload() }

    private fun saveWm() {
        val body = jsonOf("enabled" to wmOn.isChecked, "method" to if (wmMethod.selectedItemPosition == 1) "bot_password" else "oauth2", "project" to f["wm_proj"]!!.text.toString().trim(), "client_id" to f["wm_cid"]!!.text.toString().trim(),
            "client_secret" to f["wm_sec"]!!.text.toString().trim(), "bot_user" to f["wm_bu"]!!.text.toString().trim(), "bot_password" to f["wm_bp"]!!.text.toString().trim())
        act("Wikimedia", if (wmOn.isChecked) "Wikimedia login saved and ON: Wikipedia downloads sign in" else "Wikimedia login saved (off)") { it.post("/api/wikimedia_login", body) }
        f["wm_sec"]!!.setText(""); f["wm_bp"]!!.setText(""); reload()
    }

    private fun saveFolders(create: Boolean) {
        val pt = f["fd_pt"]!!.text.toString().trim(); val sd = f["fd_seeds"]!!.text.toString().trim(); val was = dl
        act("folders", "folders saved on the daemon's machine") { d ->
            if (pt != was.str("default")) d.post("/api/downloads_status", jsonOf("default" to pt, "create" to create))
            if (sd != was.str("seeds")) d.post("/api/downloads_status", jsonOf("seeds" to sd, "create" to create))
            Repo.refreshDownloads(d)
        }
        reload()
    }
}
