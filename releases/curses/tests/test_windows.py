"""Every window of the curses face, opened on a fake screen against a REAL ptorrentd (conftest's ``srv``): it loads, draws, shows what the web page shows, and the actions reach the daemon."""
import time

import pytest

from ptorrent_gui.daemon import Store
from ptorrent_gui.registry import WINDOWS
from ptorrent_gui.ui import App
from ptorrent_gui.win_people import RequestCard, decision_lines
from test_ui import FakeScr, press  # noqa: F401


@pytest.fixture()
def rig(srv):
    store = Store(srv["daemon"]); store.start()
    end = time.monotonic() + 10
    while len(store.jobs) < 2 and time.monotonic() < end:
        time.sleep(0.05)
    scr = FakeScr(30, 120)
    app = App(scr, store, {}, ".", True, windows=list(WINDOWS))
    yield app, scr, store
    assert store.stop(), store.alive_threads()


def pump(app, until, secs=10):
    """Run the App's own loop turns until ``until()`` holds."""
    end = time.monotonic() + secs
    while time.monotonic() < end:
        app.step()
        if until():
            app.step()                                          # one more turn: the App re-reads the window the load just filled
            app.draw()
            return True
    app.draw()
    return False


def settled(app):
    t = app.top
    return (getattr(t, "loaded", True) and not getattr(t, "loading", False))


def bad_status(app):
    return app.status[0] if (app.status and app.status[1]) else None


def test_registry_is_the_web_sidebar_order():
    assert [n for n, _ in WINDOWS] == ["Jobs", "Seeding", "Create / edit", "Phonebook", "Custody chain", "Access requests", "Friends", "Users & identity", "Profile", "Settings", "Log", "Help"]


@pytest.mark.parametrize("name", [n for n, _ in WINDOWS])
def test_every_window_opens_loads_and_draws(rig, name):
    app, scr, _ = rig
    app.show_window(name)
    assert pump(app, lambda: settled(app)), f"{name} never finished loading"
    assert bad_status(app) is None, bad_status(app)
    t = scr.text()
    assert name.split(" ")[0] in scr.row(0) or name in scr.row(0)
    assert "Traceback" not in t
    assert "q:quit" in scr.row(scr.h - 1)
    press(app, "k")                                           # the key map is generated from the window's commands
    assert f"Key map: {app.stack[0].title}" in scr.text()
    press(app, "left", "?")
    assert "Moving around (like lynx)" in scr.text()


def test_seeding_lists_the_artifact_and_seeds_it(rig, srv):
    app, scr, _ = rig
    app.show_window("Seeding")
    assert pump(app, lambda: settled(app) and app.top._rows)
    assert "seed.txt" in scr.text()
    app.choose = lambda *a, **k: 0                            # "off: held, not listed"
    press(app, "s")
    assert pump(app, lambda: app.status and "seeding (off)" in app.status[0], 8), app.status
    art = srv["engine"].artifacts if hasattr(srv["engine"], "artifacts") else None
    assert art is not None


def test_custody_chain_is_valid_and_exports(rig, tmp_path):
    app, scr, _ = rig
    app.show_window("Custody chain")
    assert pump(app, lambda: settled(app) and app.top._rows)
    assert "valid" in scr.row(scr.h - 2) and "✓" in scr.row(scr.h - 2)
    assert app.top.nav.cur == len(app.top._rows) - 1          # opens on the newest entry
    app.choose = lambda *a, **k: 0
    out = tmp_path / "chain.json"
    app.prompt = lambda *a, **k: str(out)
    press(app, "x")
    assert pump(app, lambda: out.exists() and out.stat().st_size > 10, 10)


def test_phonebook_search_toggle_and_card(rig, srv):
    srv["daemon"].rpc("phonebook_add", entry={"name": "Curses test dataset", "domain_tags": ["CURSES"], "dataset_url": "https://example.org/d", "tlp": "CLEAR"})
    app, scr, _ = rig
    app.show_window("Phonebook")
    assert pump(app, lambda: settled(app))
    n = len(app.top._rows)
    assert n >= 1
    app.prompt = lambda *a, **k: "zzzznosuchdataset"
    press(app, "s")
    assert pump(app, lambda: settled(app) and len(app.top._rows) == 0)
    assert "No entries match" in scr.text()
    app.prompt = lambda *a, **k: ""
    press(app, "s")
    assert pump(app, lambda: settled(app) and len(app.top._rows) == n)
    press(app, "enter")
    assert len(app.stack) == 2 and "name" in scr.text()


def test_requests_flip_direction(rig):
    app, scr, _ = rig
    app.show_window("Access requests")
    assert pump(app, lambda: settled(app))
    assert "incoming" in scr.row(scr.h - 2)
    press(app, "i")
    assert pump(app, lambda: settled(app) and app.top.direction == "outgoing")
    assert "outgoing" in scr.row(scr.h - 2)


def test_request_card_commands_follow_state_and_jurisdiction(rig):
    app, scr, _ = rig
    owner = type("O", (), {"stale": False})()
    r = {"id": "r1", "state": "OPEN", "requester_orcid": "0000-0002-1825-0097", "target": "ab" * 32, "requester_country": "FR",
         "jurisdiction": {"decision": "conditional", "from": "US", "to": "FR", "needs_ack": True, "can_grant": False, "conditions": ["c1"], "reasons": [], "pack_version": "x"}}
    c = RequestCard(app, r, "incoming", owner)
    assert set(c.commands()) == {"a", "D", "c"}                 # must acknowledge first: no grant offered
    r["jurisdiction"].update(needs_ack=False, can_grant=True)
    assert set(RequestCard(app, r, "incoming", owner).commands()) == {"G", "D", "c"}
    r["state"] = "GRANTED"
    assert RequestCard(app, r, "incoming", owner).commands() == {}
    assert RequestCard(app, dict(r, state="CLARIFY"), "outgoing", owner).commands().keys() == {"m"}
    assert decision_lines(None) == ["no jurisdiction decision"]
    assert any("CONDITIONAL" in x for x in decision_lines(r["jurisdiction"]))


def test_friends_empty_and_my_address(rig, srv):
    app, scr, _ = rig
    app.show_window("Friends")
    assert pump(app, lambda: settled(app))
    assert "No friends yet" in scr.text()
    app.prompt = lambda *a, **k: "127.0.0.1:9999"
    press(app, "M")
    assert pump(app, lambda: srv["daemon"].get("/api/settings_file").get("my_address") == "127.0.0.1:9999", 8)


def test_users_shows_identity(rig):
    app, scr, _ = rig
    app.show_window("Users & identity")
    assert pump(app, lambda: settled(app))
    t = scr.text()
    assert "Sign in with ORCID" in t and "Status" in t and "Devices" in t


def test_profile_edit_reaches_the_daemon(rig, srv):
    app, scr, _ = rig
    app.show_window("Profile")
    assert pump(app, lambda: settled(app))
    app.prompt = lambda *a, **k: "Ada Lovelace"
    press(app, "enter")                                       # first row: Name
    assert pump(app, lambda: srv["daemon"].get("/api/profile").get("name") == "Ada Lovelace", 8), bad_status(app)
    app.cursor = None
    app.top.nav.cur = 1                                       # "Name: shared"
    before = srv["daemon"].get("/api/profile")["public"]["name"]
    press(app, "enter")
    assert pump(app, lambda: srv["daemon"].get("/api/profile")["public"]["name"] != before, 8), bad_status(app)


def test_settings_toggle_auto_seed_reaches_the_daemon(rig, srv):
    app, scr, _ = rig
    app.show_window("Settings")
    assert pump(app, lambda: settled(app))
    rows = [f.label for f in app.top._rows]
    assert "Auto-seed" in rows and "Colour theme" in rows and "Engine config (config / config_set)" in rows
    before = srv["daemon"].get("/api/settings_file")["auto_seed"]
    app.top.nav.jump(rows.index("Auto-seed"))
    press(app, "enter")
    assert pump(app, lambda: srv["daemon"].get("/api/settings_file")["auto_seed"] != before, 8), bad_status(app)


def test_create_edit_lists_library_and_reports_folder(rig):
    app, scr, _ = rig
    app.show_window("Create / edit")
    assert pump(app, lambda: settled(app))
    assert app.top.folder and app.top.folder in scr.row(scr.h - 2)


def test_help_has_the_five_minute_start(rig):
    app, scr, _ = rig
    app.show_window("Help")
    app.draw()
    assert "GETTING STARTED" in scr.text()
    press(app, "end")
    assert "WHEN SOMETHING FAILS" in scr.text() or "ptorrentd" in scr.text()


def test_log_follows_tail(rig):
    app, scr, _ = rig
    app.show_window("Log")
    app.step()
    app.draw()
    assert "Seq" in scr.text() and "Payload" in scr.text()


@pytest.mark.parametrize("query", ["*", "x-ray", "1E0657-558", "bullet-cluster", "a:b", '"'])
def test_phonebook_query_with_fts_operator_characters_is_text(rig, srv, query):
    """DATA POINT, FIXED 2026-12-13. Before the fix the core passed the raw query to SQLite FTS5 MATCH (phonebook.py), so ``*`` raised 'unknown special query' and ``x-ray``,
    ``bullet-cluster``, the catalogue id ``1E0657-558`` and ``a:b`` raised 'no such column: ...' (a hyphen or colon is an FTS5 operator). The window reported it and stayed alive.
    Now the core retries as plain terms: the window shows no error, and the hyphenated id finds its entry."""
    srv["daemon"].rpc("phonebook_add", entry={"name": "Bullet Cluster 1E0657-558 all-telescope", "domain_tags": ["BULLET_CLUSTER"], "tlp": "CLEAR"})
    app, scr, _ = rig
    app.show_window("Phonebook")
    assert pump(app, lambda: settled(app))
    app.prompt = lambda *a, **k: query
    press(app, "s")
    assert pump(app, lambda: settled(app) and app.top.q == query)
    assert bad_status(app) is None, bad_status(app)
    assert not app.quit_flag and app.top.title == "Phonebook"
    if query in ("1E0657-558", "bullet-cluster"):
        assert any("1E0657-558" in e["name"] for e in app.top._rows)


def test_seeders_list_is_shown_as_a_count():
    """DATA POINT (real daemon, 2026-12-13): artifact.seeders is a LIST of seeders, not a count; the test engine's is 0. The column must show how many."""
    from ptorrent_gui.win_library import seeder_count
    assert seeder_count({"seeders": ["ORCID: 0000-0002-1825-0097", "ORCID: x"]}) == "2" and seeder_count({"seeders": 0}) == "0" and seeder_count({}) == "0"
