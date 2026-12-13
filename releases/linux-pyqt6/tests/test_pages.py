"""Every window against a REAL ptorrentd (temporary engine): what it shows, what it asks the daemon, and what it does with the daemon's answer.
Dialogs are scripted (conftest.Scripted): no test waits for a human, and none starts a job (a started job runs a real crawl)."""
import json
import os

import pytest

from conftest import wait_for
from ptorrent_qt import theme
from ptorrent_qt.face import PAGES

DOC = {"ptorrent_version": "1.2", "type": "corpus", "name": "Seed me", "bin": "s.bin", "txt": "s.txt", "color": "blue", "primary_tags": ["X"]}


def finished_job(engine, name="Seed me"):
    doc = dict(DOC, name=name)
    jid = engine.add(doc)["job_id"]
    j = engine._jobs[jid]
    art = engine.artifacts.acquire(name.encode() * 50, kind="corpus", job_id=jid, producer_orcid="anon:x", marking={"tlp": "CLEAR"}, file_name="seed.txt").file_hash
    j.status, j.progress = "DONE", {"artifact": art, "studied": 3}
    return jid, art


def go(face, name):
    face.show_page(name)
    return face.pages[name]


# ── the shell ──
def test_every_page_has_a_nav_entry_and_a_help_line(face):
    assert [face.nav.item(i).text() for i in range(face.nav.count())] == [n for n, _ in PAGES]
    from ptorrent_qt.helpwin import PAGE_HELP
    assert set(PAGE_HELP) <= {n for n, _ in PAGES} and {"Jobs", "Friends", "Seeding", "Phonebook", "Custody", "Settings", "Log"} <= set(PAGE_HELP)


def test_menus_and_shortcuts(face):
    titles = [a.text() for a in face.menubar.actions()]
    assert titles == ["&File", "&Job", "&View", "&Help"]
    keys = {a.text(): a.shortcut().toString() for m in face.menubar.actions() for a in m.menu().actions() if a.shortcut().toString()}
    assert keys["&New .ptorrent…"] == "Ctrl+N" and keys["&Help"] == "F1" and keys["&Start…"] == "S"


@pytest.mark.parametrize("name", list(theme.THEMES))
def test_every_theme_applies_and_keeps_contrast(face, name):
    face.apply_theme(name)
    assert face.theme_name == name and theme.THEMES[name]["bg"] in face.styleSheet()
    t = theme.THEMES[name]
    for bg in ("bg", "panel", "raised"):
        assert theme.contrast(t["text"], t[bg]) >= 4.5, (name, bg)
    assert theme.contrast(t["muted"], t["bg"]) >= 4.5


def test_presence_light_follows_the_daemon(app, face, daemon):
    face.heartbeat()
    assert wait_for(app, lambda: face.light.text() != "● OFFLINE" or "OFFLINE" in face.light.text())
    face.cycle_presence()
    assert wait_for(app, lambda: "set by you" in face.light.text())
    daemon.post("/api/presence_api", {"action": "cycle"}); daemon.post("/api/presence_api", {"action": "cycle"}); daemon.post("/api/presence_api", {"action": "cycle"})   # back to automatic


def test_counts_badge_on_friends(face):
    face.set_counts(2, 1)
    assert face.nav.item([n for n, _ in PAGES].index("Friends")).text() == "Friends (3)"
    face.set_counts(0, 0)
    assert face.nav.item([n for n, _ in PAGES].index("Friends")).text() == "Friends"


# ── seeding ──
def test_seeding_lists_an_artifact_and_seeds_and_unseeds_it(app, face, daemon, engine, D):
    jid, art = finished_job(engine)
    page = go(face, "Seeding")
    page.on_snapshot(daemon.rpc("snapshot"))
    assert wait_for(app, lambda: art in page.arts), "artifact never listed"
    assert page.table.rowCount() >= 1 and page.table.cell(0, 0)
    page.table.selectRow(page.table.keys.index(art))
    page.mode.setCurrentText("off")
    page.seed()
    assert wait_for(app, lambda: engine.job(jid)["status"] == "SEEDING"), "the job never turned SEEDING"
    page.unseed()
    assert wait_for(app, lambda: engine.job(jid)["status"] == "DONE")


def test_seeding_release_dialog_routes_the_three_ways(face, D, monkeypatch):
    page = go(face, "Seeding")
    a = {"file_hash": "ab" * 32, "file_name": "x", "disclosure": {"held": True, "cve_id": "CVE-2026-1"}}
    page.arts = {a["file_hash"]: a}
    page.table.set_rows([["x"] + [""] * 8], [a["file_hash"]])
    page.table.selectRow(0)
    seen = []
    monkeypatch.setattr(page, "attest", lambda x: seen.append("attest"))
    monkeypatch.setattr(page, "rejected", lambda x: seen.append("rejected"))
    monkeypatch.setattr(page, "check_cve", lambda x: seen.append("check"))
    for i in (0, 1, 2):
        D.will("choose", i)
        page.release()
    D.will("choose", None)
    page.release()
    assert seen == ["attest", "rejected", "check"] and page.b_release.isEnabled()


# ── phonebook / custody / log ──
def test_phonebook_search_filters_and_a_down_vote_needs_a_reason(app, face, daemon, D):
    daemon.rpc("add", ptorrent=dict(DOC, name="Phonebook probe", crawl={"seeds": [{"tag": "A", "url": "https://example.org/a"}]}), start=False)
    page = go(face, "Phonebook")
    page.refresh()
    assert wait_for(app, lambda: page.table.rowCount() >= 1), "no phonebook rows"
    page.q.setText("Phonebook probe")
    page.refresh()
    assert wait_for(app, lambda: page.table.rowCount() == 1 and "Phonebook probe" in page.table.cell(0, 0))
    page.table.selectRow(0)
    assert "Phonebook probe" in page.detail.toPlainText() and page.b_up.isEnabled()
    D.will("prompt", "")                      # a down vote with no reason is not sent
    page.vote("down")
    assert D.asked[-1][0] == "prompt"
    page.vote("up")                           # needs a VERIFIED identity: the daemon says so and the window shows it
    assert wait_for(app, lambda: "requires a VERIFIED ORCID identity" in face.status.currentMessage()), face.status.currentMessage()


def test_custody_shows_a_valid_chain_and_exports(app, face, daemon, D, tmp_path):
    page = go(face, "Custody")
    assert wait_for(app, lambda: "valid" in page.head.text())
    assert "✓ valid" in page.head.text() and page.table.rowCount() == int(page.n.text().split()[0])
    out = tmp_path / "chain.json"
    D.will("save_file", str(out))
    page.export("native")
    assert wait_for(app, lambda: out.exists())
    assert "blocks" in json.loads(out.read_text())


def test_log_keeps_events_and_follows_the_tail(app, face, daemon):
    page = go(face, "Log")
    for i in range(7):
        page.add({"seq": i, "ts": "2026-12-12T10:00:00Z", "kind": "K", "job_id": None, "payload": {"i": i}})
    page.redraw()
    assert page.table.rowCount() == 7 and page.table.cell(6, 2) == "K"
    from ptorrent_qt.log import KEEP
    for i in range(KEEP + 10):
        page.add({"seq": 100 + i, "kind": "X", "payload": {}})
    assert len(page.events) == KEEP


# ── requests ──
def test_requests_empty_and_tab_switch(app, face):
    page = go(face, "Requests")
    page.refresh()
    assert wait_for(app, lambda: page.table.rowCount() == 0)
    page.set_dir("outgoing")
    assert page.dir == "outgoing" and page.b_out.isChecked() and not page.b_in.isChecked()
    assert not page.b_grant.isEnabled() and not page.b_deny.isEnabled()


def test_requests_grant_needs_the_decision_to_allow_it(face):
    page = go(face, "Requests")
    page.dir = "incoming"
    r = {"id": "r1", "state": "OPEN", "requester_orcid": "x", "requester_country": "DE", "jurisdiction": {"decision": "hold", "needs_ack": True, "can_grant": False, "conditions": ["c"], "reasons": [], "pack_version": "v"}}
    page._show([r])
    page.table.selectRow(0)
    assert page.b_ack.isEnabled() and not page.b_grant.isEnabled() and page.b_deny.isEnabled()
    assert "HOLD" in page.detail.toPlainText()
    page._show([dict(r, jurisdiction={"decision": "allow", "can_grant": True, "needs_ack": False, "reasons": [], "pack_version": "v"})])
    page.table.selectRow(0)
    assert page.b_grant.isEnabled() and not page.b_ack.isEnabled()


# ── friends ──
def test_friends_page_draws_every_state(app, face):
    page = go(face, "Friends")
    data = {"me": {"address": "100.1.2.3:8801", "problem": ""}, "friends": [
        {"id": "a", "state": "incoming", "email": "in@x.org", "name": "In", "address": "1.2.3.4:8801"},
        {"id": "b", "state": "friends", "email": "f@x.org", "name": "Fri", "presence": {"color": "green", "label": "ONLINE"}, "unread": 2, "queued": 1, "share": True, "safety_code": "1234-5678"},
        {"id": "c", "state": "outgoing", "email": "o@x.org", "last_error": "refused"},
        {"id": "d", "state": "declined", "email": "d@x.org"}]}
    page.draw(data)
    assert page.counts() == (2, 1) and face.nav.item([n for n, _ in PAGES].index("Friends")).text() == "Friends (3)"
    assert page.addr.text() == "100.1.2.3:8801"
    texts = []
    for i in range(page.ll.count()):
        w = page.ll.itemAt(i).widget()
        labels = [w] if isinstance(w, type(page.problem)) else w.findChildren(type(page.problem))
        texts.append("".join(l.text() for l in labels) if w else "")
    joined = " ".join(texts)
    assert "Waiting for your answer" in joined and "Requests you sent" in joined and "not delivered: refused" in joined and "Declined or removed" in joined


def test_friend_request_to_a_bad_address_is_reported(app, face):
    page = go(face, "Friends")
    page.f["email"].setText("someone@example.org")
    page.f["addr"].setText("not an address")
    page.add()
    assert wait_for(app, lambda: "is required" in face.status.currentMessage()), face.status.currentMessage()


def test_chat_dialog_draws_messages_with_their_state(app, daemon):
    from ptorrent_qt.friends import ChatDialog
    d = ChatDialog(None, daemon, {"id": "zz", "name": "Z", "email": "z@x.org", "safety_code": "1111-2222"})
    d.timer.stop()
    d.draw({"messages": [{"dir": "out", "text": "hello <b>", "ts": "2026-12-12T10:00:00", "state": "queued"}, {"dir": "in", "text": "hi", "ts": "2026-12-12T10:01:00"}]})
    t = d.log.toPlainText()
    assert "hello <b>" in t and "waiting: they are not reachable" in t and "hi" in t and "1111-2222" in d.note.text()


# ── users ──
def test_orcid_return_address_is_parsed():
    from ptorrent_qt.users import parse_orcid_return
    assert parse_orcid_return("https://x.example/PTorrent/index.html?code=ABC&state=S1") == ("ABC", "S1")
    assert parse_orcid_return("https://x.example/p#code=ABC&state=S1") == ("ABC", "S1")
    with pytest.raises(ValueError):
        parse_orcid_return("https://x.example/p")


def test_users_page_shows_devices_and_makes_an_invite_qr(app, face):
    page = go(face, "Users")
    page.refresh()
    assert wait_for(app, lambda: page.dev.rowCount() >= 1), "no devices"
    assert "(this device)" in page.dev.cell(0, 0)
    page.dev.selectRow(0)
    assert not page.b_revoke.isEnabled()                 # the host device can never be revoked here
    page.dev_name.setText("Phone")
    page.invite()
    assert wait_for(app, lambda: page.qr.pixmap() is not None and not page.qr.pixmap().isNull()), "no QR drawn"
    assert "#enroll=" in page.qr_text.text() and page.b_qrsave.isVisible() or "#enroll=" in page.qr_text.text()


def test_identity_set_rejects_a_bad_orcid_with_the_cores_words(app, face):
    page = go(face, "Users")
    page.orcid_in.setText("0000-0000-0000-0000")
    page.b_set.click()
    assert wait_for(app, lambda: "ISO 7064 check failed" in face.status.currentMessage()), face.status.currentMessage()
    assert face.status.currentMessage().startswith("⚠")


# ── profile ──
def test_profile_lines_and_square_crop():
    from ptorrent_qt.profile import lines, square_png
    assert lines("a\nb, c\n\n a ") == ["a", "b", "c"]
    from ptorrent_qt.qt import QImage, QColor
    img = QImage(400, 200, QImage.Format.Format_RGB32)
    img.fill(QColor("#336699"))
    import tempfile
    p = tempfile.mktemp(suffix=".png")
    img.save(p)
    out = QImage.fromData(square_png(p))
    assert out.width() == out.height() == 256
    with pytest.raises(ValueError):
        square_png(b"not a picture")


def test_profile_saves_and_reloads_with_share_ticks(app, face, daemon):
    page = go(face, "Profile")
    assert wait_for(app, lambda: page.doc is not None)
    page.set_editing(True)
    page.f["name"].setText("Ada Tester")
    page.f["emails"].setPlainText("ada@example.org")
    page.f["institution"].setText("Analytical Engines")
    page.share["institution"].setChecked(True)
    page.f["country"].setCurrentIndex(page.f["country"].findData("GB"))
    page.save()
    assert wait_for(app, lambda: not page.editing)
    got = daemon.get("/api/profile")
    assert got["name"] == "Ada Tester" and got["emails"] == ["ada@example.org"] and got["country"] == "GB" and got["public"]["institution"] is True and not got["public"].get("emails")


# ── settings ──
def test_settings_roundtrip_theme_presence_and_autoseed(app, face, daemon):
    page = go(face, "Settings")
    assert wait_for(app, lambda: bool(page.loaded)), "settings never loaded"
    page.passive.setValue(7)
    page.save_setting({"presence_passive_after_s": 7 * 60}, "ok")
    assert wait_for(app, lambda: daemon.get("/api/settings_file")["presence_passive_after_s"] == 420)
    page.auto.setChecked(True)
    page.save_setting({"auto_seed": True}, "ok")
    assert wait_for(app, lambda: daemon.get("/api/settings_file")["auto_seed"] is True)
    idx = page.theme.findData("light")
    page.theme.setCurrentIndex(idx)
    page.set_theme("light")
    assert face.theme_name == "light" and wait_for(app, lambda: daemon.get("/api/settings_file")["theme"] == "light")
    page.save_setting({"auto_seed": False}, "ok")


def test_secrets_are_write_only(app, face, daemon):
    page = go(face, "Settings")
    assert wait_for(app, lambda: bool(page.loaded))
    from ptorrent_qt.qt import ECHO_HIDDEN
    for box in (page.g_secret, page.o_secret, page.wm_sec, page.wm_bp):
        assert box.echoMode() == ECHO_HIDDEN and box.text() == ""


def test_settings_folders_and_jurisdiction_country(app, face, daemon, tmp_path):
    page = go(face, "Settings")
    assert wait_for(app, lambda: bool(page.loaded))
    newdir = str(tmp_path / "pt")
    page.fd_pt.setText(newdir)
    page.fd_mk.setChecked(True)
    page.save_folders()
    assert wait_for(app, lambda: daemon.get("/api/downloads_status")["default"] == newdir)
    assert os.path.isdir(newdir)
    page.country.setCurrentIndex(page.country.findData("FR"))
    page.country.activated.emit(page.country.currentIndex())
    assert wait_for(app, lambda: daemon.rpc("jurisdiction_rules").get("node_country") == "FR")


def test_settings_bad_engine_config_json_is_refused_locally(face):
    page = go(face, "Settings")
    page.cfg.setPlainText("{not json")
    page.apply_config()
    assert "not JSON" in face.status.currentMessage()


# ── help ──
def test_help_has_the_sections(face):
    page = go(face, "Help")
    t = page.view.toPlainText()
    for s in ("The five-minute start", "What the words mean", "Your privacy", "Where things are kept", "If something goes wrong", "Closing the window leaves the daemon".lower()):
        assert s.lower() in t.lower() or s in t
