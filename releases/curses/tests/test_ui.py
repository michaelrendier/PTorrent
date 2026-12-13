"""The App, driven by keys on a fake screen against a REAL ptorrentd (conftest's ``srv``). The screen records what was drawn; the tests read it back."""
import time

import pytest

from ptorrent_gui.daemon import Store
from ptorrent_gui.ui import App, ListScreen, normalize_key
from ptorrent_gui.registry import WINDOWS
from ptorrent_gui.windows import JobCard, JobsWindow


class FakeScr:
    def __init__(self, h=24, w=100):
        self.h, self.w = h, w
        self.grid = [[" "] * w for _ in range(h)]

    def getmaxyx(self): return self.h, self.w
    def erase(self): self.grid = [[" "] * self.w for _ in range(self.h)]
    def refresh(self): pass
    def clear(self): self.erase()
    def getch(self):
        time.sleep(0.02)
        return -1

    def keypad(self, *_): pass
    def timeout(self, *_): pass

    def addstr(self, y, x, s, a=0):
        if not (0 <= y < self.h) or x < 0:
            raise __import__("curses").error("out of range")
        for i, ch in enumerate(s):
            if x + i < self.w:
                self.grid[y][x + i] = ch

    def text(self): return "\n".join("".join(r) for r in self.grid)
    def row(self, y): return "".join(self.grid[y])


@pytest.fixture()
def rig(srv):
    store = Store(srv["daemon"]); store.start()
    end = time.monotonic() + 10
    while len(store.jobs) < 2 and time.monotonic() < end:
        time.sleep(0.05)
    scr = FakeScr()
    app = App(scr, store, {}, ".", True, windows=[(n, c) for n, c in WINDOWS])
    app.show_window(0)
    yield app, scr, store
    assert store.stop(), store.alive_threads()


def press(app, *keys):
    for k in keys:
        app.handle(k)
    app.draw()


def test_jobs_listed_and_footer(rig):
    app, scr, _ = rig
    app.draw()
    t = scr.text()
    assert "Seed me" in t and "Queued one" in t
    assert "PTorrent" in scr.row(0) and "Jobs" in scr.row(0)
    assert "q:quit" in scr.row(scr.h - 1) and "?:help" in scr.row(scr.h - 1)


def test_enter_opens_card_left_returns_same_row(rig):
    app, scr, _ = rig
    press(app, "down")
    cur = app.top.nav.cur
    press(app, "enter")
    assert isinstance(app.top, JobCard) and app.trail()[0] == "Jobs" and len(app.stack) == 2
    assert "status" in scr.text()
    press(app, "left")
    assert isinstance(app.top, JobsWindow) and app.top.nav.cur == cur == 1


def test_right_opens_like_enter(rig):
    app, _, _ = rig
    press(app, "right")
    assert isinstance(app.top, JobCard)


def test_left_at_top_does_not_quit(rig):
    app, _, _ = rig
    press(app, "left")
    assert len(app.stack) == 1 and not app.quit_flag


def test_filter_cycle_and_done_filter(rig):
    app, scr, _ = rig
    for _ in range(4):
        press(app, "f")                                          # All, Running, Queued, Paused, Done
    assert "Done" in scr.row(scr.h - 2)
    names = [j["name"] for j in app.top._rows]
    assert names == ["Seed me"]


def test_type_and_tlp_filters(rig):
    app, _, _ = rig
    press(app, "y")                                              # corpus
    assert all(j["type"] == "corpus" for j in app.top._rows)
    press(app, "l", "l")                                         # GREEN: nothing is GREEN
    assert app.top._rows == []
    assert "Nothing here" in app.scr.text() or "No jobs" in app.scr.text()


def test_goto_and_number_keys(rig):
    app, scr, _ = rig
    press(app, "2")
    assert app.top.title == "Seeding"
    press(app, "1")
    assert app.top.title == "Jobs"


def test_help_and_keymap_are_generated_from_commands(rig):
    app, scr, _ = rig
    press(app, "k")
    t = scr.text()
    assert "Key map: Jobs" in t and "start" in t and "TLP" in t
    press(app, "left", "?")
    assert "Moving around (like lynx)" in scr.text()


def test_no_mouse_ever(rig):
    import inspect, ptorrent_gui.ui as ui
    src = inspect.getsource(ui)
    assert "mousemask(0)" in src and "KEY_MOUSE" not in src


def test_unknown_key_says_so(rig):
    app, scr, _ = rig
    press(app, "Z")
    assert "no command on" in scr.row(scr.h - 2)


def test_too_small_terminal(rig):
    app, scr, _ = rig
    scr.h, scr.w = 5, 30
    scr.erase()
    app.draw()
    assert "too small" in scr.text()


def test_resize_keeps_cursor(rig):
    app, scr, _ = rig
    press(app, "down")
    scr.h, scr.w = 12, 60
    scr.erase()
    app.top.on_resize(app.body_rect())
    app.draw()
    assert app.top.nav.cur == 1


class Many(ListScreen):
    title = "Many"
    columns = [("N", 0)]
    def rows(self): return list(range(200))
    def cells(self, r): return [f"row {r}"]
    def key_of(self, r): return r


def test_viewport_sweeps_whole_list(rig):
    """Acceptance (skill nes-viewport): End shows the last row, Home the first, and every row is seen when paging."""
    app, scr, _ = rig
    app.push(Many(app))
    app.draw()
    assert "row 0" in scr.text()
    seen = set()
    for _ in range(60):
        for line in scr.text().splitlines():
            if line.strip().startswith("row "):
                seen.add(int(line.split()[1]))
        press(app, "pgdn")
        if app.top.nav.cur == 199:
            break
    for line in scr.text().splitlines():
        if line.strip().startswith("row "):
            seen.add(int(line.split()[1]))
    assert seen == set(range(200))
    press(app, "home")
    assert "row 0 " in scr.text() or "row 0\n" in scr.text() or "row 0" in scr.text()
    press(app, "end")
    assert "row 199" in scr.text()


def test_normalize_key():
    assert normalize_key("\n") == "enter" and normalize_key(" ") == "space" and normalize_key("\x01") == "ctrl-a" and normalize_key(-1) is None


def test_log_time_is_hh_mm_ss():
    from ptorrent_gui.windows import _iso_time
    assert _iso_time("2026-12-13T22:41:25.579Z") == "22:41:25" and _iso_time(None) == "" and _iso_time("later") == "later"
