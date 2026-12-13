package com.ptolemy.ptorrent

import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.net.Daemon
import com.ptolemy.ptorrent.ui.Dialogs
import org.junit.Assert.*
import org.junit.Test

class FormatTest {
    @Test fun orcid_return_address_is_parsed() {
        assertEquals("ABC" to "S1", parseOrcidReturn("https://x.example/PTorrent/index.html?code=ABC&state=S1"))
        assertEquals("ABC" to "S1", parseOrcidReturn("https://x.example/p#code=ABC&state=S1"))
        assertEquals("a b" to "S", parseOrcidReturn("https://x/p?code=a%20b&state=S"))
        assertThrows(IllegalArgumentException::class.java) { parseOrcidReturn("https://x.example/p") }
        assertThrows(IllegalArgumentException::class.java) { parseOrcidReturn("https://x/p?code=A") }
    }

    @Test fun a_qr_invite_is_read() {
        val i = parseInvite("https://yoga.tail.ts.net/PTorrent/#enroll=abcdefgh12345678&daemon=6f7bb23fb4206bbf")
        assertEquals("https://yoga.tail.ts.net", i.base); assertEquals("abcdefgh12345678", i.code); assertEquals("6f7bb23fb4206bbf", i.daemon)
        assertEquals("http://100.64.0.5:8801", parseInvite("http://100.64.0.5:8801#enroll=abcdefgh12345678&daemon=x").base)
        assertThrows(IllegalArgumentException::class.java) { parseInvite("https://example.org/") }              // not an invite
        assertThrows(IllegalArgumentException::class.java) { parseInvite("https://example.org/#enroll=short") }  // not a code
    }

    @Test fun lines_split_on_newlines_and_commas_keep_order_and_drop_duplicates() = assertEquals(listOf("a", "b", "c"), lines("a\nb, c\n\n a "))

    @Test fun timestamps_and_flags() {
        assertEquals("2026-12-12 10:11", fmtTs("2026-12-12T10:11:12Z")); assertEquals("", fmtTs(null)); assertEquals("", fmtTs(""))
        assertEquals("🇩🇪", flagOf("DE")); assertEquals("", flagOf("de")); assertEquals("", flagOf("DEU")); assertEquals("", flagOf(null))
        assertEquals("12.35 MB", megabytes(12_345_678)); assertEquals("", megabytes(null))
    }

    @Test fun daemon_addresses_are_normalised() {
        assertEquals("http://100.64.0.5:8801", Daemon.normalize("100.64.0.5:8801"))
        assertEquals("http://localhost:8801", Daemon.normalize("localhost:8801"))
        assertEquals("https://my-machine.example.ts.net", Daemon.normalize("my-machine.example.ts.net/"))
        assertEquals("https://x.example/PTorrent", Daemon.normalize("https://x.example/PTorrent/"))
        assertThrows(IllegalArgumentException::class.java) { Daemon.normalize("  ") }
    }

    @Test fun passphrase_rules_are_the_desktop_faces() {
        assertEquals("the passphrase needs at least 12 characters", Dialogs.passphraseProblem(true, "short", "short"))
        assertEquals("the two passphrases differ", Dialogs.passphraseProblem(true, "a long enough passphrase", "a different long passphrase"))
        assertEquals("", Dialogs.passphraseProblem(true, "a long enough passphrase", "a long enough passphrase"))
        assertEquals("enter the passphrase", Dialogs.passphraseProblem(false, "", ""))
        assertEquals("", Dialogs.passphraseProblem(false, "x", ""))
    }
}
