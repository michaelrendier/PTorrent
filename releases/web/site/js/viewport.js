// viewport.js: the NES viewport model (Yoga-nes-viewport skill) for the browser.
// A pane is a fixed rectangle (the viewport) over content that may be far larger (the map). Only the rows that intersect
// the viewport are in the DOM; a spacer of the FULL content height gives the native scrollbar its true geometry, so the
// thumb is derived from the offset and never holds state of its own. Every move clamps: 0 <= oy <= max(0, ch - vh).
"use strict";

export const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

export class VirtualList {
  /**
   * @param {HTMLElement} el      the scroll container (the viewport); must have a bounded height (grid cell / flex 1)
   * @param {object} o            {rowHeight, header (HTMLElement|null), renderRow(item, idx) -> HTMLElement,
   *                               onSelect(idx, item), overscan, followTail, emptyText}
   */
  constructor(el, o) {
    this.el = el; this.rh = o.rowHeight; this.header = o.header || null; this.renderRow = o.renderRow;
    this.onSelect = o.onSelect || (() => {}); this.overscan = o.overscan ?? 6; this.followTail = !!o.followTail;
    this.emptyText = o.emptyText || "nothing here";
    this.items = []; this.sel = -1;
    el.classList.add("vlist"); el.tabIndex = 0;
    this.spacer = document.createElement("div"); this.spacer.className = "vlist-spacer";
    this.layer = document.createElement("div"); this.layer.className = "vlist-layer";      // the map layer
    this.empty = document.createElement("div"); this.empty.className = "vlist-empty";
    el.append(this.spacer, this.layer, this.empty);
    el.addEventListener("scroll", () => { this.render(); if (this.header) this.header.scrollLeft = el.scrollLeft; });
    el.addEventListener("keydown", (e) => this.key(e));
    el.addEventListener("click", (e) => {
      const r = e.target.closest("[data-idx]"); if (r) this.select(+r.dataset.idx);
    });
    new ResizeObserver(() => { this.clampNow(); this.render(); }).observe(el);   // resize re-clamps (skill §1)
  }
  get ch() { return this.items.length * this.rh; }
  get vh() { return this.el.clientHeight; }
  get maxOy() { return Math.max(0, this.ch - this.vh); }
  atBottom() { return this.el.scrollTop >= this.maxOy - 1; }
  setItems(items) {
    const pin = this.followTail && (this.items.length === 0 || this.atBottom());
    this.items = items;
    this.spacer.style.height = `${this.ch}px`;
    this.empty.textContent = items.length ? "" : this.emptyText;
    if (this.sel >= items.length) this.sel = items.length - 1;
    if (pin) this.el.scrollTop = this.maxOy;          // follow-tail: growth while pinned keeps the view at the end
    this.clampNow(); this.render();
  }
  clampNow() { const oy = clamp(this.el.scrollTop, 0, this.maxOy); if (oy !== this.el.scrollTop) this.el.scrollTop = oy; }
  visibleRange() {                                     // rows that intersect [oy, oy + vh)
    const oy = this.el.scrollTop, n = this.items.length;
    if (!n) return [0, -1];
    return [clamp(Math.floor(oy / this.rh), 0, n - 1), clamp(Math.ceil((oy + this.vh) / this.rh) - 1, 0, n - 1)];
  }
  render() {
    const [a, b] = this.visibleRange();
    const lo = Math.max(0, a - this.overscan), hi = Math.min(this.items.length - 1, b + this.overscan);
    const frag = document.createDocumentFragment();
    for (let i = lo; i <= hi; i++) {
      const row = this.renderRow(this.items[i], i);
      row.dataset.idx = i; row.classList.add("vrow"); if (i === this.sel) row.classList.add("sel");
      row.style.transform = `translateY(${i * this.rh}px)`; row.style.height = `${this.rh}px`;
      frag.append(row);
    }
    this.layer.replaceChildren(frag);
  }
  select(i, scroll = true) {
    if (!this.items.length) return;
    this.sel = clamp(i, 0, this.items.length - 1);
    if (scroll) this.ensureVisible(this.sel);
    this.render(); this.onSelect(this.sel, this.items[this.sel]);
  }
  ensureVisible(i) {
    const top = i * this.rh, bot = top + this.rh, oy = this.el.scrollTop;
    if (top < oy) this.el.scrollTop = top;
    else if (bot > oy + this.vh) this.el.scrollTop = bot - this.vh;
    this.clampNow();
  }
  pageRows() { return Math.max(1, Math.floor(this.vh / this.rh) - 1); }   // one row of overlap (skill §3)
  key(e) {
    const k = e.key, n = this.items.length; if (!n) return;
    const s = this.sel < 0 ? 0 : this.sel;
    const to = { ArrowUp: s - 1, ArrowDown: s + 1, PageUp: s - this.pageRows(), PageDown: s + this.pageRows(),
      Home: 0, End: n - 1 }[k];
    if (to === undefined) return;
    e.preventDefault(); this.select(to);
  }
}

/**
 * The acceptance test of the Yoga-nes-viewport skill (§4), on a live DOM pane: CLAMP, FLUSH, THUMB, SWEEP.
 * Returns {name, ok, failures[], n, ch, vh}. Leaves the pane scrolled back to the top.
 */
export function assertPaneSound(vl, name) {
  const f = [], el = vl.el, n = vl.items.length, rh = vl.rh, vh = vl.vh, ch = vl.ch;
  const keepFollow = vl.followTail; vl.followTail = false;
  const set = (y) => { el.scrollTop = y; vl.render(); };
  const near = (a, b) => Math.abs(a - b) <= 1;                     // hi-DPI scroll positions can be fractional
  const maxScroll = el.scrollHeight - el.clientHeight;
  // 1. CLAMP
  if (!near(maxScroll, Math.max(0, ch - vh))) f.push(`CLAMP max ${maxScroll} != max(0, ch-vh) ${Math.max(0, ch - vh)}`);
  set(-1e9); if (el.scrollTop !== 0) f.push(`CLAMP under: oy=${el.scrollTop}`);
  set(1e9); if (!near(el.scrollTop, maxScroll)) f.push(`CLAMP over: oy=${el.scrollTop} max=${maxScroll}`);
  const scrolls = ch > vh;
  // 2. FLUSH
  set(0);
  if (n && vl.visibleRange()[0] !== 0) f.push("FLUSH top: first visible row is not 0");
  if (scrolls) {
    set(1e9);
    const [, last] = vl.visibleRange();
    if (last !== n - 1) f.push(`FLUSH bottom: last visible ${last} != ${n - 1}`);
    const lastRow = vl.layer.querySelector(`[data-idx="${n - 1}"]`);
    if (!lastRow) f.push("FLUSH bottom: last row not rendered");
    else {
      const pr = el.getBoundingClientRect(), rr = lastRow.getBoundingClientRect();
      if (!near(rr.bottom, pr.top + el.clientTop + vh)) f.push(`FLUSH bottom: last row edge ${rr.bottom.toFixed(1)} vs viewport ${(pr.top + el.clientTop + vh).toFixed(1)}`);
    }
  }
  // 3. THUMB (native: the browser derives it from scrollHeight / clientHeight / scrollTop; check its inputs)
  if (scrolls && !near(el.scrollHeight, ch)) f.push(`THUMB basis: scrollHeight ${el.scrollHeight} != ch ${ch}`);
  if (!scrolls && el.scrollHeight > el.clientHeight + 1) f.push("THUMB: bar should be hidden when ch <= vh");
  // 4. SWEEP: page down with one row of overlap; the union of visible rows must be exactly 0..n-1
  const seen = new Set(); set(0); let guard = 0;
  while (n) {
    const [a, b] = vl.visibleRange(); for (let i = a; i <= b; i++) seen.add(i);
    if (el.scrollTop >= maxScroll - 0.5) break;
    const before = el.scrollTop; set(before + Math.max(rh, vh - rh));
    if (el.scrollTop <= before) { f.push("SWEEP: page down made no progress"); break; }
    if (++guard > 100000) { f.push("SWEEP: runaway"); break; }
  }
  if (seen.size !== n) f.push(`SWEEP: saw ${seen.size} of ${n} rows`);
  set(0); vl.followTail = keepFollow;
  return { name, ok: f.length === 0, failures: f, n, ch, vh };
}
