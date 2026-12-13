"""Colour pairs + box drawing. Legacy-BIOS palette: blue field, grey panels,
cyan selection, a red band for anything cybersecurity-classified."""
from __future__ import annotations

import curses

# pair ids
BASE = 1        # panel text on panel bg
TITLE = 2       # header / tab bar
SEL = 3         # focused field row
HELP = 4        # sidebar body
HINT = 5        # status bar
WARN = 6        # validation warnings / classified band
OK = 7         # confirmations
DIM = 8        # inactive tab / disabled field
ACCENT = 9     # values, editable markers

_HAVE_COLOR = False


# Themes (the web page's four, in the 8 colours every terminal has, plus mono). Each lists (pair, foreground, background).
def _t(base, title, sel, help_, hint, warn, ok, dim, accent):
    return {BASE: base, TITLE: title, SEL: sel, HELP: help_, HINT: hint, WARN: warn, OK: ok, DIM: dim, ACCENT: accent}


_C = curses
THEMES = {
    "bios-blue":   _t((_C.COLOR_WHITE, _C.COLOR_BLUE), (_C.COLOR_BLACK, _C.COLOR_CYAN), (_C.COLOR_BLACK, _C.COLOR_WHITE), (_C.COLOR_YELLOW, _C.COLOR_BLUE),
                      (_C.COLOR_BLACK, _C.COLOR_CYAN), (_C.COLOR_WHITE, _C.COLOR_RED), (_C.COLOR_GREEN, _C.COLOR_BLUE), (_C.COLOR_CYAN, _C.COLOR_BLUE), (_C.COLOR_CYAN, _C.COLOR_BLUE)),
    "red-blue":    _t((_C.COLOR_WHITE, _C.COLOR_BLUE), (_C.COLOR_WHITE, _C.COLOR_RED), (_C.COLOR_WHITE, _C.COLOR_RED), (_C.COLOR_RED, _C.COLOR_BLUE),
                      (_C.COLOR_WHITE, _C.COLOR_RED), (_C.COLOR_BLACK, _C.COLOR_RED), (_C.COLOR_GREEN, _C.COLOR_BLUE), (_C.COLOR_CYAN, _C.COLOR_BLUE), (_C.COLOR_RED, _C.COLOR_BLUE)),
    "darker-blue": _t((_C.COLOR_CYAN, _C.COLOR_BLACK), (_C.COLOR_BLACK, _C.COLOR_BLUE), (_C.COLOR_WHITE, _C.COLOR_BLUE), (_C.COLOR_BLUE, _C.COLOR_BLACK),
                      (_C.COLOR_BLACK, _C.COLOR_BLUE), (_C.COLOR_WHITE, _C.COLOR_RED), (_C.COLOR_GREEN, _C.COLOR_BLACK), (_C.COLOR_BLUE, _C.COLOR_BLACK), (_C.COLOR_CYAN, _C.COLOR_BLACK)),
    "darker-red":  _t((_C.COLOR_RED, _C.COLOR_BLACK), (_C.COLOR_BLACK, _C.COLOR_RED), (_C.COLOR_WHITE, _C.COLOR_RED), (_C.COLOR_YELLOW, _C.COLOR_BLACK),
                      (_C.COLOR_BLACK, _C.COLOR_RED), (_C.COLOR_WHITE, _C.COLOR_RED), (_C.COLOR_GREEN, _C.COLOR_BLACK), (_C.COLOR_RED, _C.COLOR_BLACK), (_C.COLOR_YELLOW, _C.COLOR_BLACK)),
    "light":       _t((_C.COLOR_BLACK, _C.COLOR_WHITE), (_C.COLOR_WHITE, _C.COLOR_BLUE), (_C.COLOR_WHITE, _C.COLOR_BLUE), (_C.COLOR_BLUE, _C.COLOR_WHITE),
                      (_C.COLOR_WHITE, _C.COLOR_BLUE), (_C.COLOR_WHITE, _C.COLOR_RED), (_C.COLOR_GREEN, _C.COLOR_WHITE), (_C.COLOR_BLUE, _C.COLOR_WHITE), (_C.COLOR_BLUE, _C.COLOR_WHITE)),
}
THEME_NAMES = list(THEMES) + ["mono"]
_current = "bios-blue"


def init(name: str = "bios-blue") -> None:
    """Set up colour pairs for theme ``name`` (``mono`` and a terminal without colour use reverse/bold only)."""
    global _HAVE_COLOR, _current
    _current = name if name in THEME_NAMES else "bios-blue"
    if name == "mono" or not curses.has_colors():
        _HAVE_COLOR = False
        return
    curses.start_color()
    try:
        curses.use_default_colors()
    except curses.error:
        pass
    _HAVE_COLOR = True
    for pair, (fg, bg) in THEMES[_current].items():
        curses.init_pair(pair, fg, bg)


def current() -> str:
    return _current


def attr(pair: int, *, bold: bool = False) -> int:
    a = curses.color_pair(pair) if _HAVE_COLOR else curses.A_NORMAL
    if pair in (SEL,) and not _HAVE_COLOR:
        a = curses.A_REVERSE
    if pair in (TITLE, HINT) and not _HAVE_COLOR:
        a = curses.A_REVERSE
    if pair == WARN and not _HAVE_COLOR:
        a = curses.A_REVERSE | curses.A_BOLD
    if pair == DIM and not _HAVE_COLOR:
        a = curses.A_DIM
    if pair in (HELP, ACCENT, OK) and not _HAVE_COLOR:
        a = curses.A_BOLD
    if bold:
        a |= curses.A_BOLD
    return a


# box glyphs — fall back to ASCII where the locale can't render them
_UNI = {"tl": "┌", "tr": "┐", "bl": "└", "br": "┘", "h": "─", "v": "│",
        "lt": "├", "rt": "┤", "check": "•", "empty": "·", "arrow": "▸"}
_ASC = {"tl": "+", "tr": "+", "bl": "+", "br": "+", "h": "-", "v": "|",
        "lt": "+", "rt": "+", "check": "*", "empty": ".", "arrow": ">"}


def glyphs(unicode_ok: bool) -> dict:
    return _UNI if unicode_ok else _ASC


def draw_box(win, rect, g, title: str = "", pair: int = BASE) -> None:
    a = attr(pair)
    y, x, h, w = rect.y, rect.x, rect.h, rect.w
    if h < 2 or w < 2:
        return
    top = g["tl"] + g["h"] * (w - 2) + g["tr"]
    bot = g["bl"] + g["h"] * (w - 2) + g["br"]
    _addstr(win, y, x, top, a)
    _addstr(win, y + h - 1, x, bot, a)
    for row in range(y + 1, y + h - 1):
        _addstr(win, row, x, g["v"], a)
        _addstr(win, row, x + w - 1, g["v"], a)
    if title:
        t = f" {title} "[: max(0, w - 4)]
        _addstr(win, y, x + 2, t, attr(TITLE, bold=True))


def fill(win, rect, pair: int = BASE) -> None:
    a = attr(pair)
    blank = " " * rect.w
    for row in range(rect.y, rect.bottom):
        _addstr(win, row, rect.x, blank, a)


def _addstr(win, y: int, x: int, s: str, a: int) -> None:
    try:
        win.addstr(y, x, s, a)
    except curses.error:
        pass


addstr = _addstr
