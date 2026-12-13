"""The Yoga-nes-viewport acceptance test (assets/viewport.py ``assert_viewport_sound``), ported to Qt and aimed at the REAL widget.

The model: content ``ch`` x viewport ``vh`` x offset ``oy``; ``max_oy = max(0, ch - vh)``; the bar is derived from the offset, never stored.
What is measured here is not what the widget says about itself but what is independently true:

* ``ch`` for a table is the SUM of its row heights (not the scrollbar's own range); for a scroll area it is the height of the widget inside it.
* CLAMP   scrollbar min/max: ``value`` driven to +-10**9 lands on 0 / max, and max == max(0, ch - vh).
* FLUSH   at the top row 0 starts at y=0; at the bottom the last row's far edge sits on the viewport's far edge (not clipped, no gap under it).
* THUMB   Qt draws the thumb from pageStep/(max-min+pageStep): pageStep must be vh and range+pageStep must be ch, so thumb_len = track*vh/ch.
* SWEEP   page down from the top: the union of rows seen is exactly every row; no overshoot; it terminates.
"""
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QAbstractItemView, QAbstractScrollArea, QScrollArea, QScrollBar


class Defect(AssertionError):
    pass


def _bar(w):
    return w.verticalScrollBar()


def content_height(w):
    """Independent measure of ``ch`` in pixels."""
    if isinstance(w, QScrollArea):
        return w.widget().height()
    if isinstance(w, QAbstractItemView) and hasattr(w, "rowCount"):
        return sum(w.rowHeight(r) for r in range(w.rowCount()))
    if hasattr(w, "document"):                          # QTextBrowser / QTextEdit
        w.document().documentLayout().documentSize()          # the layout, at the viewport's current width, already includes the margins
        return int(round(w.document().documentLayout().documentSize().height()))
    raise TypeError(f"no independent content measure for {type(w).__name__}")


def visible_rows(w):
    """Row indexes whose cell intersects the viewport (tables only)."""
    vp = w.viewport().rect()
    out = []
    for r in range(w.rowCount()):
        top = w.rowViewportPosition(r)
        if top + w.rowHeight(r) > 0 and top < vp.height():
            out.append(r)
    return out


def settle(w, passes=4):
    """Let a lazily laid-out widget finish. A QTextDocument lays out in slices: measured after one event-loop pass its scroll range can still be the old one (seen
    2026-12-12: 40-258 px 'extra' that vanished by the second pass; once settled range + viewport == document height exactly). Measure only a settled widget."""
    from PyQt6.QtWidgets import QApplication
    last = None
    for _ in range(passes):
        QApplication.processEvents()
        now = (w.verticalScrollBar().maximum(), w.viewport().height())
        if now == last:
            break
        last = now


def assert_viewport_sound(w, label=""):
    """Raise Defect on the first defect, naming which of the skill's failure-table rows it is."""
    settle(w)
    tag = f"[{label or type(w).__name__}] "
    bar = _bar(w)
    vh = w.viewport().height()
    ch = content_height(w)
    is_table = isinstance(w, QAbstractItemView) and hasattr(w, "rowCount")
    scrolls = ch > vh + 1
    # 1. CLAMP
    bar.setValue(-10**9)
    if bar.value() != bar.minimum() or bar.minimum() != 0:
        raise Defect(tag + f"under-clamp: value={bar.value()} min={bar.minimum()}")
    bar.setValue(10**9)
    want_max = max(0, ch - vh)
    if bar.value() != bar.maximum():
        raise Defect(tag + f"over-clamp: value={bar.value()} max={bar.maximum()}")
    if abs(bar.maximum() - want_max) > 1:
        raise Defect(tag + f"max_oy {bar.maximum()} != max(0, ch-vh) {want_max}  (ch={ch}px vh={vh}px): ch measured from the wrong thing, or ch-vh without max(0, ...)")
    # 2. FLUSH
    bar.setValue(0)
    if is_table and w.rowCount():
        if w.rowViewportPosition(0) != 0:
            raise Defect(tag + f"top not flush: row 0 at y={w.rowViewportPosition(0)}")
    bar.setValue(bar.maximum())
    if is_table and w.rowCount() and scrolls:
        last = w.rowCount() - 1
        far = w.rowViewportPosition(last) + w.rowHeight(last)
        if abs(far - vh) > 1:
            raise Defect(tag + f"bottom not flush: last row's far edge at {far}px, viewport ends at {vh}px ({'gap under it' if far < vh else 'clipped'})")
    if isinstance(w, QScrollArea) and scrolls:
        inner_bottom = w.widget().mapTo(w.viewport(), QPoint(0, w.widget().height())).y()
        if abs(inner_bottom - vh) > 1:
            raise Defect(tag + f"bottom not flush: content ends at {inner_bottom}px, viewport at {vh}px")
    # 3. THUMB
    if scrolls:
        if bar.pageStep() != vh:
            raise Defect(tag + f"thumb length wrong: pageStep {bar.pageStep()} != viewport height {vh}")
        if abs((bar.maximum() - bar.minimum() + bar.pageStep()) - ch) > 1:
            raise Defect(tag + f"thumb range wrong: range+page {bar.maximum() + bar.pageStep()} != content {ch}")
        bar.setValue(0)
        if bar.sliderPosition() != 0:
            raise Defect(tag + f"thumb stuck: slider at {bar.sliderPosition()} with the content at the top")
    else:
        if w.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded and bar.isVisible() and bar.maximum() > 1:
            raise Defect(tag + f"a bar is showing (max {bar.maximum()}) though everything fits (ch={ch} vh={vh})")
    # 4. SWEEP (tables: every row must cross the viewport)
    if is_table and w.rowCount() and scrolls:
        seen, guard = set(), 0
        bar.setValue(0)
        while True:
            seen |= set(visible_rows(w))
            if bar.value() >= bar.maximum():
                break
            before = bar.value()
            bar.triggerAction(QScrollBar.SliderAction.SliderPageStepAdd)
            if bar.value() > bar.maximum():
                raise Defect(tag + f"page_down overshoot: {bar.value()} > {bar.maximum()}")
            if bar.value() <= before:
                raise Defect(tag + "page_down made no progress")
            guard += 1
            if guard > w.rowCount() + 5:
                raise Defect(tag + "sweep did not terminate")
        seen |= set(visible_rows(w))
        missed = sorted(set(range(w.rowCount())) - seen)
        if missed:
            raise Defect(tag + f"sweep missed rows {missed[:8]}... (page delta ignores the partial last page)")
    bar.setValue(0)
    return {"ch": ch, "vh": vh, "scrolls": scrolls, "max": want_max}


def scroll_areas(root):
    """Every scrolling region below ``root`` that is shown."""
    return [w for w in root.findChildren(QAbstractScrollArea) if w.isVisibleTo(root) and w.viewport() is not None]
