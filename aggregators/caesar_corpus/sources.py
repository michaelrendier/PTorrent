"""The Julius Caesar corpus: what goes in, one .ptorrent per author, explicit links pinned to a commit. Edit here; nothing else holds the list.

Cody's design (2026-11-30): a chat model that STARTS OUT as Julius Caesar; this corpus is its initial vocabulary and usage style.
  * Julius Caesar's own works carry the PRIMARY weight.
  * Cicero and Cato (involved with him every day or nearly) are weighted more heavily than every other contemporary account.
  * The major accounts of him (Latin and Greek) are the contemporary accounts: the base weight.
  * More Latin is better for the chat model. Both languages side by side: each Latin (or Greek) text is followed by its English translation in the link list.
  * Disputed works are included (the Alexandrian, African and Spanish war narratives; the Commentariolum Petitionis).
  * Fragments are not wanted. Caesar's own words quoted inside other people's books (a slightly lower weight) are a LATER step, not here.

NUMBERS: the three tier weights are ASSIGNED, not derived: Cody gave the ORDER (Caesar > Cicero and Cato > the rest); the values 3.0, 2.0, 1.0 are mine, a placeholder, to be set by him
(they are the only place to change: WEIGHT). The commits are CITED (read from api.github.com on 2026-11-30).
"""
LATIN = {"repo": "PerseusDL/canonical-latinLit", "commit": "73723c273e0a3da6189d0fe09c0e6d724d87376b", "committed": "2026-11-25T15:47:27Z"}
GREEK = {"repo": "PerseusDL/canonical-greekLit", "commit": "6d7829caf172d43a109e89f918dfb18fbf48e3d1"}
REPO_LICENCE_BASIS = ("the repository's licence: CC BY-SA 4.0 'unless otherwise indicated' (README.md and license.md of canonical-latinLit at the pinned commit, read 2026-11-30); "
                      "this file's header states no licence of its own")
PROVENANCE_PERSEUS = "Text from the Perseus Digital Library (Tufts University), CC BY-SA 4.0 unless a file's own header says otherwise: attribution travels with each text in its header."
PROVENANCE_THAYER = ("Text from LacusCurtius (Bill Thayer, University of Chicago), which states that the text and its translation are in the public domain; that statement is the site's own and is recorded in "
                     "the manifest, not independently verified. Local use.")
WEIGHT = {"caesar": 3.0, "close": 2.0, "account": 1.0}                         # ASSIGNED (see above)

# stem -> spec. `own`: (author_id, work_id or None for every work in the repository) listed under the author's own tag (primary weight);
# `disputed`: works included but tagged <TAG>_DISPUTED (not a primary tag, so they get the context weight, 1.0).
AUTHORS = {
    "caesar":   {"name": "Gaius Julius Caesar", "tier": "caesar", "tag": "CAESAR", "repo": "latin",
                 "own": [("phi0448", "phi001"), ("phi0448", "phi002")],
                 "disputed": [("phi0426", "phi001"), ("phi0428", "phi001"), ("phi0430", "phi001")],
                 "note": "Gallic War and Civil War; disputed: the African, Alexandrian and Spanish war narratives (by other hands, the Corpus Caesarianum)"},
    "cicero":   {"name": "Marcus Tullius Cicero", "tier": "close", "tag": "CICERO", "repo": "latin",
                 "own": [("phi0474", None)], "disputed": [("phi0478", "phi003")],
                 "note": "every Cicero work in the Perseus Latin repository (speeches, rhetoric, philosophy, the four letter collections); disputed: Commentariolum Petitionis (Quintus Cicero)"},
    "sallust":  {"name": "Sallust", "tier": "account", "tag": "SALLUST", "repo": "latin", "own": [("phi0631", "phi001"), ("phi0631", "phi002")], "disputed": [],
                 "note": "Catiline (Caesar's speech and role) and Jugurtha; the Histories are fragments and are left out"},
    "livy":     {"name": "Titus Livius (Livy)", "tier": "account", "tag": "LIVY", "repo": "latin", "own": [("phi0914", "phi001")], "disputed": [],
                 "note": "Ab urbe condita, the books that survive (the books on Caesar are lost)"},
    "lucan":    {"name": "Lucan", "tier": "account", "tag": "LUCAN", "repo": "latin", "own": [("phi0917", "phi001")], "disputed": [], "note": "Pharsalia, the epic of the civil war"},
    "suetonius": {"name": "Suetonius", "tier": "account", "tag": "SUETONIUS", "repo": "latin", "own": [("phi1348", None)], "disputed": [],
                  "note": "the Lives of the Caesars as the Perseus repository holds them, beginning with the Divine Julius"},
    "florus":   {"name": "Florus", "tier": "account", "tag": "FLORUS", "repo": "latin", "own": [("phi1242", "phi001")], "disputed": [], "note": "Epitome of Roman history"},
    "nepos":    {"name": "Cornelius Nepos", "tier": "account", "tag": "NEPOS", "repo": "latin", "own": [("phi0588", None)], "disputed": [], "note": "a contemporary of Cicero and Caesar"},
    "valerius_maximus": {"name": "Valerius Maximus", "tier": "account", "tag": "VALERIUS_MAXIMUS", "repo": "latin", "own": [("phi1038", "phi001")], "disputed": [],
                         "note": "Memorable Deeds and Sayings, anecdotes of Caesar"},
}
# The Greek authors and Cato are filled in by the discovery step (greek.py / cato.py): their work ids and pages are verified before they are used.

# ── Greek (Perseus canonical-greekLit) and the Thayer pages (LacusCurtius) ──
THAYER = "https://penelope.uchicago.edu/Thayer/"
PLUTARCH_LIVES = {            # work id -> the title Perseus gives it (checked against each file's own header at the `facts` step)
    "tlg048": "Caesar", "tlg045": "Pompey", "tlg039": "Crassus", "tlg050": "Cato the Younger", "tlg055": "Cicero", "tlg061": "Brutus", "tlg058": "Antony",
    "tlg036": "Lucullus", "tlg042": "Sertorius", "tlg031": "Marius", "tlg033": "Sulla", "tlg025": "Marcus Cato",
}
AUTHORS["plutarch"] = {"name": "Plutarch", "tier": "account", "tag": "PLUTARCH", "repo": "greek", "own": [("tlg0007", w) for w in PLUTARCH_LIVES], "disputed": [], "expect": {f"tlg0007.{w}": t for w, t in PLUTARCH_LIVES.items()},
                       "note": "the Greek Lives of Caesar and of the people around him (Pompey, Crassus, Cato the Younger, Cicero, Brutus, Antony, Lucullus, Sertorius, Marius, Sulla) and of Cato the Elder; each Life in Greek, then its English"}
AUTHORS["appian"] = {"name": "Appian", "tier": "account", "tag": "APPIAN", "repo": "greek", "own": [("tlg0551", "tlg017")], "disputed": [], "expect": {"tlg0551.tlg017": "Civil Wars"},
                     "note": "the Civil Wars (Book 2 is Caesar against Pompey), in Greek and English"}
AUTHORS["cato"] = {"name": "Marcus Porcius Cato (the Elder)", "tier": "close", "tag": "CATO", "repo": "thayer", "index": THAYER + "E/Roman/Texts/Cato/De_Agricultura/home.html",
                   "kind": "pairs", "key": "Cato/De_Agricultura/",
                   "note": "De Agri Cultura, the only complete work of Cato the Elder to survive: the Latin (Goetz, Teubner 1922) and the English (Hooper and Ash, Loeb 1934), section by section, from LacusCurtius, which states both are in the public domain"}
AUTHORS["dio"] = {"name": "Cassius Dio", "tier": "account", "tag": "DIO", "repo": "thayer", "index": THAYER + "E/Roman/Texts/Cassius_Dio/home.html", "kind": "books", "key": "Cassius_Dio/", "books": (36, 47),
                  "note": "Roman History books 36 to 47 (the years of Caesar and just after), English (Cary, Loeb) from LacusCurtius; the Greek is not available as a full text in the Perseus repositories (First1KGreek holds a 17 KB stub), so it is a gap"}
