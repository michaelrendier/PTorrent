package com.ptolemy.ptorrent

import androidx.test.ext.junit.runners.AndroidJUnit4
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.Win
import com.ptolemy.ptorrent.windows.EditorFragment
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class EditorTest : UiTest() {
    private val run = System.currentTimeMillis().toString().takeLast(8)          // the test daemon outlives a run: file names must not repeat, or the app (rightly) asks to overwrite
    private fun get(path: String) = kotlinx.coroutines.runBlocking { Repo.requireDaemon().get(path) }

    @Test fun the_form_builds_a_document_and_a_hazard_asks_the_core_for_the_security_block() {
        launch().use { sc ->
            sc.show(Win.EDITOR)
            val ed = sc.fragment<EditorFragment>()
            sc.onActivity { ed.f["name"]!!.setText("Risky"); ed.f["seeds"]!!.setText("A https://x.org/a"); ed.hz["exploit_code"]!!.isChecked = true; ed.l3.isChecked = true; ed.f["s_embargo"]!!.setText("2027-06-01"); ed.f["s_contact"]!!.setText("0000-0002-1825-0097"); ed.rebuild() }
            TestEnv.waitFor(what = "the core's security block") { sc.get { ed.doc.has("security") } }
            val sec = sc.get { ed.doc.getJSONObject("security") }
            assertEquals(3, sec.getInt("level")); assertEquals("dual-use", sec.getString("classification")); assertEquals("AMBER+STRICT", sec.getJSONObject("labels").getString("tlp")); assertEquals("2027-06-01", sec.getString("embargo_until"))
            assertEquals("off", sc.get { ed.doc.getJSONObject("distribution").getString("seed_listing") })
        }
    }

    @Test fun the_core_judges_the_real_file_so_a_corpus_with_pages_gets_no_stub_warning() {
        launch().use { sc ->
            sc.show(Win.EDITOR)
            val ed = sc.fragment<EditorFragment>()
            sc.onActivity { ed.f["name"]!!.setText("Has pages"); ed.f["seeds"]!!.setText("A https://x.org/a"); ed.hz["credentials"]!!.isChecked = true; ed.rebuild() }
            TestEnv.waitFor(what = "warnings from the core") { sc.get { ed.warnings.isNotEmpty() } }
            val w = sc.get { ed.warnings.toList() }
            assertFalse("the pages were sent, so no stub complaint: $w", w.any { "neither `txt`" in it })
            assertTrue(w.any { "lawful_basis" in it })
        }
    }

    @Test fun check_with_the_core_accepts_a_good_file_and_refuses_a_bad_one() {
        launch().use { sc ->
            sc.show(Win.EDITOR)
            val ed = sc.fragment<EditorFragment>()
            sc.onActivity { ed.f["name"]!!.setText("Fine"); ed.f["seeds"]!!.setText("A https://x.org/a"); ed.checkCore() }
            TestEnv.waitFor(what = "the core's answer") { sc.get { ed.check.text.toString() }.contains("the core parses it") }
            sc.onActivity { ed.f["seeds"]!!.setText(""); ed.checkCore() }
            TestEnv.waitFor(what = "the core refuses") { val t = sc.get { ed.check.text.toString() }; t.contains("refuses") || t.contains("Pre-flight") || t.contains("neither") }
        }
    }

    @Test fun save_lands_in_the_library_and_opens_back_unchanged() {
        launch().use { sc ->
            sc.show(Win.EDITOR)
            val ed = sc.fragment<EditorFragment>()
            TestEnv.scripted().will("prompt", "android-saved-$run.ptorrent")
            sc.onActivity { ed.f["name"]!!.setText("Saved on a phone"); ed.f["seeds"]!!.setText("A https://x.org/a\nB https://x.org/b"); ed.f["desc"]!!.setText("two pages"); ed.save(false) }
            TestEnv.waitFor(10000, "in the library") { get("/api/library_list").getJSONArray("files").let { a -> (0 until a.length()).any { a.getJSONObject(it).getString("name") == "android-saved-$run.ptorrent" } } }
            val doc = get("/api/library_file?name=android-saved-$run.ptorrent").getJSONObject("doc")
            assertEquals("Saved on a phone", doc.getString("name")); assertEquals(2, doc.getJSONObject("crawl").getJSONArray("seeds").length())
            sc.onActivity { ed.loadLibrary() }
            TestEnv.waitFor(what = "listed") { sc.get { ed.lib.currentList.any { it.ref == "android-saved-$run.ptorrent" } } }
            sc.onActivity { ed.newDoc() }
            assertEquals("", sc.get { ed.f["name"]!!.text.toString() })
            sc.onActivity { ed.open(sc.get { ed.lib.currentList.first { it.ref == "android-saved-$run.ptorrent" } }) }
            TestEnv.waitFor(what = "reopened") { sc.get { ed.f["name"]!!.text.toString() } == "Saved on a phone" }
            assertEquals("two pages", sc.get { ed.f["desc"]!!.text.toString() }); assertEquals(1, sc.get { ed.f["seeds"]!!.text.toString().count { it == '\n' } })
        }
    }

    @Test fun overwrite_asks_first_and_apply_json_fills_the_form() {
        launch().use { sc ->
            sc.show(Win.EDITOR)
            val ed = sc.fragment<EditorFragment>()
            TestEnv.scripted().will("prompt", "twice-$run.ptorrent")
            sc.onActivity { ed.f["name"]!!.setText("Twice"); ed.f["seeds"]!!.setText("A https://x.org/a"); ed.save(false) }
            TestEnv.waitFor(10000) { sc.get { ed.libName } == "twice-$run.ptorrent" }
            sc.onActivity { ed.loadLibrary() }
            TestEnv.waitFor { sc.get { ed.lib.currentList.any { it.ref == "twice-$run.ptorrent" } } }
            TestEnv.scripted().will("prompt", "twice-$run.ptorrent"); TestEnv.scripted().will("confirm", false)
            sc.onActivity { ed.save(true) }
            TestEnv.waitFor(what = "the overwrite question") { TestEnv.scripted().asked.any { it.startsWith("confirm: Overwrite") } }
            sc.onActivity { ed.f["json"]!!.setText("""{"ptorrent_version":"1.2","type":"dataset","name":"From JSON","color":"cyan","primary_tags":["A","B"],"source":{"mode":"rest","endpoint":"https://api.example.org"},"distribution":{"seed_listing":"off","trackers":["t1"]}}"""); ed.applyJson() }
            assertEquals("From JSON", sc.get { ed.f["name"]!!.text.toString() }); assertEquals("https://api.example.org", sc.get { ed.f["endpoint"]!!.text.toString() }); assertEquals("A, B", sc.get { ed.f["tags"]!!.text.toString() }); assertEquals("t1", sc.get { ed.f["trackers"]!!.text.toString() })
        }
    }

    @Test fun the_sanitize_tab_has_the_cores_seventeen_expressions_and_writes_the_chosen() {
        launch().use { sc ->
            sc.show(Win.EDITOR)
            val ed = sc.fragment<EditorFragment>()
            assertEquals(17, sc.get { ed.san.size }); assertEquals(17, sc.get { ed.rules.size })
            val first = sc.get { ed.rules.first() }
            sc.onActivity { ed.f["name"]!!.setText("San"); ed.f["seeds"]!!.setText("A https://x.org/a"); ed.san[first.id]!!.isChecked = true; ed.f["san_script"]!!.setText("custom()"); ed.rebuild() }
            TestEnv.waitFor { sc.get { ed.doc.has("sanitize") } }
            val s = sc.get { ed.doc.getJSONObject("sanitize") }
            assertEquals(first.regex[0], s.getJSONObject("regex").getString(first.names[0])); assertEquals("custom()", s.getString("script"))
        }
    }

    @Test fun bad_modules_json_is_flagged_not_silently_dropped() {
        launch().use { sc ->
            sc.show(Win.EDITOR)
            val ed = sc.fragment<EditorFragment>()
            sc.onActivity { ed.type.setSelection(3); ed.f["name"]!!.setText("Mods"); ed.f["ev_j_expr"]!!.setText("a/b"); ed.f["ev_modules"]!!.setText("[{broken"); ed.rebuild() }
            TestEnv.waitFor { sc.get { ed.warnings.any { "modules is not valid JSON" in it } } }
        }
    }
}
