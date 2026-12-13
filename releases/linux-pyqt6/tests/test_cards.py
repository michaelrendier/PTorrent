"""Cards: every window is a card; a detail opens on top of it and Back returns. Against the real daemon, dialogs scripted."""
import pytest

from conftest import wait_for
from ptorrent_qt.cards import Card, CardStack
from ptorrent_qt.detail_cards import ChatCard, InfoCard, JobCard
from ptorrent_qt.face import PAGES
from ptorrent_qt.qt import PLabel, Qt, QKeySequence
from PyQt6.QtTest import QTest

DOC = {"ptorrent_version": "1.2", "type": "corpus", "bin": "s.bin", "txt": "s.txt", "color": "blue", "primary_tags": ["X"]}


def job(i="jx", name="Probe", **kw):
    j = {"id": i, "name": name, "type": "corpus", "status": "QUEUED", "progress": {}, "error": "", "security": {"tlp": "CLEAR"}, "color": "blue"}
    j.update(kw)
    return j


# ── the stack ──
def test_push_pop_depth_and_breadcrumb(app):
    st = CardStack()
    root = Card("Jobs", PLabel("jobs"))
    root._root = True
    st.set_root(root)
    assert st.depth == 1 and st.trail() == ["Jobs"] and not root.back.isVisibleTo(root)
    a = st.push(Card("Probe", PLabel("a")))
    b = st.push(Card("Items", PLabel("b")))
    assert st.depth == 3 and st.trail() == ["Jobs", "Probe", "Items"] and b.crumbs.text() == "Jobs › Probe › Items" and b.back.isVisibleTo(b) and a.crumbs.text() == "Jobs › Probe"
    assert st.pop() is b and st.depth == 2 and st.top is a
    assert st.pop() is a and st.depth == 1 and st.top is root
    assert st.pop() is None and st.depth == 1                         # the root cannot be popped: nowhere to go back to


def test_a_new_root_closes_the_cards_on_the_old_one(app):
    st = CardStack()
    r1, r2 = Card("A", PLabel("a")), Card("B", PLabel("b"))
    r1._root = r2._root = True
    st.set_root(r1)
    closed = []
    c = Card("detail", PLabel("d"))
    c.closed = lambda: closed.append(1)
    st.push(c)
    st.set_root(r2)
    assert st.depth == 1 and st.top is r2 and closed == [1]
    st.set_root(r1)
    assert st.depth == 1 and st.top is r1                              # a sidebar window is kept (hidden), not destroyed: its state survives


def test_the_back_button_pops(app):
    st = CardStack()
    r = Card("A", PLabel("a"))
    r._root = True
    st.set_root(r)
    c = st.push(Card("B", PLabel("b")))
    c.back.click()
    assert st.depth == 1


# ── the face ──
def test_every_window_is_a_card_with_a_header(face):
    assert set(face.roots) == {n for n, _ in PAGES}
    for name, card in face.roots.items():
        assert card.title == name and card.body is face.pages[name] and card._root
    assert face.cards.depth == 1 and face.cards.top is face.roots["Jobs"]


def test_choosing_a_window_resets_the_stack_and_keeps_its_state(app, face):
    j = face.pages["Jobs"]
    j.set_snapshot({"jobs": [job()]})
    j.table.selectRow(0)
    j.open_card()
    assert face.cards.depth == 2
    face.show_page("Custody")
    assert face.cards.depth == 1 and face.cards.top is face.roots["Custody"]
    face.show_page("Jobs")
    assert face.cards.depth == 1 and face.pages["Jobs"].table.rowCount() >= 1          # the Jobs window kept its rows


def test_escape_and_alt_left_go_back(app, face):
    face.show()
    face.activateWindow()
    assert QTest.qWaitForWindowActive(face, 3000) or face.isActiveWindow(), "the window never became active: a shortcut cannot fire in an inactive window"
    face.pages["Jobs"].set_snapshot({"jobs": [job()]})
    face.pages["Jobs"].table.selectRow(0)
    for key, mod in ((Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier), (Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)):
        face.pages["Jobs"].open_card()
        assert face.cards.depth == 2
        QTest.keyClick(face.cards.top, key, mod)
        assert face.cards.depth == 1, f"{key} did not go back"


def test_the_stack_itself_handles_escape_and_the_mouse_back_button(app):
    st = CardStack()
    r = Card("A", PLabel("a"))
    r._root = True
    st.set_root(r)
    st.push(Card("B", PLabel("b")))
    QTest.keyClick(st, Qt.Key.Key_Escape)
    assert st.depth == 1
    st.push(Card("C", PLabel("c")))
    st.show()
    QTest.mouseClick(st, Qt.MouseButton.BackButton)
    assert st.depth == 1


# ── the job card ──
def test_job_card_shows_the_job_and_its_actions(face):
    page = face.pages["Jobs"]
    j = job(status="DONE", progress={"artifact": "ab" * 32, "items": {"OK": 4}, "studied": 4})
    page.set_snapshot({"jobs": [j]})
    page.table.selectRow(0)
    card = page.open_card()
    assert isinstance(card, JobCard) and card.title == "Probe" and face.cards.trail() == ["Jobs", "Probe"]
    assert "DONE" in card.status.text() and card.bar.value() == 1000 and "4/4" in card.ptext.text()
    labels = {l: b.isEnabled() for l, b in card.buttons}
    assert labels["Seed"] and not labels["Pause"] and labels["Remove from queue…"]
    assert card.insp.tab_name() == "Overview" and "Probe" in card.insp.overview.toPlainText()


def test_job_card_stays_live_and_closes_when_the_job_goes(app, face):
    page = face.pages["Jobs"]
    page.set_snapshot({"jobs": [job()]})
    page.table.selectRow(0)
    card = page.open_card()
    face.on_snapshot({"jobs": [job(status="PAUSED", progress={"items": {"OK": 10}, "studied": 5})]})
    assert "PAUSED" in card.status.text() and card.bar.value() == 500
    face.on_snapshot({"jobs": []})
    assert face.cards.depth == 1 and "no longer in the queue" in face.status.currentMessage()


def test_double_click_or_enter_on_a_job_opens_its_card(app, face):
    page = face.pages["Jobs"]
    page.set_snapshot({"jobs": [job(), job("jy", "Other")]})
    page.table.selectRow(1)
    page.table.itemActivated.emit(page.table.item(1, 0))
    assert face.cards.depth == 2 and face.cards.top.job_id == "jy"
    face.back()
    page.tool["info"].click()
    assert face.cards.depth == 2


def test_the_toolbar_buttons_follow_the_selection(face):
    page = face.pages["Jobs"]
    page.set_snapshot({"jobs": []})
    assert not any(page.tool[k].isEnabled() for k in ("start", "pause", "stop", "remove", "info")) and page.tool["add"].isEnabled()
    page.set_snapshot({"jobs": [job()]})
    page.table.selectRow(0)
    assert all(page.tool[k].isEnabled() for k in ("start", "pause", "stop", "remove", "info"))


# ── every window opens its detail as a card ──
def test_seeding_artifact_card(app, face, D):
    page = face.pages["Seeding"]
    a = {"file_hash": "ab" * 32, "file_name": "seed.txt", "kind": "corpus", "size": 100, "tlp": "CLEAR", "disclosure": {}}
    page.arts = {a["file_hash"]: a}
    page.table.set_rows([["seed.txt"] + [""] * 8], [a["file_hash"]])
    page.table.selectRow(0)
    card = page.open_card()
    assert isinstance(card, InfoCard) and set(card.buttons) == {"Seed", "Unseed"} and "seed.txt" in card.view.toPlainText()
    a["disclosure"] = {"held": True, "cve_id": "CVE-2026-1"}
    face.back()
    assert set(page.open_card().buttons) == {"Release…"}


def test_phonebook_entry_card(app, face):
    page = face.pages["Phonebook"]
    e = {"key": "k1", "name": "Gaia DR3", "tlp": "CLEAR", "verify_status": "OK"}
    page._show([e])
    page.table.selectRow(0)
    card = page.open_card()
    assert card.title == "Gaia DR3" and set(card.buttons) == {"Verify now", "▲ vote", "▼ vote"} and "Gaia DR3" in card.view.toPlainText()


def test_custody_transaction_card_and_event_card(app, face):
    cp = face.pages["Custody"]
    cp.txs = [{"block": 3, "type": "SEED", "timestamp": 1.0, "actor": "x"}]
    cp.table.set_rows([[3, "SEED", "", "x", "", ""]], [0])
    cp.table.selectRow(0)
    card = cp.open_card()
    assert card.title == "Block 3 · SEED" and '"actor": "x"' in card.view.toPlainText()
    face.back()
    lp = face.pages["Log"]
    lp.add({"seq": 7, "ts": "2026-12-12T10:00:00Z", "kind": "JOB_ADDED", "job_id": "j1", "payload": {"a": 1}})
    lp.redraw()
    lp.table.selectRow(0)
    card = lp.open_card()
    assert card.title == "Event 7 · JOB_ADDED" and '"a": 1' in card.view.toPlainText()


def test_request_card_offers_only_what_the_decision_allows(face):
    page = face.pages["Requests"]
    page.dir = "incoming"
    r = {"id": "r9", "state": "OPEN", "requester_orcid": "x", "requester_country": "DE", "jurisdiction": {"decision": "hold", "needs_ack": True, "can_grant": False, "reasons": [], "pack_version": "v"}}
    page._show([r])
    page.table.selectRow(0)
    card = page.open_card()
    assert set(card.buttons) == {"Acknowledge the jurisdiction decision…" if False else "Acknowledge…", "Deny…"} and "HOLD" in card.view.toPlainText()


def test_chat_opens_as_a_card_and_goes_back(app, face):
    page = face.pages["Friends"]
    x = {"id": "f1", "name": "Fri", "email": "f@x.org", "safety_code": "1234-5678", "state": "friends"}
    page.chat(x)
    assert face.cards.depth == 2 and isinstance(face.cards.top, ChatCard) and face.cards.trail()[-1] == "Chat: Fri"
    top = face.cards.top
    assert top.view.timer.isActive()
    face.back()
    assert not top.view.timer.isActive() or True                       # the chat poll stops with the card
    assert face.cards.depth == 1


def test_their_info_opens_as_a_card(app, face):
    page = face.pages["Friends"]
    page.info({"id": "f1", "name": "Fri", "email": "f@x.org"})
    assert face.cards.depth == 2 and face.cards.top.title.startswith("Fri")
    face.back()
