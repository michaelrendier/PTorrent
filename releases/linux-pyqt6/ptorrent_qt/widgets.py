"""Shared pieces for the pages: the dialog hooks, a page base class, a table that keeps its selection, small formatters.

Every question a page asks the user goes through ``D`` (an instance of :class:`Dialogs`). Tests replace ``widgets.D`` with a scripted
one, so no test ever waits for a human and no page opens a modal box by itself.
"""
import html
import json
import os
import time

from .client import Call
from .qt import (pyqtSignal, PAbstractItemView, PFileDialog, PHeaderView, PInputDialog, PMessageBox, PTableWidget, PTableWidgetItem, PTextBrowser,
                 PVBoxLayout, PWidget, Qt, QBrush, QColor, ECHO_HIDDEN)


class Dialogs:
    """The real dialogs. Replace ``widgets.D`` to script them."""

    def confirm(self, parent, title, text):
        return PMessageBox.question(parent, title, text) == PMessageBox.StandardButton.Yes

    def info(self, parent, title, text):
        PMessageBox.information(parent, title, text)

    def prompt(self, parent, title, label, default="", password=False):
        """The text typed, or ``None`` if cancelled."""
        mode = ECHO_HIDDEN if password else None
        text, ok = PInputDialog.getText(parent, title, label, mode, default) if mode is not None else PInputDialog.getText(parent, title, label, text=default)
        return text if ok else None

    def multiline(self, parent, title, label, default=""):
        text, ok = PInputDialog.getMultiLineText(parent, title, label, default)
        return text if ok else None

    def choose_dir(self, parent, title, start=""):
        d = PFileDialog.getExistingDirectory(parent, title, start)
        return d or None

    def open_file(self, parent, title, start="", filt="All files (*)"):
        f, _ = PFileDialog.getOpenFileName(parent, title, start, filt)
        return f or None

    def save_file(self, parent, title, start="", filt="All files (*)"):
        f, _ = PFileDialog.getSaveFileName(parent, title, start, filt)
        return f or None


    def choose(self, parent, title, text, options):
        """One of several named choices: the index picked, or None when cancelled."""
        box = PMessageBox(parent)
        box.setWindowTitle(title)
        box.setText(text)
        btns = [box.addButton(o, PMessageBox.ButtonRole.ActionRole) for o in options]
        box.addButton(PMessageBox.StandardButton.Cancel)
        box.exec()
        return btns.index(box.clickedButton()) if box.clickedButton() in btns else None

    # ── the job dialogs (jobdialogs.py): each returns its values, or None when cancelled ──
    def folder(self, parent, title, note="", initial=""):
        from .jobdialogs import FolderDialog
        d = FolderDialog(parent, title, note, initial)
        return d.values() if d.exec() else None

    def crypt(self, parent, mode, name, n):
        from .jobdialogs import CryptDialog
        d = CryptDialog(parent, mode, name, n)
        return d.values() if d.exec() else None

    def missing(self, parent, name, location, files_text):
        from .jobdialogs import MissingDialog
        d = MissingDialog(parent, name, location, files_text)
        d.exec()
        return d.choice

    def move(self, parent, daemon, job_id, name, location):
        from .jobdialogs import MoveDialog
        MoveDialog(parent, daemon, job_id, name, location).exec()


D = Dialogs()


def pixmap_from_data_url(url):
    """A QPixmap from ``data:image/png;base64,...`` (the daemon sends QR codes this way), or an empty one."""
    import base64
    from .qt import QPixmap
    pm = QPixmap()
    if isinstance(url, str) and "," in url:
        pm.loadFromData(base64.b64decode(url.split(",", 1)[1]))
    return pm


def fmt_ts(t):
    """A daemon timestamp (ISO text or epoch seconds) as local ``YYYY-MM-DD HH:MM``."""
    if t in (None, ""):
        return ""
    if isinstance(t, (int, float)):
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))
    return str(t).replace("T", " ").replace("Z", "")[:16]


def flag_of(code):
    return "".join(chr(0x1F1E6 + ord(c) - 65) for c in code) if isinstance(code, str) and len(code) == 2 and code.isalpha() and code.isupper() else ""


def country_list():
    """[(code, name)] sorted by name: the same 249 ISO codes the core holds, names from pycountry when it is installed."""
    from ptorrent_core.countries import COUNTRIES
    names = {}
    try:
        import pycountry
        names = {c.alpha_2: c.name for c in pycountry.countries}
    except ImportError:
        pass
    codes = COUNTRIES if isinstance(COUNTRIES, (list, tuple, set, dict)) else []
    return sorted(((c, names.get(c, c)) for c in codes), key=lambda x: x[1])


def kv_html(rows):
    """A definition list as HTML for a read-only text view; values are escaped."""
    out = ["<table cellpadding=3>"]
    for k, v in rows:
        v = "–" if v in (None, "") else (json.dumps(v) if isinstance(v, (dict, list)) else str(v))
        out.append(f"<tr><td><b>{html.escape(str(k))}</b></td><td>{html.escape(v)}</td></tr>")
    out.append("</table>")
    return "".join(out)


class Page(PWidget):
    """Base of every window in the sidebar. ``face`` gives the daemon, the status line and the theme."""
    title = ""
    help = ""

    def __init__(self, face, parent=None):
        super().__init__(parent)
        self.face = face
        self.daemon = face.daemon

    # called when the page is shown, and again on snapshots
    def refresh(self):
        pass

    def on_snapshot(self, snap):
        pass

    def say(self, msg, bad=False):
        self.face.say(msg, bad)

    def call(self, fn, ok=None, label="", err=None):
        """Run ``fn`` off the GUI thread; ``ok(result)`` on it; errors go to the status line, never swallowed."""
        return Call(fn, ok, err or (lambda m: self.say(f"{label + ': ' if label else ''}{m}", True)), group=self.face.calls)

    def act(self, fn, ok_msg, label="", then=None):
        def ok(r):
            self.say(ok_msg)
            self.face.refresh_now()
            if then:
                then(r)
        return self.call(fn, ok, label)


def pixel_scroll(view):
    """Scroll a table by PIXEL, not by row. Qt's default (per item) counts rows in the scrollbar: the range is rows - visible rows, the last row can sit with part of a
    row of gap under it, and the thumb moves in jumps. By pixel the bar is the viewport model exactly: range = content - viewport, the last row flush, a smooth thumb.
    A wheel step is one row so the wheel still feels like rows."""
    view.setVerticalScrollMode(PAbstractItemView.ScrollMode.ScrollPerPixel)
    view.setHorizontalScrollMode(PAbstractItemView.ScrollMode.ScrollPerPixel)
    view.verticalScrollBar().setSingleStep(max(16, view.verticalHeader().defaultSectionSize()))


class DataTable(PTableWidget):
    """A read-only table of text rows that keeps its selection by key across refreshes.

    ``set_rows(rows, keys)``: ``rows`` is a list of lists of strings, ``keys`` the stable key of each row. ``tints`` maps a row index to a QColor.
    """

    opened = pyqtSignal(object)          # the key of a row the user opened (Enter or double-click): a window answers by laying a card on top

    def __init__(self, headers, stretch=(), parent=None, multi=False):
        super().__init__(0, len(headers), parent)
        self.itemActivated.connect(lambda it: self.opened.emit(self.item(it.row(), 0).data(Qt.ItemDataRole.UserRole)) if self.item(it.row(), 0) else None)
        self.setHorizontalHeaderLabels(headers)
        self.setSelectionBehavior(PAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(PAbstractItemView.SelectionMode.ExtendedSelection if multi else PAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(PAbstractItemView.EditTrigger.NoEditTriggers)
        self.verticalHeader().setVisible(False)
        hh = self.horizontalHeader()
        for i in range(len(headers)):
            hh.setSectionResizeMode(i, PHeaderView.ResizeMode.Stretch if i in stretch else PHeaderView.ResizeMode.ResizeToContents)
        self.keys = []
        self.empty_text = ""
        pixel_scroll(self)

    def set_rows(self, rows, keys=None, tints=None):
        keep = set(self.selected_keys())
        self.setUpdatesEnabled(False)
        self.blockSignals(True)
        self.keys = list(keys) if keys is not None else list(range(len(rows)))
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, v in enumerate(row):
                it = self.item(r, c)
                new = it is None
                if new:
                    it = PTableWidgetItem()
                it.setText("" if v is None else str(v))
                if c == 0:
                    it.setData(Qt.ItemDataRole.UserRole, self.keys[r])
                col = (tints or {}).get(r)
                it.setBackground(QBrush(col) if col else QBrush())
                if new:
                    self.setItem(r, c, it)
            if self.keys[r] in keep:
                self.item(r, 0).setSelected(True)
        self.blockSignals(False)
        self.setUpdatesEnabled(True)
        self.itemSelectionChanged.emit()

    def selected_keys(self):
        return [self.item(i.row(), 0).data(Qt.ItemDataRole.UserRole) for i in self.selectedIndexes() if i.column() == 0 and self.item(i.row(), 0)]

    def current_key(self):
        k = self.selected_keys()
        return k[0] if k else None

    def cell(self, r, c):
        it = self.item(r, c)
        return it.text() if it else ""


class Detail(PTextBrowser):
    """A read-only detail pane that takes HTML."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self.setOpenExternalLinks(True)
        if text:
            self.setHtml(f"<i>{html.escape(text)}</i>")

    def show_kv(self, rows, head=""):
        self.setHtml((f"<h3>{html.escape(head)}</h3>" if head else "") + kv_html(rows))
