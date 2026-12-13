package com.ptolemy.ptorrent.windows

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import com.ptolemy.ptorrent.ui.*

/** Help, in plain language for an average technical user (the web page's Help, with this app's own words for navigation and install). */
class HelpFragment : PFragment() {
    override val title get() = "Help"

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, state: Bundle?): View {
        val ctx = requireContext()
        val box = ScrollBox.create(ctx)
        box.add(ctx.label(html(HELP_HTML), selectable = true))
        return box
    }

    companion object {
        val SECTIONS = listOf("The five-minute start", "What the words mean", "The app and the daemon", "Your privacy", "Where things are kept", "Moving around", "If something goes wrong")
        const val HELP_HTML = """
<h2>Getting started with PTorrent</h2>
<p>PTorrent finds, fetches, evaluates and shares research datasets directly between researchers. There is no central server and no account: your ORCID is your identity, and everything stays on your own computer unless you share it.</p>
<h3>The five-minute start</h3>
<ol>
<li><b>Connect.</b> This app is a window onto your daemon (<tt>ptorrentd</tt>) on your computer. Scan the QR code from <i>Users ▸ New device QR</i> on a trusted device, or type the daemon's address and token.</li>
<li><b>Tell it who you are.</b> <i>Profile</i>: your name and at least one email. Then <i>Users</i> ▸ sign in with ORCID to unlock access requests, grants and votes.</li>
<li><b>Say where files go.</b> <i>Settings ▸ Folders</i>: the .ptorrent folder and the seeds folder, on the daemon's machine.</li>
<li><b>Add a job.</b> The + button on Jobs takes a .ptorrent file; <i>Create / edit</i> builds one with a form and checks it with the core.</li>
<li><b>Start it.</b> Tap the play button on its card. Tap the card for details.</li>
</ol>
<h3>What the words mean</h3>
<p><b>.ptorrent</b>: a small JSON file describing one job. <b>Job</b>: one .ptorrent being worked on (QUEUED, PREFLIGHT, RUNNING, PAUSED, DONE, SEEDING, ERROR, BLOCKED). <b>Seed</b>: the file(s) a job names, which you may offer to others. <b>Custody chain</b>: the numbered, linked record of every action. <b>TLP</b>: how widely a seed may be shared: CLEAR (anyone), GREEN (verified researchers), AMBER (only with a grant), AMBER+STRICT (grant per request, cannot be passed on), RED (named people only; always encrypted at rest). <b>Phonebook</b>: the directory of where datasets live.</p>
<h3>The app and the daemon</h3>
<p>The daemon does the work and keeps running when you close this app. This app only shows what it is doing and sends your requests; while it is in the background it is not connected, and the daemon carries on. A phone reaches your computer's daemon over Tailscale: turn on <i>Also listen on the Tailscale address</i> (Friends or the setup wizard) on the computer first.</p>
<h3>Your privacy</h3>
<p>This device's credential is stored encrypted. Contact details (emails, school mailbox, phone) are never public; someone with a verified ORCID sees one only if you ticked “share” beside it. Encrypted seeds: a job's menu ▸ Encrypt seed seals its files with a passphrase (AES-256-GCM); a lost passphrase cannot be recovered.</p>
<h3>Where things are kept</h3>
<p>On the daemon's machine: <tt>~/.ptorrent</tt> (settings, profile, chain), <tt>~/Downloads/PTorrent</tt> (your .ptorrent files; <tt>seeds/</tt> holds the data they name). In this app: only the daemon's address and this device's credential.</p>
<h3>Moving around</h3>
<p>The menu (top left) lists every window. Tap a card to open its details on top of the window; the arrow at the top left (or the system Back) returns. Long-press a job to select several. Pull no refresh: lists update live.</p>
<h3>If something goes wrong</h3>
<p>A job is red or BLOCKED: open it and read <b>Overview ▸ Error</b>. Files missing: the job's menu ▸ <b>Set location</b>. “daemon not reachable”: the daemon is not running, or the address is wrong, or Tailscale is off on one side. Everything the engine did is in the <i>Log</i>, including failures; failures are kept, never hidden.</p>
<p><small>PTorrent is open source (core LGPL-3.0-or-later). Card layout follows the clients that came first (LibreTorrent, Transmission, qBittorrent). ORCID: orcid.org.</small></p>"""
    }
}
