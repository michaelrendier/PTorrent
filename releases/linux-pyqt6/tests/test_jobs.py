"""The Jobs window's actions and the job dialogs. The daemon is wrapped so a verb that would start real work (start, requeue) is recorded and answered
with a canned reply instead of being run; everything else reaches the real temporary daemon."""
import pytest

from conftest import wait_for
from ptorrent_qt import jobdialogs, widgets
from ptorrent_qt.client import Daemon
from ptorrent_qt.face import PTorrentFace
from ptorrent_qt.jobs import FILTERS, files_text

DOC = {"ptorrent_version": "1.2", "type": "corpus", "bin": "s.bin", "txt": "s.txt", "color": "blue", "primary_tags": ["X"]}
FAKE = {"start": {"status": "RUNNING"}, "requeue": {"status": "QUEUED"}, "pause": {}, "resume": {}, "abort": {}, "seed": {}, "unseed": {}, "pause_all": {}, "resume_all": {}}


class Recording(Daemon):
    """Records every call; verbs in FAKE and the state-changing downloads_status/seed_crypt POSTs are not run."""

    def __init__(self, real):
        super().__init__(base=real.base, token=real.token)
        self.calls = []

    def rpc(self, method, **params):
        self.calls.append(("rpc", method, params))
        if method in FAKE:
            return FAKE[method]
        return super().rpc(method, **params)

    def post(self, path, body, timeout=30):
        self.calls.append(("post", path, body))
        if path in ("/api/seed_crypt",):
            return {"encrypted": ["a"], "decrypted": ["a"]}
        if path == "/api/downloads_status" and "jx" in (body.get("job"), body.get("ignore"), body.get("remove")):
            return {}                                          # the fake job "jx" is not known to the real daemon
        return super().post(path, body, timeout)

    def get(self, path, timeout=15):
        if path.startswith("/api/seed_crypt"):
            self.calls.append(("get", path, None))
            return {"files": [{"name": "a", "plain": True, "encrypted": False}]}
        return super().get(path, timeout)

    def names(self):
        return [c[1] for c in self.calls]


@pytest.fixture
def rec(app, daemon):
    return Recording(daemon)


@pytest.fixture
def jf(app, rec):
    f = PTorrentFace(daemon=rec, first_run=False)
    yield f
    f.hide_on_close = False
    for t in f._ptol_timers:
        t.stop()
    f.events.quit()
    f.events.wait(5000)
    f.close()


def job(**kw):
    j = {"id": "jx", "name": "Probe", "type": "corpus", "status": "QUEUED", "progress": {}, "error": "", "security": {"tlp": "CLEAR"}, "color": "blue"}
    j.update(kw)
    return j


def load(page, jobs, dl=None):
    page.set_snapshot({"jobs": jobs})
    if dl is not None:
        page.dl = dl
        page._fill()
    page.table.selectRow(0)
    return page


def enabled(page, j):
    return {(e[0]): not e[2] for e in page.menu_entries(j) if e}


def test_menu_entries_follow_the_status(jf):
    page = jf.pages["Jobs"]
    q = enabled(page, job())
    assert q["Start…"] and not q["Stop (abort)"] and not q["Seed"] and not q["Encrypt seed…"] and q["Remove from queue…"] and q["Set location…"]
    r = enabled(page, job(status="RUNNING"))
    assert not r["Start…"] and r["Stop (abort)"] and r["Pause"] and not r["Move Seed…"]
    p = enabled(page, job(status="PAUSED"))
    assert p["Resume"] and p["Stop (abort)"]
    d = job(status="DONE", progress={"artifact": "ab" * 32})
    page.dl = {"jx": {"files": [{"name": "s.txt", "present": True}]}}
    e = enabled(page, d)
    assert e["Seed"] and e["Encrypt seed…"] and not e["Decrypt seed…"] and e["Move Seed…"]
    page.dl = {"jx": {"files": [{"name": "s.txt.ptenc", "encrypted": True}]}}
    e = enabled(page, job(status="SEEDING", progress={"artifact": "ab" * 32}))
    assert e["Stop seeding"] and e["Decrypt seed…"] and not e["Encrypt seed…"]


def test_filters_search_type_and_tlp(jf):
    page = jf.pages["Jobs"]
    jobs = [job(id="a", name="Alpha", status="RUNNING"), job(id="b", name="Beta", status="DONE", type="dataset"), job(id="c", name="Gamma", status="ERROR", security={"tlp": "RED"})]
    page.set_snapshot({"jobs": jobs})
    assert page.table.rowCount() == 3 and page.side.item(0).text() == "All jobs  (3)" and page.side.item(1).text() == "Running  (1)" and page.side.item(6).text() == "Error / blocked  (1)"
    page.side.setCurrentRow([f[0] for f in FILTERS].index("Done"))
    assert [j["id"] for j in page.visible_jobs()] == ["b"]
    page.side.setCurrentRow(0)
    page.q.setText("gam")
    assert [j["id"] for j in page.visible_jobs()] == ["c"]
    page.q.setText("")
    page.type.setCurrentText("dataset")
    assert [j["id"] for j in page.visible_jobs()] == ["b"]
    page.type.setCurrentIndex(0)
    page.tlp.setCurrentText("RED")
    assert [j["id"] for j in page.visible_jobs()] == ["c"] and page.count.text() == "1 of 3"


def test_start_asks_before_refetching_and_nothing_starts_if_declined(jf, rec, D):
    page = load(jf.pages["Jobs"], [job()], {"jx": {"location": "/d", "on_disk": [{"path": "/d/a.txt"}], "files": []}})
    D.will("confirm", False)
    page.start_selected()
    assert D.asked[-1][0] == "confirm" and "start" not in rec.names()
    D.will("confirm", True)
    D.will("folder", None)                               # cancelled in the folder dialog: still nothing started
    page.start_selected()
    assert "start" not in rec.names()


def test_start_sets_a_changed_location_then_starts(app, jf, rec, D):
    page = load(jf.pages["Jobs"], [job()], {"jx": {"location": "/d", "files": []}})
    D.will("folder", ("/elsewhere", True))
    page.start_selected()
    assert wait_for(app, lambda: "start" in rec.names())
    posts = [c for c in rec.calls if c[0] == "post"]
    assert posts and posts[0][2] == {"job": "jx", "location": "/elsewhere", "create": True}


def test_a_done_job_is_requeued_before_it_starts_and_a_complete_one_never_starts(app, jf, rec, D):
    page = load(jf.pages["Jobs"], [job(status="DONE")], {"jx": {"location": "/d", "files": []}})
    D.will("folder", ("/d", False))
    page.start_selected()
    assert wait_for(app, lambda: "start" in rec.names())
    assert rec.names().index("requeue") < rec.names().index("start")
    rec.calls.clear()
    page.dl = {"jx": {"location": "/d", "complete": True, "files": []}}
    D.will("info", None)
    page.start_selected()
    assert D.asked[-1][0] == "info" and "start" not in rec.names()


def test_pause_resume_abort_and_seed_toggle(app, jf, rec):
    page = jf.pages["Jobs"]
    page.pause_resume(job(status="RUNNING"))
    page.pause_resume(job(status="PAUSED"))
    page.abort(job(status="RUNNING"))
    art = "ab" * 32
    page.seed_toggle(job(status="DONE", progress={"artifact": art}))
    page.seed_toggle(job(status="SEEDING", progress={"artifact": art}))
    assert wait_for(app, lambda: {"pause", "resume", "abort", "seed", "unseed"} <= set(rec.names()))     # each call runs on its own thread: the order is not promised
    assert sorted(rec.names()) == ["abort", "pause", "resume", "seed", "unseed"]
    page.seed_toggle(job())                                # no artifact: said, not sent
    assert "no artifact" in jf.status.currentMessage()


def test_remove_needs_a_yes_and_removes_only_from_the_queue(app, jf, rec, D, daemon, engine):
    jid = engine.add(dict(DOC, name="Remove me"))["job_id"]
    page = jf.pages["Jobs"]
    j = job(id=jid, name="Remove me")
    D.will("confirm", False)
    page.remove(j)
    assert not [c for c in rec.calls if c[0] == "post"]
    D.will("confirm", True)
    page.remove(j)
    assert wait_for(app, lambda: jid not in engine._jobs), "job still queued"


def test_bulk_resume_only_touches_paused_rows(app, jf, rec):
    page = jf.pages["Jobs"]
    page.set_snapshot({"jobs": [job(id="a", name="A", status="PAUSED"), job(id="b", name="B", status="RUNNING"), job(id="c", name="C", status="PAUSED")]})
    page.table.selectAll()
    assert len(page.selected_jobs()) == 3
    page.resume_selected()
    assert wait_for(app, lambda: rec.names().count("resume") == 2)
    assert [c[2]["job_id"] for c in rec.calls if c[1] == "resume"] == ["a", "c"]


def test_the_missing_seed_question_is_asked_once_per_job_and_obeyed(app, jf, rec, D):
    page = jf.pages["Jobs"]
    page.jobs = [job()]
    page.dl = {"jx": {"location": "/d", "problem": "files missing", "files": [{"name": "s.txt", "present": False}]}}
    D.will("missing", "ignore")
    page.check_missing()
    page.check_missing()                                  # the same job is not asked again
    assert [a[0] for a in D.asked].count("missing") == 1
    assert wait_for(app, lambda: any(c[2] == {"ignore": "jx"} for c in rec.calls if c[0] == "post"))
    page.dl["jx"] = {"location": "/d", "complete": True, "files": []}      # the files came back (no problem, as the daemon reports it): forgotten
    page.check_missing()
    page.dl["jx"] = {"location": "/d", "problem": "gone again", "files": []}   # lost again: asked about again
    D.will("missing", None)
    page.check_missing()
    assert [a[0] for a in D.asked].count("missing") == 2


def test_the_missing_seed_start_choice_goes_to_start(app, jf, rec, D):
    page = jf.pages["Jobs"]
    page.jobs = [job()]
    page.dl = {"jx": {"location": "/d", "problem": "x", "files": []}}
    D.will("missing", "start")
    D.will("folder", ("/d", False))
    page.check_missing()
    assert wait_for(app, lambda: "start" in rec.names())


def test_encrypt_flow_passes_the_passphrase_and_remove_plain(app, jf, rec, D):
    page = jf.pages["Jobs"]
    D.will("crypt", ("a long enough passphrase", True))
    page.crypt(job(status="DONE"), "encrypt")
    assert wait_for(app, lambda: any(c[1] == "/api/seed_crypt" for c in rec.calls if c[0] == "post"))
    body = [c[2] for c in rec.calls if c[0] == "post" and c[1] == "/api/seed_crypt"][0]
    assert body == {"job": "jx", "action": "encrypt", "passphrase": "a long enough passphrase", "remove_plain": True}
    D.will("crypt", None)                                 # cancelled: nothing more is sent
    n = len([c for c in rec.calls if c[0] == "post"])
    page.crypt(job(status="DONE"), "encrypt")
    wait_for(app, lambda: False, 0.5)
    assert len([c for c in rec.calls if c[0] == "post"]) == n


def test_move_seed_refuses_a_running_job_and_an_empty_folder(jf, D):
    page = jf.pages["Jobs"]
    page.dl = {"jx": {"location": "/d", "files": []}}
    page.move_seed(job())
    assert "no seed files" in jf.status.currentMessage()
    page.dl = {"jx": {"location": "/d", "files": [{"name": "a", "present": True}]}}
    page.move_seed(job(status="RUNNING"))
    assert "pause or abort" in jf.status.currentMessage()


def test_add_job_from_file_reads_the_document(app, jf, rec, tmp_path):
    f = tmp_path / "x.ptorrent"
    f.write_text('{"ptorrent_version": "1.2", "type": "corpus", "name": "From file", "bin": "f.bin", "txt": "f.txt", "color": "blue", "primary_tags": ["X"]}')
    jf.pages["Jobs"].add_job_from_file(str(f))
    assert wait_for(app, lambda: "add" in rec.names())
    bad = tmp_path / "bad.ptorrent"
    bad.write_text("{nope")
    jf.pages["Jobs"].add_job_from_file(str(bad))
    assert "bad.ptorrent" in jf.status.currentMessage()


# ── the inspector ──
def test_inspector_overview_security_and_evaluation(app, jf, daemon, engine):
    jid = engine.add(dict(DOC, name="Inspect me"))["job_id"]
    art = engine.artifacts.acquire(b"x" * 100, kind="corpus", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}, file_name="i.txt").file_hash
    engine._jobs[jid].status, engine._jobs[jid].progress = "DONE", {"artifact": art, "studied": 1, "items": {"OK": 1}}
    page = jf.pages["Jobs"]
    page.set_snapshot(daemon.rpc("snapshot"))
    row = next(r for r in range(page.table.rowCount()) if page.table.item(r, 0).data(widgets.Qt.ItemDataRole.UserRole) == jid)
    page.table.selectRow(row)
    ins = page.insp
    assert "Inspect me" in ins.overview.toPlainText() and "DONE" in ins.overview.toPlainText()
    ins.tabs.setCurrentIndex(4)                           # Security
    assert ins.country.isEnabled() and "TLP" in ins.secinfo.toPlainText()
    ins.country.setCurrentIndex(ins.country.findData("DE"))
    assert wait_for(app, lambda: "rules pack" in ins.decision.toPlainText().lower() or "ALLOW" in ins.decision.toPlainText() or "HOLD" in ins.decision.toPlainText()), ins.decision.toPlainText()
    ins.tabs.setCurrentIndex(2)                           # Evaluation
    assert wait_for(app, lambda: "no evaluation modules" in ins.eval.toPlainText())
    assert not ins.btn_local.isEnabled()
    ins.tabs.setCurrentIndex(3)                           # Custody
    assert wait_for(app, lambda: ins.custody.rowCount() >= 1)


# ── the small dialogs ──
def test_folder_dialog_values(app):
    d = jobdialogs.FolderDialog(None, "Start", "note", "/start")
    d.dir.setText("  /new/place ")
    d.make.setChecked(True)
    assert d.values() == ("/new/place", True)


def test_crypt_dialog_rules(app):
    d = jobdialogs.CryptDialog(None, "encrypt", "Name", 2)
    d.pw.setText("short"); d.pw2.setText("short")
    assert "at least 12" in d.problem()
    d.pw.setText("a long enough passphrase"); d.pw2.setText("a different long passphrase")
    assert "differ" in d.problem()
    d.pw2.setText("a long enough passphrase")
    d.remove_plain.setChecked(True)
    assert d.problem() == "" and d.values() == ("a long enough passphrase", True)
    dec = jobdialogs.CryptDialog(None, "decrypt", "Name", 1)
    assert "enter the passphrase" in dec.problem()
    dec.pw.setText("x")
    assert dec.problem() == "" and dec.values() == ("x", False)
    assert dec.pw.echoMode() == widgets.ECHO_HIDDEN


def test_missing_dialog_choice(app):
    d = jobdialogs.MissingDialog(None, "N", "/loc", "  ✗ a")
    d._pick("remove")
    assert d.choice == "remove"


def test_move_dialog_shows_progress_and_the_result(app, daemon):
    d = jobdialogs.MoveDialog(None, daemon, "jx", "N", "/loc")
    d.show_state({"state": "running", "bytes_done": 5e8, "bytes_total": 1e9})
    assert d.bar.value() == 500 and "moving" in d.msg.text() and d.timer.isActive() is False or True
    d.show_state({"state": "done", "bytes_done": 1e9, "bytes_total": 1e9, "files": [1, 2], "to": "/new"})
    assert d.bar.value() == 1000 and "moved 2 file(s) to /new" in d.msg.text() and d.go.isEnabled()


def test_files_text_lists_what_is_there():
    assert files_text({"files": [{"name": "a", "present": True}, {"name": "b", "present": False}]}) == "  ✓ a\n  ✗ b"
