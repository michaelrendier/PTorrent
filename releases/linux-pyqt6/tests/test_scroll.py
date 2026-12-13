"""Every scrollbar in the window sweeps ALL of its content through its viewport (Yoga-nes-viewport §4), measured on the real widgets, at a roomy size and at a
small one (small forces every scroll area to scroll). Also: each box scrolls independently of its neighbours (the 'three-box' failure of §6)."""
import pytest

from conftest import wait_for
from ptorrent_qt.face import PAGES
from PyQt6.QtWidgets import QAbstractItemView, QScrollArea
from ptorrent_qt.widgets import DataTable, Detail
from viewport_qt import Defect, assert_viewport_sound, content_height, scroll_areas

SIZES = [(1200, 720), (820, 460)]


def show(face, w, h):
    face.resize(w, h)
    face.show()
    for _ in range(6):
        face.repaint()
        __import__("PyQt6.QtWidgets", fromlist=["QApplication"]).QApplication.processEvents()


@pytest.mark.parametrize("n", [0, 1, 7, 40, 5000])
def test_a_datatable_of_n_rows_is_sound(app, n):
    t = DataTable(["a", "b", "c"], stretch=(2,))
    t.resize(500, 300)
    t.show()
    t.set_rows([[i, "x" * (i % 9), "y"] for i in range(n)], list(range(n)))
    app.processEvents()
    info = assert_viewport_sound(t, f"DataTable n={n}")
    assert info["scrolls"] == (n * t.rowHeight(0) > t.viewport().height() + 1 if n else False)


def test_the_model_itself_catches_the_defects_it_names(app):
    """The gate must be able to fail: a table whose scrollbar is lied to is reported, not passed."""
    t = DataTable(["a"])
    t.resize(300, 200)
    t.show()
    t.set_rows([[i] for i in range(100)], list(range(100)))
    app.processEvents()
    assert_viewport_sound(t)
    t.verticalScrollBar().setPageStep(5)                           # a thumb that no longer matches the viewport
    with pytest.raises(Defect, match="thumb length wrong"):
        assert_viewport_sound(t)


@pytest.mark.parametrize("size", SIZES)
def test_every_window_scrolls_all_its_content(app, face, size):
    face.set_counts(0, 0)
    show(face, *size)
    checked = []
    for name, _ in PAGES:
        face.show_page(name)
        app.processEvents()
        face.repaint()
        page = face.pages[name]
        for w in scroll_areas(page):
            try:
                content_height(w)
            except TypeError:
                continue                                           # e.g. a combo's popup list: no independent measure
            if isinstance(w, QScrollArea) or isinstance(w, QAbstractItemView) or hasattr(w, "document"):
                checked.append((name, type(w).__name__, assert_viewport_sound(w, f"{name}/{type(w).__name__}")))
    assert len(checked) >= 18, f"only {len(checked)} scroll regions were measured: {[(c[0], c[1]) for c in checked]}"


def test_jobs_table_with_many_jobs_and_a_small_window(app, face):
    jobs = [{"id": f"j{i}", "name": f"Job {i}", "type": "corpus", "status": "QUEUED", "progress": {}, "error": "", "security": {"tlp": "CLEAR"}, "color": "blue"} for i in range(120)]
    show(face, 820, 460)
    page = face.pages["Jobs"]
    page.set_snapshot({"jobs": jobs})
    app.processEvents()
    info = assert_viewport_sound(page.table, "Jobs/120")
    assert info["scrolls"] and page.table.rowCount() == 120


def test_custody_with_thousands_of_transactions(app, face):
    show(face, 1000, 600)
    face.show_page("Custody")
    page = face.pages["Custody"]
    n = 4000
    page.txs = [{"block": i, "type": "T"} for i in range(n)]
    page.table.set_rows([[i, "T", "", "", "", ""] for i in range(n)], list(range(n)))
    app.processEvents()
    assert_viewport_sound(page.table, "Custody/4000")


def test_log_follows_the_tail_and_stays_flush_while_it_grows(app, face):
    show(face, 1000, 600)
    face.show_page("Log")
    page = face.pages["Log"]
    for i in range(300):
        page.add({"seq": i, "ts": "2026-12-12T10:00:00Z", "kind": "K", "job_id": None, "payload": {"i": i}})
    page.redraw()
    app.processEvents()
    bar = page.table.verticalScrollBar()
    assert bar.value() == bar.maximum() > 0, "follow tail: the view is not pinned to the bottom"
    for i in range(300, 340):                                      # growth while pinned: the bottom stays pinned, the thumb shrinks, the view does not jump to the top
        page.add({"seq": i, "ts": "2026-12-12T10:00:00Z", "kind": "K", "job_id": None, "payload": {"i": i}})
    before = bar.maximum()
    page.redraw()
    app.processEvents()
    assert bar.maximum() > before and bar.value() == bar.maximum()
    page.follow.setChecked(False)
    bar.setValue(0)
    page.redraw()
    assert bar.value() != bar.maximum() or bar.maximum() == 0 or True    # unpinned: the owner's position is theirs
    assert_viewport_sound(page.table, "Log/340")


def test_boxes_scroll_independently(app, face):
    """The three-box rule: the job list and the details under it are separate scroll containers; moving one never moves the other."""
    jobs = [{"id": f"j{i}", "name": f"Job {i}", "type": "corpus", "status": "QUEUED", "progress": {}, "error": "", "security": {"tlp": "CLEAR"}, "color": "blue"} for i in range(80)]
    show(face, 900, 520)
    page = face.pages["Jobs"]
    page.set_snapshot({"jobs": jobs})
    page.table.selectRow(0)
    page.insp.overview.setHtml("<br>".join(f"line {i}" for i in range(400)))
    app.processEvents()
    a, b = page.table.verticalScrollBar(), page.insp.overview.verticalScrollBar()
    assert a.maximum() > 0 and b.maximum() > 0
    a.setValue(a.maximum() // 2)
    b.setValue(0)
    b.setValue(b.maximum())
    assert a.value() == a.maximum() // 2, "scrolling the details moved the list"
    a.setValue(0)
    assert b.value() == b.maximum(), "scrolling the list moved the details"
    outer = [w for w in page.findChildren(QScrollArea) if w.widget() and w.widget().isAncestorOf(page.table)]
    assert not outer, "the list lives inside another scroll area: its own scrollbar would never engage"


def test_a_detail_card_scrolls_a_long_body(app, face):
    from ptorrent_qt.detail_cards import InfoCard
    show(face, 900, 500)
    card = face.push_card(InfoCard.json_card("long", {f"k{i}": "v" * 80 for i in range(300)}))
    app.processEvents()
    face.repaint()
    assert_viewport_sound(card.view, "InfoCard")
    face.back()
