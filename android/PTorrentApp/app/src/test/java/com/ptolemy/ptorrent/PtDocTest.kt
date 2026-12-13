package com.ptolemy.ptorrent

import com.ptolemy.ptorrent.logic.*
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

private fun rules(): List<PtDoc.Rule> = listOf(
    PtDoc.Rule("control", "Clean characters", "remove", "d", listOf("Clean characters"), listOf("[\\x00-\\x08]"), listOf("remove")),
    PtDoc.Rule("hyphen", "Rejoin hyphens", "remove", "d", listOf("Rejoin hyphens"), listOf("(?<=[a-z])-\\n"), listOf("remove")))

class PtDocTest {
    @Test fun slug_clean_and_seeds() {
        assertEquals("wave-mechanics", PtDoc.slug("Wave  Mechanics!")); assertEquals("untitled", PtDoc.slug(""))
        val c = PtDoc.clean(JSONObject("""{"a":"","b":[null,0,false],"c":{"d":""}}""")) as JSONObject
        assertEquals("""{"b":[0,false]}""", c.toString())
        assertEquals(listOf("WAVES" to "https://x.org/a", "" to "https://y.org/b"), PtDoc.parseSeeds("WAVES https://x.org/a\nhttps://y.org/b\n\n"))
        assertEquals("A u\nv", PtDoc.seedsText(listOf("A" to "u", "" to "v")))
    }

    @Test fun a_corpus_gets_a_bin_and_a_distribution() {
        val s = PtDoc.State(name = "Wave mechanics", seeds = listOf("W" to "https://x.org"), tags = listOf("PHYS"))
        val d = PtDoc.build(s)
        assertEquals("monad_wave-mechanics.bin", d.getString("bin")); assertEquals("W", d.getJSONObject("crawl").getJSONArray("seeds").getJSONObject(0).getString("tag"))
        assertEquals("off", d.getJSONObject("distribution").getString("seed_listing")); assertEquals("1.2", d.getString("ptorrent_version"))
        assertFalse(d.has("security")); assertFalse(d.has("sanitize"))
    }

    @Test fun an_evaluation_carries_the_sigma_table_and_a_restricted_file_is_never_listed() {
        val s = PtDoc.State(type = "evaluation", name = "E", evaluation = JSONObject("""{"j_expr":"a/b"}"""), seedListing = "opt-in")
        val sec = JSONObject("""{"classification":"restricted","level":2,"labels":{"tlp":"AMBER"}}""")
        val d = PtDoc.build(s, security = sec)
        assertEquals("causality", d.getJSONObject("evaluation").getJSONObject("σ_table").getString("½")); assertEquals("off", d.getJSONObject("distribution").getString("seed_listing"))
        assertEquals("opt-in", PtDoc.build(s).getJSONObject("distribution").getString("seed_listing"))
    }

    @Test fun unknown_keys_survive_a_round_trip() {
        val doc = JSONObject("""{"ptorrent_version":"1.2","type":"dataset","name":"D","color":"blue","primary_tags":["X"],"source":{"mode":"rest","endpoint":"https://e","future_field":7},"custom_top":{"keep":"me"},"distribution":{"seed_listing":"off","trackers":[],"extra_d":1}}""")
        val out = PtDoc.build(PtDoc.read(doc, rules()), rules())
        assertEquals("me", out.getJSONObject("custom_top").getString("keep")); assertEquals(7, out.getJSONObject("source").getInt("future_field")); assertEquals(1, out.getJSONObject("distribution").getInt("extra_d"))
        assertEquals("https://e", out.getJSONObject("source").getString("endpoint")); assertEquals("D", out.getString("name"))
    }

    @Test fun sanitize_writes_every_expression_in_full_and_reads_back() {
        val s = PtDoc.State(type = "corpus", name = "S", sanRules = listOf("control", "hyphen"), sanExtra = mapOf("mine" to ("x+" to "remove")), sanScript = "print(1)")
        val block = PtDoc.sanitizeBlock(s, rules())!!
        assertEquals("python-re", block.getString("dialect")); assertEquals("[\\x00-\\x08]", block.getJSONObject("regex").getString("Clean characters")); assertEquals("x+", block.getJSONObject("regex").getString("mine")); assertEquals("print(1)", block.getString("script"))
        val back = PtDoc.read(JSONObject().put("type", "corpus").put("name", "S").put("sanitize", block), rules())
        assertEquals(listOf("control", "hyphen"), back.sanRules); assertEquals(mapOf("mine" to ("x+" to "remove")), back.sanExtra); assertEquals("print(1)", back.sanScript)
        assertNull(PtDoc.sanitizeBlock(PtDoc.State(sanScript = "  "), rules()))
        block.getJSONObject("regex").put("Clean characters", "changed")                          // an edited expression is no longer the catalogue one
        assertFalse("control" in PtDoc.read(JSONObject().put("type", "corpus").put("sanitize", block), rules()).sanRules)
    }

    @Test fun sanitize_only_for_corpus_dataset_transfer() {
        val s = PtDoc.State(type = "phonebook", name = "P", phonebook = JSONObject("""{"dataset_url":"https://d"}"""), sanRules = listOf("control"))
        assertFalse(PtDoc.build(s, rules()).has("sanitize"))
        s.type = "dataset"; assertTrue(PtDoc.build(s, rules()).has("sanitize"))
    }

    @Test fun the_core_is_sent_the_real_file_not_a_stub() {
        val s = PtDoc.State(name = "N", hazards = listOf("exploit_code"), level3 = true, embargoUntil = "2027-01-01", contactOrcid = "0000-0002-1825-0097", cwe = listOf("CWE-79"), seeds = listOf("A" to "https://x.org/a"), bin = "b.bin")
        val a = PtDoc.answersForCore(s)
        assertEquals("exploit_code", a.getJSONArray("hazards").getString(0)); assertTrue(a.getBoolean("level3_test")); assertEquals("CWE-79", a.getJSONArray("cwe").getString(0))
        assertEquals("https://x.org/a", a.getJSONArray("seeds").getJSONObject(0).getString("url")); assertEquals("b.bin", a.getString("bin"))
    }

    @Test fun the_sanitizer_asset_is_the_cores_catalogue_shape() {
        val f = java.io.File("src/main/assets/sanitizers.json")
        assertTrue("run android/tools/gen_sanitizers.py", f.exists())
        val rs = JSONArray(f.readText()).objects()
        assertEquals(17, rs.size)
        for (r in rs) { assertEquals(r.arr("names").length(), r.arr("regex").length()); assertEquals(r.arr("names").length(), r.arr("actions").length()); assertTrue(r.str("id").isNotEmpty()) }
        assertEquals(rs.size, rs.map { it.str("id") }.toSet().size)
    }
}
