package com.ptolemy.ptorrent

import com.ptolemy.ptorrent.logic.*
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

private fun job(status: String = "QUEUED", progress: String = "{}", error: String = "", id: String = "j1", name: String = "Probe", type: String = "corpus", tlp: String = "CLEAR") =
    Job.from(JSONObject("""{"id":"$id","name":"$name","type":"$type","status":"$status","progress":$progress,"error":"$error","color":"blue","security":{"tlp":"$tlp"}}"""))

class JobsLogicTest {
    @Test fun progress_rules_match_the_web_page() {
        val a = jobProgress(job("RUNNING", """{"items":{"OK":8,"X":2},"studied":3,"skipped":1}"""))
        assertEquals(0.4, a.frac, 1e-9); assertEquals("4/10  ✓3  ✗1", a.text)
        assertEquals(Progress(0.0, "Waiting…"), jobProgress(job("QUEUED")))
        assertEquals(Progress(1.0, "5 rows"), jobProgress(job("DONE", """{"row_count":5}""")))
        assertEquals(Progress(0.0, "no network"), jobProgress(job("ERROR", error = "PRE-FLIGHT FAILED: no network\\nmore")))
        assertEquals("waiting for the TAP service: submitted (2 min)", jobProgress(job("RUNNING", """{"tap_phase":"submitted","waited_s":120}""")).text)
        assertEquals(1.0, jobProgress(job("SEEDING")).frac, 0.0)
        assertTrue(jobProgress(job("RUNNING", """{"items":{}}""")).frac == 0.0)         // no items: no division by zero
    }

    @Test fun note_is_appended_when_present() = assertEquals("1/1  ✓1  ✗0  · seeding", jobProgress(job("DONE", """{"items":{"OK":1},"studied":1,"seed_note":"seeding"}""")).text)

    @Test fun sigma_half_reads_the_tally() {
        assertEquals("–", sigmaHalf(job()))
        assertEquals("½ 25%", sigmaHalf(job("DONE", """{"tally":{"sigma_half_frac":0.25}}""")))
    }

    @Test fun tint_prefers_missing_then_running_then_done() {
        val missing = JSONObject("""{"problem":"files missing"}""")
        assertEquals(Tint.MISSING, tintOf(job("QUEUED"), missing))
        assertEquals(Tint.NONE, tintOf(job("QUEUED"), JSONObject("""{"problem":"x","ignored":true}""")))
        assertEquals(Tint.RUN, tintOf(job("RUNNING"), missing))                       // a running job is never "missing"
        assertEquals(Tint.DONE, tintOf(job("DONE"), null)); assertEquals(Tint.DONE, tintOf(job("SEEDING"), null)); assertEquals(Tint.NONE, tintOf(job("PAUSED"), null))
    }

    @Test fun filters_search_type_and_tlp_compose() {
        val jobs = listOf(job("RUNNING", id = "a", name = "Alpha"), job("DONE", id = "b", name = "Beta", type = "dataset"), job("ERROR", id = "c", name = "Gamma", tlp = "RED"))
        fun f(l: String) = JOB_FILTERS.first { it.label == l }
        assertEquals(3, visibleJobs(jobs, f("All")).size)
        assertEquals(listOf("a"), visibleJobs(jobs, f("Running")).map { it.id })
        assertEquals(listOf("b"), visibleJobs(jobs, f("Done")).map { it.id })
        assertEquals(listOf("c"), visibleJobs(jobs, f("Error")).map { it.id })
        assertEquals(listOf("c"), visibleJobs(jobs, f("All"), query = " gam ").map { it.id })
        assertEquals(listOf("b"), visibleJobs(jobs, f("All"), type = "dataset").map { it.id })
        assertEquals(listOf("c"), visibleJobs(jobs, f("All"), tlp = "RED").map { it.id })
        assertTrue(visibleJobs(jobs, f("Done"), query = "alpha").isEmpty())
    }

    @Test fun the_job_menu_follows_the_status_as_on_the_desktop() {
        fun on(j: Job, files: String? = null) = jobActions(j, files?.let { JSONObject(it) }).filter { it.second }.map { it.first }.toSet()
        assertEquals(setOf("Start", "Set location", "Remove from queue"), on(job("QUEUED")))
        assertEquals(setOf("Pause", "Stop", "Set location", "Remove from queue"), on(job("RUNNING")))
        assertTrue("Resume" in on(job("PAUSED")))
        val done = job("DONE", """{"artifact":"ab"}""")
        assertTrue("Seed" in on(done)); assertFalse("Encrypt seed" in on(done))
        val plain = """{"files":[{"name":"s","present":true}]}"""
        assertTrue("Encrypt seed" in on(done, plain) && "Move seed" in on(done, plain) && "Decrypt seed" !in on(done, plain))
        val locked = """{"files":[{"name":"s.ptenc","encrypted":true}]}"""
        assertTrue("Decrypt seed" in on(job("SEEDING", """{"artifact":"ab"}"""), locked) && "Stop seeding" in on(job("SEEDING", """{"artifact":"ab"}"""), locked))
        assertFalse("Move seed" in on(job("RUNNING"), plain))                              // not while it runs
    }

    @Test fun jobs_with_equal_content_are_equal_so_the_list_does_not_redraw_them() {
        assertEquals(job("RUNNING", """{"studied":1}"""), job("RUNNING", """{"studied":1}"""))
        assertNotEquals(job("RUNNING", """{"studied":1}"""), job("RUNNING", """{"studied":2}"""))
        assertNotEquals(job("RUNNING"), job("PAUSED"))
    }
}
