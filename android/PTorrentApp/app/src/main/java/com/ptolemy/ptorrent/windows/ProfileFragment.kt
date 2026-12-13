package com.ptolemy.ptorrent.windows

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.ArrayAdapter
import android.widget.CheckBox
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import com.google.android.material.textfield.TextInputEditText
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.*
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.util.Locale

/** A centred square crop at [size] px as PNG bytes (the web page does the same before it saves the avatar). */
fun squarePng(bmp: Bitmap, size: Int = 256): ByteArray {
    val side = minOf(bmp.width, bmp.height)
    val sq = Bitmap.createBitmap(bmp, (bmp.width - side) / 2, (bmp.height - side) / 2, side, side)
    val out = Bitmap.createScaledBitmap(sq, size, size, true)
    return ByteArrayOutputStream().also { out.compress(Bitmap.CompressFormat.PNG, 100, it) }.toByteArray()
}

/**
 * Profile: who you are to other researchers. Stored only on the daemon's machine. Only an email is required; emails, school mailboxes and phone numbers are never public:
 * a researcher with a verified ORCID and a "share" tick can read them.
 */
class ProfileFragment : PFragment() {
    override val title get() = "Profile"
    private lateinit var head: TextView
    private lateinit var view_: TextView
    private lateinit var avatar: ImageView
    private lateinit var emailBox: LinearLayout
    private lateinit var editBox: LinearLayout
    private lateinit var viewBox: LinearLayout
    private lateinit var primary: CheckBox
    private lateinit var primaryNote: TextView
    private var doc: JSONObject = JSONObject()
    private var emailStatus: JSONObject? = null
    private var newImage: ByteArray? = null
    private val f = HashMap<String, TextInputEditText>()
    private val share = HashMap<String, CheckBox>()
    private lateinit var country: Spinner
    private lateinit var introduce: CheckBox
    private val codes = Locale.getISOCountries().sortedBy { Locale("", it).displayCountry }
    val editing get() = editBox.visibility == View.VISIBLE

    private val pick = registerForActivityResult(ActivityResultContracts.GetContent()) { uri: Uri? ->
        if (uri == null) return@registerForActivityResult
        try {
            val bmp = requireContext().contentResolver.openInputStream(uri).use { BitmapFactory.decodeStream(it) } ?: throw IllegalStateException("not a picture")
            newImage = squarePng(bmp); avatar.setImageBitmap(BitmapFactory.decodeByteArray(newImage, 0, newImage!!.size))
            say("picture cropped to a centred 256 px square; it is saved when you press Save")
        } catch (e: Exception) { say("that file is not a picture this app can read", true) }
    }

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, state: Bundle?): View {
        val c = requireContext(); val box = ScrollBox.create(c)
        val top = LinearLayout(c).apply { orientation = LinearLayout.HORIZONTAL; gravity = android.view.Gravity.CENTER_VERTICAL }
        avatar = ImageView(c).apply { scaleType = ImageView.ScaleType.CENTER_CROP }
        top.addView(avatar, LinearLayout.LayoutParams(c.dp(72), c.dp(72)).also { it.marginEnd = c.dp(12) })
        head = c.label("", com.google.android.material.R.style.TextAppearance_Material3_TitleMedium); top.addView(head, LinearLayout.LayoutParams(0, -2, 1f))
        box.add(top)
        viewBox = LinearLayout(c).apply { orientation = LinearLayout.VERTICAL }
        view_ = c.label("", selectable = true); viewBox.addView(view_)
        emailBox = LinearLayout(c).apply { orientation = LinearLayout.VERTICAL }; viewBox.addView(emailBox)
        viewBox.addView(c.buttonRow(c.button("Edit profile") { setEditing(true) }, c.button("What peers see") { whatPeersSee() }))
        box.add(viewBox, 12)
        editBox = LinearLayout(c).apply { orientation = LinearLayout.VERTICAL; visibility = View.GONE }
        val spec = listOf("name" to "Name", "discipline" to "Discipline(s), one per line", "institution" to "Institution", "orcid" to "ORCID", "emails" to "Email(s): required, one per line",
            "school_emails" to "School / institute mailbox", "phones" to "Phone number", "social" to "Social media / links", "bio" to "About")
        for ((k, label) in spec) {
            val multi = k in setOf("discipline", "emails", "school_emails", "phones", "social", "bio")
            val (l, e) = c.input(label, multiline = multi); f[k] = e
            editBox.addView(l, LinearLayout.LayoutParams(-1, -2).also { it.topMargin = c.dp(8) })
            editBox.addView(CheckBox(c).apply { text = "share"; share[k] = this })
        }
        country = Spinner(c).apply { adapter = ArrayAdapter(c, android.R.layout.simple_spinner_dropdown_item, listOf("— country not set —") + codes.map { "${flagOf(it)}  ${Locale("", it).displayCountry}" }) }
        editBox.addView(c.note("Country (the rules of your country apply to cybersecurity seeds)")); editBox.addView(country)
        share["country"] = CheckBox(c).apply { text = "share" }; editBox.addView(share["country"])
        introduce = CheckBox(c).apply { text = "Introductions: when I download a seed from another researcher (or one of mine is downloaded), send my contact details to them" }; editBox.addView(introduce)
        editBox.addView(c.note("Email is the only required field. “share” = peers may see this field while you are online and seeding. Contact details start unshared."))
        editBox.addView(c.buttonRow(c.button("Upload image…") { pick.launch("image/*") }, c.button("Save / update current profile") { save() }, c.button("Cancel") { setEditing(false) }))
        box.add(editBox, 12)
        primary = CheckBox(c); primaryNote = c.note(""); box.add(primary, 12); box.add(primaryNote)
        primary.setOnClickListener { val on = primary.isChecked; act("primary", if (on) "this machine is now your primary machine" else "no primary machine selected") { it.post("/api/devices_api", jsonOf("action" to "primary", "id" to if (on) "host" else "")) }; reload() }
        return box
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) { reload() }

    fun reload() = load {
        val d = Repo.requireDaemon()
        doc = d.get("/api/profile")
        emailStatus = try { d.get("/api/email_api") } catch (_: Exception) { null }
        val dev = try { d.get("/api/devices_api") } catch (_: Exception) { null }
        val av = try { d.getBytes("/api/avatar") } catch (_: Exception) { null }
        if (view == null) return@load
        av?.let { avatar.setImageBitmap(BitmapFactory.decodeByteArray(it, 0, it.size)) }
        drawView(); drawEmails()
        val host = dev?.arr("devices")?.objects()?.firstOrNull { it.str("id") == "host" }
        primary.visibility = if (host != null) View.VISIBLE else View.GONE; primaryNote.visibility = primary.visibility
        if (host != null) {
            primary.text = "This daemon's machine (${host.str("name")}) is my primary machine"; primary.isChecked = dev.str("primary") == "host"
            primaryNote.text = "The primary machine is the one that holds your files and runs the daemon your other devices reach."
        }
    }

    private fun drawView() {
        val d = doc; val pub = d.obj("public")
        val flag = d.str("country").let { if (it.isEmpty()) "" else "${flagOf(it)} ${Locale("", it).displayCountry}" }
        head.text = "${d.str("name").ifEmpty { "No name yet" }}\n" + listOf(d.str("institution"), flag, if (d.str("orcid").isNotEmpty()) "ORCID ${d.str("orcid")}" else "").filter { it.isNotEmpty() }.joinToString(" · ").ifEmpty { "Your profile stays on this device." }
        fun row(k: String, label: String, v: Any?) = (label + if (pub.bool(k)) "" else "  [not shared]") to v
        view_.text = html(kvHtml(listOf(row("discipline", "Discipline(s)", d.arr("discipline").strings().joinToString(", ")), row("institution", "Institution", d.str("institution")), row("country", "Country", flag), row("orcid", "ORCID", d.str("orcid")),
            row("emails", "Email(s)", d.arr("emails").strings().joinToString(", ")), row("school_emails", "School / institute mailbox(es)", d.arr("school_emails").strings().joinToString(", ")), row("phones", "Phone(s)", d.arr("phones").strings().joinToString(", ")),
            row("social", "Social / links", d.arr("social").strings().joinToString("\n")), row("bio", "About", d.str("bio")))) + "<p><small>Stored only on the daemon's machine. ${if (d.str("updated").isNotEmpty()) "Last saved ${d.str("updated")}" else "Not saved yet."}</small></p>")
    }

    private fun drawEmails() {
        val c = requireContext(); emailBox.removeAllViews()
        val rows = emailStatus?.arr("emails")?.objects().orEmpty().associateBy { it.str("email").lowercase() }
        val googleReady = emailStatus?.bool("google_ready") == true
        for (e in doc.arr("emails").strings() + doc.arr("school_emails").strings()) {
            val r = rows[e.lowercase()]
            val line = LinearLayout(c).apply { orientation = LinearLayout.VERTICAL }
            if (r != null && r.bool("verified")) {
                val cross = when (r.opt("orcid_listed")) { true -> "also on your ORCID record"; false -> "not public on your ORCID record"; else -> "not cross-checked (sign in with ORCID)" }
                line.addView(c.label("✔ $e · verified (${r.str("method")}) · $cross"))
            } else {
                line.addView(c.label("$e · not verified"))
                val bs = mutableListOf<View>()
                if (googleReady || e.lowercase().endsWith("@gmail.com") || e.lowercase().endsWith("@googlemail.com")) bs += c.button("Verify with Google") { act("Google") { d -> val u = d.post("/api/google_begin", jsonOf("email" to e)).str("authorize_url"); startActivity(android.content.Intent(android.content.Intent.ACTION_VIEW, Uri.parse(u))) } }
                bs += c.button("Send link…") { act("email") { d -> val r2 = d.post("/api/email_api", jsonOf("action" to "start", "email" to e, "base" to d.base + "/")); Repo.say(if (r2.str("state") == "sent") "A link was sent to $e. Open it on the computer where PTorrent runs; it works once, for 24 hours." else "The message to $e is queued: ${r2.arr("problems").strings().joinToString("; ").ifEmpty { "the mailer is not ready" }}.", r2.str("state") != "sent") } }
                line.addView(c.buttonRow(*bs.toTypedArray()))
            }
            emailBox.addView(line, LinearLayout.LayoutParams(-1, -2).also { it.topMargin = c.dp(6) })
        }
        if (emailStatus?.bool("orcid_verified") == true && rows.values.any { it.bool("verified") }) emailBox.addView(c.button("Check against ORCID again") { act("recheck", "checked against your ORCID record") { it.post("/api/email_api", jsonOf("action" to "recheck")) }; reload() })
    }

    private fun whatPeersSee() = act("profile") { d ->
        val r = d.get("/api/profile_public")
        Repo.say(r.keys().asSequence().map { "$it: ${r.opt(it)}" }.filter { !it.endsWith(": ") }.joinToString("  "))
    }

    fun setEditing(on: Boolean) {
        editBox.visibility = if (on) View.VISIBLE else View.GONE; viewBox.visibility = if (on) View.GONE else View.VISIBLE
        if (!on) return
        val d = doc; newImage = null
        for (k in listOf("name", "institution", "orcid", "bio")) f[k]!!.setText(d.str(k))
        for (k in listOf("discipline", "emails", "school_emails", "phones", "social")) f[k]!!.setText(d.arr(k).strings().joinToString("\n"))
        country.setSelection(codes.indexOf(d.str("country")) + 1)
        for ((k, cb) in share) cb.isChecked = d.obj("public").bool(k)
        introduce.isChecked = d.opt("introduce") != false
    }

    fun collect(): JSONObject = JSONObject().apply {
        for (k in listOf("name", "institution", "orcid")) put(k, f[k]!!.text.toString().trim())
        put("bio", f["bio"]!!.text.toString())
        for (k in listOf("discipline", "emails", "school_emails", "phones", "social")) put(k, jsonArrayOf(lines(f[k]!!.text.toString())))
        put("country", codes.getOrNull(country.selectedItemPosition - 1) ?: "")
        put("introduce", introduce.isChecked)
        put("public", JSONObject().also { p -> share.forEach { (k, cb) -> p.put(k, cb.isChecked) } })
    }

    private fun save() {
        val body = collect(); val img = newImage
        act("profile", "profile saved on the daemon's machine") { d ->
            d.post("/api/profile", body)
            if (img != null) d.postRaw("/api/avatar", img, "image/png")
        }
        setEditing(false); reload()
    }
}
