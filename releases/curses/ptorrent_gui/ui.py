"""The curses face's UI core: keys, screens, and the App with lynx-style navigation (skill nes-viewport §9).

Keyboard only: the mouse is never enabled (Cody, 2026-12-13), so a terminal's own text selection keeps working and nothing is click-only.

* Keys are normalised to names (``down``, ``enter``, ``ctrl-a``, ``f1``, ``a``…); a screen declares its commands as DATA (``commands()``), and the footer, the ``k``
  key-map screen and the help are generated from that data, so no key is documented in two places.
* The cursor lives on ITEMS (:class:`ListScreen`): Down/Up move, Right/Enter open (push a card on the stack), Left goes back and the screen below returns with the same
  item under the cursor and the same offset (the screens persist on the stack).
* Layout: row 0 the breadcrumb and link light; the body; a status row; a key-hint footer.
* Nothing here touches the network: it reads :class:`~ptorrent_gui.daemon.Store`; user actions go through ``store.act`` and answer as messages.
"""
from __future__ import annotations

import curses
import os
import subprocess
import tempfile
import textwrap
import time

from .common import theme
from .common.geometry import Rect
from .nav import ListNav

MIN_W, MIN_H = 40, 8
MESSAGE_SECONDS = 8.0
TICK_SECONDS = 3.0

# ── keys ──
_FUNC = {curses.KEY_UP: "up", curses.KEY_DOWN: "down", curses.KEY_LEFT: "left", curses.KEY_RIGHT: "right", curses.KEY_ENTER: "enter",
         curses.KEY_BACKSPACE: "backspace", curses.KEY_DC: "delete", curses.KEY_NPAGE: "pgdn", curses.KEY_PPAGE: "pgup", curses.KEY_HOME: "home",
         curses.KEY_END: "end", curses.KEY_BTAB: "btab", curses.KEY_RESIZE: "resize", curses.KEY_IC: "insert"}
for _i in range(1, 13):
    _FUNC[getattr(curses, f"KEY_F{_i}", 264 + _i)] = f"f{_i}"

KEY_LABEL = {"enter": "Enter", "left": "Left", "right": "Right", "up": "Up", "down": "Down", "space": "Space", "backspace": "Bksp", "esc": "Esc", "tab": "Tab",
             "btab": "S-Tab", "pgdn": "PgDn", "pgup": "PgUp", "home": "Home", "end": "End", "delete": "Del", "ctrl-a": "^A", "ctrl-e": "^E"}


def normalize_key(ch) -> str | None:
    """A curses key (an int from getch / KEY_*, or a str from get_wch) as a name. None for 'no key' (timeout)."""
    if ch is None or ch == -1:
        return None
    if isinstance(ch, str):
        if ch in ("\n", "\r"):
            return "enter"
        if ch == "\x1b":
            return "esc"
        if ch == "\t":
            return "tab"
        if ch in ("\x7f", "\x08"):
            return "backspace"
        if ch == " ":
            return "space"
        if len(ch) == 1 and ord(ch) < 32:
            return "ctrl-" + chr(ord(ch) + 96)
        return ch
    if ch in _FUNC:
        return _FUNC[ch]
    if isinstance(ch, int) and 0 <= ch < 256:
        return normalize_key(chr(ch))
    return None


def key_label(k: str) -> str:
    return KEY_LABEL.get(k, k)


def put(scr, y: int, x: int, text: str, attr: int = 0, width: int | None = None) -> None:
    """addstr clipped to ``width`` (and to the screen); never raises."""
    if width is not None:
        text = text[:max(0, width)]
    if text:
        theme.addstr(scr, y, x, text, attr)


def draw_scrollbar(scr, rect: Rect, n: int, top: int, vh: int, unicode_ok: bool = True) -> None:
    """The bar is a pure function of the offset (viewport model): thumb length = rows*vh/n, position = (rows-len)*top/max_top. Hidden when nothing scrolls."""
    if n <= vh or rect.h < 2:
        return
    track = rect.h
    length = max(1, min(track, round(track * vh / n)))
    max_top = max(1, n - vh)
    pos = round((track - length) * top / max_top)
    on, off = ("█", "│") if unicode_ok else ("#", "|")
    for i in range(track):
        put(scr, rect.y + i, rect.x, on if pos <= i < pos + length else off, theme.attr(theme.HINT if pos <= i < pos + length else theme.DIM))


class Screen:
    """One window or one card. ``title`` is its name in the breadcrumb."""
    title = ""
    help_text: list[str] = []

    def __init__(self, app):
        self.app = app

    # ── what the screen offers ──
    def commands(self) -> dict:
        """key name -> (label, handler). Shown in the footer and the key map; only what is valid NOW."""
        return {}

    def key(self, k: str) -> bool:
        """Handle a key. The default runs the declared commands; True if handled."""
        c = self.commands().get(k)
        if c:
            c[1]()
            return True
        return False

    def draw(self, scr, rect: Rect) -> None:
        pass

    def refresh(self) -> None:
        """The store changed (or the screen was shown again): re-read what you show. Must not block."""

    def info(self) -> list[str]:
        return [self.title]

    def hint(self) -> str:
        return ""

    def on_resize(self, rect: Rect) -> None:
        pass

    def closed(self) -> None:
        """Popped from the stack: stop any polling this screen started."""

    def tick(self) -> None:
        """Called about every TICK_SECONDS while this screen is on top (a chat card asks for new messages). Must not block: use ``store.act``."""


class ListScreen(Screen):
    """A list of items with a cursor (the lynx model). Subclasses set ``columns`` and provide ``rows()``; Enter/Right call ``open_row(row)``.

    ``columns``: [(header, width)] where width is an int, or 0 for 'takes the rest' (one column only). ``cells(row)`` returns the strings.
    """
    columns: list[tuple[str, int]] = []
    empty_text = "Nothing here."
    searchable = True

    def __init__(self, app):
        super().__init__(app)
        self._rows: list = []
        self.nav = ListNav(0, 1)
        self.tags: set = set()
        self.query = ""
        self.rect = Rect(0, 0, 10, 40)

    # ── to provide ──
    def rows(self) -> list:
        return []

    def cells(self, row) -> list[str]:
        return [str(row)]

    def key_of(self, row):
        return id(row)

    def row_attr(self, row) -> int:
        return theme.attr(theme.BASE)

    def open_row(self, row) -> None:
        pass

    def search_text(self, row) -> str:
        return " ".join(self.cells(row))

    # ── plumbing ──
    @property
    def row(self):
        return self._rows[self.nav.cur] if 0 <= self.nav.cur < len(self._rows) else None

    def tagged(self) -> list:
        return [r for r in self._rows if self.key_of(r) in self.tags]

    def targets(self) -> list:
        """The tagged rows, or the one under the cursor."""
        t = self.tagged()
        return t or ([self.row] if self.row is not None else [])

    def refresh(self) -> None:
        keep = self.key_of(self.row) if self.row is not None else None
        self._rows = list(self.rows())
        self.nav.resize(n=len(self._rows), vh=self.nav.vh)
        if keep is not None:                                    # the same item stays under the cursor when rows change around it
            for i, r in enumerate(self._rows):
                if self.key_of(r) == keep:
                    self.nav.cur = i
                    self.nav._fix()
                    break
        self.tags &= {self.key_of(r) for r in self._rows}

    def body_height(self, rect: Rect) -> int:
        return max(1, rect.h - 1)                               # one row for the column header

    def on_resize(self, rect: Rect) -> None:
        self.rect = rect
        self.nav.resize(vh=self.body_height(rect))

    def commands(self) -> dict:
        return {"enter": ("open", self._open), "right": ("open", self._open)}

    def _open(self):
        r = self.row
        if r is not None:
            self.open_row(r)

    NAV = {"down": "down", "up": "up", "pgdn": "page_down", "space": "page_down", "+": "page_down", "ctrl-f": "page_down", "pgup": "page_up", "b": "page_up", "-": "page_up",
           "ctrl-b": "page_up", ")": "half_down", "(": "half_up", "home": "home", "ctrl-a": "home", "end": "end", "ctrl-e": "end"}

    def key(self, k: str) -> bool:
        m = self.NAV.get(k)
        if m:
            getattr(self.nav, m)()
            return True
        if k == "ctrl-n":
            self.nav.move(2); return True
        if k == "ctrl-p":
            self.nav.move(-2); return True
        if self.searchable and k == "/":
            q = self.app.prompt("Find: ", self.query)
            if q:
                self.query = q
                self._find(True)
            return True
        if self.searchable and k in ("n", "N") and self.query:
            self._find(k == "n")
            return True
        if k == "t" and self.row is not None and self.tag_allowed():
            kk = self.key_of(self.row)
            self.tags.symmetric_difference_update({kk})
            self.nav.down()
            return True
        return super().key(k)

    def tag_allowed(self) -> bool:
        return False

    def _find(self, forward: bool) -> None:
        ok = self.nav.search(lambda i: self.search_text(self._rows[i]), self.query, forward)
        self.app.flash(f"“{self.query}”" + ("" if ok else " not found"), bad=not ok)

    # ── drawing ──
    def widths(self, w: int) -> list[int]:
        fixed = sum(c[1] for c in self.columns if c[1])
        gaps = len(self.columns) - 1
        rest = max(6, w - fixed - gaps)
        return [c[1] or rest for c in self.columns]

    def draw(self, scr, rect: Rect) -> None:
        self.rect = rect
        vh = self.body_height(rect)
        if self.nav.vh != vh:
            self.nav.resize(vh=vh)
        w = rect.w - (1 if self._rows and len(self._rows) > vh else 0)
        ws = self.widths(w)
        head = " ".join(h.ljust(cw)[:cw] for (h, _), cw in zip(self.columns, ws))
        put(scr, rect.y, rect.x, head.ljust(w)[:w], theme.attr(theme.TITLE, bold=True))
        if not self._rows:
            put(scr, rect.y + 2, rect.x + 2, self.empty_text, theme.attr(theme.DIM), rect.w - 4)
            return
        g = theme.glyphs(self.app.unicode_ok)
        for i in range(vh):
            idx = self.nav.top + i
            if idx >= len(self._rows):
                break
            row = self._rows[idx]
            cs = self.cells(row)
            line = " ".join(str(c).ljust(cw)[:cw] for c, cw in zip(cs, ws))
            if self.key_of(row) in self.tags:
                line = ("*" + line[1:]) if line else "*"
            at = theme.attr(theme.SEL, bold=True) if idx == self.nav.cur else self.row_attr(row)
            put(scr, rect.y + 1 + i, rect.x, line.ljust(w)[:w], at)
        draw_scrollbar(scr, Rect(rect.y + 1, rect.right - 1, vh, 1), len(self._rows), self.nav.top, vh, self.app.unicode_ok)

    def info(self) -> list[str]:
        r = self.row
        return [self.title, f"item {self.nav.cur + 1} of {len(self._rows)}"] + ([] if r is None else ["", *self.cells(r)])


class TextScreen(Screen):
    """Scrolling text (a detail, a log entry, help). Wraps to the width; Down/Up scroll; the bar shows where you are."""

    def __init__(self, app, title: str, lines, commands=None, live=None):
        super().__init__(app)
        self.title = title
        self.lines = list(lines)
        self._cmds = commands or {}
        self.live = live                                        # a function returning fresh lines each refresh (a card that stays live)
        self.nav = ListNav(0, 1)
        self._wrapped: list[str] = []
        self._w = 0
        self.rect = Rect(0, 0, 10, 40)

    def commands(self) -> dict:
        return dict(self._cmds)

    def refresh(self) -> None:
        if self.live:
            self.lines = list(self.live())
        self._rewrap(self._w or 78)

    def _rewrap(self, w: int) -> None:
        self._w = w
        out: list[str] = []
        for ln in self.lines:
            out += textwrap.wrap(ln, max(10, w), replace_whitespace=False, drop_whitespace=False) or [""]
        self._wrapped = out
        self.nav.resize(n=len(out), vh=self.nav.vh)

    def on_resize(self, rect: Rect) -> None:
        self.rect = rect
        self.nav.resize(vh=max(1, rect.h))
        self._rewrap(rect.w - 3)

    NAV = ListScreen.NAV

    def key(self, k: str) -> bool:
        m = self.NAV.get(k)
        if m:
            getattr(self.nav, m)()
            return True
        if k == "/":
            q = self.app.prompt("Find: ")
            if q:
                self._q = q
                self._find(True)
            return True
        if k in ("n", "N") and getattr(self, "_q", ""):
            self._find(k == "n")
            return True
        return super().key(k)

    def _find(self, forward):
        ok = self.nav.search(lambda i: self._wrapped[i], self._q, forward)
        self.app.flash(f"“{self._q}”" + ("" if ok else " not found"), bad=not ok)

    def draw(self, scr, rect: Rect) -> None:
        if (rect.w - 3) != self._w or self.nav.vh != rect.h:
            self.on_resize(rect)
        self.rect = rect
        for i in range(rect.h):
            idx = self.nav.top + i
            if idx >= len(self._wrapped):
                break
            put(scr, rect.y + i, rect.x + 1, self._wrapped[idx], theme.attr(theme.BASE), rect.w - 3)
        draw_scrollbar(scr, Rect(rect.y, rect.right - 1, rect.h, 1), len(self._wrapped), self.nav.top, rect.h, self.app.unicode_ok)

    def info(self) -> list[str]:
        return [self.title, f"line {self.nav.cur + 1} of {len(self._wrapped)}"]


# ── the global keys (data: the footer, `k` and help are generated from this) ──
GLOBAL_KEYS = [
    ("left", "back"), ("g", "go to a window"), ("1-9", "window by number"), ("?", "help"), ("k", "key map"), ("=", "info"), ("backspace", "history"),
    ("o", "options"), ("F1", "menu"), ("q", "quit"), ("Q", "quit now"), ("ctrl-l", "redraw"),
]
NAV_KEYS = [
    ("Down/Up", "next / previous item"), ("Right, Enter", "open the item"), ("Left", "back (same item, same place)"), ("Space, +, ^F / b, -, ^B", "page down / up"),
    (") / (", "half page down / up"), ("^A / ^E, Home / End", "first / last item"), ("/ , n , N", "find, next, previous"),
]


class App:
    def __init__(self, scr, store, cfg: dict | None = None, out_dir: str = ".", unicode_ok: bool = True, outcome=None, windows=None, editor=None, clock=time.monotonic):
        self.scr, self.store = scr, store
        self.cfg = cfg or {}
        self.out_dir = out_dir
        self.unicode_ok = unicode_ok
        self.outcome = outcome                                  # the boot.Outcome: did this terminal start a private daemon?
        self.windows = windows or []                            # [(name, factory(app) -> Screen)]
        self.editor = editor or self._external_editor
        self.clock = clock
        self.stack: list[Screen] = []
        self.status: tuple[str, bool, float] | None = None
        self.dirty = True
        self.quit_flag = False
        self.menu = None
        self.last_version = -1
        self.last_tick = clock()

    # ── navigation ──
    @property
    def top(self) -> Screen:
        return self.stack[-1]

    def show_window(self, which) -> None:
        """Choosing a window starts a fresh stack at it (the cards on the old one are closed)."""
        name, factory = self.windows[which] if isinstance(which, int) else next(w for w in self.windows if w[0] == which)
        while self.stack:
            self.stack.pop().closed()
        s = factory(self)
        self.stack.append(s)
        self._enter(s)

    def push(self, screen: Screen) -> Screen:
        self.stack.append(screen)
        self._enter(screen)
        return screen

    def _enter(self, s: Screen) -> None:
        s.on_resize(self.body_rect())
        s.refresh()
        self.dirty = True

    def back(self) -> bool:
        if len(self.stack) <= 1:
            self.flash("this is the top window: nothing to go back to (q quits)")
            return False
        self.stack.pop().closed()
        self.top.refresh()
        self.dirty = True
        return True

    def trail(self) -> list[str]:
        return [s.title for s in self.stack]

    # ── geometry ──
    def size(self):
        return self.scr.getmaxyx()

    def body_rect(self) -> Rect:
        h, w = self.size()
        return Rect(1, 0, max(1, h - 3), w)

    # ── status ──
    def flash(self, text: str, bad: bool = False) -> None:
        self.status = (text, bad, self.clock() + MESSAGE_SECONDS)
        self.dirty = True

    def pump_messages(self) -> None:
        while True:
            m = self.store.pop_message()
            if m is None:
                break
            self.flash(m[1], m[2])

    # ── drawing ──
    def draw(self) -> None:
        scr = self.scr
        h, w = self.size()
        scr.erase()
        if h < MIN_H or w < MIN_W:
            put(scr, 0, 0, f"terminal too small ({w}x{h}); need {MIN_W}x{MIN_H}", theme.attr(theme.WARN))
            scr.refresh()
            return
        g = theme.glyphs(self.unicode_ok)
        arrow = g["arrow"]
        # row 0: breadcrumb + link
        put(scr, 0, 0, " " * w, theme.attr(theme.TITLE))
        crumb = " PTorrent " + "".join(f"{arrow} {t} " for t in self.trail())
        link = self._link_text()
        put(scr, 0, 0, crumb[: max(0, w - len(link) - 1)], theme.attr(theme.TITLE, bold=True))
        put(scr, 0, max(0, w - len(link) - 1), link, theme.attr(theme.TITLE))
        # body
        body = Rect(1, 0, h - 3, w)
        theme.fill(scr, body, theme.BASE)
        if self.stack:
            self.top.draw(scr, body)
        # status + footer
        st = self._status_line()
        put(scr, h - 2, 0, st.ljust(w)[:w], theme.attr(theme.WARN if (self.status and self.status[1]) else theme.HINT))
        put(scr, h - 1, 0, self.footer_text(w).ljust(w)[:w], theme.attr(theme.TITLE))
        scr.refresh()

    def _link_text(self) -> str:
        s = self.store
        if s.link_ok is None:
            return "… connecting"
        dot = "●" if (s.link_ok and self.unicode_ok) else "○" if self.unicode_ok else ("*" if s.link_ok else "-")
        running = sum(1 for j in s.jobs if j.get("status") == "RUNNING")
        return f"{dot} {s.d.base.replace('http://', '')}  {len(s.jobs)} jobs{f', {running} running' if running else ''}" if s.link_ok else f"{dot} {s.link_text}"[:60]

    def _status_line(self) -> str:
        if self.status and self.clock() < self.status[2]:
            return (" ⚠ " if self.status[1] and self.unicode_ok else " ! " if self.status[1] else " ") + self.status[0]
        return " " + (self.top.hint() if self.stack else "")

    def footer_text(self, w: int) -> str:
        """The global keys are always shown (right); this window's commands fill what is left, and those that do not fit are dropped (``k`` lists them all)."""
        tail = "Left:back  ?:help  k:keys  g:goto  q:quit"
        parts, seen = [], set()
        for k, (label, _fn) in self.top.commands().items():
            if k == "right":                                    # Enter and Right are the same command: show one
                continue
            p = f"{key_label(k)}:{label}"
            if p not in seen:
                seen.add(p); parts.append(p)
        room = w - len(tail) - 4
        head, used = [], 0
        for p in parts:
            if used + len(p) + 2 > room:
                head.append("…")
                break
            head.append(p); used += len(p) + 2
        return " " + "  ".join(head + [tail])

    # ── input ──
    def read_key(self) -> str | None:
        scr = self.scr
        try:
            ch = scr.get_wch() if hasattr(scr, "get_wch") else scr.getch()
        except curses.error:
            return None
        return normalize_key(ch)

    def run(self) -> None:
        scr = self.scr
        try:
            curses.mousemask(0)                                 # keyboard only: no mouse events, ever
        except Exception:  # noqa: BLE001
            pass
        scr.keypad(True)
        scr.timeout(250)
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        theme.init(self.cfg.get("display", {}).get("theme", "bios-blue") if self.cfg else "bios-blue")
        if not self.stack and self.windows:
            self.show_window(0)
        while not self.quit_flag:
            self.step()

    def step(self) -> None:
        """One turn of the loop: redraw if anything changed, then read and handle one key (or an idle tick)."""
        v = self.store.version
        if v != self.last_version:
            self.last_version = v
            self.pump_messages()
            if self.stack:
                self.top.refresh()
            self.dirty = True
        if self.status and self.clock() >= self.status[2]:
            self.status, self.dirty = None, True
        if self.stack and self.clock() - self.last_tick >= TICK_SECONDS:
            self.last_tick = self.clock()
            self.top.tick()
        if self.dirty:
            self.dirty = False
            self.draw()
        k = self.read_key()
        if k is None:
            return
        self.store.touch()
        self.dirty = True
        if k == "resize":
            try:
                curses.update_lines_cols()
            except Exception:  # noqa: BLE001
                pass
            self.top.on_resize(self.body_rect())
            return
        self.handle(k)

    def handle(self, k: str) -> None:
        if self.stack and self.top.key(k):
            return
        if k == "left":
            self.back()
        elif k == "g":
            self.goto()
        elif k in ("?", "h"):
            self.help()
        elif k == "k":
            self.keymap()
        elif k == "=":
            self.popup("Info", self.top.info())
        elif k == "backspace":
            self.history_page()
        elif k == "f1":
            self.open_menu()
        elif k == "o":
            self.show_window("Settings") if any(n == "Settings" for n, _ in self.windows) else None
        elif k == "q":
            self.quit()
        elif k == "Q":
            self.quit(force=True)
        elif k == "ctrl-l":
            self.scr.clear()
        elif len(k) == 1 and k in "123456789" and int(k) <= len(self.windows):
            self.show_window(int(k) - 1)
        else:
            self.flash(f"no command on “{key_label(k)}” here: ? for help, k for the key map", bad=False)

    # ── global commands ──
    def goto(self) -> None:
        names = [n for n, _ in self.windows]
        i = self.choose("Go to", names, start=max(0, names.index(self.stack[0].title)) if self.stack and self.stack[0].title in names else 0)
        if i is not None:
            self.show_window(i)

    def help(self) -> None:
        s = self.top
        lines = [f"{s.title}", ""] + list(s.help_text) + ([""] if s.help_text else []) + ["Moving around (like lynx):"] + [f"  {k:<28} {d}" for k, d in NAV_KEYS] + [""] + ["Everywhere:"] + [f"  {k:<28} {d}" for k, d in GLOBAL_KEYS]
        lines += ["", "The mouse is not used: everything is on the keyboard. Press k for the key map of this window, Left to leave."]
        self.push(TextScreen(self, "Help", lines))

    def keymap(self) -> None:
        s = self.top
        lines = [f"Key map: {s.title}", "", "This window:"]
        cmds = s.commands()
        shown = set()
        for k, (label, fn) in cmds.items():
            if (label, fn.__name__ if hasattr(fn, '__name__') else id(fn)) in shown and k == "right":
                continue
            shown.add((label, fn.__name__ if hasattr(fn, '__name__') else id(fn)))
            lines.append(f"  {key_label(k):<14} {label}")
        lines += ["", "Moving:"] + [f"  {k:<28} {d}" for k, d in NAV_KEYS] + ["", "Everywhere:"] + [f"  {k:<28} {d}" for k, d in GLOBAL_KEYS]
        self.push(TextScreen(self, "Key map", lines))

    def history_page(self) -> None:
        t = self.trail()
        i = self.choose("History (pick one to return to it)", t, start=len(t) - 1)
        if i is not None:
            while len(self.stack) > i + 1:
                self.stack.pop().closed()
            self.top.refresh()
            self.dirty = True

    def open_menu(self) -> None:
        from .menu import MenuBar
        entries = [("Windows", [(n, f"win:{n}") for n, _ in self.windows]), ("Help", [("Help", "help"), ("Key map", "keymap"), ("Quit", "quit")])]
        act = MenuBar(entries).navigate(self.scr, row=0)
        if not act:
            return
        if act.startswith("win:"):
            self.show_window(act[4:])
        elif act == "help":
            self.help()
        elif act == "keymap":
            self.keymap()
        elif act == "quit":
            self.quit()

    def quit(self, force: bool = False) -> None:
        if not force and self.cfg.get("display", {}).get("confirm_on_quit", True):
            if not self.ask("Quit PTorrent? The daemon keeps running."):
                return
        o = self.outcome
        if o is not None and o.started == "private" and o.info:
            self.stop_private = self.ask("Also stop the daemon this terminal started? Stopping it ends seeding.", default=False)
        self.quit_flag = True

    stop_private = False

    # ── modal helpers (blocking mini-loops, drawn over the current screen) ──
    def prompt(self, label: str, default: str = "", mask: bool = False) -> str | None:
        """A one-line editor on the status row. Enter accepts, Esc cancels (None). ^U clears, ^A/^E start/end, ^K kills to the end."""
        buf, pos = list(default), len(default)
        h, w = self.size()
        try:
            curses.curs_set(1)
        except curses.error:
            pass
        try:
            while True:
                shown = ("*" * len(buf)) if mask else "".join(buf)
                width = max(1, w - len(label) - 2)
                start = max(0, pos - width + 1)
                put(self.scr, h - 2, 0, (" " + label + shown[start:start + width]).ljust(w)[:w], theme.attr(theme.HINT, bold=True))
                put(self.scr, h - 1, 0, " Enter:accept  Esc:cancel  ^U:clear  ^A/^E:start/end".ljust(w)[:w], theme.attr(theme.TITLE))
                try:
                    self.scr.move(h - 2, min(w - 1, 1 + len(label) + pos - start))
                except curses.error:
                    pass
                self.scr.refresh()
                k = self.read_key()
                if k is None:
                    continue
                if k == "enter":
                    return "".join(buf)
                if k == "esc":
                    return None
                if k == "backspace" and pos:
                    del buf[pos - 1]; pos -= 1
                elif k == "delete" and pos < len(buf):
                    del buf[pos]
                elif k == "left":
                    pos = max(0, pos - 1)
                elif k == "right":
                    pos = min(len(buf), pos + 1)
                elif k in ("home", "ctrl-a"):
                    pos = 0
                elif k in ("end", "ctrl-e"):
                    pos = len(buf)
                elif k == "ctrl-u":
                    buf, pos = [], 0
                elif k == "ctrl-k":
                    del buf[pos:]
                elif k == "space":
                    buf.insert(pos, " "); pos += 1
                elif len(k) == 1:
                    buf.insert(pos, k); pos += 1
        finally:
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            self.dirty = True

    def ask(self, question: str, default: bool = False) -> bool:
        """A yes/no on the status row, lynx style: y or n (Enter takes the default, Esc is no)."""
        h, w = self.size()
        while True:
            put(self.scr, h - 2, 0, (" " + question + ("  (Y/n) " if default else "  (y/N) ")).ljust(w)[:w], theme.attr(theme.WARN, bold=True))
            put(self.scr, h - 1, 0, " y:yes  n:no  Esc:no".ljust(w)[:w], theme.attr(theme.TITLE))
            self.scr.refresh()
            k = self.read_key()
            if k is None:
                continue
            self.dirty = True
            if k in ("y", "Y"):
                return True
            if k in ("n", "N", "esc"):
                return False
            if k == "enter":
                return default

    def choose(self, title: str, options: list[str], start: int = 0, filterable: bool = True) -> int | None:
        """A popup list (the lynx cursor model). Type to filter; Enter picks; Esc cancels. Returns the index into ``options`` or None."""
        flt = ""
        nav = ListNav(len(options), 1)
        nav.jump(start)
        g = theme.glyphs(self.unicode_ok)
        while True:
            idxs = [i for i, o in enumerate(options) if flt.lower() in o.lower()]
            h, w = self.size()
            bw = min(w - 4, max(30, max((len(o) for o in options), default=10) + 6, len(title) + 6))
            bh = min(h - 4, max(5, min(len(idxs), 14) + 4))
            box = Rect(max(1, (h - bh) // 2), max(1, (w - bw) // 2), bh, bw)
            theme.fill(self.scr, box, theme.BASE)
            theme.draw_box(self.scr, box, g, title)
            inner_h = box.h - 3
            nav.resize(n=len(idxs), vh=max(1, inner_h))
            for r in range(inner_h):
                j = nav.top + r
                if j >= len(idxs):
                    break
                txt = options[idxs[j]]
                put(self.scr, box.y + 1 + r, box.x + 2, txt.ljust(box.w - 4)[:box.w - 4], theme.attr(theme.SEL, bold=True) if j == nav.cur else theme.attr(theme.BASE))
            put(self.scr, box.y + box.h - 2, box.x + 2, (("filter: " + flt) if (filterable and flt) else "↑↓ choose · Enter pick · Esc cancel · type to filter")[: box.w - 4], theme.attr(theme.DIM))
            self.scr.refresh()
            k = self.read_key()
            if k is None:
                continue
            if k == "enter":
                return idxs[nav.cur] if idxs else None
            if k == "esc":
                return None
            m = ListScreen.NAV.get(k)
            if m and not (filterable and len(k) == 1 and k.isalnum() and k not in "b"):
                getattr(nav, m)()
            elif k == "backspace":
                flt = flt[:-1]
            elif filterable and (k == "space" or len(k) == 1):
                flt += " " if k == "space" else k
                nav.jump(0)

    def popup(self, title: str, lines: list[str]) -> None:
        """A modal read-only text box; Down/Up/PgDn scroll, anything else closes it."""
        text: list[str] = []
        nav = ListNav(0, 1)
        g = theme.glyphs(self.unicode_ok)
        while True:
            h, w = self.size()
            box = Rect(max(1, (h - min(h - 4, len(lines) + 4)) // 2), 3, min(h - 4, max(6, len(lines) + 4)), max(20, w - 6))
            text = []
            for ln in lines:
                text += textwrap.wrap(ln, box.w - 4) or [""]
            theme.fill(self.scr, box, theme.BASE)
            theme.draw_box(self.scr, box, g, title)
            vh = max(1, box.h - 3)
            nav.resize(n=len(text), vh=vh)
            for r in range(vh):
                if nav.top + r < len(text):
                    put(self.scr, box.y + 1 + r, box.x + 2, text[nav.top + r], theme.attr(theme.BASE), box.w - 4)
            put(self.scr, box.y + box.h - 2, box.x + 2, "any other key closes", theme.attr(theme.DIM))
            self.scr.refresh()
            k = self.read_key()
            if k is None:
                continue
            m = ListScreen.NAV.get(k)
            if m and k not in ("space",):
                getattr(nav, m)()
            else:
                self.dirty = True
                return

    def run_modal(self, fn):
        """Run an older blocking curses screen (the wizard, the console preferences) on this terminal, then take the terminal back as this App likes it."""
        try:
            return fn(self.scr)
        finally:
            self.scr.keypad(True)
            self.scr.timeout(250)
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            theme.init(self.cfg.get("display", {}).get("theme", "bios-blue") if self.cfg else "bios-blue")
            self.scr.clear()
            self.dirty = True

    # ── the user's own editor ──
    def _external_editor(self, text: str, suffix: str = ".json") -> str | None:
        """Suspend curses, run $VISUAL/$EDITOR on a private temp file, resume. The file is deleted after reading it back. None if the editor failed."""
        ed = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nano"
        fd, path = tempfile.mkstemp(suffix=suffix, prefix="ptorrent-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            curses.def_prog_mode()
            curses.endwin()
            try:
                r = subprocess.run([ed, path])
            finally:
                curses.reset_prog_mode()
                self.scr.refresh()
                self.dirty = True
            if r.returncode != 0:
                self.flash(f"{ed} exited with {r.returncode}: nothing changed", bad=True)
                return None
            with open(path, encoding="utf-8") as f:
                return f.read()
        except OSError as ex:
            self.flash(f"could not run {ed}: {ex}", bad=True)
            return None
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass


class LoadedList(ListScreen):
    """A list whose rows come from the daemon. ``fetch(daemon)`` runs on a worker (``store.act``) when the window opens and on ``r``; ``view(data)`` turns it into rows.
    Nothing here blocks the key loop; a failed load says why in the status row and ``r`` tries again."""
    loaded = False
    loading = False
    stale = False                                               # set after an action: the next refresh re-reads, and the old rows stay on screen meanwhile
    data = None
    empty_loading = "loading…"

    def fetch(self, d):
        return []

    def view(self, data) -> list:
        return list(data or [])

    def reload(self) -> None:
        if self.loading:
            return
        self.loading = True

        def run(d):
            try:
                return self.fetch(d)
            except BaseException:
                self.loading = False                            # a failed load can be tried again with r
                raise
        self.app.store.act(self.title, run, then=self._got)

    def _got(self, r) -> None:
        self.data, self.loaded, self.stale, self.loading = r, True, False, False
        self.app.store.bump()                                   # the App re-reads the window at once, not at the next snapshot

    def rows(self) -> list:
        return self.view(self.data) if self.loaded else []

    def refresh(self) -> None:
        if (not self.loaded or self.stale) and not self.loading:
            self.reload()
        super().refresh()

    def commands(self) -> dict:
        c = dict(super().commands())
        c["r"] = ("reload", self.reload)
        return c

    def draw(self, scr, rect) -> None:
        self.empty_text = self.empty_loading if (not self.loaded and self.loading) else type(self).empty_text
        super().draw(scr, rect)
