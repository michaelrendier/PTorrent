// Plain-language help for the PTorrent web face (2026-11-30). Written for an average technical user: what a thing is, what to click, where the files are.
// Conventions (Yoga cs-paper-code-conventions): the code's own names (`.ptorrent`, `~/.ptorrent/ptorrent.settings`), no maths, no narrative; the one command-line
// session is shown as a literal transcript (convention D) that a reader can retype; every block reads cold (restates what it needs).
// Sources: this repository (github.com/michaelrendier/PTorrent, LGPL-3.0-or-later); layout after Transmission 4.0.5 (GPL-2.0/3.0, transmissionbt.com).

// One short "what is this page?" strip per page: shown above the page, collapsed to one line, remembered per page.
export const PAGE_HELP = {
  jobs: ["Jobs: everything you asked PTorrent to do",
    "A job is one .ptorrent file being worked on: finding a dataset, fetching it, evaluating it where it lives, or seeding it. Select a row to see details underneath; right-click a row for Start, Pause, Stop, Encrypt seed, Move Seed and more. The Tools menu holds tools that work on the selected job; the first is Move Seed, which moves a job's files to another folder or drive and keeps the job pointed at them. " +
    "Row colours: light red = downloading, light blue = finished, red = its files went missing (Job ▸ Set location… points it at the right folder)."],
  friends: ["Friends: researchers you know",
    "Add a researcher by email (ORCID is optional) and the address of their daemon; they must approve. Each friend has a Share box: ticked, they can read your contact details; unticked, only your public profile. " +
    "Chat is text only and sealed end to end between the two daemons, with nothing in the middle. The light at the top right is your presence: green ONLINE while you use this window, yellow PASSIVE when it is open but unused, red OFFLINE when the app is closed; click it to set it yourself."],
  seeding: ["Seeding: files you share",
    "A seed is a file you hold and offer to other researchers. Choose who may see it: off (nobody), anonymous, or identified (your verified ORCID is attached). Restricted seeds also need an access grant first."],
  edit: ["Create / edit a .ptorrent",
    "A .ptorrent file is a small text (JSON) description of a job: what to get, from where, how politely, and how sensitive it is. The form checks it with the same rules the engine uses, so a green check means the engine will accept it."],
  phonebook: ["Phonebook: where datasets live",
    "A directory of datasets: the web address, API, licence and the date someone last checked it. Search it, verify an entry, or vote an entry up or down. Adding any job also adds its dataset here."],
  custody: ["Custody chain: the tamper-evident record",
    "Every action (fetching a file, granting access, encrypting a seed) is written as a numbered entry linked to the one before it, with the ORCID of whoever did it. If any old entry is changed the chain shows INVALID. You can export it for audits."],
  requests: ["Access requests: who may have restricted data",
    "When a seed is restricted, a researcher asks for it here with a reason. You can answer a question, grant, or deny. Each grant records the requester's country and your acknowledgement, and is written to the custody chain."],
  users: ["Users & identity: your ORCID",
    "ORCID is a free, permanent researcher ID (orcid.org). Signing in with it makes your actions attributable and unlocks the verified-only features: requesting access, granting, being introduced to collaborators."],
  profile: ["Your profile",
    "Who you are to other researchers. It lives only on this computer (~/.ptorrent/profile.settings). Only an email is required. Emails, school mailboxes and phone numbers are never public: a researcher with a verified ORCID sees them only if you tick “share”."],
  settings: ["Settings",
    "Theme (kept in ~/.ptorrent/ptorrent.settings, with a default copy beside it), ORCID app keys, folders, where this machine is (for border rules), and the raw engine config."],
  log: ["Event log",
    "A running list of everything the engine did, newest at the bottom. Useful when something fails: the error and its reason are kept here, never hidden."],
};

const mk = (h) => ({
  p: (...c) => h("p", {}, ...c), b: (t) => h("b", {}, t), code: (t) => h("code", { class: "mono" }, t),
  sec: (title, ...c) => h("section", { class: "help-sec" }, h("h3", {}, title), ...c),
  li: (...c) => h("li", {}, ...c),
});

export function helpPage(h, go) {
  const { p, b, code, sec, li } = mk(h);
  const jump = (page, label) => h("a", { href: "#", onclick: (e) => { e.preventDefault(); go(page); } }, label);
  const dl = (rows) => h("dl", { class: "kv" }, rows.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
  return h("section", { class: "page" }, h("div", { class: "scrollbox help" },
    h("h2", {}, "Getting started with PTorrent"),
    p("PTorrent finds, fetches, evaluates and shares research datasets directly between researchers. There is no central server and no account: your ORCID is your identity, and everything stays on this computer unless you share it."),

    sec("The five-minute start",
      h("ol", {},
        li(b("Tell it who you are. "), jump("profile", "Open your profile"), ": enter your name and at least one email (the only required field). Then ", jump("users", "sign in with ORCID"), " to unlock access requests and introductions."),
        li(b("Say where files go. "), jump("settings", "Settings ▸ Folders"), ": the .ptorrent folder (your job files) and the seeds folder (the data they name). The defaults are ", code("~/Downloads/PTorrent"), " and its ", code("seeds"), " subfolder."),
        li(b("Add a job. "), "File ▸ ", b("New"), " builds a .ptorrent with a form and checks it; File ▸ ", b("Add .ptorrent as a job"), " takes one you already have. A new job waits in the queue, nothing runs yet."),
        li(b("Start it. "), "Select the job, press ", b("Start"), " (or ", code("s"), "). Watch progress in the list and details underneath."),
        li(b("Share it (optional). "), "Right-click a finished job ▸ ", b("Encrypt seed…"), " if the data is sensitive, then use ", jump("seeding", "Seeding"), " to choose who can see it."))),

    sec("What the words mean",
      dl([
        [".ptorrent", "A small JSON text file describing one job. You can open and edit it in any text editor."],
        ["Job", "One .ptorrent being worked on. Statuses: QUEUED (waiting), PREFLIGHT (checking it is allowed), RUNNING, PAUSED, DONE, SEEDING (finished and being shared: Settings ▸ Auto-seed, or right-click ▸ Seed), ERROR, BLOCKED (a rule stopped it: the reason is shown)."],
        ["Seed", "The file(s) a job names, held in your seeds folder, which you may offer to others."],
        ["Evaluate in situ", "Run a calculation on each record as it streams past, keep only the result, and discard the data. Lets you analyse far more than your disk can hold."],
        ["ORCID", "Your free, permanent researcher ID. “Verified” means you proved you own it by signing in at orcid.org."],
        ["Custody chain", "The numbered, linked record of every action. It is how anyone can check nothing was altered afterwards."],
        ["TLP", "Traffic Light Protocol, how widely a seed may be shared: CLEAR (anyone), GREEN (verified researchers), AMBER (only with a grant from the owner), AMBER+STRICT (grant per request, cannot be passed on), RED (named people only; always encrypted at rest)."],
        ["Phonebook", "The directory of where datasets live."],
        ["Grant", "The owner's recorded yes to an access request."]])),

    sec("Your privacy, in plain terms",
      h("ul", {},
        li("Your profile, keys and settings live in ", code("~/.ptorrent"), " on this computer. The page only talks to the program running here (127.0.0.1); it makes no outside network calls."),
        li("Contact details (emails, school mailbox, phone) are never public. Someone with a verified ORCID sees one only if you ticked “share” beside it."),
        li(b("Introductions: "), "when a researcher downloads a seed from another researcher, both of them can get one email introducing them to each other, to encourage collaboration. Only each person's first email is used, only if both have a verified ORCID and both left ", b("Introductions"), " ticked in their profile. Untick it any time. Seeing the outbox and sending an introduction need your own ORCID to be verified. Messages are held in an outbox (", code("~/.ptorrent/outbox"), ") and only sent when this computer's mail (PHP and sendmail) is set up and a From address is configured."),
        li(b("Encrypted seeds: "), "right-click a job ▸ Encrypt seed… to seal its files as ", code("<name>.ptenc"), " with a passphrase of your choice (AES-256-GCM). There is no way to recover a lost passphrase. Your original files are kept unless you ask to remove them, and then only after the encrypted copy has been checked."))),

    sec("Where things are kept",
      dl([
        ["~/.ptorrent/ptorrent.settings", "your display settings (theme); ptorrent.settings.default beside it is restored if the file is deleted or damaged"],
        ["~/.ptorrent/profile.settings", "your profile; avatar.* is your picture"],
        ["~/.ptorrent/outbox/", "queued and sent introduction emails (kept, never deleted)"],
        ["~/.ptorrent/custody_chain.json", "the custody chain"],
        ["~/Downloads/PTorrent/", "your .ptorrent files; seeds/ holds the data they name"]])),

    sec("Keys and mouse",
      dl([["↑ ↓ PgUp PgDn Home End", "move through a list"], ["s", "start the selected job"], ["Space", "pause or resume"], ["Del", "stop (abort) the job"],
        ["n / o", "new / open a .ptorrent"], ["i", "show or hide the details panel"], ["/", "search"], ["F1", "open the menu"], ["Right-click a job", "Start, Pause, Stop, Encrypt, Set location, Remove"]])),

    sec("Running it from a terminal",
      p("The page is served by a small program, ", code("ptorrentd"), ". A literal session (the token it prints is different every time):"),
      h("pre", { class: "mono transcript" },
        "$ cd releases/web && ../../.venv/bin/python -m ptorrentd --engine ~/.ptorrent --port 8801\n" +
        "ptorrentd: http://127.0.0.1:8801/  (open it with #token=<the token it printed>)\n"),
      p("Open that address in your browser. Nothing is reachable from other computers unless you turn that on in the ", jump("wizard", "setup wizard"), ".")),

    sec("If something goes wrong",
      h("ul", {},
        li("A job is red or BLOCKED: select it and read ", b("Overview ▸ Error"), " in the details panel. The reason is written out, not coded."),
        li("Files missing: Job ▸ ", b("Set location…"), " and point it at the folder they are in now. Nothing was deleted."),
        li("Page says offline: the program is not running or the token expired; start ", code("ptorrentd"), " again and reopen the link it prints."),
        li("Everything the engine did is in the ", jump("log", "Event log"), ", including failures. Failures are kept, never hidden."))),

    h("div", { class: "note gap" }, "PTorrent is open source (LGPL-3.0-or-later): ", h("a", { href: "https://github.com/michaelrendier/PTorrent", target: "_blank", rel: "noopener noreferrer" }, "github.com/michaelrendier/PTorrent"),
      ". Window layout follows ", h("a", { href: "https://transmissionbt.com/", target: "_blank", rel: "noopener noreferrer" }, "Transmission"), " 4.0.5. Inspired by Cohen, “Incentives Build Robustness in BitTorrent” (2003). ORCID: ", h("a", { href: "https://orcid.org/", target: "_blank", rel: "noopener noreferrer" }, "orcid.org"), ".")));
}
