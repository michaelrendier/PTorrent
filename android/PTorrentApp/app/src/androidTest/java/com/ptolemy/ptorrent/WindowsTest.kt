package com.ptolemy.ptorrent

import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.ptolemy.ptorrent.data.Prefs
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.Win
import com.ptolemy.ptorrent.windows.*
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/** Every window against the real test daemon (android/tools/test_daemon.py): what it shows, what it asks the daemon, what it does with the answer. Dialogs are scripted. */
@RunWith(AndroidJUnit4::class)
class WindowsTest : UiTest() {
    private fun get(path: String) = kotlinx.coroutines.runBlocking { Repo.requireDaemon().get(path) }
    private fun post(path: String, body: JSONObject) = kotlinx.coroutines.runBlocking { Repo.requireDaemon().post(path, body) }
    private fun texts(v: android.view.View) = viewsOf(v) { it is TextView }.joinToString("\n") { (it as TextView).text }
    private fun buttons(v: android.view.View) = viewsOf(v) { it is com.google.android.material.button.MaterialButton }.map { (it as com.google.android.material.button.MaterialButton).text.toString() }

    @Test fun jobs_filter_chips_search_and_counts() {
        launch().use { sc ->
            sc.show(Win.JOBS)
            val f = sc.fragment<JobsFragment>()
            TestEnv.waitFor(what = "rows") { sc.get { f.rows.size } >= 60 }
            val all = Repo.snapshot.value!!.jobs
            sc.onActivity { a -> a.findViewById<com.google.android.material.textfield.TextInputEditText>(R.id.search).setText("Seed me") }
            TestEnv.waitFor(what = "search") { sc.get { f.rows.map { it.job.name } } == listOf("Seed me") }
            sc.onActivity { a -> a.findViewById<com.google.android.material.textfield.TextInputEditText>(R.id.search).setText("") }
            sc.onActivity { a -> val g = a.findViewById<com.google.android.material.chip.ChipGroup>(R.id.chips); (0 until g.childCount).map { g.getChildAt(it) as com.google.android.material.chip.Chip }.first { it.text == "Done" }.performClick() }
            TestEnv.waitFor(what = "done filter") { sc.get { f.rows.map { it.job.status }.toSet() } == setOf("DONE") }
            assertEquals(all.count { it.status == "DONE" }, sc.get { f.rows.size })
        }
    }

    @Test fun a_done_job_can_be_seeded_and_unseeded_from_its_card() {
        launch().use { sc ->
            sc.show(Win.JOBS)
            val j = Repo.snapshot.value!!.jobs.first { it.name == "Seed me" }
            sc.onActivity { a -> (a.supportFragmentManager.findFragmentByTag("root") as JobsFragment).open(j) }
            TestEnv.waitFor { sc.get { it.depth() } == 1 }
            val card = sc.fragment<JobDetailFragment>()
            TestEnv.waitFor(what = "buttons") { sc.get { viewsOf(card.view!!) { it is com.google.android.material.button.MaterialButton && it.text == "Seed" && it.isEnabled }.isNotEmpty() } }
            sc.onActivity { assertTrue(card.view!!.clickText("Seed")) }
            TestEnv.waitFor(10000, "SEEDING") { jobStatus("Seed me") == "SEEDING" }
            TestEnv.waitFor(what = "the card follows the job") { sc.get { "Stop seeding" in buttons(card.view!!) } }
            sc.onActivity { assertTrue(card.view!!.clickText("Stop seeding")) }
            TestEnv.waitFor(10000, "back to DONE") { jobStatus("Seed me") == "DONE" }
        }
    }

    @Test fun the_job_card_tabs_load_their_data() {
        launch().use { sc ->
            sc.show(Win.JOBS)
            val j = Repo.snapshot.value!!.jobs.first { it.name == "Queued one" }
            sc.onActivity { a -> (a.supportFragmentManager.findFragmentByTag("root") as JobsFragment).open(j) }
            TestEnv.waitFor { sc.get { it.depth() } == 1 }
            val card = sc.fragment<JobDetailFragment>()
            assertTrue(sc.get { card.overview.text.toString().contains("Queued one") })
            sc.onActivity { card.pager.currentItem = 2 }
            TestEnv.waitFor(what = "evaluation text") { sc.get { card.evalText.text.toString().contains("no evaluation modules") } }
            sc.onActivity { card.pager.currentItem = 4 }
            TestEnv.waitFor { sc.get { card.secInfo.text.toString().contains("TLP") } }
            assertFalse("no seed yet: the country box is off", sc.get { card.country.isEnabled })
            sc.onActivity { card.pager.currentItem = 3 }
            TestEnv.waitFor(what = "custody rows") { sc.get { card.custodyList.adapter!!.itemCount } >= 1 }
        }
    }

    @Test fun the_jurisdiction_check_on_a_job_with_a_seed() {
        launch().use { sc ->
            sc.show(Win.JOBS)
            val j = Repo.snapshot.value!!.jobs.first { it.name == "Seed me" }
            sc.onActivity { a -> (a.supportFragmentManager.findFragmentByTag("root") as JobsFragment).open(j) }
            TestEnv.waitFor { sc.get { it.depth() } == 1 }
            val card = sc.fragment<JobDetailFragment>()
            sc.onActivity { card.pager.currentItem = 4 }
            TestEnv.waitFor { sc.get { card.country.isEnabled } }
            sc.onActivity { card.country.setSelection(1 + java.util.Locale.getISOCountries().sortedBy { java.util.Locale("", it).displayCountry }.indexOf("DE")) }
            TestEnv.waitFor(what = "the decision") { sc.get { card.decision.text.toString().contains("rules pack") } }
        }
    }

    @Test fun removing_a_job_asks_first_and_takes_it_out_of_the_queue_only() {
        rpc("add", jsonOf("ptorrent" to JSONObject("""{"ptorrent_version":"1.2","type":"corpus","bin":"r.bin","txt":"r.txt","color":"blue","primary_tags":["X"],"name":"Remove me"}"""), "start" to false))
        launch().use { sc ->
            sc.show(Win.JOBS)
            TestEnv.waitFor { Repo.snapshot.value!!.jobs.any { it.name == "Remove me" } }
            val j = Repo.snapshot.value!!.jobs.first { it.name == "Remove me" }
            TestEnv.scripted().will("confirm", false)
            sc.onActivity { JobOps.remove(it, j) }
            Thread.sleep(500); assertTrue("declined: the job stays", Repo.snapshot.value!!.jobs.any { it.name == "Remove me" })
            TestEnv.scripted().will("confirm", true)
            sc.onActivity { JobOps.remove(it, j) }
            TestEnv.waitFor(10000, "removed") { Repo.snapshot.value!!.jobs.none { it.name == "Remove me" } }
        }
    }

    @Test fun long_press_selects_and_the_selection_survives_a_refresh() {
        launch().use { sc ->
            sc.show(Win.JOBS)
            val f = sc.fragment<JobsFragment>()
            TestEnv.waitFor { sc.get { f.rows.size } >= 3 }
            sc.onActivity { a -> a.findViewById<RecyclerView>(R.id.list).findViewHolderForAdapterPosition(0)!!.itemView.performLongClick() }
            TestEnv.waitFor(what = "selected") { sc.get { f.selectedJobs().size } == 1 }
            Repo.refreshNow(); Thread.sleep(600)
            assertEquals(1, sc.get { f.selectedJobs().size })
            sc.onActivity { a -> a.findViewById<RecyclerView>(R.id.list).findViewHolderForAdapterPosition(1)!!.itemView.performClick() }
            TestEnv.waitFor { sc.get { f.selectedJobs().size } == 2 }
        }
    }

    @Test fun seeding_lists_the_artifact_and_opens_it_as_a_card() {
        launch().use { sc ->
            sc.show(Win.SEEDING)
            val f = sc.fragment<SeedingFragment>()
            TestEnv.waitFor(what = "the artifact") { sc.get { f.shown.size } >= 1 }
            val row = sc.get { f.shown.first() }
            assertEquals("seed.txt", row.name)
            sc.onActivity { f.open(row) }
            TestEnv.waitFor { sc.get { it.depth() } == 1 }
            assertEquals(listOf("Seed (off)", "Seed (anon)", "Seed (identified)", "Unseed"), sc.get { buttons(it.top().view!!) })
        }
    }

    @Test fun phonebook_searches_filters_and_a_vote_needs_a_verified_identity() {
        launch().use { sc ->
            sc.show(Win.PHONEBOOK)
            val f = sc.fragment<PhonebookFragment>()
            TestEnv.waitFor(what = "entries") { sc.get { f.shown.size } >= 3 }
            sc.onActivity { f.query.setText("Queued one") }
            TestEnv.waitFor(what = "filtered") { sc.get { f.shown.map { it.name } } == listOf("Queued one") }
            val e = sc.get { f.shown.first() }
            sc.onActivity { f.open(e) }
            TestEnv.waitFor { sc.get { it.depth() } == 1 }
            sc.onActivity { assertTrue(it.top().view!!.clickText("▲ vote")) }
            TestEnv.waitFor(what = "the daemon's refusal in words") { lastMessageContains("requires a VERIFIED ORCID identity") }
            assertTrue(messages.any { it.startsWith("⚠") })
        }
    }

    @Test fun custody_shows_a_valid_chain_and_its_transaction_count() {
        launch().use { sc ->
            sc.show(Win.CUSTODY)
            val f = sc.fragment<CustodyFragment>()
            TestEnv.waitFor(what = "the chain") { sc.get { f.head.text.toString() }.contains("✓ valid") }
            val n = sc.get { f.head.text.toString() }.lines().last().substringBefore(" ").toInt()
            assertEquals(n, sc.get { f.shown.size })
            assertTrue(n >= 1)
        }
    }

    @Test fun requests_are_empty_and_the_tabs_change_the_words() {
        launch().use { sc ->
            sc.show(Win.REQUESTS)
            val f = sc.fragment<RequestsFragment>()
            TestEnv.waitFor(what = "empty") { sc.get { f.emptyView.visibility } == android.view.View.VISIBLE }
            assertEquals("No incoming requests.", sc.get { f.emptyView.text.toString() })
            sc.onActivity { viewsOf(f.view!!) { it is com.google.android.material.chip.Chip && it.text == "outgoing" }.first().performClick() }
            TestEnv.waitFor { sc.get { f.emptyView.text.toString() } == "No outgoing requests." }
        }
    }

    @Test fun friends_draw_every_state_and_a_bad_address_is_reported() {
        launch().use { sc ->
            sc.show(Win.FRIENDS)
            val f = sc.fragment<FriendsFragment>()
            sc.onActivity {
                f.draw(JSONObject("""{"me":{"address":"100.1.2.3:8801","problem":""},"friends":[
                    {"id":"a","state":"incoming","email":"in@x.org","name":"In","address":"1.2.3.4:8801"},
                    {"id":"b","state":"friends","email":"f@x.org","name":"Fri","presence":{"color":"green","label":"ONLINE"},"unread":2,"queued":1,"share":true,"safety_code":"1234-5678"},
                    {"id":"c","state":"outgoing","email":"o@x.org","last_error":"refused"},{"id":"d","state":"declined","email":"d@x.org"}]}"""))
            }
            val text = sc.get { texts(f.listBox) + "\n" + buttons(f.listBox).joinToString("\n") }
            for (s in listOf("Waiting for your answer (1)", "Friends (1)", "Chat (2 new)", "Requests you sent", "not delivered: refused", "Declined or removed (1)", "message(s) waiting")) assertTrue("missing: $s", s in text)
            assertEquals("100.1.2.3:8801", sc.get { f.addr.text.toString() })
            sc.onActivity { f.f["email"]!!.setText("someone@example.org"); f.f["addr"]!!.setText("not an address") }
            sc.onActivity { assertTrue(f.view!!.clickText("Send friend request")) }
            TestEnv.waitFor(what = "the daemon's words") { lastMessageContains("is required") }
        }
    }

    @Test fun a_chat_opens_as_a_card_and_draws_messages() {
        launch().use { sc ->
            sc.show(Win.FRIENDS)
            val friend = JSONObject("""{"id":"f1","name":"Fri","email":"f@x.org","safety_code":"1234-5678"}""")
            sc.onActivity { it.push(ChatFragment.of(friend)) }
            TestEnv.waitFor { sc.get { it.depth() } == 1 && sc.title() == "Chat: Fri" }
            val chat = sc.fragment<ChatFragment>()
            sc.onActivity { chat.draw(listOf(JSONObject("""{"dir":"out","text":"hello <b>","ts":"2026-12-12T10:00:00","state":"queued"}"""), JSONObject("""{"dir":"in","text":"hi","ts":"2026-12-12T10:01:00"}"""))) }
            val t = sc.get { texts(chat.view!!) }
            assertTrue("hello <b>" in t && "waiting: they are not reachable" in t && "hi" in t && "1234-5678" in t)
        }
    }

    @Test fun users_shows_the_devices_and_makes_an_invite_qr() {
        launch().use { sc ->
            sc.show(Win.USERS)
            val f = sc.fragment<UsersFragment>()
            TestEnv.waitFor(what = "devices") { sc.get { texts(f.devBox) }.contains("(this device)") }
            assertFalse("the host device can never be revoked here", "Revoke" in sc.get { buttons(f.devBox) })
            sc.onActivity { f.nameIn.setText("Phone"); assertTrue(f.view!!.clickText("New device QR")) }
            TestEnv.waitFor(what = "the QR") { sc.get { f.qrImage.drawable != null } }
            assertTrue("#enroll=" in sc.get { f.qrText.text.toString() })
        }
    }

    @Test fun users_set_orcid_reports_the_cores_words_for_a_bad_iD() {
        launch().use { sc ->
            sc.show(Win.USERS)
            val f = sc.fragment<UsersFragment>()
            sc.onActivity { f.orcidIn.setText("0000-0000-0000-0000"); assertTrue(f.view!!.clickText("Set ORCID")) }
            TestEnv.waitFor(what = "the core's words") { lastMessageContains("ISO 7064 check failed") }
        }
    }

    @Test fun profile_saves_and_reloads_with_share_ticks() {
        launch().use { sc ->
            sc.show(Win.PROFILE)
            val f = sc.fragment<ProfileFragment>()
            TestEnv.waitFor(what = "profile loaded") { sc.get { f.head.text.toString() }.isNotEmpty() }
            sc.onActivity { f.setEditing(true); f.f["name"]!!.setText("Ada Tester"); f.f["emails"]!!.setText("ada@example.org"); f.f["institution"]!!.setText("Analytical Engines"); f.share["institution"]!!.isChecked = true }
            sc.onActivity { assertTrue(f.view!!.clickText("Save / update current profile")) }
            TestEnv.waitFor(10000, "saved") { get("/api/profile").optString("name") == "Ada Tester" }
            val got = get("/api/profile")
            assertEquals("ada@example.org", got.getJSONArray("emails").getString(0)); assertTrue(got.getJSONObject("public").getBoolean("institution")); assertFalse(got.getJSONObject("public").optBoolean("emails"))
            TestEnv.waitFor(what = "view mode again") { sc.get { !f.editing } }
        }
    }

    @Test fun a_picture_is_cropped_to_a_centred_256_square() {
        val bmp = android.graphics.Bitmap.createBitmap(400, 200, android.graphics.Bitmap.Config.ARGB_8888).apply { eraseColor(android.graphics.Color.rgb(51, 102, 153)) }
        val png = squarePng(bmp)
        val back = android.graphics.BitmapFactory.decodeByteArray(png, 0, png.size)
        assertEquals(256, back.width); assertEquals(256, back.height)
    }

    @Test fun settings_round_trip_and_secrets_are_write_only() {
        launch().use { sc ->
            sc.show(Win.SETTINGS)
            val f = sc.fragment<SettingsFragment>()
            TestEnv.waitFor(what = "settings loaded") { sc.get { f.loaded } }
            for (k in listOf("g_secret", "o_secret", "wm_sec", "wm_bp")) {
                val e = sc.get { f.f[k]!! }
                assertEquals("$k must be a password box", android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD, sc.get { e.inputType and android.text.InputType.TYPE_MASK_VARIATION })
                assertEquals("$k must be empty (the daemon never says a secret)", "", sc.get { e.text.toString() })
            }
            sc.onActivity { f.auto.performClick() }
            TestEnv.waitFor(10000, "auto-seed saved") { get("/api/settings_file").optBoolean("auto_seed") }
            post("/api/settings_file", jsonOf("auto_seed" to false))
        }
    }

    @Test fun changing_the_theme_is_kept_here_and_on_the_daemon() {
        launch().use { sc ->
            sc.show(Win.SETTINGS)
            val f = sc.fragment<SettingsFragment>()
            TestEnv.waitFor { sc.get { f.loaded } }
            sc.onActivity { f.setTheme("light") }
            TestEnv.waitFor(10000, "the daemon has the theme") { get("/api/settings_file").optString("theme") == "light" }
            assertEquals("light", Prefs.theme)
            post("/api/settings_file", jsonOf("theme" to "red-blue"))
        }
    }

    @Test fun log_shows_new_events_and_help_has_its_sections() {
        launch().use { sc ->
            sc.show(Win.LOG)
            val f = sc.fragment<LogFragment>()
            rpc("add", jsonOf("ptorrent" to JSONObject("""{"ptorrent_version":"1.2","type":"corpus","bin":"l.bin","txt":"l.txt","color":"blue","primary_tags":["X"],"name":"Log probe"}"""), "start" to false))
            TestEnv.waitFor(10000, "an event row") { sc.get { f.shown.any { it.kind == "JOB_ADDED" } } }
            sc.show(Win.HELP)
            val t = sc.get { texts(it.top().view!!) }
            for (s in HelpFragment.SECTIONS) assertTrue("help is missing: $s", s in t)
        }
    }
}
