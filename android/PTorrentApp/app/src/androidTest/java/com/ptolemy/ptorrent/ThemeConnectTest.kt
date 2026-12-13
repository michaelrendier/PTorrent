package com.ptolemy.ptorrent

import android.content.res.Resources
import android.view.ContextThemeWrapper
import androidx.core.graphics.ColorUtils
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.google.android.material.color.MaterialColors
import com.ptolemy.ptorrent.data.Prefs
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.MainActivity
import com.ptolemy.ptorrent.ui.Win
import com.ptolemy.ptorrent.ui.themeRes
import com.ptolemy.ptorrent.windows.ConnectFragment
import com.ptolemy.ptorrent.windows.WizardFragment
import com.ptolemy.ptorrent.windows.needsWizard
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ThemeConnectTest : UiTest() {
    private fun get(path: String, ctxBase: String = TestEnv.base, tok: String = TestEnv.token) = kotlinx.coroutines.runBlocking { com.ptolemy.ptorrent.net.Daemon(ctxBase, tok).get(path) }
    private fun post(path: String, body: JSONObject, tok: String = TestEnv.token) = kotlinx.coroutines.runBlocking { com.ptolemy.ptorrent.net.Daemon(TestEnv.base, tok).post(path, body) }

    private fun contrast(a: Int, b: Int) = ColorUtils.calculateContrast(ColorUtils.setAlphaComponent(a, 255), ColorUtils.setAlphaComponent(b, 255))

    @Test fun every_theme_keeps_text_readable_on_every_surface() {
        val ctx = TestEnv.ctx
        for (name in listOf("red-blue", "darker-blue", "darker-red", "light")) {
            val t = ContextThemeWrapper(ctx, themeRes(name))
            fun c(attr: Int) = MaterialColors.getColor(t, attr, 0)
            val m = com.google.android.material.R.attr.colorSurface
            val pairs = listOf(
                "onSurface/surface" to (c(com.google.android.material.R.attr.colorOnSurface) to c(m)),
                "onBackground/background" to (c(com.google.android.material.R.attr.colorOnBackground) to c(android.R.attr.colorBackground)),
                "onSurfaceVariant/surface" to (c(com.google.android.material.R.attr.colorOnSurfaceVariant) to c(m)),
                "onPrimary/primary" to (c(com.google.android.material.R.attr.colorOnPrimary) to c(com.google.android.material.R.attr.colorPrimary)),
                "onPrimaryContainer/primaryContainer" to (c(com.google.android.material.R.attr.colorOnPrimaryContainer) to c(com.google.android.material.R.attr.colorPrimaryContainer)),
                "onSecondaryContainer/secondaryContainer" to (c(com.google.android.material.R.attr.colorOnSecondaryContainer) to c(com.google.android.material.R.attr.colorSecondaryContainer)),
                "onErrorContainer/errorContainer" to (c(com.google.android.material.R.attr.colorOnErrorContainer) to c(com.google.android.material.R.attr.colorErrorContainer)))
            for ((label, p) in pairs) if (p.first != 0 && p.second != 0) assertTrue("$name $label contrast ${"%.2f".format(contrast(p.first, p.second))} < 4.5", contrast(p.first, p.second) >= 4.5)
            // The web page documents border >= 3:1 on the dark themes. Its Light theme border (#c9d5e8 on white) is 1.4:1 by design: tested as the web has it, flagged in TODO.md.
            val need = if (name == "light") 1.3 else 3.0
            assertTrue("$name: the card outline vs the surface is ${"%.2f".format(contrast(c(com.google.android.material.R.attr.colorOutline), c(m)))}, needs $need", contrast(c(com.google.android.material.R.attr.colorOutline), c(m)) >= need)
        }
    }

    @Test fun every_theme_launches_the_app() {
        for (name in listOf("red-blue", "darker-blue", "darker-red", "light")) {
            Prefs.theme = name
            launch().use { sc -> sc.show(Win.JOBS); TestEnv.waitFor { Repo.snapshot.value != null }; Shots.take("theme-$name") }
        }
        Prefs.theme = "red-blue"
    }

    @Test fun a_wrong_token_is_refused_in_words_and_the_right_one_opens_jobs() {
        Prefs.forget()
        Repo.configure("", "")
        androidx.test.core.app.ActivityScenario.launch(MainActivity::class.java).use { sc ->
            TestEnv.waitFor(what = "the connect screen") { sc.get { it.toolbar.title.toString() } == "Connect to your daemon" }
            assertEquals("the menu is locked until there is a daemon to talk to", androidx.drawerlayout.widget.DrawerLayout.LOCK_MODE_LOCKED_CLOSED, sc.get { it.drawer.getDrawerLockMode(androidx.core.view.GravityCompat.START) })
            val f = sc.fragment<ConnectFragment>()
            val addr = sc.get { viewsOf(f.view!!) { it is com.google.android.material.textfield.TextInputEditText }.map { it as com.google.android.material.textfield.TextInputEditText } }
            sc.onActivity { addr[0].setText(TestEnv.base); addr[1].setText("x".repeat(43)); assertTrue(f.view!!.clickText("Connect")) }
            TestEnv.waitFor(10000, "refusal") { sc.get { viewsOf(f.view!!) { it is android.widget.TextView && it.text.contains("401") || it is android.widget.TextView && it.text.contains("token") }.isNotEmpty() } || lastMessageContains("HTTP 401") || lastMessageContains("token") }
            assertFalse(Prefs.configured)
            sc.onActivity { addr[1].setText(TestEnv.token); assertTrue(f.view!!.clickText("Connect")) }
            TestEnv.waitFor(15000, "Jobs after a good token") { sc.get { it.toolbar.title.toString() } == "Jobs" }
            assertTrue(Prefs.configured); assertEquals(TestEnv.token, Prefs.token)
        }
    }

    @Test fun a_qr_invite_enrols_the_phone_and_the_device_credential_then_works() {
        val invite = post("/api/devices_api", jsonOf("action" to "invite", "base" to TestEnv.base, "name" to "Test phone"))
        val url = invite.getString("url")
        assertTrue("#enroll=" in url)
        Prefs.forget(); Repo.configure("", "")
        androidx.test.core.app.ActivityScenario.launch(MainActivity::class.java).use { sc ->
            TestEnv.waitFor { sc.get { it.toolbar.title.toString() } == "Connect to your daemon" }
            val f = sc.fragment<ConnectFragment>()
            sc.onActivity { f.join(url) }
            TestEnv.waitFor(10000, "a pending device on the daemon") { get("/api/devices_api").getJSONArray("devices").let { a -> (0 until a.length()).any { a.getJSONObject(it).getString("status") == "pending" } } }
            val pending = get("/api/devices_api").getJSONArray("devices").let { a -> (0 until a.length()).map { a.getJSONObject(it) }.first { it.getString("status") == "pending" } }
            assertEquals("phone", pending.getString("kind"))
            post("/api/devices_api", jsonOf("action" to "approve", "id" to pending.getString("id")))                         // a trusted device (the host) approves
            TestEnv.waitFor(15000, "Jobs with the device's own credential") { sc.get { it.toolbar.title.toString() } == "Jobs" }
            assertTrue(Prefs.configured); assertNotEquals("the phone must hold its OWN credential, not the host's session token", TestEnv.token, Prefs.token)
            assertEquals(pending.getString("id"), Prefs.deviceId)
            TestEnv.waitFor(10000) { Repo.snapshot.value != null }
        }
        post("/api/devices_api", jsonOf("action" to "revoke", "id" to Prefs.deviceId))
    }

    @Test fun the_wizard_is_offered_until_it_is_finished_or_skipped() {
        assertTrue(needsWizard(JSONObject("""{"state":{"completed":false,"skipped":false}}""")))
        assertFalse(needsWizard(JSONObject("""{"state":{"completed":true}}""")))
        assertFalse(needsWizard(JSONObject("""{"state":{"skipped":true}}""")))
        launch().use { sc ->
            sc.show(Win.JOBS)
            val info = get("/api/wizard_api")
            sc.onActivity { it.push(WizardFragment().withInfo(info)) }
            TestEnv.waitFor { sc.get { it.depth() } == 1 }
            sc.onActivity { assertTrue(sc.fragment<WizardFragment>().view!!.clickText("Skip")) }
            TestEnv.waitFor(10000, "recorded by the daemon") { get("/api/wizard_api").getJSONObject("state").optBoolean("skipped") }
            TestEnv.waitFor { sc.get { it.depth() } == 0 }
        }
    }
}
