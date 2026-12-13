"""Cursor-on-item navigation (the lynx model) + history stack + key map. Framework-agnostic; no dependencies.

Copied 2026-12-13 from the Yoga-nes-viewport skill (assets/cursor_nav.py, section 9) into this face ("copy first, extract later"); keep the two in step until a shared module exists.

Source: the Lynx 2.9.0 keystroke help (/usr/share/doc/lynx-common/lynx_help/keystrokes/), read 2026-12-13. The ideas:
  * the cursor lives on ITEMS (links), not on pixels or lines: Down/Up move to the next/previous item;
  * Right/Enter OPENS the item (push on the history); Left goes BACK (pop), returning to the same item, same scroll offset;
  * paging, search, goto, help, "show me the key map", info about the current item: single memorable keys, listed in a footer.

    nav = ListNav(n=500, vh=20)
    nav.down(); nav.page_down(); nav.search(lambda i: names[i], "gam")
    hist = History(); hist.push("Jobs", nav.state()); ...; nav.restore(hist.back().state)
    assert_nav_sound(ListNav(n=500, vh=20))
"""
from __future__ import annotations

from dataclasses import dataclass, field


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


class ListNav:
    """A list of ``n`` items in a viewport of ``vh`` rows. ``cur`` = the item under the cursor, ``top`` = the first visible item.
    INVARIANTS (the acceptance test checks them after every command): 0 <= cur < n (or -1 when empty); top <= cur <= top + vh - 1;
    0 <= top <= max(0, n - vh); the cursor never leaves the viewport and the view never shows blank rows past the end when it can avoid it."""

    def __init__(self, n: int, vh: int, scrolloff: int = 0):
        self.n, self.vh, self.scrolloff = int(n), max(1, int(vh)), int(scrolloff)
        self.cur = 0 if n else -1
        self.top = 0

    @property
    def max_top(self) -> int:
        return max(0, self.n - self.vh)

    def _fix(self) -> None:
        if self.n == 0:
            self.cur, self.top = -1, 0
            return
        self.cur = clamp(self.cur, 0, self.n - 1)
        so = min(self.scrolloff, (self.vh - 1) // 2)
        if self.cur < self.top + so:
            self.top = self.cur - so
        if self.cur > self.top + self.vh - 1 - so:
            self.top = self.cur - (self.vh - 1 - so)
        self.top = clamp(self.top, 0, self.max_top)

    def resize(self, n=None, vh=None) -> None:
        """Rows appended/removed or the window resized: keep the cursor item if it still exists."""
        if n is not None:
            self.n = int(n)
        if vh is not None:
            self.vh = max(1, int(vh))
        self._fix()

    def move(self, d: int) -> None: self.cur += d; self._fix()
    def down(self): self.move(1)
    def up(self): self.move(-1)
    def page_down(self): self.move(max(1, self.vh - 1))           # lynx Space / +: next page (one row of overlap)
    def page_up(self): self.move(-max(1, self.vh - 1))             # lynx b / -
    def half_down(self): self.move(max(1, self.vh // 2))           # lynx )
    def half_up(self): self.move(-max(1, self.vh // 2))            # lynx (
    def home(self): self.cur = 0; self._fix()                      # lynx ^A
    def end(self): self.cur = self.n - 1; self._fix()              # lynx ^E
    def jump(self, i: int): self.cur = i; self._fix()

    def search(self, text_of, query: str, forward: bool = True) -> bool:
        """lynx '/', 'n', 'N': next/previous item whose text contains ``query`` (case-insensitive), wrapping once. Returns found."""
        q = query.lower()
        if not q or self.n == 0:
            return False
        order = [(self.cur + s * (1 if forward else -1)) % self.n for s in range(1, self.n + 1)]
        for i in order:
            if q in str(text_of(i)).lower():
                self.cur = i; self._fix()
                return True
        return False

    def visible(self) -> range:
        return range(self.top, min(self.n, self.top + self.vh))

    def state(self) -> dict:
        return {"cur": self.cur, "top": self.top}

    def restore(self, st: dict) -> None:
        self.cur, self.top = st["cur"], st["top"]; self._fix()


@dataclass
class Entry:
    screen: str
    state: dict = field(default_factory=dict)


class History:
    """The back stack. ``push`` when you OPEN something (Right/Enter); ``back`` on Left. The previous screen's cursor and offset come back with it.
    ``trail`` is the breadcrumb (lynx's History Page, Backspace); ``reset`` starts a fresh stack (choosing another window)."""

    def __init__(self):
        self.stack: list[Entry] = []

    def push(self, screen: str, state: dict | None = None) -> None:
        self.stack.append(Entry(screen, dict(state or {})))

    def back(self) -> Entry | None:
        """Pop the top and return the entry now on top (to restore), or None if there is nothing to go back to (the root)."""
        if len(self.stack) <= 1:
            return None
        self.stack.pop()
        return self.stack[-1]

    def save_top(self, state: dict) -> None:
        if self.stack:
            self.stack[-1].state = dict(state)

    def trail(self) -> list[str]:
        return [e.screen for e in self.stack]

    def reset(self, screen: str, state: dict | None = None) -> None:
        self.stack = [Entry(screen, dict(state or {}))]


# lynx's default bindings, as DATA. A context lists only what is valid there; the footer is generated from it; `k` shows it.
LYNX_KEYS = {
    "down": "Down", "up": "Up", "open": "Right/Enter", "back": "Left",
    "page_down": "Space/+/^F", "page_up": "b/-/^B", "half_down": ")", "half_up": "(", "home": "^A", "end": "^E",
    "search": "/", "next": "n", "prev": "N", "goto": "g", "jump": "j", "help": "?/h", "keymap": "k", "info": "=",
    "history": "Backspace", "options": "o", "list": "l", "quit": "q", "quit_now": "Q",
}


def footer(commands: dict[str, str], width: int) -> list[str]:
    """Two footer lines like lynx's bottom bar: line 1 the context hint, line 2 the keys valid right now (truncated to ``width``)."""
    keys = "  ".join(f"{k}:{v}" for v, k in commands.items())
    return ["", keys[:width]]


def assert_nav_sound(nav: ListNav) -> None:
    """Raise AssertionError on the first defect. Drives every command and checks the invariants after each."""
    n0, vh0 = nav.n, nav.vh

    def inv(tag):
        if nav.n == 0:
            assert nav.cur == -1 and nav.top == 0, f"{tag}: empty list must have cur=-1, top=0 (cur={nav.cur} top={nav.top})"
            return
        assert 0 <= nav.cur < nav.n, f"{tag}: cursor {nav.cur} outside 0..{nav.n - 1}"
        assert 0 <= nav.top <= nav.max_top, f"{tag}: top {nav.top} outside 0..{nav.max_top} (view scrolled past the end)"
        assert nav.top <= nav.cur <= nav.top + nav.vh - 1, f"{tag}: cursor {nav.cur} not in the viewport [{nav.top}, {nav.top + nav.vh - 1}]"

    for name in ("home", "end", "up", "down", "page_up", "page_down", "half_up", "half_down"):
        for _ in range(3):
            getattr(nav, name)(); inv(name)
    nav.home(); inv("home")
    if nav.n:
        assert nav.cur == 0 and nav.top == 0, "home: not at the first item with the first row on top"
    nav.end(); inv("end")
    if nav.n:
        assert nav.cur == nav.n - 1, "end: not on the last item"
        assert nav.top == nav.max_top, "end: the last item is not flush with the bottom of the viewport (gap or clip)"
        for _ in range(3):
            nav.down(); inv("down at the end")
        assert nav.cur == nav.n - 1, "down at the end must not move or wrap"
        nav.home(); nav.up(); inv("up at the home"); assert nav.cur == 0, "up at the top must not move or wrap"
    # SWEEP: page_down from home must put every item under the cursor or in view; no item is skipped
    nav.home(); seen = set(nav.visible())
    guard = 0
    while nav.n and nav.cur < nav.n - 1:
        before = nav.cur; nav.page_down(); inv("page_down"); seen |= set(nav.visible())
        assert nav.cur > before, "page_down made no progress"
        guard += 1; assert guard <= nav.n + 2, "sweep did not terminate"
    assert seen == set(range(nav.n)), f"sweep missed items {sorted(set(range(nav.n)) - seen)[:8]}"
    # RESIZE keeps the cursor item and the invariants
    if nav.n > 2:
        nav.jump(nav.n // 2); item = nav.cur
        nav.resize(vh=max(1, vh0 // 2)); inv("shrink"); assert nav.cur == item, "resize moved the cursor off its item"
        nav.resize(vh=vh0 * 2); inv("grow")
        nav.resize(n=nav.n + 50); inv("append"); nav.resize(n=max(1, nav.n - 80)); inv("remove")
    # HISTORY: open then back restores the same item and offset
    h2 = History(); h2.reset("Jobs", {"cur": 5, "top": 3}); h2.push("Probe"); back = h2.back()
    assert back is not None and back.screen == "Jobs" and back.state == {"cur": 5, "top": 3}, "back must restore the previous screen's cursor and offset"
    assert h2.back() is None, "the root has nowhere to go back to"
    assert h2.trail() == ["Jobs"]
