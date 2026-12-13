"""Help: plain language for an average technical user, ported from the web page's Help (``site/js/help.js``), with this window's own words for keys and install.
Per-page one-line help is kept in ``PAGE_HELP`` and shown in the status bar when a page opens."""
from .qt import PTextBrowser, PVBoxLayout
from .widgets import Page

PAGE_HELP = {
    "Jobs": "Jobs: everything you asked PTorrent to do. A job is one .ptorrent file being worked on. Select a row for details underneath; right-click for Start, Pause, Stop, Encrypt, Set location, Remove. Light red = downloading, light blue = finished, red = its files went missing.",
    "Friends": "Friends: researchers you know. Add one by email and the address of their daemon; they must approve. Chat is text only and sealed end to end between the two daemons. The light at the bottom is your presence.",
    "Seeding": "Seeding: files you share. Choose who may see each: off (nobody), anon, or identified (your verified ORCID is attached). Restricted seeds also need an access grant first.",
    "Create / edit": "Create / edit a .ptorrent: a small JSON file describing a job. The core checks it with the same rules the engine uses.",
    "Phonebook": "Phonebook: where datasets live. Search it, verify an entry, or vote an entry up or down. Adding any job also adds its dataset here.",
    "Custody": "Custody chain: the tamper-evident record. Every action is a numbered entry linked to the one before it; if an old entry is changed the chain shows INVALID.",
    "Requests": "Access requests: who may have restricted data. Answer a question, grant, or deny. Each grant records the requester's country and your acknowledgement on the custody chain.",
    "Users": "Users & identity: your ORCID. Signing in with it makes your actions attributable and unlocks the verified-only features.",
    "Profile": "Your profile: stored only on this computer. Only an email is required; contact details are never public.",
    "Settings": "Settings: theme, presence, seeding, ORCID/Google/Wikimedia keys, folders, where this machine is (for border rules), and the raw engine config.",
    "Log": "Event log: a running list of everything the engine did, newest at the bottom. Failures are kept here, never hidden.",
}

HELP_HTML = """
<h2>Getting started with PTorrent</h2>
<p>PTorrent finds, fetches, evaluates and shares research datasets directly between researchers. There is no central server and no account: your ORCID is your identity, and everything stays on this computer unless you share it.</p>
<h3>The five-minute start</h3>
<ol>
<li><b>Tell it who you are.</b> Open <i>Profile</i>: enter your name and at least one email (the only required field). Then <i>Users</i> ▸ sign in with ORCID to unlock access requests, grants and votes.</li>
<li><b>Say where files go.</b> <i>Settings ▸ Folders</i>: the .ptorrent folder (your job files) and the seeds folder (the data they name). The defaults are <tt>~/Downloads/PTorrent</tt> and its <tt>seeds</tt> folder.</li>
<li><b>Add a job.</b> <i>Create / edit</i> builds a .ptorrent with a form and checks it with the core; <i>File ▸ Add .ptorrent as a job</i> takes one you already have. A new job waits in the queue, nothing runs yet.</li>
<li><b>Start it.</b> Select the job and press <b>Start</b> (or <tt>s</tt>). Watch progress in the list and the details underneath.</li>
<li><b>Share it (optional).</b> Right-click a finished job ▸ <b>Encrypt seed…</b> if the data is sensitive, then use <i>Seeding</i> to choose who can see it.</li>
</ol>
<h3>What the words mean</h3>
<table cellpadding=4>
<tr><td><b>.ptorrent</b></td><td>A small JSON text file describing one job. You can open and edit it in any text editor.</td></tr>
<tr><td><b>Job</b></td><td>One .ptorrent being worked on. Statuses: QUEUED (waiting), PREFLIGHT (checking it is allowed), RUNNING, PAUSED, DONE, SEEDING (finished and being shared), ERROR, BLOCKED.</td></tr>
<tr><td><b>Seed</b></td><td>The file(s) a job names, held in your seeds folder, which you may offer to others.</td></tr>
<tr><td><b>Evaluate in situ</b></td><td>Run a calculation on each record as it streams past, keep only the result, and discard the data.</td></tr>
<tr><td><b>ORCID</b></td><td>Your free, permanent researcher ID. “Verified” means you proved you own it by signing in at orcid.org.</td></tr>
<tr><td><b>Custody chain</b></td><td>The numbered, linked record of every action. It is how anyone can check nothing was altered afterwards.</td></tr>
<tr><td><b>TLP</b></td><td>Traffic Light Protocol, how widely a seed may be shared: CLEAR (anyone), GREEN (verified researchers), AMBER (only with a grant from the owner), AMBER+STRICT (grant per request, cannot be passed on), RED (named people only; always encrypted at rest).</td></tr>
<tr><td><b>Phonebook</b></td><td>The directory of where datasets live.</td></tr>
<tr><td><b>Grant</b></td><td>The owner's recorded yes to an access request.</td></tr>
</table>
<h3>The window and the daemon</h3>
<p>This window is a client of the PTorrent daemon (<tt>ptorrentd</tt>), a program that keeps running in the background. <b>Closing the window leaves the daemon and your seeds running</b> (the tray icon stays). Only <b>Exit PTorrent</b> in the tray menu stops the daemon, and with it the seeding.</p>
<h3>Your privacy, in plain terms</h3>
<ul>
<li>Your profile, keys and settings live in <tt>~/.ptorrent</tt> on this computer. The daemon listens on 127.0.0.1 only unless you turn on the Tailscale address in Friends or the setup wizard.</li>
<li>Contact details (emails, school mailbox, phone) are never public. Someone with a verified ORCID sees one only if you ticked “share” beside it.</li>
<li><b>Introductions:</b> when a researcher downloads a seed from another researcher, both can get one email introducing them to each other, if both have a verified ORCID and both left Introductions ticked in their profile.</li>
<li><b>Encrypted seeds:</b> right-click a job ▸ Encrypt seed… to seal its files as <tt>&lt;name&gt;.ptenc</tt> with a passphrase (AES-256-GCM). There is no way to recover a lost passphrase.</li>
</ul>
<h3>Where things are kept</h3>
<table cellpadding=4>
<tr><td><tt>~/.ptorrent/ptorrent.settings</tt></td><td>your display settings; <tt>ptorrent.settings.default</tt> beside it is restored if the file is deleted or damaged</td></tr>
<tr><td><tt>~/.ptorrent/profile.settings</tt></td><td>your profile; <tt>avatar.*</tt> is your picture</td></tr>
<tr><td><tt>~/.ptorrent/outbox/</tt></td><td>queued and sent introduction emails (kept, never deleted)</td></tr>
<tr><td><tt>~/.config/ptorrent/ptorrentd.token</tt></td><td>the session token this window uses to talk to the daemon (mode 600)</td></tr>
<tr><td><tt>~/Downloads/PTorrent/</tt></td><td>your .ptorrent files; <tt>seeds/</tt> holds the data they name</td></tr>
</table>
<h3>Keys</h3>
<table cellpadding=4>
<tr><td><tt>↑ ↓ PgUp PgDn Home End</tt></td><td>move through a list</td></tr><tr><td><tt>s</tt></td><td>start the selected job</td></tr>
<tr><td><tt>Space</tt></td><td>pause or resume</td></tr><tr><td><tt>Del</tt></td><td>stop (abort) the job</td></tr>
<tr><td><tt>Ctrl+N / Ctrl+O</tt></td><td>new / open a .ptorrent</td></tr><tr><td><tt>Ctrl+F</tt></td><td>search the job list</td></tr>
<tr><td><tt>Ctrl+I</tt></td><td>show or hide the details panel</td></tr><tr><td><tt>F1</tt></td><td>this help</td></tr>
<tr><td>Right-click a job</td><td>Start, Pause, Stop, Seed, Encrypt, Move, Set location, Remove</td></tr>
</table>
<h3>If something goes wrong</h3>
<ul>
<li>A job is red or BLOCKED: select it and read <b>Overview ▸ Error</b> in the details. The reason is written out, not coded.</li>
<li>Files missing: Job ▸ <b>Set location…</b> and point it at the folder they are in now. Nothing was deleted.</li>
<li>The window says it cannot reach the daemon: <tt>systemctl --user status ptorrentd</tt>, or run the installer again (<tt>python releases/linux-pyqt6/install.py</tt>).</li>
<li>Everything the engine did is in the <i>Log</i>, including failures. Failures are kept, never hidden.</li>
</ul>
<p><small>PTorrent is open source (LGPL-3.0-or-later core; this window is GPL v3 through PyQt6): github.com/michaelrendier/PTorrent. Window layout follows Transmission 4.0.5. Inspired by Cohen, “Incentives Build Robustness in BitTorrent” (2003).</small></p>
"""


class HelpPage(Page):
    title = "Help"

    def __init__(self, face, parent=None):
        super().__init__(face, parent)
        lay = PVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.view = PTextBrowser()
        self.view.setOpenExternalLinks(True)
        self.view.setHtml(HELP_HTML)
        lay.addWidget(self.view)
