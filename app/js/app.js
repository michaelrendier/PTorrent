// app.js: PTorrent web face, ROUGH DRAFT (2026-11-28, branch web-api).
// Sources of the layout: Transmission 4.0.5 (window: toolbar / filter bar / list / details tabs / status bar; web client:
// JSON-RPC to a daemon), the curses face (F1 menu, four-tab wizard, F8 check / F10 build, fault list, preferences,
// alarms), the Android Ptolemy Seeder 9.0 (corpus cards: colour chip, "idx/total ✓studied ✗skipped [TAG]", URL rows
// with ✓ ✗ ▶ ○, the stats Total/Studied/Skipped/Success rate, the ＋ PTorrent create card, Settings API keys).
// Every list is a VirtualList (viewport.js). Everything the page shows comes from ptorrent_core over rpc.js.
"use strict";
import { Session, Daemon, rpc, api, Store, RpcError } from "./rpc.js";
import { startPresence, paintMarks, FriendsPage, emailMarks, presenceSettings } from "./people.js";
import { VirtualList, assertPaneSound } from "./viewport.js";
import { flagOf, countryName, countryList } from "./countries.js";
import { PAGE_HELP, helpPage } from "./help.js";
import { $, h, span, toast } from "./dom.js";

const fmtTs = (t) => (typeof t === "number" ? new Date(t * 1000) : new Date(t)).toISOString().replace("T", " ").slice(0, 19);
const COLORS = new Set(["cyan", "orange", "green", "red", "purple", "yellow", "blue", "white"]);
const colorVar = (c) => (COLORS.has(c) ? `var(--c-${c})` : "var(--mut)");

async function act(method, params, okMsg) {                // every command goes through here: faults are shown, never fatal
  try { const r = await rpc(method, params); if (okMsg) toast(okMsg); Store.refresh(); return r; }
  catch (e) {
    const code = e.data && e.data.error ? ` [${e.data.error}]` : "";
    toast(`${method}: ${e.message}${code}`, true); return null;
  }
}

// ── progress, as the Android card and the curses status line show it ────────────────────────────────────────────────
function jobProgress(j) {
  const p = j.progress || {};
  if (p.items && typeof p.items === "object") {
    const total = Object.values(p.items).reduce((a, b) => a + (+b || 0), 0);
    const done = (p.studied || 0) + (p.skipped || 0);
    return { frac: total ? done / total : 0, text: `${done}/${total}  ✓${p.studied || 0}  ✗${p.skipped || 0}${p.seed_note ? "  · " + p.seed_note : ""}` };
  }
  if (p.tap_phase && p.row_count == null && j.status === "RUNNING") return { frac: 0, text: `waiting for the TAP service: ${p.tap_phase}${p.waited_s ? ` (${Math.round(p.waited_s / 60)} min)` : ""}` };
  if (p.row_count != null) return { frac: j.status === "DONE" || j.status === "SEEDING" ? 1 : 0, text: `${p.row_count} rows` };
  if (j.error) return { frac: 0, text: j.error.replace(/^PRE-FLIGHT FAILED:\s*/, "").split("\n")[0].trim() };
  return { frac: j.status === "DONE" || j.status === "SEEDING" ? 1 : 0, text: j.status === "QUEUED" ? "Waiting…" : "" };
}
function sigmaHalf(j) {
  const t = (j.progress || {}).tally; if (!t || t.sigma_half_frac == null) return "–";
  return `½ ${(t.sigma_half_frac * 100).toFixed(0)}%`;
}

// ── routing: one page at a time in #main, the sidebar is the section list ──────────────────────────────────────────
const UI = { page: "jobs", filter: "all", jobSel: null, marked: new Set(), inspector: true, tab: "overview", lists: {} };

// Where each list was left (Cody 2026-12-02: "remember position of seed list through updates or refreshes"): the scroll offset and the selected row's key, kept in localStorage
// as they change, and put back once the rows are there: after the page is mounted again (an update) and after a browser refresh. Nothing secret is stored.
const Pos = {
  KEY: "ptorrent.pos",
  all() { try { return JSON.parse(localStorage.getItem(this.KEY) || "{}") || {}; } catch { return {}; } },
  get(name) { return this.all()[name] || null; },
  put(name, v) { try { const a = this.all(); a[name] = v; localStorage.setItem(this.KEY, JSON.stringify(a)); } catch { /* private window: the position is simply not kept */ } },
  attach(name, vl, keyOf) {
    let timer = 0, done = false;
    const save = () => { clearTimeout(timer); timer = setTimeout(() => { if (done) this.put(name, { top: vl.el.scrollTop, key: vl.sel >= 0 && vl.items[vl.sel] != null ? keyOf(vl.items[vl.sel]) : null }); }, 150); };
    ["scroll", "click", "keyup"].forEach((ev) => vl.el.addEventListener(ev, save));
    return { restore() {                                                    // once, when the first rows arrive; later updates leave the reader where they are
      if (done || !vl.items.length) return; done = true;
      const p = Pos.get(name); if (!p) return;
      const k = p.key ? vl.items.findIndex((it) => keyOf(it) === p.key) : -1;
      if (k >= 0) vl.sel = k;
      vl.el.scrollTop = Math.min(p.top || 0, vl.maxOy); vl.render();
    } };
  },
};
const PAGES = {};
const People = { unread: 0, incoming: 0 };          // the Friends badge: unread messages + requests waiting for an answer
function go(page, filter) {
  UI.page = page; if (filter !== undefined) UI.filter = filter;
  location.hash = filter && filter !== "all" ? `${page}/${filter}` : page;
  renderSidebar(); PAGES[page].mount($("#main"));
}
// A one-line "what is this page?" strip above every page; open/closed is remembered per page. A page re-renders #main often, so the strip is put back whenever it is missing.
function stripHelp() {
  const main = $("#main"); const e = PAGE_HELP[UI.page]; if (!main || !e || main.querySelector(":scope > .pagehelp")) return;
  let open = false; try { open = localStorage.getItem(`ptorrent.help.${UI.page}`) === "1"; } catch {}
  const d = h("details", { class: "pagehelp", open: open ? "" : null }, h("summary", {}, e[0]), h("div", {}, e[1], " ", h("a", { href: "#", onclick: (ev) => { ev.preventDefault(); go("help"); } }, "More help")));
  d.addEventListener("toggle", () => { try { localStorage.setItem(`ptorrent.help.${UI.page}`, d.open ? "1" : "0"); } catch {} });
  main.prepend(d);
}
new MutationObserver(stripHelp).observe(document.getElementById("main"), { childList: true });
function renderSidebar() {
  const s = Store.snap || { jobs: [], phonebook: {}, chain: {}, identity: {} };
  const by = (st) => s.jobs.filter((j) => st.includes(j.status)).length;
  const TIP = { jobs: "Everything you asked PTorrent to do", seeding: "Files you share with other researchers", edit: "Make or change a .ptorrent job file", phonebook: "Where datasets live",
    custody: "The tamper-evident record of every action", requests: "Who is asking for restricted data", users: "Your ORCID sign-in", friends: "Researchers you know: requests, sharing and encrypted chat", settings: "Theme, folders, ORCID keys, location", log: "Everything the engine did", help: "Start here" };
  const link = (page, label, n, filter, sub) => h("a", {
    title: TIP[page] || "", href: "#", class: (UI.page === page && (filter === undefined || UI.filter === filter) ? "on " : "") + (sub ? "sub" : ""),
    onclick: (e) => { e.preventDefault(); go(page, filter); },
  }, span(label), span(n ?? "", "n"));
  $("#sidebar").replaceChildren(
    h("h3", {}, "TRANSFERS"),
    link("jobs", "All jobs", s.jobs.length, "all"),
    link("jobs", "Running", by(["RUNNING", "PREFLIGHT"]), "running", true),
    link("jobs", "Queued", by(["QUEUED"]), "queued", true),
    link("jobs", "Paused", by(["PAUSED"]), "paused", true),
    link("jobs", "Done", by(["DONE"]), "done", true),
    link("jobs", "Seeding", by(["SEEDING"]), "seeding", true),
    link("jobs", "Error / blocked", by(["ERROR", "BLOCKED"]), "error", true),
    link("seeding", "Seeding", ""),
    h("h3", {}, "LIBRARY"),
    link("edit", "Create / edit .ptorrent", ""),
    link("phonebook", "Phonebook", s.phonebook.count ?? ""),
    link("custody", "Custody chain", s.chain.height ?? ""),
    h("h3", {}, "PEOPLE"),
    link("requests", "Access requests", ""),
    link("users", "Users & identity", ""),
    link("friends", "Friends", (People.unread + People.incoming) || ""),
    h("h3", {}, "SYSTEM"),
    link("settings", "Settings", ""),
    link("log", "Event log", Store.events.length || ""),
    link("help", "Help & getting started", ""),
  );
}
const tip = (el, t) => { el.title = t; return el; };
function renderStatus() {
  const s = Store.snap; if (!s) return;
  const run = s.jobs.filter((j) => j.status === "RUNNING").length;
  $("#statusbar").replaceChildren(
    span("⚑ "), h("b", {}, s.identity.state || "ANONYMOUS"), span(s.identity.orcid ? ` ${s.identity.orcid}` : ""),
    tip(span(`chain h=${s.chain.height} ${s.chain.valid ? "✓" : "✗ INVALID"}`), "Custody chain: number of entries, and whether every link still checks out"),
    tip(span(`phonebook ${s.phonebook.count} · ${s.phonebook.stale} stale · ${s.phonebook.dead} dead`), "Phonebook: datasets known; stale = not checked lately; dead = address no longer answers"),
    tip(span(`▶ ${run} running / ${s.jobs.length} jobs`), "Jobs running now, out of all jobs in the queue"),
    tip(span(`seq ${s.events_seq}`), "Event number: how many things the engine has recorded"),
  );
  const c = $("#conn"); c.className = Store.conn; c.textContent = Store.conn === "live" ? "live · localhost ptorrentd" : Store.conn;
}

// ── generic table page: header outside the scroller, VirtualList inside ──────────────────────────────────────────────
function table(cols, colsClass, renderCells, o = {}) {
  const head = h("div", { class: "thead" }, h("div", { class: `cols ${colsClass}` }, cols.map((c) => span(c))));
  const body = h("div", {});
  const vl = new VirtualList(body, {
    rowHeight: o.rowHeight || 24, header: head, emptyText: o.emptyText, followTail: o.followTail,
    onSelect: o.onSelect, renderRow: (it, i) => h("div", { class: `cols ${colsClass}${o.rowClass ? " " + (o.rowClass(it) || "") : ""}` }, renderCells(it, i)),
  });
  return { head, body, vl };
}

// ── where each job's files live (Transmission: it remembers where; the entry turns red when the files are moved) ──────────────
const DL = {
  data: null, busy: false,
  of(id) { return this.data?.jobs?.[id] || null; },
  async load() {
    if (this.busy) return; this.busy = true;
    try { this.data = await api("downloads_status"); } catch { /* the page works without it */ } finally { this.busy = false; }
    if (UI.page === "jobs") PAGES.jobs.refresh?.();
    checkMissing();
  },
  async post(json) { this.data = null; const r = await api("downloads_status", { method: "POST", json }); await this.load(); return r; },
};
// "Save where": the folder the files of a job live in. Default ~/Downloads/PTorrent (Cody 2026-11-29); each job remembers its own.
function folderDialog({ title, note, initial, ok }) {
  const dir = h("input", { type: "text", value: initial || DL.data?.seeds || "~/Downloads/PTorrent/seeds", "aria-label": "folder", style: "width:100%" });
  const mk = h("input", { type: "checkbox" });
  const close = () => dlg.remove();
  const go = async () => { try { await ok(dir.value, mk.checked); close(); } catch (e) { toast(e.message, true); } };
  const dlg = h("div", { class: "dlg-back", role: "dialog", "aria-label": title, onclick: (e) => { if (e.target === dlg) close(); } }, h("div", { class: "dlg" },
    h("h2", {}, title), note ? h("p", { class: "note" }, note) : null,
    h("label", {}, "Save where"), dir,
    h("label", {}, mk, " create the folder if it does not exist"),
    h("div", { style: "display:flex;gap:8px;justify-content:flex-end" }, h("button", { onclick: close }, "Cancel"), h("button", { onclick: go }, "OK"))));
  dir.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); if (e.key === "Escape") close(); });
  document.body.append(dlg); dir.focus(); dir.select();
}
async function addWithLocation(doc, label) {
  folderDialog({ title: "Add as a job: where its seeds are saved", note: `${label}. The job remembers this folder; if its files are later moved the entry turns red.`,
    ok: async (loc, create) => {
      const r = await rpc("add", { ptorrent: doc, start: false });
      if (r?.job_id) await DL.post({ job: r.job_id, location: loc, create });
      toast(`added ${label} (not started), files in ${loc}`); Store.refresh();
    } });
}
// Transmission's colours (Cody 2026-11-29): downloading = light red/pink, finished (all files there) = light blue, files gone = red.
function rowTint(j) {
  const d = DL.of(j.id);
  if (d?.problem) return d.ignored ? "tint-missing tint-ignored" : "tint-missing";
  if (j.status === "RUNNING" || j.status === "PREFLIGHT") return "tint-run";
  if (d?.complete || d?.on_disk?.some((x) => x.kind === "data")) return "tint-done";
  return "";
}
const fileList = (d) => h("div", { style: "max-height:30vh;overflow:auto" }, d.files.map((f) => h("div", { style: `color:${f.present ? "var(--ok)" : "var(--bad)"}` },
  `${f.present ? "✓" : "✗"} ${f.name}${f.present ? " (" + f.size.toLocaleString() + " B)" : ""}`)));
// Start: like Transmission, list what the job holds and ask for the folder. A job whose files are all there is already downloaded: nothing to start.
function startDialog(j) {
  const d = DL.of(j.id); if (!d) return toast("the download folders are not loaded yet", true);
  const close = () => dlg.remove();
  if (!d.complete && d.on_disk?.length && j.status === "QUEUED" && !confirm(`“${j.name}” already has these on this machine:\n\n${onDiskText(d)}\n\nDownload it again?`)) return;
  if (d.complete) {
    const dlg = h("div", { class: "dlg-back", role: "dialog", "aria-label": "Already downloaded", onclick: (e) => { if (e.target === dlg) close(); } }, h("div", { class: "dlg" },
      h("h2", {}, "Already downloaded"), h("p", { class: "note" }, `Every file “${j.name}” names is already in ${d.location}. Nothing is started, so nothing is fetched again.`), fileList(d),
      h("div", { style: "display:flex;justify-content:flex-end" }, h("button", { onclick: close }, "OK"))));
    return document.body.append(dlg);
  }
  const dir = h("input", { type: "text", value: d.location, style: "width:100%", "aria-label": "folder" }), mk = h("input", { type: "checkbox" });
  const go = async () => {
    try { if (dir.value.trim() !== d.location) await DL.post({ job: j.id, location: dir.value.trim(), create: mk.checked });
      close();
      if (j.status === "DONE") await act("requeue", { job_id: j.id, reason: "fetch again from the Start dialog" }, "back in the queue");       // the engine ignores Start on a DONE job
      await act("start", { job_id: j.id }, "started"); } catch (e) { toast(e.message, true); }
  };
  const dlg = h("div", { class: "dlg-back", role: "dialog", "aria-label": "Start", onclick: (e) => { if (e.target === dlg) close(); } }, h("div", { class: "dlg" },
    h("h2", {}, `Start “${j.name}”`), h("p", { class: "note" }, "Its files, and the folder to save them in:"), fileList(d),
    h("label", {}, "Save where"), dir, h("label", {}, mk, " create the folder if it does not exist"),
    h("div", { style: "display:flex;gap:8px;justify-content:flex-end" }, h("button", { onclick: close }, "Cancel"), h("button", { onclick: go }, "Start"))));
  document.body.append(dlg); dir.focus();
}
// A queued job whose data is already on this machine says so (the daemon looks on disk each time the list is loaded).
const onDiskText = (d) => d.on_disk.map((x) => `${x.path} (${x.size.toLocaleString()} B${x.files > 1 ? `, ${x.files} files` : ""})`).join("\n");
function statusCell(j, d, bad) {
  if (bad) return span(`${j.status} · files missing`, "st-ERROR");
  if (j.status === "QUEUED" && d?.on_disk?.length) { const s = span(d.on_disk.some((x) => x.kind === "data") ? "ON DISK" : "RESULT ON DISK", "st-DONE"); s.title = onDiskText(d); return s; }
  return span(j.status, `st-${j.status}`);
}
async function removeFromQueue(j) {
  if (!confirm(`Remove “${j.name}” from the queue?\n\nNo file on disk is touched. The .ptorrent file stays where it is.`)) return false;
  try { await DL.post({ remove: j.id }); toast(`removed ${j.name} from the queue`); Store.refresh(); return true; } catch (e) { toast(e.message, true); return false; }
}
// A job's files are missing: one dialog per job, never silent. Ignore leaves it red to deal with later; Remove takes it out of the queue.
// Asked once per job per visit: a job the owner has answered (Start…, Remove, Ignore, or closed) is not asked about again until its files come back. Never two dialogs at once.
let missingOpen = false;
const handledMissing = new Set();
function checkMissing() {
  if (!DL.data || !Store.snap) return;
  for (const x of Store.snap.jobs) if (DL.of(x.id)?.complete) handledMissing.delete(x.id);        // files are back: ask again if they go missing later
  if (missingOpen || document.querySelector(".dlg-back")) return;
  const j = Store.snap.jobs.find((x) => { const d = DL.of(x.id); return d?.problem && !d.ignored && x.status !== "RUNNING" && !handledMissing.has(x.id); });
  if (!j) return;
  handledMissing.add(j.id);
  const d = DL.of(j.id); missingOpen = true;
  const next = () => { dlg.remove(); missingOpen = false; setTimeout(checkMissing, 50); };
  const dlg = h("div", { class: "dlg-back", role: "alertdialog", "aria-label": "Seed files missing", onclick: (e) => { if (e.target === dlg) next(); } }, h("div", { class: "dlg" },
    h("h2", { style: "color:var(--bad)" }, "Seed files are missing"),
    h("p", { class: "note" }, `“${j.name}” expects its files in ${d.location}, and some are not there (moved or lost). It is pulled from seeding until they are back.`), fileList(d),
    h("div", { style: "display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap" },
      h("button", { onclick: async () => { await DL.post({ ignore: j.id }); next(); } }, "Ignore (deal with it later)"),
      h("button", { onclick: async () => { if (await removeFromQueue(j)) next(); } }, "Remove from queue"),
      h("button", { onclick: () => { next(); startDialog(j); } }, "Start (fetch again)…"))));
  document.body.append(dlg);
}
async function adoptFolder() {
  try {
    const r = await DL.post({ adopt: true });
    toast(`${r.added.length} added, ${r.linked.length} already jobs (folder remembered), ${r.refused.length} refused · ${r.folder}`, r.refused.length > 0);
    Store.refresh();
  } catch (e) { toast(e.message, true); }
}

// ═══ Jobs (Transmission main window) ═══════════════════════════════════════════════════════════════════════════════
const JOB_FILTER = { all: null, running: ["RUNNING", "PREFLIGHT"], queued: ["QUEUED"], paused: ["PAUSED"], done: ["DONE"], seeding: ["SEEDING"],
  error: ["ERROR", "BLOCKED"] };
setInterval(() => { if (UI.page === "jobs" && !document.hidden) DL.load(); }, 30000);       // files appear and disappear without a job event
PAGES.jobs = {
  mount(main) {
    DL.load();
    const q = h("input", { type: "search", placeholder: "⌕ filter by name…", "aria-label": "search jobs" });
    const type = h("select", { "aria-label": "type" }, ["all types", "corpus", "dataset", "evaluation", "transfer", "phonebook"].map((t) => h("option", {}, t)));
    const tlp = h("select", { "aria-label": "TLP" }, ["any TLP", "CLEAR", "GREEN", "AMBER", "AMBER+STRICT", "RED"].map((t) => h("option", {}, t)));
    const count = span("", "count");
    const t = table(["", "Name", "Type", "Status", "Progress", "Items", "σ", "TLP", "Id"], "jobcols", (j) => {
      const p = jobProgress(j);
      const d = DL.of(j.id), bad = !!d?.problem;
      return [h("span", {}, h("i", { class: "chip", style: `background:${colorVar(j.color)}` })),
        span(j.name, bad ? "st-ERROR" : "", "font-weight:600"), span(j.type),
        statusCell(j, d, bad),
        h("span", {}, h("div", { class: "bar", title: `${(p.frac * 100).toFixed(1)}%` }, h("i", { style: `width:${(p.frac * 100).toFixed(1)}%` }))),
        span(p.text, j.error ? "st-ERROR" : "", "", ), span(sigmaHalf(j)),
        h("span", {}, span(j.security?.tlp || "CLEAR", `tlp tlp-${j.security?.tlp || "CLEAR"}`)), span(j.id, "", "color:var(--mut)")];
    }, { emptyText: "No jobs yet. Press n to build a .ptorrent with a form, or File ▸ Add .ptorrent as a job to use one you already have. Help & getting started is in the sidebar.",
      rowClass: (j) => rowTint(j) + (UI.marked.has(j.id) ? " marked" : ""),
      onSelect: (i, j) => { UI.jobSel = j.id; renderInspector(); } });
    UI.lists.jobs = t.vl;
    // several jobs at once: Ctrl/⌘-click adds or removes one, Shift-click takes the run from the selected row (Ctrl+Shift adds that run), Ctrl/⌘-A takes every row shown, a plain click goes back to one
    t.vl.el.addEventListener("click", (e) => {                          // capture: before the list selects the row and draws it
      const r = e.target.closest("[data-idx]"); if (!r) return;
      const i = +r.dataset.idx, id = t.vl.items[i]?.id; if (!id) return;
      const anchor = t.vl.items.findIndex((x) => x.id === UI.jobSel);
      if (e.shiftKey && anchor >= 0) { if (!(e.ctrlKey || e.metaKey)) UI.marked.clear(); for (let k = Math.min(anchor, i); k <= Math.max(anchor, i); k++) UI.marked.add(t.vl.items[k].id); e.stopPropagation(); t.vl.render(); }
      else if (e.ctrlKey || e.metaKey) { if (!UI.marked.size && anchor >= 0) UI.marked.add(UI.jobSel); UI.marked.has(id) ? UI.marked.delete(id) : UI.marked.add(id); }
      else UI.marked.clear();
    }, true);
    t.vl.el.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") { e.preventDefault(); UI.marked = new Set(t.vl.items.map((x) => x.id)); t.vl.render(); count.textContent = `${UI.marked.size} selected`; } });
    const mem = Pos.attach(`jobs:${UI.filter}`, t.vl, (j) => j.id);        // one remembered position per sidebar filter
    const insp = h("div", { class: "bottom" }); const gutter = h("div", { class: "gutter", title: "drag to resize" });
    const top = h("div", { class: "top" }, t.head, t.body);
    const split = h("div", { class: "split" + (UI.inspector ? "" : " noinsp") }, top, gutter, insp);
    dragSplit(gutter, top, insp);
    const page = h("section", { class: "page" },
      h("div", { class: "filterbar" }, span("Show"), type, tlp, q, span("", "grow"), count), split);
    main.replaceChildren(page);
    const apply = () => {
      const s = Store.snap; if (!s) return;
      const want = JOB_FILTER[UI.filter], qq = q.value.toLowerCase();
      const rows = s.jobs.filter((j) => (!want || want.includes(j.status)) &&
        (type.selectedIndex === 0 || j.type === type.value) &&
        (tlp.selectedIndex === 0 || (j.security?.tlp || "CLEAR") === tlp.value) &&
        (!qq || j.name.toLowerCase().includes(qq)));
      t.vl.setItems(rows); count.textContent = `${rows.length} of ${s.jobs.length}`;
      if (!UI.jobSel) { const p = Pos.get(`jobs:${UI.filter}`); if (p?.key && rows.some((j) => j.id === p.key)) UI.jobSel = p.key; }      // after a refresh: the same job is selected again
      const k = rows.findIndex((j) => j.id === UI.jobSel);
      if (k >= 0) { t.vl.sel = k; t.vl.render(); }
      mem.restore();
    };
    [q, type, tlp].forEach((e) => e.addEventListener("input", apply));
    this.apply = apply; this.insp = insp; apply(); renderInspector(); t.body.focus();
  },
  refresh() { this.apply && this.apply(); renderInspector(); },
};
function dragSplit(gutter, top, bottom) {
  gutter.addEventListener("pointerdown", (e) => {
    gutter.setPointerCapture(e.pointerId);
    const parent = gutter.parentElement.getBoundingClientRect();
    const move = (ev) => {
      const y = Math.min(Math.max(ev.clientY - parent.top, 80), parent.height - 86);
      top.style.flex = `0 0 ${y}px`; bottom.style.flex = "1 1 0";
    };
    const up = () => { gutter.removeEventListener("pointermove", move); gutter.removeEventListener("pointerup", up); };
    gutter.addEventListener("pointermove", move); gutter.addEventListener("pointerup", up);
  });
}

// The evaluator engines for one job (RedPages/ENGINE_RULES.txt): the LOCAL engine runs the .ptorrent's modules over the files here, keeps them, and marks the data USED when every
// run has finished; the IN SITU engine fetches each seed, uses it and discards it. The code of every module is shown (it ships with the output).
function evalPanel(j) {
  const box = h("div", { style: "margin-bottom:12px" }); let timer = null;
  const draw = async () => {
    let st; try { st = await api(`evaluate_api?job=${encodeURIComponent(j.id)}`); } catch (e) { box.textContent = e.message; return; }
    if (!st.declared.length) { box.replaceChildren(h("div", { class: "note" }, "This .ptorrent declares no evaluation modules.")); return; }
    const state = st.data_state;
    const run = async (which) => { try { await api("evaluate_api", { method: "POST", json: { job: j.id, which } }); toast(`${which === "local" ? "local" : "in situ"} evaluation started`); draw(); } catch (e) { toast(e.message, true); } };
    box.replaceChildren(h("h3", {}, "Evaluation modules"),
      h("div", {}, "Data: ", span(state || "not downloaded here", state === "USED" ? "tag-ok" : state === "FAILED" ? "st-ERROR" : ""), st.detail ? span(` ${st.detail}`, "", "color:var(--mut)") : "", st.running ? span(`  running (${st.running})…`, "st-QUEUED") : ""),
      h("div", { class: "note" }, "The local engine runs every module over the files in their folder, keeps the data, and marks it USED when all runs have finished. The in situ engine fetches each seed, uses it and discards it."),
      h("div", { style: "display:flex;gap:8px;margin:8px 0;flex-wrap:wrap" },
        h("button", { disabled: st.can_local && !st.running ? null : "disabled", title: st.can_local ? "" : "all the data must be in its folder first", onclick: () => run("local") }, "Evaluate here (keeps the data)"),
        h("button", { disabled: st.can_in_situ && !st.running ? null : "disabled", title: st.can_in_situ ? "" : "needs crawl seeds", onclick: () => run("in_situ") }, "Evaluate in situ (discards each piece)")),
      h("dl", { class: "kv" }, st.declared.flatMap((m) => [h("dt", {}, m.name), h("dd", {}, `${m.language}, ${m.mode} mode, sha256 ${m.sha256.slice(0, 16)}…`)])),
      st.runs.length ? h("div", {}, h("b", {}, `Runs (${st.runs.length})`), st.runs.slice(-12).map((r) => h("div", { class: "note" }, `${r.engine} · ${r.module} · ${r.input_name.split("/").pop()} · `,
        span(r.status, r.status === "OK" ? "tag-ok" : "st-ERROR"), ` · ${r.seconds.toFixed(2)} s · input ${r.input_sha256.slice(0, 12)}…${r.detail ? " · " + r.detail : ""}`))) : null);
    clearTimeout(timer); if (st.running) timer = setTimeout(() => { if (box.isConnected) draw(); }, 2000);
  };
  draw(); return box;
}

// ── the inspector (Transmission's Details dialog, docked under the list) ─────────────────────────────────────────────
const TABS = [["overview", "Overview"], ["items", "Items"], ["evaluation", "Evaluation"], ["custody", "Custody"], ["security", "Security"]];
function locate(j) {
  const d = DL.of(j.id);
  folderDialog({ title: "Set location", initial: d?.location, note: `Where the files of “${j.name}” are. Transmission's “Set location”: point it at the folder they are in now.`,
    ok: async (loc, create) => { await DL.post({ job: j.id, location: loc, create }); toast(`location set: ${loc}`); } });
}
function selectedJob() { return Store.snap?.jobs.find((j) => j.id === UI.jobSel) || null; }
async function renderInspector() {
  const box = PAGES.jobs.insp; if (!box || UI.page !== "jobs") return;
  const j = selectedJob();
  const tabs = h("div", { class: "tabs" }, TABS.map(([k, label]) => h("button", {
    class: UI.tab === k ? "on" : "", onclick: () => { UI.tab = k; renderInspector(); } }, label)));
  const body = h("div", { class: "tabbody" });
  box.replaceChildren(tabs, body);
  if (!j) { body.append(h("div", { class: "scrollbox" }, span("Select a job (↑↓, click).", "", "color:var(--mut)"))); return; }
  const kv = (pairs) => h("dl", { class: "kv" }, pairs.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v ?? "–")]));
  if (UI.tab === "overview") {
    const p = jobProgress(j);
    body.append(h("div", { class: "scrollbox" }, kv([
      ["Name", j.name], ["Id", j.id], ["Type", j.type], ["Status", span(j.status, `st-${j.status}`)],
      ["Colour", h("span", {}, h("i", { class: "chip", style: `background:${colorVar(j.color)}` }), ` ${j.color}`)],
      ["Files", (() => { const d = DL.of(j.id); if (!d) return "–";
          return h("span", {}, span(d.state === "ok" ? "all there" : d.state === "locked" ? "encrypted (locked)" : d.state === "none" ? "none expected" : d.problem ? "MISSING" : "not downloaded yet", d.problem ? "st-ERROR" : ""),
            " ", d.files.map((f) => span(`${f.present ? "✓" : "✗"} ${f.name}${f.present ? " (" + f.size.toLocaleString() + " B)" : ""}`, "", `margin-left:8px;color:${f.present ? "var(--ok)" : d.problem ? "var(--bad)" : "var(--mut)"}`))); })()],
      ["Saved in", (() => { const d = DL.of(j.id); if (!d) return "–";
          return h("span", {}, d.location, d.own ? "" : " (default)", " ", h("button", { onclick: () => locate(j) }, "Set location…")); })()],
      ["Progress", p.text || "–"], ["Error", j.error ? h("pre", { style: "margin:0;white-space:pre-wrap;color:var(--bad)" }, j.error) : "–"], ["Raw progress", JSON.stringify(j.progress)],
    ]), h("div", { class: "note" }, "Android card line: ", p.text || "Waiting…")));
  } else if (UI.tab === "items") {
    const t = table(["#", "", "Tag", "Status", "Via", "Robots", "URL", "Detail"], "itemcols", (it) => {
      const icon = { OK: ["✓", "var(--ok)"], OK_UNCHANGED: ["✓", "var(--ok)"], SKIPPED: ["✗", "var(--bad)"],
        ERROR: ["✗", "var(--bad)"], MALFORMED: ["✗", "var(--bad)"], ROBOTS_DENIED: ["⊘", "var(--bad)"],
        ACTIVE: ["▶", "var(--warn)"], DEFERRED: ["…", "var(--warn)"] }[it.status] || ["○", "var(--mut)"];
      return [span(it.idx), span(icon[0], "", `color:${icon[1]}`), span(it.tag), span(it.status), span(it.resolved_via),
        span(it.robots_state), span(it.url), span(it.detail || "")];
    }, { emptyText: "No items yet: seeds become items when the job starts." });
    t.head.querySelector(".cols").style.gridTemplateColumns = t.body.dataset.cols = "60px 18px 110px 120px 100px 90px minmax(360px,1fr) 200px";
    body.append(t.head, t.body);
    const items = await rpc("items", { job_id: j.id, offset: 0, limit: 100000 }).catch(() => []);
    t.vl.renderRow = ((orig) => (it, i) => { const r = orig(it, i); r.style.gridTemplateColumns = t.body.dataset.cols; return r; })(t.vl.renderRow);
    t.vl.setItems(items); UI.lists.items = t.vl;
  } else if (UI.tab === "evaluation") {
    const tally = (j.progress || {}).tally;
    const box2 = h("div", { class: "scrollbox" });
    box2.append(evalPanel(j));
    if (!tally) box2.append(h("div", { class: "note" }, j.type === "evaluation"
      ? "No tally yet: the σ-face tally appears when the evaluation has streamed its rows."
      : "Not an evaluation job (in-situ evaluation runs for type = evaluation)."));
    else {
      const faces = Object.entries(tally).filter(([k]) => /^sigma_\w+_frac$/.test(k)).map(([k, v]) => [k.slice(6, -5), v]);
      box2.append(h("div", { class: "facebar" }, faces.map(([f, v]) => h("i", { class: `f-${f}`, style: `width:${v * 100}%`, title: `${f} ${(v * 100).toFixed(1)}%` }))),
        kv(Object.entries(tally).map(([k, v]) => [k, typeof v === "number" ? +v.toFixed(6) : JSON.stringify(v)])),
        h("div", { class: "note" }, "Faces and fractions come from the core's .peval tally; the page computes nothing."));
    }
    body.append(box2);
  } else if (UI.tab === "custody") {
    const ce = await rpc("chain_export", { fmt: "native" }).catch(() => ({ blocks: [] }));
    const txs = ce.blocks.flatMap((b) => b.transactions.map((t) => ({ ...t, block: b.index })))
      .filter((t) => JSON.stringify(t).includes(j.id) || JSON.stringify(t).includes(j.name));
    const t = table(["Block", "Type", "Time", "Actor", "Object", "Note"], "cc", (x) => [span(x.block), span(x.type),
      span(fmtTs(x.timestamp)), span(x.actor), span((x.object_hash || "").slice(0, 16)), span(x.note || "")],
      { emptyText: "No custody transactions mention this job." });
    body.append(t.head, t.body); t.vl.setItems(txs);
  } else if (UI.tab === "security") {
    const s = j.security || {};
    body.append(h("div", { class: "scrollbox" }, jurisdictionPanel(j)));
    body.append(h("div", { class: "scrollbox" }, kv([
      ["TLP", span(s.tlp || "CLEAR", `tlp tlp-${s.tlp || "CLEAR"}`)], ["Level", s.level], ["Classification", s.classification],
      ["Embargo until", s.embargo_until || "–"], ["Contact ORCID", s.contact_orcid || "–"],
      ["Acknowledge required", String(!!s.acknowledge_required)],
    ]), h("div", { class: "note" }, "Derived by the core on add() from the .ptorrent's cybersecurity answers; a marking can never be silently downgraded (E_MARKING_DOWNGRADE).")));
  }
}

// ═══ Seeding (Transmission's seeding state; Android "seed" verb) ═══════════════════════════════════════════════════
PAGES.seeding = {
  async mount(main) {
    const hashes = [...new Set((Store.snap?.jobs || []).map((j) => j.progress?.artifact).filter(Boolean))];
    const arts = (await Promise.all(hashes.map((x) => rpc("artifact", { file_hash: x }).catch(() => null)))).filter(Boolean);
    // A seed whose file says "responsible disclosure in progress" is HELD by the seeding engine until the CVE record is published and matches you.
    const checkCve = async (a) => {
      try {
        const r = await rpc("disclosure_check", { file_hash: a.file_hash, name: PF.doc?.name || "" });
        const why = (r.reason || "").replace(r.held ? /$^/ : / The hold stays\.$/, "");        // do not say "the hold stays" about a seed that is already released
        toast(`${r.released ? "Verified and released" : r.held ? "Still held" : "Not verified (the release by attestation stands)"}: ${why}${r.note ? " (" + r.note + ")" : ""}`, !r.released);
        if (r.released) PAGES.seeding.mount(main);
      } catch (e) { toast(`CVE check: ${e.message}`, true); }
    };
    // The request being followed is to wait for ASSIGNMENT. An assigned ID is not public until published, so the engine cannot see it: you attest it.
    const rejected = async (a) => {
      if (!confirm("Release this seed because the CVE request was REJECTED or REFUSED?\n\nThere is then nothing left to wait for. This is recorded on your word (not verified).")) return;
      const note = (prompt("Optional: a request or reference number, or a note (kept with the record).", "") || "").trim();
      try { await rpc("disclosure_attest", { file_hash: a.file_hash, outcome: "rejected", note }); toast("Released: the request was rejected or refused"); PAGES.seeding.mount(main); }
      catch (e) { toast(`Release: ${e.message}`, true); }
    };
    // One small dialog with the three ways a held seed is released (the first column is too narrow for three buttons, and a phone needs big targets).
    const releaseDialog = (a) => {
      const close = () => dlg.remove();
      const go2 = (fn) => () => { close(); fn(a); };
      const dlg = h("div", { class: "dlg-back", role: "dialog", "aria-label": "Release this seed", onclick: (e) => { if (e.target === dlg) close(); } }, h("div", { class: "dlg" },
        h("h2", {}, "Release this seed"),
        h("p", { class: "note" }, `Held: a responsible disclosure is in progress${a.disclosure?.cve_id ? " (" + a.disclosure.cve_id + ")" : ""}. The request you are following is to wait until a CVE is assigned. There is no date.`),
        h("button", { class: "dlg-b", onclick: go2(attest) }, h("b", {}, "A CVE ID was assigned…"), h("span", {}, "Enter the ID. Released on your word: an assignment is not public until published.")),
        h("button", { class: "dlg-b", onclick: go2(rejected) }, h("b", {}, "The request was rejected or refused…"), h("span", {}, "Nothing is left to wait for. Released on your word.")),
        h("button", { class: "dlg-b", onclick: go2(checkCve) }, h("b", {}, "Check the public CVE record"), h("span", {}, "Verifies against cve.org once the record is published (or rejected).")),
        h("button", { onclick: close, style: "margin-top:8px" }, "Cancel")));
      document.body.append(dlg);
    };
    const attest = async (a) => {
      const id = (prompt("Enter the CVE ID the CVE Numbering Authority assigned to this report (for example CVE-2026-12345).\n\nThis releases the seed on your word: the engine cannot verify an assignment until the record is published.", a.disclosure?.cve_id || "") || "").trim().toUpperCase();
      if (!id) return;
      try { const r = await rpc("disclosure_attest", { file_hash: a.file_hash, cve_id: id }); toast(`Released on your attestation of ${id}`); PAGES.seeding.mount(main); }
      catch (e) { toast(`Attest: ${e.message}`, true); }
    };
    const t = table(["File", "Kind", "Size", "TLP", "Retained", "Seeders", "Votes", "Hash", ""], "seedcols", (a) => [
      h("span", {}, a.file_name,
        a.disclosure?.held ? [span(" HELD · " + (a.disclosure.cve_id || "no CVE id yet"), "tag-private"), " ", h("button", { onclick: () => releaseDialog(a) }, "Release…")]
          : a.disclosure?.status === "in_progress" ? [span(` released · ${a.disclosure.outcome === "rejected" ? "rejected or refused · " : ""}${a.disclosure.match}`, "tag-ok"), " ", h("button", { onclick: () => checkCve(a) }, "Verify")] : null), span(a.kind), span(`${(a.size / 1e6).toFixed(2)} MB`), span(a.tlp, `tlp tlp-${a.tlp}`),
      span(a.retained ? "yes" : "no"), span(a.seeders ?? 0), span(JSON.stringify(a.votes ?? {})), span(a.file_hash.slice(0, 16)),
      a.disclosure?.held
        ? h("span", {}, span("held until a CVE is assigned, or the request is rejected or refused", "tag-private"))
        : h("span", {}, h("select", { onchange: (e) => act("seed", { file_hash: a.file_hash, list_mode: e.target.value }, "seeding") },
          h("option", {}, "seed as…"), h("option", {}, "off"), h("option", {}, "anon"), h("option", {}, "identified")), " ",
          h("button", { onclick: () => act("unseed", { file_hash: a.file_hash }, "unseeded") }, "unseed"))]);
    t.head.querySelector(".cols").style.gridTemplateColumns = "minmax(220px,2fr) 90px 90px 90px 70px 70px 120px 140px 230px";
    const cols = "minmax(220px,2fr) 90px 90px 90px 70px 70px 120px 140px 230px";
    t.vl.renderRow = ((o) => (a, i) => { const r = o(a, i); r.style.gridTemplateColumns = cols; return r; })(t.vl.renderRow);
    t.vl.emptyText = "Nothing to seed yet: an artifact appears when a job produces one.";
    main.replaceChildren(h("section", { class: "page" },
      h("div", { class: "pagehead" }, h("h2", {}, "Seeding"), h("p", {}, "Artifacts this device holds. Seeding always writes a SEED custody transaction; the phonebook beacon (listed) only for TLP:CLEAR and opt-in.")),
      h("div", { class: "note gap", style: "margin:6px 10px" }, "API GAP: the core has artifact(hash) but no list of artifacts; this page only finds artifacts that a job's progress names. A list query (e.g. artifacts(job_id?, retained?)) belongs on main."),
      t.head, t.body));
    const mem = Pos.attach("seeding", t.vl, (a) => a.file_hash);
    t.vl.setItems(arts); mem.restore();
  },
};

// ═══ Phonebook (the Alexandrian library) ════════════════════════════════════════════════════════════════════════════
PAGES.phonebook = {
  async mount(main) {
    const q = h("input", { type: "search", placeholder: "⌕ search the phonebook…" });
    const apiOnly = h("input", { type: "checkbox" }), dumpOnly = h("input", { type: "checkbox" });
    const count = span("", "count"), sched = span("", "count");
    const cols = "minmax(260px,2fr) 170px 60px 60px 90px 110px 90px 80px 60px";
    const t = table(["Name", "Domain", "API", "Dump", "Size GB", "Verified", "Status", "TLP", "Seen"], "pbcols", (e) => [
      span(e.name), span((e.domain_tags || []).join(" ")), span(e.api && Object.keys(e.api).length ? "yes" : "–"),
      span(e.dumps && e.dumps.length ? "yes" : "–"), span(e.size_gb ?? "–"), span(e.last_verified || "never"),
      span(e.verify_status || "–"), span(e.tlp || "CLEAR", `tlp tlp-${e.tlp || "CLEAR"}`), span(e.seen_count ?? "")],
      { emptyText: "No entries match.", onSelect: (i, e) => detail(e) });
    t.head.querySelector(".cols").style.gridTemplateColumns = cols;
    t.vl.renderRow = ((o) => (a, i) => { const r = o(a, i); r.style.gridTemplateColumns = cols; return r; })(t.vl.renderRow);
    const det = h("div", { class: "scrollbox" }, span("Select an entry.", "", "color:var(--mut)"));
    const detail = (e) => det.replaceChildren(h("dl", { class: "kv" }, Object.entries(e).flatMap(([k, v]) =>
      [h("dt", {}, k), h("dd", {}, typeof v === "object" ? JSON.stringify(v) : String(v))])),
      h("div", { style: "margin-top:8px;display:flex;gap:6px" },
        h("button", { onclick: () => act("phonebook_verify", { key: e.key }, "verify requested") }, "Verify now"),
        h("button", { onclick: () => act("vote", { target: e.key, value: "up" }, "voted") }, "▲ vote"),
        h("button", { onclick: () => { const r = prompt("Reason for a down vote (required):"); if (r) act("vote", { target: e.key, value: "down", reason: r }, "voted"); } }, "▼ vote")));
    const top = h("div", { class: "top" }, t.head, t.body), bottom = h("div", { class: "bottom" }, det), gutter = h("div", { class: "gutter" });
    dragSplit(gutter, top, bottom);
    main.replaceChildren(h("section", { class: "page" },
      h("div", { class: "filterbar" }, q, h("label", {}, apiOnly, " has API"), h("label", {}, dumpOnly, " has dump"),
        h("button", { onclick: () => act("phonebook_verify", { key: "all" }, "verifying all") }, "Verify all"), span("", "grow"), sched, count),
      h("div", { class: "split" }, top, gutter, bottom)));
    api("phonebook_schedule").then((x) => {                       // the daemon re-verifies the phonebook by itself (ptorrentd/phonebook_refresh.py)
      sched.textContent = x.enabled ? `auto-verify every ${Math.round(x.interval_seconds / 60)} min · ${x.due} due · last pass ${x.last_run ? fmtTs(x.last_run) : "not yet"}` : "auto-verify is off";
      sched.title = x.enabled ? `Every ${x.interval_seconds} s the daemon verifies up to ${x.batch} entries that were never verified or were last verified more than ${x.max_age_days} days ago (never-verified first, then the oldest). ${x.checked_total} checked since the daemon started.${x.last_error ? " Last error: " + x.last_error : ""}` : "Start ptorrentd without --phonebook-interval 0 to turn it on";
    }).catch(() => {});
    const run = async () => {
      const p = { q: q.value }; if (apiOnly.checked) p.api = true; if (dumpOnly.checked) p.dump = true;
      const rows = await rpc("phonebook_search", p).catch((e) => { toast(e.message, true); return []; });
      t.vl.setItems(rows); count.textContent = `${rows.length} entr${rows.length === 1 ? "y" : "ies"}`;
    };
    [q, apiOnly, dumpOnly].forEach((e) => e.addEventListener("input", run)); run();
  },
};

// ═══ Custody chain ═══════════════════════════════════════════════════════════════════════════════════════════════════
PAGES.custody = {
  async mount(main) {
    const [v, ce] = await Promise.all([rpc("chain_verify"), rpc("chain_export", { fmt: "native" })]);
    const txs = ce.blocks.flatMap((b) => b.transactions.map((t) => ({ ...t, block: b.index, bhash: b.hash })));
    const cols = "60px 150px 175px 120px 150px minmax(300px,1fr)";
    const t = table(["Block", "Type", "Time", "Actor", "Object", "Note"], "cc", (x) => [span(x.block), span(x.type),
      span(fmtTs(x.timestamp)), span(x.actor), span((x.object_hash || "").slice(0, 16)), span(x.note || "")], { emptyText: "Empty chain." });
    t.head.querySelector(".cols").style.gridTemplateColumns = cols;
    t.vl.renderRow = ((o) => (a, i) => { const r = o(a, i); r.style.gridTemplateColumns = cols; return r; })(t.vl.renderRow);
    const exp = (fmt) => rpc("chain_export", { fmt }).then((d) => download(`ptorrent_chain_${fmt}.json`, JSON.stringify(d, null, 2)))
      .catch((e) => toast(`${fmt}: ${e.message}`, true));
    main.replaceChildren(h("section", { class: "page" },
      h("div", { class: "pagehead" }, h("h2", {}, `Custody chain · height ${v.height} · ${v.valid ? "✓ valid" : "✗ INVALID"}`),
        h("p", {}, `tip ${v.tip_hash}`)),
      h("div", { class: "filterbar" }, span("Export:"), ["native", "case", "stix", "aff4"].map((f) => h("button", { onclick: () => exp(f) }, f)),
        span("", "grow"), span(`${txs.length} transactions`, "count")),
      t.head, t.body));
    t.vl.setItems(txs); UI.lists.custody = t.vl;
  },
};
function download(name, text) {
  const a = h("a", { href: URL.createObjectURL(new Blob([text], { type: "application/json" })), download: name });
  document.body.append(a); a.click(); a.remove();
}

// ── jurisdiction: where the seed sits, where it is going, and the road between (rules are data; see Settings ▸ Jurisdiction) ──────────────
const DEC = { allow: ["ALLOW", "tag-ok"], conditional: ["CONDITIONAL", "st-QUEUED"], hold: ["HOLD", "st-QUEUED"], refuse: ["REFUSE", "st-ERROR"] };
function decisionView(d) {
  if (!d) return h("div", { class: "note" }, "no decision");
  const [lab, cls] = DEC[d.decision] || [d.decision, ""]; const ctry = (c) => (c ? `${flagOf(c)} ${c}` : "unknown");
  return h("div", {}, h("div", {}, span(lab, cls), `  ${ctry(d.from)} → ${ctry(d.to)}`, d.classes?.length ? span(`  ${d.classes.join(", ")}`, "", "color:var(--mut)") : "", d.unreviewed ? span("  (rules not yet reviewed)", "", "color:var(--mut)") : ""),
    (d.reasons || []).map((x) => h("div", { class: "note", style: "margin:3px 0" }, span(`${x.side} · ${x.rule} · ${x.effect.toUpperCase()}${x.status === "reviewed" ? "" : " · unreviewed"}`, "mono"), " ", x.text || "", x.citation ? h("div", { style: "color:var(--mut)" }, x.citation) : null)),
    d.conditions?.length ? h("div", { class: "note" }, h("b", {}, "Conditions: "), d.conditions.join("; ")) : null,
    h("div", { class: "note", style: "color:var(--mut)" }, `rules pack ${d.pack_version}. A refusal cannot be overridden; a hold or condition needs a recorded acknowledgement. Not legal advice.`));
}
// the Security tab: "where can this go?"
function jurisdictionPanel(j) {
  const hash = (j.progress || {}).artifact; const box = h("div", {}, h("h3", {}, "Where can this go?"));
  if (!hash) { box.append(h("div", { class: "note" }, "No seed yet: once this job has produced a seed, check here where it may be sent.")); return box; }
  const sel = h("select", { "aria-label": "recipient country" }, h("option", { value: "" }, "— the recipient's country —"), countryList().map((c) => h("option", { value: c.code }, `${flagOf(c.code)}  ${c.name}`)));
  const out = h("div", {});
  const go = async () => { try { out.replaceChildren(decisionView(await rpc("jurisdiction_check", { file_hash: hash, to_country: sel.value }))); } catch (e) { out.textContent = e.message; } };
  sel.addEventListener("change", go); box.append(h("div", { class: "note" }, "Judged on both ends and the road between: where this machine is (Settings ▸ Jurisdiction) and where the recipient is."), sel, out); go();
  return box;
}

// ═══ Access requests ═════════════════════════════════════════════════════════════════════════════════════════════════
PAGES.requests = {
  async mount(main, dir = "incoming") {
    const rows = await rpc("requests", { direction: dir }).catch(() => []);
    const cols = "120px 100px 150px 150px 90px 120px minmax(200px,1fr)";
    const detail = h("div", { class: "scrollbox", style: "max-height:42vh" }, h("div", { class: "note" }, "Select a request to see its jurisdiction decision."));
    const showReq = (r) => {
      const d = r.jurisdiction; const acts = [];
      const act = (label, fn) => acts.push(h("button", { onclick: async () => { try { await fn(); this.mount(main, dir); } catch (e) { toast(e.message, true); } } }, label));
      if (dir === "incoming" && (r.state === "OPEN" || r.state === "CLARIFY")) {
        if (d && d.needs_ack) act("Acknowledge the jurisdiction decision…", async () => { const n = prompt((d.conditions?.length ? `Conditions: ${d.conditions.join("; ")}\nWrite “conditions met” and what you did.\n\n` : "") + "Your note for the record (it goes on the custody chain as a hash):"); if (n === null) return; await rpc("jurisdiction_ack", { request_id: r.id, note: n }); toast("acknowledged and recorded"); });
        if (!d || d.can_grant) act("Grant…", async () => { const sec = prompt("The key or secret to deliver to the requester (passed personally):"); if (!sec) return; await rpc("grant_access", { request_id: r.id, secret: sec }); toast("granted"); });
        act("Deny…", async () => { const why = prompt("Reason:"); if (why === null) return; await rpc("deny_access", { request_id: r.id, reason: why }); toast("denied"); });
      }
      detail.replaceChildren(h("div", {}, h("b", {}, `Request ${r.id}`), ` · ${r.state} · from ${r.requester_orcid} · recipient country ${r.requester_country ? flagOf(r.requester_country) + " " + r.requester_country : "not stated"}`),
        decisionView(d), h("div", { style: "display:flex;gap:8px;margin-top:8px;flex-wrap:wrap" }, acts));
    };
    const t = table(["Request", "State", "Target", "From", "Country", "Jurisdiction", "Message"], "rq", (r) => [span(r.id || r.request_id), span(r.state),
      span((r.target || "").slice(0, 16)), span(r.requester_orcid || r.owner_orcid || ""), span(r.requester_country ? `${flagOf(r.requester_country)} ${r.requester_country}` : "–"),
      span(r.jurisdiction ? (DEC[r.jurisdiction.decision] || [r.jurisdiction.decision])[0] : "–", r.jurisdiction ? (DEC[r.jurisdiction.decision] || [])[1] : ""), span(r.message || (r.thread && r.thread[0] ? r.thread[0].text : ""))],
      { emptyText: `No ${dir} requests.`, onSelect: (i, r) => showReq(r) });
    t.head.querySelector(".cols").style.gridTemplateColumns = cols;
    t.vl.renderRow = ((o) => (a, i) => { const r = o(a, i); r.style.gridTemplateColumns = cols; return r; })(t.vl.renderRow);
    main.replaceChildren(h("section", { class: "page" },
      h("div", { class: "pagehead" }, h("h2", {}, "Access requests"),
        h("p", {}, "request → clarify ↔ respond → grant / deny. A grant delivers its secret only to the caller over this live transport; the chain records sha256(secret).")),
      h("div", { class: "tabs" }, ["incoming", "outgoing"].map((d) => h("button", { class: d === dir ? "on" : "", onclick: () => this.mount(main, d) }, d))),
      t.head, t.body, detail));
    t.vl.setItems(rows);
  },
};

// ═══ Users & identity (to be designed together: this is the draft's starting point) ═════════════════════════════════
// Sign in with ORCID (the OAuth authorize request). ORCID sends the browser back to the REDIRECT address registered for the client, and a page's session token lives in sessionStorage,
// which belongs to one origin: if this page is on another origin than the redirect (http://localhost/... vs https://127.0.0.1/...), the return would arrive with no token and be refused.
// So first move to the redirect's origin carrying the token in the #fragment (the same way the token always arrives), where boot() continues the sign-in.
async function orcidSignIn(os) {
  try {
    const red = new URL(os.redirect_uri);
    if (red.origin !== location.origin) {
      const hosted = /\.github\.io$/.test(red.hostname);          // the registered redirect is on GitHub Pages: the app lives in its app/ folder
      const target = hosted ? red.origin + red.pathname.replace(/[^/]*$/, "") + "app/" : red.origin + red.pathname.replace(/\/?$/, "/");
      const daemon = location.origin + location.pathname.replace(/[^/]*$/, "");
      location.href = `${target}#token=${encodeURIComponent(Session.token || "")}&daemon=${encodeURIComponent(daemon)}&signin=1`;
      return;
    }
    location.href = (await api("orcid_begin", { method: "POST", json: {} })).authorize_url;
  } catch (e) { toast(`ORCID sign-in: ${e.message}`, true); }
}

// The copy on GitHub Pages has no daemon of its own: the researcher says where THEIR daemon is (and gives its session token) and everything else is the same app.
function connectScreen() {
  const addr = h("input", { type: "text", size: 44, value: Daemon.base, placeholder: "100.64.0.5:8801  or  https://my-machine.example.ts.net", "aria-label": "daemon address", autocomplete: "off" });
  const tok = h("input", { type: "password", size: 44, placeholder: "session token", "aria-label": "session token", autocomplete: "off" });
  const msg = h("div", { class: "note", style: "min-height:1.6em" });
  const say = (t, bad) => { msg.textContent = t; msg.classList.toggle("bad", !!bad); };
  const connect = async () => {
    let base; try { base = Daemon.normalize(addr.value); } catch (e) { return say(e.message, true); }
    say(Daemon.blockedAsMixed(base) ? "This page is https, so the browser refuses a plain http address that is not this machine. Trying anyway… (if it fails, give the daemon an https address: see below)" : "connecting…");
    try {
      const r = await fetch(base + "api/presence_api", { headers: { "X-PTorrent-Token": tok.value.trim() } });          // any cheap call that needs the token
      if (r.status === 401) return say("The daemon answered, but it does not accept that token.", true);
      if (!r.ok) return say(`The daemon answered HTTP ${r.status}.`, true);
      Daemon.set(base); try { sessionStorage.setItem("ptorrent.token", tok.value.trim()); } catch { /* the page asks again on reload */ }
      location.reload();
    } catch (e) { say(`Could not reach ${base}: is ptorrentd running there, and can this browser reach it? (${e.message})`, true); }
  };
  tok.addEventListener("keydown", (e) => { if (e.key === "Enter") connect(); });
  $("#main").replaceChildren(h("div", { class: "scrollbox" }, h("h2", {}, "Connect to your daemon"),
    h("p", {}, "This page is only the app. Your data and your daemon (ptorrentd) stay on your own computer. Say where it is:"),
    h("div", { class: "field" }, h("label", {}, "Daemon address"), addr), h("div", { class: "field" }, h("label", {}, "Session token"), tok),
    h("div", { style: "margin:6px 0" }, h("button", { onclick: connect }, "Connect")), msg,
    h("div", { class: "note gap" }, "The token is in ", span("~/.config/ptorrent/ptorrentd.token", "mono"), " on the machine running the daemon. It is kept in this tab only and forgotten when you close it."),
    h("div", { class: "note" }, "Your browser will probably ask whether this page may reach devices on your local network (or this computer). Allow it: that is how the page talks to your own daemon. If you dismissed the question, click the padlock or settings icon beside the address and allow “Local network access”, then press Connect again."),
    h("details", {}, h("summary", {}, "Which address?"), h("div", { class: "note" },
      "On the same computer: 127.0.0.1:8801. From another computer or a phone: the daemon's address on your Tailscale network (100.x.y.z:8801; Tailscale punches through any network, install it on both devices and sign in), " +
      "or a public ip:port. A page on https can only call plain http on the same machine; for any other device give the daemon an https address, for example by running ",
      span("tailscale serve --bg --https=443 http://127.0.0.1:8801", "mono"), " on the daemon's machine and using the https://….ts.net name it prints.")),
    h("p", { class: "note" }, "No daemon yet? ", h("a", { href: "../" }, "Install it from the PTorrent page"), ".")));
}

PAGES.friends = { mount(main) { return FriendsPage.mount(main, { onCounts: (c) => { People.unread = c.unread; People.incoming = c.incoming; renderSidebar(); } }); } };
PAGES.users = {
  async mount(main) {
    const oi = (await api("orcid_status").catch(() => null)) || { state: "NONE" };
    const os = (await api("orcid_settings").catch(() => null)) || {};
    const ready = !!(os.client_id && os.secret_set && os.redirect_uri);
    const signin = () => orcidSignIn(os);
    const id = Store.snap?.identity || {};
    const orcid = h("input", { placeholder: "0000-0002-1825-0097", value: id.orcid || "", size: 22 });
    const dev = h("div", {}, devicesCard(), totpCard());
    main.replaceChildren(h("section", { class: "page" }, h("div", { class: "scrollbox" },
      h("h2", {}, "Users & identity"),
      h("h3", {}, "Sign in with ORCID"),
      h("dl", { class: "kv" }, [["Status", oi.state === "VERIFIED" ? `VERIFIED by ORCID on ${oi.verified_at}` : "not signed in"], ["ORCID iD", oi.orcid], ["Name at ORCID", oi.name],
        ["Profile iD", oi.profile_orcid && (oi.state !== "VERIFIED" ? oi.profile_orcid : oi.matches_profile ? `${oi.profile_orcid} (matches)` : `${oi.profile_orcid}  DIFFERENT from the verified iD`)]]
        .flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v || "–")])),
      h("div", { style: "display:flex;gap:6px;margin:8px 0;flex-wrap:wrap" },
        h("button", { class: "orcid-btn", onclick: signin, disabled: ready ? null : "disabled" }, h("img", { src: "img/orcid-id.svg", alt: "ORCID iD" }), oi.state === "VERIFIED" ? "Sign in with ORCID again" : "Sign in with ORCID"),
        oi.state === "VERIFIED" ? h("button", { onclick: async () => { await api("orcid_forget", { method: "POST", json: {} }); PF.ident = null; toast("verified identity removed from this device"); paintMarks(); this.mount(main); } }, "Remove verified identity") : null),
      h("div", { class: "note gap" }, ready ? "You are sent to orcid.org to sign in and approve, then returned here. ORCID signs a token naming your iD; PTorrent checks that signature and that your record has a verified email. ORCID's access token is discarded." :
        "Not ready: Settings ▸ ORCID needs your own ORCID API client id, client secret and redirect address (free: orcid.org ▸ Developer tools)."),
      h("dl", { class: "kv" }, [["State", id.state], ["ORCID", id.orcid], ["Name", id.name], ["Verified at", id.verified_at], ["Method", id.method]]
        .flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v || "–")])),
      h("div", { style: "display:flex;gap:6px;margin:10px 0;flex-wrap:wrap" }, orcid,
        h("button", { onclick: () => act("identity_set", { orcid: orcid.value.trim() }, "ORCID set (ISO 7064 checked by the core)") }, "Set ORCID"),
        
        h("button", { onclick: () => act("identity_clear", {}, "identity cleared") }, "Clear")),
      h("div", { class: "note gap" }, "TO DISCUSS: who the users of this page are. Today the core has ONE identity per engine (ANONYMOUS → ORCID set → VERIFIED), " +
        "and the daemon has ONE session token for whoever opened the page. Open questions: several people on one daemon; roles " +
        "(owner, researcher, viewer); where the Android app's API keys (Anthropic, GitHub, NIST NVD, SMTP) live for a web user; " +
        "the core's identity_set / identity_verify (typed iD, public-record lookup) are CLAIMS; only the sign-in above proves control of the iD."),
      h("div", { class: "note" }, "Votes need a VERIFIED identity (no self-votes, a down vote needs a reason); access requests and grants are ORCID-attributed."),
      dev)));
  },
};


// The primary-machine checkbox on the Profile page: the one machine the account treats as home (the daemon host here). Stored with the device list.
async function primaryBox() {
  let st; try { st = await api("devices_api"); } catch { return null; }
  const host = st.devices.find((x) => x.id === "host"); if (!host) return null;
  const box = h("input", { type: "checkbox", checked: st.primary === "host" ? "" : null, "aria-label": "primary machine" });
  const other = st.primary && st.primary !== "host" ? st.devices.find((x) => x.id === st.primary) : null;
  box.addEventListener("change", async () => {
    try { await api("devices_api", { method: "POST", json: { action: "primary", id: box.checked ? "host" : "" } }); toast(box.checked ? `${host.name} is now your primary machine` : "no primary machine selected"); }
    catch (e) { box.checked = !box.checked; toast(e.message, true); }
  });
  return h("div", { class: "pf-row", style: "margin:10px 0" }, h("label", {}, box, ` This machine (${host.name}) is my primary machine`),
    h("div", { class: "note" }, other ? `Currently the primary machine is “${other.name}”; ticking this makes this machine primary instead.` : "The primary machine is the one that holds your files and runs the daemon your other devices talk to. One per account."));
}

// Read the QR code in a picture file (a photo that came by a messenger, a screenshot, a file copied over): in this browser, nothing is uploaded.
async function readQrFromFile(file) {
  if (!window.jsQR) throw new Error("the QR reader did not load");
  const bmp = await createImageBitmap(file);
  for (const maxSide of [Math.max(bmp.width, bmp.height), 1400, 900, 600]) {
    const k = Math.min(1, maxSide / Math.max(bmp.width, bmp.height)), w = Math.max(1, Math.round(bmp.width * k)), h2 = Math.max(1, Math.round(bmp.height * k));
    const cv = document.createElement("canvas"); cv.width = w; cv.height = h2;
    const cx = cv.getContext("2d", { willReadFrequently: true }); cx.drawImage(bmp, 0, 0, w, h2);
    const r = window.jsQR(cx.getImageData(0, 0, w, h2).data, w, h2, { inversionAttempts: "attemptBoth" });
    if (r && r.data) return r.data;
  }
  throw new Error("no QR code found in that picture: try a sharper or larger one");
}
// A picture of an invite QR -> go to the invite link it holds (that opens the join screen).
function pictureJoinButton() {
  const pick = h("input", { type: "file", accept: "image/*", hidden: "" }), msg = h("span", { class: "note", style: "margin-left:8px" });
  pick.addEventListener("change", async () => {
    try { const t = await readQrFromFile(pick.files[0]); if (!/^https?:\/\/[^\s]+#enroll=/.test(t)) throw new Error("that QR code is not a PTorrent invite"); location.href = t; }
    catch (e) { msg.textContent = e.message; }
    pick.value = "";
  });
  return h("div", { style: "margin:10px 0" }, pick, h("button", { onclick: () => pick.click() }, "Join with a picture of a QR code…"), msg);
}

// ── Six-digit authenticator codes (Google Authenticator and the like): PTorrent shows a QR to add, a new device must then give the current six digits ──
function totpCard() {
  const box = h("div", {}), body = h("div", {});
  const call = async (json) => { try { return await api("totp_api", { method: "POST", json }); } catch (e) { toast(e.message, true); return null; } };
  const draw = async () => {
    let st; try { st = await api("totp_api"); } catch (e) { body.textContent = e.message; return; }
    if (st.enabled) {
      const code = h("input", { type: "text", size: 14, placeholder: "6 digits or recovery code", autocomplete: "off", "aria-label": "code to turn off" });
      return body.replaceChildren(h("div", {}, span("ON", "tag-ok"), ` A new device must give the six-digit code. ${st.recovery_left} recovery codes left.`),
        h("div", { style: "display:flex;gap:6px;margin:8px 0;flex-wrap:wrap" }, code,
          h("button", { onclick: async () => { if (await call({ action: "disable", code: code.value.trim() })) { toast("authenticator turned off"); draw(); } } }, "Turn off")));
    }
    if (st.pending) { /* an unfinished setup: start again */ }
    body.replaceChildren(h("div", { class: "note" }, "Not set up. Turn it on and a new device must also give the current six digits from your authenticator app."),
      h("button", { onclick: async () => {
        const r = await call({ action: "begin" }); if (!r) return;
        const code = h("input", { type: "text", size: 8, maxlength: 7, inputmode: "numeric", placeholder: "123456", autocomplete: "one-time-code", "aria-label": "six digits" });
        const img = h("img", { src: r.png, alt: "QR code to add to your authenticator", style: "width:260px;height:260px;background:#fff;padding:6px;border-radius:6px;display:block" });
        body.replaceChildren(h("b", {}, "1. Add it to your authenticator"), h("div", { class: "note" }, "In Google Authenticator: + ▸ Scan a QR code. Or type this key by hand:"),
          img, h("div", { class: "mono", style: "word-break:break-all;margin:6px 0" }, r.secret),
          h("b", {}, "2. Type the six digits it shows now"), h("div", { style: "display:flex;gap:6px;margin:6px 0;flex-wrap:wrap" }, code,
            h("button", { onclick: async () => {
              const c = await call({ action: "confirm", code: code.value.trim() }); if (!c) return;
              body.replaceChildren(span("ON", "tag-ok"), h("b", {}, " Saved. Keep these recovery codes somewhere safe: each works once if you lose the phone. They are not shown again."),
                h("pre", { class: "mono", style: "user-select:all" }, c.recovery_codes.join("\n")), h("button", { onclick: draw }, "I saved them"));
            } }, "Turn on")));
      } }, "Set up an authenticator…"));
  };
  box.append(h("h3", {}, "Six-digit code (2FA)"), body); draw(); return box;
}

// ── Devices: one account, many devices; each has its own long-lived credential and its own QR code; a trusted device approves a new one ──────────
function devicesCard() {
  const box = h("div", {}), list = h("div", {}), qrbox = h("div", {});
  const adv = h("input", { type: "text", size: 46, placeholder: "https://<address>/PTorrent/", "aria-label": "advertised address" });
  const net = h("div", { class: "note" }), hint = h("input", { type: "text", size: 20, placeholder: "name for the new device", "aria-label": "device name" });
  let timer = null, state = null;
  const post = async (json) => { try { return await api("devices_api", { method: "POST", json }); } catch (e) { toast(e.message, true); return null; } };
  const when = (t) => t ? t.replace("T", " ").replace("Z", " UTC") : "–";
  const draw = () => {
    if (!state) return;
    const byId = Object.fromEntries(state.devices.map((d) => [d.id, d.name]));
    list.replaceChildren(h("dl", { class: "kv" }, [["Daemon id", state.daemon_id], ["You are", byId[state.you] || state.you]].flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])),
      ...state.devices.map((d) => h("div", { class: "dlg-b", style: `border:1px solid var(--line);border-radius:6px;margin:6px 0;padding:8px;${d.status === "pending" ? "background:color-mix(in srgb,var(--warn) 22%,transparent)" : d.status === "revoked" ? "opacity:.55" : ""}` },
        h("b", {}, d.name), ` · ${d.kind} · `, span(d.status.toUpperCase(), d.status === "active" ? "tag-ok" : d.status === "pending" ? "st-QUEUED" : "st-ERROR"),
        d.id === state.you ? " · this device" : "", d.id === state.primary ? span(" ★ PRIMARY", "tag-ok") : "",
        h("div", { class: "note" }, `introduced by ${byId[d.introduced_by] || d.introduced_by || "–"}${d.approved_by ? ", approved by " + (byId[d.approved_by] || d.approved_by) : ""} · requested ${when(d.created)}${d.last_ip ? " from " + d.last_ip : ""} · last seen ${when(d.last_seen)}`),
        h("div", { style: "display:flex;gap:6px;margin-top:4px;flex-wrap:wrap" },
          d.status === "pending" ? h("button", { onclick: async () => { if (await post({ action: "approve", id: d.id })) load(); } }, "Approve") : null,
          d.status === "pending" ? h("button", { onclick: async () => { if (await post({ action: "deny", id: d.id })) load(); } }, "Deny") : null,
          d.status === "active" && d.id !== "host" ? h("button", { onclick: async () => { if (confirm(`Revoke “${d.name}”? Its credential stops working at once.`) && await post({ action: "revoke", id: d.id })) load(); } }, "Revoke") : null,
          d.status !== "revoked" ? h("button", { onclick: async () => { const n = prompt("Device name", d.name); if (n && await post({ action: "rename", id: d.id, name: n })) load(); } }, "Rename") : null,
          d.status === "active" && d.id !== state.primary ? h("button", { onclick: async () => { if (await post({ action: "primary", id: d.id })) load(); } }, "Make primary") : null,
          d.status === "active" ? h("button", { onclick: () => invite(d.id) }, "QR from this device…") : null))));
    if (document.activeElement !== adv) adv.value = state.advertise || adv.value;
  };
  const load = async () => { try { state = await api("devices_api"); draw(); } catch (e) { list.textContent = e.message; } };
  const invite = async () => {
    const r = await post({ action: "invite", base: adv.value.trim() || (location.origin + location.pathname), name: hint.value.trim() });
    if (!r) return;
    const left = h("span", {}), t0 = Date.now();
    const tick = () => { const s = Math.max(0, r.expires_in - Math.round((Date.now() - t0) / 1000)); left.textContent = s ? `valid ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}, once` : "EXPIRED: make a new one"; if (!s) clearInterval(tk); };
    const tk = setInterval(tick, 1000); tick();
    const img = h("img", { src: r.png, alt: "QR code", style: "width:280px;height:280px;background:#fff;padding:8px;border-radius:6px;display:block" });   // the QR with the Ptolemy mark in the middle; it can also be saved as a picture and sent
    qrbox.replaceChildren(h("div", { class: "dlg", style: "width:auto;max-width:360px;margin:8px 0" }, h("b", {}, "Scan this on the new device"), img,
      h("div", { class: "note", style: "word-break:break-all" }, r.url), left,
      h("div", { style: "display:flex;gap:6px;flex-wrap:wrap" }, h("a", { href: r.png, download: "ptorrent-invite-qr.png" }, h("button", {}, "Save as a picture")), h("button", { onclick: () => { clearInterval(tk); qrbox.replaceChildren(); } }, "Close")),
      h("div", { class: "note" }, "A picture of this code can be sent by a messenger and read on a computer with no camera (Join with a picture, or python -m ptorrentd.enroll --image). It works once, for ten minutes.")));
  };
  const detect = async () => {
    try { const n = await api("network_status", { method: "POST", json: { detect: true } });
      net.replaceChildren(`LAN ${n.lan || "–"} · public ${n.public || "–"} `, ...n.suggestions.map((u) => h("button", { onclick: () => { adv.value = u; } }, `use ${u}`))); }
    catch (e) { toast(e.message, true); }
  };
  box.append(h("h3", {}, "Devices (one account, many devices)"),
    h("div", { class: "note gap" }, "Each device has its own long-lived credential and its own QR code. A new device scans a QR from a trusted device, then a trusted device approves it here. " +
      "The daemon keeps only a hash of each credential. Revoking one device leaves the others alone. The QR holds a one-time code (ten minutes), never a password."),
    h("div", { class: "field" }, h("label", {}, "Address devices use"), adv,
      h("button", { onclick: async () => { const r = await post({ action: "advertise", url: adv.value.trim() }); if (r) { toast("address saved"); load(); } } }, "Save"),
      h("button", { onclick: detect, title: "Asks one public what-is-my-address service, only when you press this" }, "Find my addresses")), net,
    h("div", { style: "display:flex;gap:6px;margin:8px 0;flex-wrap:wrap" }, hint, h("button", { onclick: () => invite() }, "New device QR")), qrbox, list);
  load(); timer = setInterval(() => { if (!box.isConnected || UI.page !== "users") return clearInterval(timer); load(); }, 5000);
  return box;
}

// "verified" means ORCID itself confirmed this iD to the daemon at sign-in (Users & identity); a typed iD is only a claim.
function orcidLine(typed) {
  const i = PF.ident;
  if (i && i.state === "VERIFIED") {
    if (!typed || i.matches_profile) return h("span", {}, i.orcid, " ", span("✓ verified by ORCID " + i.verified_at.slice(0, 10), "tag-ok"));
    return h("span", {}, typed, " ", span(`not verified: ORCID confirmed ${i.orcid}, a different iD`, "tag-private"));
  }
  return typed ? h("span", {}, typed, " ", span("typed, not verified", "tag-private")) : "";
}

// ═══ Create / edit .ptorrent (Cody 2026-11-29): create.html inside the app window, so the menu bar and sidebar stay around it ═══
// File ▸ New and File ▸ Open land here. The editor is one self-contained page (it also works alone, e.g. on a phone); inside this window it hides its own
// "back" link because this window's menu is above it. Same origin and same tab: it finds the session token in sessionStorage and talks to api/library_*.
const EDIT = { frame: null };
const editSrc = (mode) => {
  const q = new URLSearchParams({ framed: "1", theme: localTheme() === "red-blue" ? "dark" : localTheme() });
  if (mode === "new") q.set("new", "1"); else if (mode === "library") q.set("library", "1");
  else if (mode?.startsWith("open:")) q.set("open", mode.slice(5)); else if (mode?.startsWith("job:")) q.set("job", mode.slice(4));
  return `create.html?${q}`;
};
PAGES.edit = {
  mount(main) {
    const mode = UI.filter && UI.filter !== "all" ? UI.filter : "";
    EDIT.frame = h("iframe", { src: editSrc(mode), title: "Create / edit .ptorrent", style: "flex:1;width:100%;min-height:0;border:0;background:var(--bg)" });
    main.replaceChildren(EDIT.frame);
    if (mode) { UI.filter = "all"; history.replaceState(null, "", "#edit"); }       // a reload must not repeat "new" and clear the draft
  },
};
function openEditor(mode) {
  const live = UI.page === "edit" && EDIT.frame && EDIT.frame.isConnected && EDIT.frame.contentWindow;
  if (live && mode === "library" && typeof EDIT.frame.contentWindow.openLibrary === "function") return EDIT.frame.contentWindow.openLibrary();
  if (live && mode === "new" && typeof EDIT.frame.contentWindow.startOver === "function") return EDIT.frame.contentWindow.startOver();     // asks before clearing
  go("edit", mode);
}

// ═══ Profile (Cody 2026-11-28): lives on THIS device, shown to peers while this node is online and seeding ═══════════
// No account and no login: ptorrentd keeps one profile file (and an avatar) beside the engine. Each field has a "share"
// switch; /api/profile_public returns only the shared fields, which is what a seeding node will serve to peers.
const PF = { doc: null, avatarUrl: null, editing: false, ident: null };
const initials = (n) => (n || "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "?";
function paintAvatar(el) {
  el.replaceChildren(PF.avatarUrl ? h("img", { src: PF.avatarUrl, alt: "" }) : initials(PF.doc?.name));
}
async function loadProfile() {
  try { PF.doc = await api("profile"); } catch (e) { PF.doc = null; return; }
  PF.ident = await api("orcid_status").catch(() => null);
  if (PF.avatarUrl) { URL.revokeObjectURL(PF.avatarUrl); PF.avatarUrl = null; }
  if (PF.doc.avatar) { try { PF.avatarUrl = URL.createObjectURL(await api("avatar", { blob: true })); } catch {} }
  paintAvatar($("#avatar-top")); $("#um-name").textContent = [flagOf(PF.doc.country), PF.doc.name || "Your profile"].filter(Boolean).join(" ");
}
// shrink + centre-crop to a 256 px square in the browser: the upload is small, and re-encoding drops any metadata
function squareImage(file) {
  return new Promise((resolve, reject) => {
    const img = new Image(), url = URL.createObjectURL(file);
    img.onload = () => {
      const s = Math.min(img.naturalWidth, img.naturalHeight), c = document.createElement("canvas");
      c.width = c.height = 256; c.getContext("2d").drawImage(img, (img.naturalWidth - s) / 2, (img.naturalHeight - s) / 2, s, s, 0, 0, 256, 256);
      URL.revokeObjectURL(url); c.toBlob((b) => (b ? resolve(b) : reject(new Error("could not encode the image"))), "image/png");
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("that file is not an image the browser can read")); };
    img.src = url;
  });
}
const lines = (t) => t.split(/\n|,/).map((x) => x.trim()).filter(Boolean);
PAGES.profile = {
  async mount(main) {
    if (!PF.doc) await loadProfile();
    const d = PF.doc;
    const es = await api("email_api").catch(() => null);                       // which of my emails carry the blue check
    const soon = () => { let n = 0; const t = setInterval(() => { if (UI.page !== "profile" || PF.editing || ++n > 36) return clearInterval(t); PAGES.profile.mount(main); }, 5000); };    // watch for the link being opened
    if (!d) return main.replaceChildren(h("section", { class: "page" }, h("div", { class: "scrollbox" }, h("h2", {}, "Profile"),
      h("div", { class: "note" }, "The daemon did not answer (offline or no token). Reload from the link ptorrentd printed."))));
    const av = h("span", { class: "avatar big" }); paintAvatar(av);
    if (!PF.editing) {
      const priv = (k) => (d.public[k] ? null : span("not shared", "tag-private"));
      const row = (k, label, val) => [h("dt", {}, label, priv(k)), h("dd", {}, val || "–")];
      main.replaceChildren(h("section", { class: "page" }, h("div", { class: "scrollbox" },
        h("div", { class: "profile-head" }, av, h("div", {}, h("h2", {}, d.name || "No name yet"),
          h("div", { class: "sub" }, [d.institution, d.country && `${flagOf(d.country)} ${countryName(d.country)}`, d.orcid && `ORCID ${d.orcid}`].filter(Boolean).join(" · ") || "Your profile stays on this device."),
          h("div", { style: "margin-top:8px" }, h("button", { onclick: () => { PF.editing = true; this.mount(main); } }, "Edit profile")))),
        h("dl", { class: "kv pf-view" },
          row("discipline", "Discipline(s)", d.discipline.length ? h("span", { class: "chips" }, d.discipline.map((x) => span(x))) : ""),
          row("institution", "Institution", d.institution), row("country", "Country", d.country ? `${flagOf(d.country)} ${countryName(d.country)}` : ""), row("orcid", "ORCID", orcidLine(d.orcid)),
          row("emails", "Email(s)", emailMarks(d.emails, es, { onChange: soon })), row("school_emails", "School / institute mailbox(es)", emailMarks(d.school_emails, es, { onChange: soon })), row("phones", "Phone number(s)", d.phones.join(", ")),
          row("social", "Social / links", d.social.length ? h("span", {}, d.social.map((u) => h("div", {}, h("a", { href: u, target: "_blank", rel: "noopener noreferrer" }, u)))) : ""),
          row("bio", "About", d.bio)),                                  // h() flattens its children: no .flat() here (it threw on a DOM element)
        h("div", { class: "note", style: "margin-top:6px" }, h("span", { class: "vcheck" }, "✔"), " = you confirmed the address by opening a one-time link sent to it. It can also be checked against the public emails on your ORCID record. ",
          es?.orcid_verified && es.emails.some((r) => r.verified) ? h("button", { onclick: async () => { try { await api("email_api", { method: "POST", json: { action: "recheck" } }); toast("checked against your ORCID record"); this.mount(main); } catch (e) { toast(e.message, true); } } }, "Check against my ORCID record")
            : span(es?.orcid_verified ? "" : "Sign in with ORCID (Users & identity) to cross-check.")),
        await primaryBox(),
        h("div", { class: "note gap" }, "This profile is stored only on this device (", span("~/.ptorrent/profile.settings", "mono"), " and the picture beside it (",span("~/.ptorrent/avatar.*", "mono"),")", "). Peers see the shared fields while this node is online and seeding; there is no account and no password. Public preview: ",
          h("a", { href: "#", onclick: async (e) => { e.preventDefault(); toast(JSON.stringify(await api("profile_public"))); } }, "what peers see")),
        h("div", { class: "note" }, d.updated ? `Last saved ${d.updated}` : "Not saved yet."))));
      return;
    }
    const f = {
      name: h("input", { type: "text", value: d.name, maxlength: 200 }), institution: h("input", { type: "text", value: d.institution, maxlength: 200 }),
      discipline: h("textarea", { rows: 2, placeholder: "one per line, or comma separated" }, d.discipline.join("\n")),
      country: (() => { const s = h("select", {}, h("option", { value: "" }, "— not set —"), countryList().map((c) => h("option", { value: c.code }, `${flagOf(c.code)}  ${c.name}`))); s.value = d.country || ""; return s; })(),
      orcid: h("input", { type: "text", value: d.orcid, placeholder: "0000-0002-1825-0097", size: 22 }),
      emails: h("textarea", { rows: 2, placeholder: "one per line (required: at least one)" }, d.emails.join("\n")),
      school_emails: h("textarea", { rows: 2, placeholder: "optional, one per line" }, d.school_emails.join("\n")),
      phones: h("textarea", { rows: 2, placeholder: "optional, one per line, e.g. +49 30 1234567" }, d.phones.join("\n")),
      social: h("textarea", { rows: 3, placeholder: "https://github.com/you  (one link per line)" }, d.social.join("\n")),
      bio: h("textarea", { rows: 4, maxlength: 1000 }, d.bio),
    };
    const share = {}; const row = (k, label) => h("div", { class: "pf-row" }, h("label", {}, label), f[k],
      h("label", { class: "share" }, share[k] = h("input", { type: "checkbox", checked: d.public[k] ? "" : null }), " share"));
    const intro = h("input", { type: "checkbox", checked: d.introduce === false ? null : "" });
    const pick = h("input", { type: "file", accept: "image/*", hidden: "" });
    let newImage = null;
    pick.addEventListener("change", async () => {
      try { newImage = await squareImage(pick.files[0]); if (PF.avatarUrl) URL.revokeObjectURL(PF.avatarUrl); PF.avatarUrl = URL.createObjectURL(newImage); paintAvatar(av); }
      catch (e) { toast(e.message, true); }
    });
    const collect = () => ({ name: f.name.value, institution: f.institution.value, country: f.country.value, discipline: lines(f.discipline.value), orcid: f.orcid.value.trim(),
      emails: lines(f.emails.value), school_emails: lines(f.school_emails.value), phones: lines(f.phones.value), introduce: intro.checked, social: lines(f.social.value), bio: f.bio.value,
      public: Object.fromEntries(Object.keys(share).map((k) => [k, share[k].checked])) });
    const save = async () => {
      try {
        PF.doc = await api("profile", { method: "POST", json: collect() });
        if (newImage) await api("avatar", { method: "POST", raw: newImage });
        PF.editing = false; await loadProfile(); toast("profile saved on this device"); this.mount(main);
      } catch (e) { toast(`profile: ${e.message}`, true); }
    };
    main.replaceChildren(h("section", { class: "page" }, h("div", { class: "scrollbox" },
      h("h2", {}, "Edit profile"),
      h("div", { class: "profile-head" }, av, h("div", {}, pick, h("button", { onclick: () => pick.click() }, "Upload image…"),
        h("div", { class: "note" }, "Shown as a circle. The page crops it to a centred 256 px square before it is saved."))),
      row("name", "Name"), row("discipline", "Discipline(s)"), row("institution", "Institution"), row("country", "Country (the rules of your country apply to cybersecurity seeds)"), row("orcid", "ORCID"),
      row("emails", "Email(s) — required"), row("school_emails", "School / institute mailbox"), row("phones", "Phone number"), row("social", "Social media / links"), row("bio", "About"),
      h("div", { class: "note" }, "Email is the only required field. Emails, school mailboxes and phone numbers are contact details: they are never shown to the public, only to a researcher with a verified ORCID, and only if you tick “share”. They start unshared."),
      h("div", { class: "pf-row" }, h("label", {}, "Introductions"), h("label", { class: "share", style: "grid-column:2/-1" }, intro, " when I download a seed from another researcher (or one of mine is downloaded), introduce us to each other by email")),
      await primaryBox(),
      h("div", { class: "note" }, "“share” = peers may see this field while you are online and seeding. Contact details start unshared."),
      h("div", { style: "display:flex;gap:8px;margin:12px 0" },
        h("button", { onclick: save }, "Save / update current profile"),
        h("button", { onclick: async () => { PF.editing = false; await loadProfile(); this.mount(main); } }, "Cancel")))));
  },
};

// ═══ Settings (curses Settings ▸ Preferences + the Android Settings screen) ═══════════════════════════════════════
PAGES.help = { mount(main) { main.replaceChildren(helpPage(h, go)); }, refresh() {} };
PAGES.settings = {
  async mount(main) {
    const cfg = await rpc("config").catch(() => ({}));
    const ta = h("textarea", { style: "width:100%;min-height:180px" }, JSON.stringify(cfg, null, 2));
    const os = (await api("orcid_settings").catch(() => null)) || {};
    const oc = { id: h("input", { type: "text", value: os.client_id || "", placeholder: "APP-XXXXXXXXXXXXXXXX", size: 26, autocomplete: "off" }),
      secret: h("input", { type: "password", value: "", placeholder: os.secret_set ? "set (leave blank to keep)" : "client secret", size: 40, autocomplete: "new-password" }),
      red: h("input", { type: "text", value: os.redirect_uri || "", placeholder: "https://127.0.0.1/PTorrent", size: 40, autocomplete: "off" }) };
    const saveOrcid = async () => {
      try {
        await api("orcid_settings", { method: "POST", json: { client_id: oc.id.value.trim(), client_secret: oc.secret.value.trim(), redirect_uri: oc.red.value.trim() } });
        oc.secret.value = ""; toast("ORCID settings saved on this device"); this.mount(main);
      } catch (e) { toast(`ORCID settings: ${e.message}`, true); }
    };
    const wm = (await api("wikimedia_login").catch(() => null)) || { explanation: {}, method: "oauth2" };
    const wmx = wm.explanation || {};
    const wf = { on: h("input", { type: "checkbox", id: "wmon" }), method: h("select", { "aria-label": "login method" }, h("option", { value: "oauth2" }, "OAuth 2 (recommended)"), h("option", { value: "bot_password" }, "Bot password (only if OAuth is not possible)")),
      proj: h("input", { type: "text", value: wm.project || "en.wikipedia.org", size: 24, autocomplete: "off", "aria-label": "applicable project" }),
      cid: h("input", { type: "text", value: wm.client_id || "", placeholder: "client id", size: 40, autocomplete: "off" }),
      sec: h("input", { type: "password", value: "", placeholder: wm.secret_set ? "set (leave blank to keep)" : "client secret", size: 40, autocomplete: "new-password" }),
      bu: h("input", { type: "text", value: wm.bot_user || "", placeholder: "Name@botname", size: 30, autocomplete: "off" }),
      bp: h("input", { type: "password", value: "", placeholder: wm.bot_password_set ? "set (leave blank to keep)" : "bot password", size: 40, autocomplete: "new-password" }) };
    wf.on.checked = wm.enabled === true; wf.method.value = wm.method || "oauth2";
    const saveWm = async () => {
      try {
        await api("wikimedia_login", { method: "POST", json: { enabled: wf.on.checked, method: wf.method.value, project: wf.proj.value.trim(), client_id: wf.cid.value.trim(), client_secret: wf.sec.value.trim(), bot_user: wf.bu.value.trim(), bot_password: wf.bp.value.trim() } });
        toast(wf.on.checked ? "Wikimedia login saved and ON: Wikipedia downloads sign in" : "Wikimedia login saved (off)"); this.mount(main);
      } catch (e) { toast(`Wikimedia login: ${e.message}`, true); }
    };
    const testWm = async () => { try { const r = await api("wikimedia_login_test", { method: "POST", json: {} }); toast(r.ok ? `Wikimedia: ${r.note}` : `Wikimedia: ${r.error}`, !r.ok); } catch (e) { toast(`Wikimedia login: ${e.message}`, true); } };
    const forgetWm = async () => { try { await api("wikimedia_login", { method: "DELETE" }); toast("Wikimedia login forgotten"); this.mount(main); } catch (e) { toast(e.message, true); } };
    const dl = (await api("downloads_status").catch(() => null)) || {};
    const fd = { pt: h("input", { type: "text", value: dl.default || "", size: 60, "aria-label": ".ptorrent folder" }),
      seeds: h("input", { type: "text", value: dl.seeds || "", size: 60, "aria-label": "seeds folder" }), mk: h("input", { type: "checkbox" }) };
    const saveFolders = async () => {
      try {
        const create = fd.mk.checked;
        if (fd.pt.value.trim() !== dl.default) await api("downloads_status", { method: "POST", json: { default: fd.pt.value.trim(), create } });
        if (fd.seeds.value.trim() !== dl.seeds) await api("downloads_status", { method: "POST", json: { seeds: fd.seeds.value.trim(), create } });
        toast("folders saved on this device's engine"); await DL.load(); this.mount(main);
      } catch (e) { toast(`folders: ${e.message}`, true); }
    };
    const jr = (await rpc("jurisdiction_rules").catch(() => null)) || { active: {}, history: [], node_country: "" };
    const loc = h("select", { "aria-label": "this machine is located in" }, h("option", { value: "" }, "— unknown (restricted seeds are held for review) —"), countryList().map((c) => h("option", { value: c.code }, `${flagOf(c.code)}  ${c.name}`)));
    loc.value = jr.node_country || "";
    loc.addEventListener("change", async () => { try { await rpc("config_set", { patch: { "node.country": loc.value } }); toast(loc.value ? `this machine is in ${loc.value}` : "location cleared"); } catch (e) { toast(e.message, true); } });
    const packBox = h("textarea", { rows: 5, placeholder: "paste a jurisdiction rules pack (JSON) here, or choose a file", style: "width:100%", class: "mono" });
    const packFile = h("input", { type: "file", accept: ".json,application/json", hidden: "" });
    packFile.addEventListener("change", async () => { if (packFile.files[0]) packBox.value = await packFile.files[0].text(); });
    const importPack = async () => { try { const r = await rpc("jurisdiction_import", { pack: JSON.parse(packBox.value), activate: true }); toast(`pack ${r.version} imported and active: ${r.rules} rules, ${r.reviewed_rules} reviewed`); this.mount(main); } catch (e) { toast(e.message, true); } };
    const presenceBlock = await presenceSettings();
    const stg = (await api("settings_file").catch(() => null)) || {};
    const auto = h("input", { type: "checkbox", id: "autoseed" }); auto.checked = stg.auto_seed === true;
    auto.addEventListener("change", async () => {
      try { await api("settings_file", { method: "POST", json: { auto_seed: auto.checked } }); toast(auto.checked ? "auto-seed on: a job that finishes starts SEEDING" : "manual seed: use right-click ▸ Seed on a finished job"); }
      catch (e) { auto.checked = !auto.checked; toast(`seeding setting: ${e.message}`, true); }
    });
    const seedBlock = h("div", {}, h("h3", {}, "Seeding"),
      h("div", { class: "field" }, h("label", { for: "autoseed" }, "Auto-seed"), auto, h("span", { class: "note", style: "margin-left:8px" }, "Seed finished jobs automatically (checked) or by hand (unchecked)")),
      h("div", { class: "note" }, "A finished job that is being seeded shows SEEDING; unchecked, right-click a DONE job ▸ Seed (and ▸ Stop seeding to return it to DONE). Seeding is unlisted unless you list it on the Seeding page. " +
        "A file marked TLP:RED, held for responsible disclosure, or needing a verified identity is refused: the job stays DONE and says why."));
    const theme = h("select", { onchange: (e) => setTheme(e.target.value) }, THEMES.map(([k, label]) => h("option", { value: k, selected: localTheme() === k ? "" : null }, label)));
    main.replaceChildren(h("section", { class: "page" }, h("div", { class: "scrollbox" },
      h("h2", {}, "Settings"),
      h("h3", {}, "Display"), h("div", { class: "field" }, h("label", {}, "Theme"), theme),
      h("div", { class: "note" }, "Kept in ~/.ptorrent/ptorrent.settings. A copy of the defaults, ptorrent.settings.default, sits beside it: if the settings file is deleted or damaged it is restored from the default (a damaged one is kept aside, never thrown away). ",
        h("button", { onclick: async () => { try { const s = await api("settings_file", { method: "POST", json: { reset: true } }); paintTheme(s.theme); toast("settings reset to the defaults"); this.mount(main); } catch (e) { toast(e.message, true); } } }, "Reset to defaults")),
      presenceBlock, seedBlock,
      h("h3", {}, "Google (verify your email)"),
      await googleSettings(),
      h("h3", {}, "ORCID (your own ORCID API client)"),
      h("div", { class: "field" }, h("label", {}, "Client id"), oc.id),
      h("div", { class: "field" }, h("label", {}, "Client secret"), oc.secret),
      h("div", { class: "field" }, h("label", {}, "Redirect address"), oc.red),
      h("div", { style: "margin:6px 0" }, h("button", { onclick: saveOrcid }, "Save ORCID settings"),
        os.source && os.source !== "none" ? h("span", { class: "note", style: "margin-left:8px" }, `values come from: ${os.source}; the secret is never shown again`) : null),
      h("div", { class: "note gap" }, "Register a free Public API client at orcid.org ▸ Developer tools, with the redirect address typed exactly as above. " +
        "The secret is stored only on this device (mode 600, beside the profile), never shown again, never sent to peers, never written to the custody chain. Your iD is the ORCID field of your Profile; sign in under Users & identity."),
      h("h3", {}, "Wikimedia login (a higher rate limit for Wikipedia downloads)"),
      h("div", { class: "note" }, wmx.why || "", " ", wmx.scope || ""),
      h("div", { class: "note gap" }, wmx.which || ""), h("div", { class: "note gap" }, wmx.account || ""),
      h("div", { class: "field" }, h("label", { for: "wmon" }, "Sign in to Wikipedia"), wf.on, h("span", { class: "note", style: "margin-left:8px" }, "Off by default. Credentials go only to Wikipedia's API, over https.")),
      h("div", { class: "field" }, h("label", {}, "Method"), wf.method),
      h("div", { class: "field" }, h("label", {}, "Applicable project"), wf.proj, h("span", { class: "note", style: "margin-left:8px" }, "as registered: en.wikipedia.org, another language, or * for all")),
      h("div", { class: "field" }, h("label", {}, "OAuth client id"), wf.cid), h("div", { class: "field" }, h("label", {}, "OAuth client secret"), wf.sec),
      h("div", { class: "field" }, h("label", {}, "Bot user"), wf.bu), h("div", { class: "field" }, h("label", {}, "Bot password"), wf.bp),
      h("div", { style: "margin:6px 0;display:flex;gap:8px;flex-wrap:wrap" }, h("button", { onclick: saveWm }, "Save Wikimedia login"), h("button", { onclick: testWm }, "Test it now"), h("button", { onclick: forgetWm }, "Forget it")),
      h("div", { class: "note gap" }, wmx.safe || "", " ", wmx.more || "", " Source: ", span(wmx.source || "", "mono")),
      h("h3", {}, "Folders (kept by this device's engine)"),
      h("div", { class: "field" }, h("label", {}, ".ptorrent files"), fd.pt), h("div", { class: "field" }, h("label", {}, "Seeds"), fd.seeds),
      h("div", { style: "margin:6px 0" }, h("label", {}, fd.mk, " create a folder that does not exist "), h("button", { onclick: saveFolders }, "Save folders")),
      h("div", { class: "note gap" }, "Where the .ptorrent files are kept, and where the files they name (the seeds) are saved and looked for. The engine keeps this, not the browser: the engine is the one that touches the disk. " +
        "Each job can also have its own seeds folder (Job ▸ Set location…). An install program will set both."),
      h("h3", {}, "Jurisdiction (where this machine is, and the rules for crossing borders)"),
      h("div", { class: "note" }, "A restricted seed is judged on both ends and the road between: where it sits (here) and where it is going (the recipient). The rules are a pack your legal reviewer maintains; the built-in baseline only restricts."),
      h("div", { class: "field" }, h("label", {}, "This machine is in"), loc),
      h("dl", { class: "kv" }, [["Rules pack", jr.active.version], ["Rules", `${jr.active.rules ?? 0} (${jr.active.reviewed_rules ?? 0} reviewed, ${jr.active.unreviewed_rules ?? 0} not yet)`], ["Maintainer", jr.active.maintainer], ["History", (jr.history || []).join(", ") || "baseline only"]]
        .flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v || "–")])),
      h("div", { class: "note" }, "Only a REVIEWED rule (a named reviewer and a date) can allow anything; an unreviewed rule can only hold or refuse. A pack is never overwritten: a changed pack needs a new version."),
      packFile, packBox, h("div", { style: "margin:6px 0;display:flex;gap:8px;flex-wrap:wrap" }, h("button", { onclick: () => packFile.click() }, "Choose a pack file…"), h("button", { onclick: importPack }, "Import and activate")),
      h("h3", {}, "Engine config (config / config_set)"), ta,
      h("div", { style: "margin:6px 0" }, h("button", { onclick: () => { let p; try { p = JSON.parse(ta.value); } catch (e) { return toast("not JSON: " + e.message, true); } act("config_set", { patch: p }, "config saved"); } }, "Save config")),
      h("h3", {}, "Curses preferences not yet mapped here"),
      h("div", { class: "note" }, "Notifications (bell / desktop: on job complete, error, embargo lifted, access request, grant, vote, phonebook stale), " +
        "section alarms (still-alive ping every 3 h while RUNNING, running longer than, idle for, error count over, all done), " +
        "Help sidebar, tooltips, confirm on quit, Unicode glyphs, defaults for new .ptorrent (politeness delay, User-Agent), paths, poll interval."),
      h("h3", {}, "API keys (Android Settings: Anthropic, GitHub, NIST NVD, SMTP, custom)"),
      h("div", { class: "note gap" }, "Deliberately NOT a form yet: these are secrets. Whether a web user's keys live in the engine, in the browser, or nowhere is part of the users discussion."))));
  },
};
// "bios-blue" was the old name of the default theme; a browser that stored it now gets "Red & Blue".
// The authority is ~/.ptorrent/ptorrent.settings (the engine keeps it, with a default copy); the browser only caches the theme so the page does not flash before the engine answers.
const THEMES = [["red-blue", "Red & Blue"], ["darker-blue", "Darker Blue"], ["darker-red", "Darker Red"], ["light", "Light"]];
const goodTheme = (t) => (THEMES.some(([k]) => k === t) ? t : "red-blue");
const localTheme = () => { try { return goodTheme(localStorage.getItem("ptorrent.theme")); } catch { return "red-blue"; } };
function paintTheme(t) { t = goodTheme(t); document.documentElement.dataset.theme = t === "red-blue" ? "" : t; try { localStorage.setItem("ptorrent.theme", t); } catch {} return t; }
function setTheme(t) { t = paintTheme(t); api("settings_file", { method: "POST", json: { theme: t } }).catch((e) => toast(`theme not saved to ptorrent.settings: ${e.message}`, true)); }
async function loadSettings() { try { const s = await api("settings_file"); paintTheme(s.theme); } catch { /* offline: the cached theme stays */ } }

// ═══ Event log (auto-scroll archetype: follow-tail pinned to the bottom) ════════════════════════════════════════════
PAGES.log = {
  mount(main) {
    const cols = "80px 160px 170px 120px minmax(320px,1fr)";
    const t = table(["Seq", "Time", "Kind", "Job", "Payload"], "lg", (e) => [span(e.seq), span(fmtTs(e.ts)), span(e.kind),
      span(e.job_id || ""), span(JSON.stringify(e.payload))], { emptyText: "No events yet.", followTail: true });
    t.head.querySelector(".cols").style.gridTemplateColumns = cols;
    t.vl.renderRow = ((o) => (a, i) => { const r = o(a, i); r.style.gridTemplateColumns = cols; return r; })(t.vl.renderRow);
    const follow = h("input", { type: "checkbox", checked: "", onchange: (e) => { t.vl.followTail = e.target.checked; } });
    main.replaceChildren(h("section", { class: "page" },
      h("div", { class: "filterbar" }, h("label", {}, follow, " follow tail"), span("", "grow"), span("live from api/events (id = seq)", "count")),
      t.head, t.body));
    t.vl.setItems([...Store.events]); UI.lists.log = t.vl;
    this.refresh = () => t.vl.setItems([...Store.events]);
  },
};

// ═══ Wizard: File ▸ New (curses four tabs; the core builds and checks) ════════════════════════════════════════════
const WIZ = {
  "Dataset": [["name", "Name", "text", "Human-readable name, e.g. \"Wave mechanics\" (Android create card)."],
    ["type", "Type", ["corpus", "dataset", "evaluation", "transfer", "phonebook"], "What the job does: corpus/dataset fetch, evaluation streams and reduces, phonebook records where data lives."],
    ["color", "Colour", ["cyan", "orange", "green", "red", "purple", "yellow", "blue", "white"], "Accent colour shown on the job's card and chip."],
    ["description", "Description", "area", "One or two sentences."],
    ["primary_tags", "Primary tags", "text", "CAPS, comma-separated (Android: custom tag)."],
    ["bin", "Bin", "text", "Output bin file, e.g. monad_name.bin (the core derives one from the name when empty)."],
    ["seeds", "Seeds", "area", "One per line: TAG url   (the [TAG] URL list format)."],
    ["dataset_url", "Dataset URL", "text", "Canonical landing page.", true], ["license", "License", "text", "SPDX id or URL.", true],
    ["citation", "Citation", "text", "", true],
    ["seed_listing", "Seed listing", ["off", "opt-in"], "Advertise yourself as a live seed source (default off).", true]],
  "Crawler options": [["resolution", "Resolution ladder", "text", "declared_api, known_api, sitemap, feed, html: tried left to right per seed.", true],
    ["max_pages", "Max pages", "number", "", true], ["max_depth", "Max depth", "number", "", true],
    ["respect_robots", "Respect robots.txt", ["yes"], "Always on: the crawler is robots-compliant by design.", true],
    ["default_delay_s", "Politeness delay (s)", "number", "Per-host delay; Crawl-delay from robots.txt wins.", true],
    ["ua", "User-Agent", "text", "Mozilla/5.0 (compatible; PtorrentBot/1.0; +…)", true],
    ["evaluation", "Evaluation block", "area", "JSON evaluation{} block: algorithm, j_expr (safe arithmetic over column names), reductions (Android: paste sources[] or evaluation{})."],
    ["source", "Source block", "area", "JSON source{} (mode, endpoint) for API sources."]],
  "Cybersecurity": [["scan", "This data / its output…", "multi", "Self-identification; the core derives classification, level, TLP and security.labels."],
    ["embargo_until", "Embargo until", "date", "Required for level-3 dual-use (E_EMBARGO blocks until then)."],
    ["contact_orcid", "Contact ORCID", "text", ""], ["cwe", "CWE", "text", ""], ["cvss", "CVSS vector / score", "text", ""],
    ["atlas_techniques", "ATLAS techniques", "text", ""], ["atlas_mitigations", "ATLAS mitigations", "text", ""],
    ["atlas_offensive", "ATLAS: offensive sample?", ["", "offensive", "defensive"], ""],
    ["hazards", "Hazards", "area", ""], ["lawful_basis", "Lawful basis", "text", ""]],
  "User information": [["u_name", "Name", "text", "", true], ["u_orcid", "ORCID", "text", "", true],
    ["u_affiliation", "Affiliation", "text", "", true], ["u_email", "E-mail", "text", "Never sent anywhere by this page.", true]],
};
let scanChoices = [];
async function openWizard() {
  const dlg = $("#wizard"); let tab = "Dataset"; const vals = WIZ.__vals || (WIZ.__vals = { type: "corpus", color: "cyan", seed_listing: "off" });
  if (!scanChoices.length) {
    const q = await rpc("wizard_questionnaire").catch(() => ({ steps: [] }));
    scanChoices = (q.steps.find((s) => s.id === "C") || {}).multi || [];
  }
  const helpBox = h("div", { class: "wiz-help" }), fields = h("div", { class: "wiz-fields" }), faults = h("div", { class: "faults" });
  const tabs = h("div", { class: "tabs" });
  const answers = () => {
    const a = {};
    for (const [k, v] of Object.entries(vals)) if (v !== "" && v != null && !k.startsWith("u_")) a[k] = v;
    if (typeof a.primary_tags === "string") a.primary_tags = a.primary_tags.split(",").map((s) => s.trim()).filter(Boolean);
    if (typeof a.seeds === "string") a.seeds = a.seeds.split("\n").map((l) => l.trim()).filter(Boolean)
      .map((l) => { const m = l.match(/^\[?([A-Za-z0-9_]+)\]?\s+(\S+)$/); return m ? { tag: m[1], url: m[2] } : { tag: "", url: l }; });
    for (const k of ["evaluation", "source"]) if (typeof a[k] === "string") { try { a[k] = JSON.parse(a[k]); } catch { a[`__bad_${k}`] = a[k]; delete a[k]; } }
    return a;
  };
  const check = async () => {                       // F8: the core is the authority; the page only lists what it says
    const a = answers(); const out = [];
    for (const k of Object.keys(a)) if (k.startsWith("__bad_")) out.push(["e", "Crawler options", k.slice(6), "not valid JSON"]);
    let built = null;
    try { built = await rpc("ptorrent_build", { answers: a }); (built.warnings || []).forEach((w) => out.push(["w", "core", "", w])); }
    catch (e) { out.push(["e", "core", "", e.message]); }
    if (built) {
      const pf = await rpc("preflight", { ptorrent: built.ptorrent }).catch((e) => ({ passed: false, failures: [e.message] }));
      (pf.failures || []).forEach((f) => out.push(["e", "preflight", "", typeof f === "string" ? f : JSON.stringify(f)]));
      if (pf.embargo) out.push(["w", "preflight", "embargo_until", "embargoed: E_EMBARGO will block the run until the date"]);
    }
    faults.replaceChildren(out.length ? h("div", {}, out.map(([lv, sec, f, msg]) => h("div", { class: lv }, `${lv === "e" ? "✖" : "▲"} [${sec}] ${f} ${msg}`)))
      : h("div", { style: "color:var(--ok)" }, "✓ no faults (core build + preflight)"));
    return { built, errors: out.filter((o) => o[0] === "e").length };
  };
  const drawTabs = () => tabs.replaceChildren(...Object.keys(WIZ).filter((k) => !k.startsWith("__")).map((k, i) =>
    h("button", { class: k === tab ? "on" : "", onclick: () => { tab = k; draw(); } }, `${i + 1} ${k}`)));
  const draw = () => {
    drawTabs();
    fields.replaceChildren(...WIZ[tab].map(([k, label, kind, help, gap]) => {
      let input;
      if (Array.isArray(kind)) input = h("select", {}, kind.map((o) => h("option", { selected: vals[k] === o ? "" : null }, o)));
      else if (kind === "area") input = h("textarea", {}, vals[k] || "");
      else if (kind === "multi") {
        input = h("div", {}, scanChoices.map(([key, text]) => h("label", { style: "display:block" },
          h("input", { type: "checkbox", checked: (vals.scan || []).includes(key) ? "" : null,
            onchange: (e) => { const s = new Set(vals.scan || []); e.target.checked ? s.add(key) : s.delete(key); vals.scan = [...s]; } }), ` ${key}: ${text}`)));
      } else input = h("input", { type: kind, value: vals[k] || "" });
      if (kind !== "multi") input.addEventListener("input", (e) => { vals[k] = e.target.value; });
      const row = h("div", { class: "field" }, h("label", {}, label), input,
        gap ? h("div", { class: "gapnote" }, "shown for parity with the curses wizard; core.build does not read this field yet") : null);
      row.addEventListener("focusin", () => { fields.querySelectorAll(".field").forEach((f) => f.classList.remove("focus")); row.classList.add("focus");
        helpBox.replaceChildren(h("h3", {}, label), h("p", {}, help || "–"), h("p", { class: "note" }, "Item Specific Help (curses: right panel)")); });
      return row;
    }));
  };
  const build = async (andAdd) => {
    const { built, errors } = await check(); if (!built || errors) return toast("errors block the build: fix them first", true);
    if (andAdd) { const r = await act("add", { ptorrent: built.ptorrent, start: false }, "job added (not started)"); if (r) dlg.close(); }
    else download(`${(built.ptorrent.name || "job").replace(/[^A-Za-z0-9_-]+/g, "_")}.ptorrent`, JSON.stringify(built.ptorrent, null, 2));
  };
  dlg.replaceChildren(
    h("div", { class: "wiz-head" }, h("b", {}, "PTorrent: new .ptorrent"), h("button", { onclick: () => dlg.close() }, "Esc ✕")),
    tabs, h("div", { class: "wiz-body" }, fields, helpBox), faults,
    h("div", { class: "wiz-foot" }, span("F8 check · F10 build & add · Tab section", "", "color:var(--mut)"), span("", "grow"),
      h("button", { onclick: check }, "F8 Check"), h("button", { onclick: () => build(false) }, "Download .ptorrent"),
      h("button", { onclick: () => build(true) }, "F10 Build & add")));
  dlg.onkeydown = (e) => { if (e.key === "F8") { e.preventDefault(); check(); } if (e.key === "F10") { e.preventDefault(); build(true); } };
  draw(); dlg.showModal();
  helpBox.replaceChildren(h("h3", {}, "Item Specific Help"), h("p", {}, "Focus a field to see its help here (curses: the right-hand panel). F8 asks the core to build and preflight the .ptorrent; errors block F10, warnings do not."));
}

// ── seed encryption (at rest, per-seed key; passphrase is sent to the loopback API once and never kept) ─────────────────────────────
async function seedCryptDialog(j, mode) {
  let st; try { st = await api(`seed_crypt?job=${encodeURIComponent(j.id)}`); } catch (e) { toast(e.message, true); return; }
  const enc = mode === "encrypt";
  const n = st.files.filter((f) => (enc ? f.plain : f.encrypted)).length;
  if (!n) { toast(enc ? "none of this job's seed files is present to encrypt" : "none of this job's seed files is encrypted", true); return; }
  const pw = h("input", { type: "password", autocomplete: "new-password", "aria-label": "passphrase", style: "width:100%" });
  const pw2 = h("input", { type: "password", autocomplete: "new-password", "aria-label": "repeat passphrase", style: "width:100%" });
  const rm = h("input", { type: "checkbox" });
  const close = () => dlg.remove();
  const go = async () => {
    if (enc && pw.value !== pw2.value) { toast("the two passphrases differ", true); return; }
    try {
      const r = await api("seed_crypt", { method: "POST", json: { job: j.id, action: mode, passphrase: pw.value, remove_plain: enc && rm.checked } });
      toast(enc ? `encrypted ${r.encrypted.length} file(s)${rm.checked ? "; plain copies removed" : "; plain copies kept"}` : `decrypted ${r.decrypted.length} file(s)`);
      pw.value = pw2.value = ""; close(); DL.load();
    } catch (e) { toast(e.message, true); }
  };
  const dlg = h("div", { class: "dlg-back", role: "dialog", "aria-label": enc ? "Encrypt seed" : "Decrypt seed", onclick: (e) => { if (e.target === dlg) close(); } }, h("div", { class: "dlg" },
    h("h2", {}, enc ? "Encrypt seed" : "Decrypt seed"),
    h("p", { class: "note" }, enc
      ? `“${j.name}”: ${n} file(s) become <name>.ptenc (AES-256-GCM, a fresh key per file, wrapped by your passphrase). Nobody can recover them without it: there is no reset. Minimum 12 characters.`
      : `“${j.name}”: ${n} encrypted file(s) are restored beside their .ptenc. A wrong passphrase changes nothing.`),
    h("label", {}, "Passphrase"), pw, enc ? h("label", {}, "Repeat passphrase") : null, enc ? pw2 : null,
    enc ? h("label", {}, rm, " remove the plain files afterwards (only after the encrypted copy has been decrypted back and matched)") : null,
    h("div", { style: "display:flex;gap:8px;justify-content:flex-end" }, h("button", { onclick: close }, "Cancel"), h("button", { onclick: go }, enc ? "Encrypt" : "Decrypt"))));
  dlg.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); if (e.key === "Escape") close(); });
  document.body.append(dlg); pw.focus();
}

// ── Tools ▸ Move Seed… (also in the right-click menu): move the job's seed files and point the job at the new folder ──
const gb = (n) => (n >= 1e9 ? (n / 1e9).toFixed(2) + " GB" : n >= 1e6 ? (n / 1e6).toFixed(1) + " MB" : n.toLocaleString() + " B");
function moveSeedDialog(j) {
  const d = DL.of(j.id);
  const files = (d?.files || []).filter((f) => f.present || f.encrypted);
  if (!files.length) return toast("this job has no seed files in its folder to move (if they are somewhere else, use Set location…)", true);
  if (j.status === "RUNNING" || j.status === "PREFLIGHT") return toast("the job is running: pause or abort it first", true);
  const dir = h("input", { type: "text", value: d.location, style: "width:100%", "aria-label": "destination folder" });
  const mk = h("input", { type: "checkbox" });
  const msg = h("div", { class: "note", style: "min-height:1.4em" }), fill = h("i", { style: "width:0%" }), bar = h("div", { class: "bar", style: "margin:6px 0;display:none" }, fill);
  const list = h("div", { style: "max-height:22vh;overflow:auto;margin:6px 0" });
  const go = h("button", {}, "Move"), shut = h("button", { onclick: () => close() }, "Close");
  let timer = null, done = false;
  const close = () => { clearTimeout(timer); dlg.remove(); };
  const draw = (s) => {
    list.replaceChildren(...(s.files || files).map((f) => h("div", { style: `color:${f.state === "moved" ? "var(--ok)" : f.state === "failed" ? "var(--bad)" : "var(--fg)"}` },
      `${f.state === "moved" ? "✓" : f.state === "failed" ? "✗" : "·"} ${f.name} (${gb(f.size)})${f.state && f.state !== "waiting" ? " — " + f.state : ""}`)));
    if (s.state === "running" || s.state === "done") { bar.style.display = ""; fill.style.width = `${(100 * s.bytes_done / Math.max(1, s.bytes_total)).toFixed(1)}%`; msg.textContent = `${gb(s.bytes_done)} of ${gb(s.bytes_total)}`; msg.style.color = ""; }
  };
  const poll = async () => {
    try {
      const s = await api(`seed_move?job=${encodeURIComponent(j.id)}`); draw(s);
      if (s.state === "running") { timer = setTimeout(poll, 1000); return; }
      go.disabled = false;
      if (s.state === "done") { done = true; msg.textContent = `moved ${s.files.length} file(s) to ${s.to}; the job now looks there`; toast(`seed moved to ${s.to}`); await DL.load(); Store.refresh(); timer = setTimeout(close, 1500); }
      else if (s.state === "error") { msg.textContent = `stopped: ${s.error}. Nothing was overwritten and the job's location did not change; what was already verified stays where it is, and running the move again carries on.`; msg.style.color = "var(--bad)"; }
    } catch (e) { msg.textContent = e.message; msg.style.color = "var(--bad)"; go.disabled = false; }
  };
  go.onclick = async () => {
    go.disabled = true; msg.textContent = "starting…"; msg.style.color = "";
    try { await api("seed_move", { method: "POST", json: { job: j.id, dest: dir.value.trim(), create: mk.checked } }); poll(); }
    catch (e) { msg.textContent = e.message; msg.style.color = "var(--bad)"; go.disabled = false; }
  };
  const dlg = h("div", { class: "dlg-back", role: "dialog", "aria-label": "Move Seed", onclick: (e) => { if (e.target === dlg && (done || go.disabled === false)) close(); } }, h("div", { class: "dlg" },
    h("h2", {}, "Move Seed"),
    h("p", { class: "note" }, `“${j.name}”: its ${files.length} file(s) (${gb(files.reduce((a, f) => a + f.size, 0))}) are moved out of ${d.location} and the job is pointed at the new folder. On another drive each file is copied and checked against the original before the original is removed. Nothing is overwritten.`),
    list, h("label", {}, "Move to"), dir, h("label", {}, mk, " create the folder if it does not exist"), bar, msg,
    h("div", { style: "display:flex;gap:8px;justify-content:flex-end" }, shut, go)));
  dir.addEventListener("keydown", (e) => { if (e.key === "Enter" && !go.disabled) go.click(); if (e.key === "Escape") close(); });
  document.body.append(dlg); draw({ files }); dir.focus(); dir.select();
  api(`seed_move?job=${encodeURIComponent(j.id)}`).then((s) => { if (s.state === "running") { go.disabled = true; poll(); } }).catch(() => {});      // a move already under way: show it
}

// ── right-click menu on the queue list ──────────────────────────────────────────────────────────────────────────────
function closeCtx() { document.querySelector(".ctxmenu")?.remove(); }
// Resume every selected job that is PAUSED; the others are left alone and counted.
async function resumeSelected() {
  const ids = UI.marked.size ? [...UI.marked] : (UI.jobSel ? [UI.jobSel] : []);
  const jobs = (Store.snap?.jobs || []).filter((j) => ids.includes(j.id)), paused = jobs.filter((j) => j.status === "PAUSED");
  if (!paused.length) return toast(jobs.length ? "none of the selected jobs is PAUSED" : "select jobs first", true);
  let ok = 0; const failed = [];
  for (const j of paused) { try { await rpc("resume", { job_id: j.id }); ok++; } catch (e) { failed.push(`${j.name}: ${e.message}`); } }
  await Store.refresh();
  const left = jobs.length - paused.length;
  toast(`${ok} resumed${left ? `, ${left} not paused (left as they were)` : ""}${failed.length ? ` · failed: ${failed.join("; ")}` : ""}`, failed.length > 0);
}
function openCtx(x, y, j) {
  closeCtx();
  if (UI.marked.size > 1 && UI.marked.has(j.id)) {                      // a menu for the whole selection
    const n = (Store.snap?.jobs || []).filter((x2) => UI.marked.has(x2.id) && x2.status === "PAUSED").length;
    const bulk = h("div", { class: "ctxmenu", role: "menu" }, h("button", { disabled: n ? null : "disabled", onclick: () => { closeCtx(); resumeSelected(); } }, `Resume ${n} paused of ${UI.marked.size} selected`));
    document.body.append(bulk);
    bulk.style.left = Math.min(x, innerWidth - bulk.offsetWidth - 4) + "px"; bulk.style.top = Math.min(y, innerHeight - bulk.offsetHeight - 4) + "px";
    return;
  }
  const d = DL.of(j.id), running = j.status === "RUNNING", paused = j.status === "PAUSED";
  const locked = d?.files?.some((f) => f.encrypted), plain = d?.files?.some((f) => f.present);
  const seeding = j.status === "SEEDING", canSeed = (j.status === "DONE" || seeding) && !!j.progress?.artifact;
  const item = (label, act, off) => h("button", { disabled: off ? "disabled" : null, onclick: () => { closeCtx(); doAct(act); } }, label);
  const m = h("div", { class: "ctxmenu", role: "menu" },
    item("Start…", "start", running), item(paused ? "Resume" : "Pause", "pause", !running && !paused), item("Stop (abort)", "abort", !running && !paused),
    h("hr"), item(seeding ? "Stop seeding" : "Seed", "seed_job", !canSeed),
    item("Encrypt seed…", "encrypt", !plain), item("Decrypt seed…", "decrypt", !locked),
    h("hr"), item("Move Seed…", "move_seed", !(plain || locked) || running), item("Set location…", "locate"), item("Remove from queue…", "remove"));
  document.body.append(m);
  m.style.left = Math.min(x, innerWidth - m.offsetWidth - 4) + "px"; m.style.top = Math.min(y, innerHeight - m.offsetHeight - 4) + "px";
}
document.addEventListener("click", closeCtx);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeCtx(); });
document.addEventListener("contextmenu", (e) => {
  const row = e.target.closest("#main .top .cols"); if (!row || UI.page !== "jobs" || row.closest(".thead")) return;
  e.preventDefault();
  const hit = UI.lists.jobs?.items[+row.dataset.idx];
  if (hit && UI.marked.size > 1 && UI.marked.has(hit.id)) return openCtx(e.clientX, e.clientY, hit);      // right-click inside a selection keeps it
  row.click();                                                       // the list's own click handler selects the row
  const j = selectedJob(); if (j) openCtx(e.clientX, e.clientY, j);
});

// ── toolbar / menu actions and keys (same keys as the curses face) ──────────────────────────────────────────────────
async function doAct(a) {
  const j = selectedJob();
  const need = () => { if (!j) toast("select a job first", true); return j; };
  switch (a) {
    case "new": return openEditor("new");                          // the Create page (the old quick wizard, openWizard(), is kept in the code, unlinked)
    case "open": return openEditor("library");                    // look at, change and save .ptorrent files that already exist
    case "add_job": return $("#openfile").click();               // what Open used to do: add a file from this device as a job (not started)
    case "wizard": return go("wizard");
    case "help": return go("help");
    case "adopt": return adoptFolder();
    case "locate": return need() && locate(j);
    case "move_seed": return need() && moveSeedDialog(j);
    case "encrypt": return need() && seedCryptDialog(j, "encrypt");
    case "decrypt": return need() && seedCryptDialog(j, "decrypt");
    case "start": return need() && startDialog(j);
    case "remove": return need() && removeFromQueue(j);
    case "pause": return need() && act(j.status === "PAUSED" ? "resume" : "pause", { job_id: j.id }, j.status === "PAUSED" ? "resumed" : "paused");
    case "abort": return need() && act("abort", { job_id: j.id }, "aborted");
    case "resume_selected": return resumeSelected();
    case "pause_all": return act("pause_all", {}, "all paused");
    case "resume_all": return act("resume_all", {}, "all resumed");
    case "seed_job": {                                                // right-click ▸ Seed / Stop seeding on a finished job: the status follows (DONE <-> SEEDING)
      if (!need()) return;
      const art = j.progress?.artifact; if (!art) return toast("this job has no artifact to seed", true);
      return j.status === "SEEDING" ? act("unseed", { file_hash: art }, "stopped seeding: back to DONE") : act("seed", { file_hash: art, list_mode: "off" }, "seeding (unlisted)");
    }
    case "seed": return need() && (j.progress?.artifact ? act("seed", { file_hash: j.progress.artifact, list_mode: "off" }, "seeding (unlisted)") : toast("this job has no artifact yet", true));
    case "inspector": UI.inspector = !UI.inspector; return UI.page === "jobs" && PAGES.jobs.mount($("#main"));
    case "theme": { const i = THEMES.findIndex(([k]) => k === localTheme()); return setTheme(THEMES[(i + 1) % THEMES.length][0]); }
    case "export": return go("custody");
    case "selftest": return runSelftest();
    case "keys": return toast("↑↓ PgUp PgDn Home End move · Enter inspector · Space pause/resume · s start · Del abort · n new · o open · / search · i inspector · F1 menu");
    case "profile": PF.editing = false; return go("profile");
    case "profile_edit": PF.editing = true; return go("profile");
    case "identity": return go("users");
    case "friends": return go("friends");
    case "settings": return go("settings");
    case "security": return toast("Attack vectors (privilege escalation, RATs, key theft, passive-content exploits, supply chain) are being engineered against; status and design: github.com/michaelrendier/PTorrent/blob/main/SECURITY.md · Report a vulnerability: github.com/michaelrendier/PTorrent/security/advisories/new · Until scanning and the sandbox exist, do not open seeds from people you do not trust.");
    case "about": return toast("PTorrent web face, rough draft · ptorrent_core LGPL-3.0-or-later · branch web-api · security: Help ▸ Security & reporting");
  }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-act]"); if (b) { document.querySelectorAll(".m.open").forEach((m) => m.classList.remove("open")); doAct(b.dataset.act); return; }
  const m = e.target.closest("#menubar .m > button");
  document.querySelectorAll(".m.open").forEach((x) => { if (!m || x !== m.parentElement) x.classList.remove("open"); });
  if (m) m.parentElement.classList.toggle("open");
});
document.addEventListener("keydown", (e) => {
  if (e.target.closest("input, textarea, select, dialog")) return;
  const k = e.key;
  if (k === "F1") { e.preventDefault(); $("#menubar .m > button").click(); return; }
  const map = { n: "new", o: "open", s: "start", " ": "pause", Delete: "abort", i: "inspector" };
  if (map[k]) { e.preventDefault(); doAct(map[k]); return; }
  if (k === "/") { e.preventDefault(); $("#main input[type=search]")?.focus(); return; }
  if (k === "Enter" && UI.page === "jobs") { UI.inspector = true; PAGES.jobs.mount($("#main")); }
});
$("#openfile").addEventListener("change", async (e) => {
  const f = e.target.files[0]; if (!f) return;
  try { const doc = JSON.parse(await f.text()); await addWithLocation(doc, f.name); }
  catch (err) { toast(`${f.name}: ${err.message}`, true); }
  e.target.value = "";
});

// ── viewport self-test (?selftest=1 or View ▸ Run viewport self-test): the skill's §4 on live panes ───────────────────
async function runSelftest() {
  const out = $("#selftest"); out.hidden = false; out.textContent = "running…";
  const results = [];
  go("jobs", "all"); await new Promise((r) => setTimeout(r, 50));
  results.push(assertPaneSound(UI.lists.jobs, `job list (${UI.lists.jobs.items.length} real jobs)`));
  // synthetic panes in an off-screen box: the same VirtualList class, the archetypes of the skill's §5
  const host = h("div", { style: "position:fixed;left:-10000px;top:0;width:640px;height:300px;display:flex;flex-direction:column" });
  document.body.append(host);
  const mk = (n, rh, follow) => {
    host.replaceChildren(); const el = h("div", { style: "flex:1;min-height:0" }); host.append(el);
    const vl = new VirtualList(el, { rowHeight: rh, followTail: follow, renderRow: (it) => h("div", {}, `row ${it}`) });
    vl.setItems(Array.from({ length: n }, (_, i) => i)); return vl;
  };
  results.push(assertPaneSound(mk(0, 24), "empty list (screen-locked: Balloon Fight)"));
  results.push(assertPaneSound(mk(5, 24), "short list, no scroll (screen-locked)"));
  results.push(assertPaneSound(mk(5000, 24), "5,000 rows (vertical scroller: 1942)"));
  results.push(assertPaneSound(mk(1001, 23), "1,001 rows of 23 px: viewport not a row multiple"));
  const tail = mk(200, 24, true); const before = tail.el.scrollTop;
  tail.setItems(Array.from({ length: 260 }, (_, i) => i));
  const pinned = Math.abs(tail.el.scrollTop - tail.maxOy) <= 1 && tail.el.scrollTop > before;
  results.push({ name: "follow-tail growth stays pinned (auto-scroll: Gradius)", ok: pinned, failures: pinned ? [] : [`oy ${tail.el.scrollTop} max ${tail.maxOy}`] });
  const rs = mk(3000, 24); host.style.height = "180px"; await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  results.push(assertPaneSound(rs, "after a resize (re-clamp)"));
  // NEGATIVE CONTROL: a pane whose spacer lies about the content height must FAIL, or the test proves nothing.
  const bad = mk(400, 24); bad.spacer.style.height = `${bad.ch - 120}px`;
  const neg = assertPaneSound(bad, "negative control: spacer 120 px short");
  results.push({ name: "negative control (a broken pane is caught)", ok: !neg.ok, failures: neg.ok ? ["the broken pane PASSED: the test is blind"] : [], caught: neg.failures });
  host.remove();
  const ok = results.every((r) => r.ok);
  out.replaceChildren(h("b", {}, ok ? "viewport self-test: ALL PASS" : "viewport self-test: FAILURES"),
    h("ul", {}, results.map((r) => h("li", { style: `color:${r.ok ? "var(--ok)" : "var(--bad)"}` }, `${r.ok ? "PASS" : "FAIL"} ${r.name}${r.failures.length ? ": " + r.failures.join("; ") : ""}`))),
    h("button", { onclick: () => { out.hidden = true; } }, "close"));
  out.dataset.result = JSON.stringify({ ok, results });
  return { ok, results };
}
window.ptorrentSelftest = runSelftest;

// ORCID returns the browser to <redirect>/?code=..&state=.. (or ?error=..). The code leaves the address bar at once and the
// daemon does the rest: it checks state, exchanges the code with the client secret, and keeps only the verified iD.
async function orcidReturn() {
  const q = new URLSearchParams(location.search);
  if (!q.has("state") && !q.has("error") && !q.has("code")) return null;
  const code = q.get("code"), state = q.get("state"), err = q.get("error"), why = (q.get("error_description") || "").slice(0, 120);
  history.replaceState(null, "", location.pathname + "#users");
  if (err) return { ok: false, msg: `ORCID: ${err}${why ? ": " + why : ""}` };
  try { return { ok: true, r: await api("orcid_complete", { method: "POST", json: { code, state } }) }; }
  catch (e) { return { ok: false, msg: e.message }; }
}

// ── boot ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
// ═══ Setup wizard (new user) ══════════════════════════════════════════════════════════════════════════════════════════
// Two paths: "this is my first (primary) machine" or "I already have a primary machine". Everything it does goes through endpoints that already exist (folders, profile, devices, QR,
// authenticator) plus wizard_api (Tailscale status and ping, probing the primary machine, the saved choice). Installing software is shown as instructions, never done silently.
const WZ = { role: "", i: 0, info: null, pings: {}, probe: null, primaryAddr: "" };
async function wzLoad() { try { WZ.info = await api("wizard_api"); } catch (e) { WZ.info = null; WZ.err = e.message; } }
const WZ_STEPS = { primary: ["Welcome", "Folders", "About you", "Connect your devices", "Security", "Add a device", "Finish"],
                   secondary: ["Welcome", "Connect to Tailscale", "Find your primary machine", "Join", "Finish"] };
const TS_HELP = {
  Linux: ["Debian, Ubuntu, Mint: the signed apt repository, or the install script:", "curl -fsSL https://tailscale.com/install.sh | sh", "Then sign in (it prints a link to open):", "sudo tailscale up"],
  Windows: ["Download the installer from tailscale.com/download, run it, and sign in from the tray icon."],
  macOS: ["Install Tailscale from the Mac App Store or tailscale.com/download, open it and sign in."],
  iPhone: ["Install Tailscale from the App Store, open it and sign in with the SAME account."],
  Android: ["Install Tailscale from Google Play, open it and sign in with the SAME account."],
};
function wzTailscale(box, { primary }) {
  const t = WZ.info?.tailscale, osName = WZ.info?.system?.os || "Linux", tab = h("div", {}), body = h("div", {});
  const picked = { v: ["Linux", "Windows", "macOS"].includes(osName) ? osName : "Linux" };
  const drawHelp = () => tab.replaceChildren(h("div", { style: "display:flex;gap:6px;flex-wrap:wrap;margin:6px 0" },
    Object.keys(TS_HELP).map((k) => h("button", { class: picked.v === k ? "on" : "", onclick: () => { picked.v = k; drawHelp(); } }, k))),
    ...TS_HELP[picked.v].map((l) => /^(curl|sudo) /.test(l) ? h("pre", { class: "mono", style: "user-select:all;margin:4px 0" }, l) : h("p", { class: "note", style: "margin:4px 0" }, l)));
  drawHelp();
  const status = !t ? h("div", { class: "note" }, "Could not read Tailscale's status.") : !t.installed
    ? h("div", {}, span("NOT INSTALLED", "st-QUEUED"), h("div", { class: "note" }, "Tailscale is not installed on this machine. Install it on EVERY machine and device you want to connect (instructions below; it is not bundled with PTorrent, see NOTICE for its licence: the Personal plan is free for non-commercial use), sign in with the same account everywhere, then press Check again."))
    : !t.running
    ? h("div", {}, span(t.state.toUpperCase(), "st-QUEUED"), h("div", { class: "note" }, t.state === "NeedsLogin" ? "Installed, but not signed in: run  sudo tailscale up  and open the link it prints." : "Installed but not running. Start it, then press Check again."))
    : h("div", {}, span("CONNECTED", "tag-ok"), h("dl", { class: "kv" }, [["This machine", t.self?.name], ["Tailscale address", t.self?.ip4], ["Short name", t.self?.short]].flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v || "–")])));
  const pingOut = h("div", { class: "note" });
  const peers = (t?.peers || []).map((p) => h("div", { style: "display:flex;gap:8px;align-items:center;margin:3px 0;flex-wrap:wrap" },
    span(p.online ? "●" : "○", "", `color:${p.online ? "var(--ok)" : "var(--mut)"}`), h("b", {}, p.short || p.name), span(p.ip4 || "", "mono"), span(p.os || "", "", "color:var(--mut)"),
    h("button", { onclick: async () => {
      pingOut.textContent = `pinging ${p.short || p.name}…`;
      try { const r = await api("wizard_api", { method: "POST", json: { action: "ping", target: p.ip4 || p.name } });
        pingOut.textContent = r.ok ? `✓ ${p.short}: ${r.pongs} of 3 answered, best ${r.best_ms} ms, ${r.path} path` : `✗ ${p.short} did not answer (${r.detail}). Same account? Tailscale running there? The machine awake?`; }
      catch (e) { pingOut.textContent = e.message; } } }, "Ping")));
  box.append(h("div", { class: "note" }, primary ? "Tailscale joins your devices into one private network, so a phone or another computer can reach this machine from anywhere. It takes about a minute per device."
        : "To reach your primary machine from this device, both need Tailscale, signed in to the same account."),
    status, h("div", { style: "margin:8px 0" }, h("button", { onclick: async () => { await wzLoad(); wzRender(); } }, "Check again")),
    t?.running ? h("div", {}, h("b", {}, "Your other devices"), peers.length ? h("div", {}, peers) : h("div", { class: "note" }, "No other device on your tailnet yet: install Tailscale on it and sign in with the same account."), pingOut) : null,
    h("details", { style: "margin-top:10px" }, h("summary", {}, "How to install Tailscale"), tab));
}
function wzRender() {
  const main = $("#main"); const steps = WZ_STEPS[WZ.role] || ["Welcome"]; const last = steps.length - 1;
  const body = h("div", { style: "min-height:240px" });
  const next = h("button", {}, WZ.i === last ? "Finish" : "Next ›"), back = h("button", { disabled: WZ.i === 0 ? "disabled" : null }, "‹ Back");
  const go2 = (d) => { WZ.i = Math.max(0, Math.min(last, WZ.i + d)); wzRender(); };
  back.onclick = () => go2(-1);
  const finish = async (skipped) => {
    try { await api("wizard_api", { method: "POST", json: { action: "finish", role: WZ.role || "primary", primary_address: WZ.primaryAddr || "", skipped: !!skipped } });
      toast(skipped ? "setup skipped: File ▸ Setup wizard… brings it back" : "setup finished"); WZ.info = null; go("jobs", "all"); } catch (e) { toast(e.message, true); }
  };
  next.onclick = () => (WZ.i === last ? finish(false) : go2(1));
  const title = steps[WZ.i];
  if (WZ.i === 0) {
    next.hidden = true;
    body.append(h("p", {}, "Welcome. PTorrent keeps this device's settings in ", span(WZ.info?.engine_dir || "~/.ptorrent", "mono"), ". Which describes you?"),
      h("button", { class: "dlg-b", style: "display:block;width:100%;margin:6px 0", onclick: () => { WZ.role = "primary"; WZ.i = 1; wzRender(); } },
        h("b", {}, "This is my first PTorrent machine"), h("span", {}, "It becomes my primary machine: it holds my files and runs the daemon my other devices talk to.")),
      h("button", { class: "dlg-b", style: "display:block;width:100%;margin:6px 0", onclick: () => { WZ.role = "secondary"; WZ.i = 1; wzRender(); } },
        h("b", {}, "I already have a primary machine"), h("span", {}, "Connect this device to it (Tailscale, then a QR code from the primary).")),
      h("button", { onclick: () => finish(true) }, "Skip setup for now"));
  } else if (WZ.role === "primary") {
    if (title === "Folders") {
      const ptd = h("input", { type: "text", size: 60, "aria-label": ".ptorrent folder" }), sd = h("input", { type: "text", size: 60, "aria-label": "seeds folder" }), mk = h("input", { type: "checkbox", checked: "" });
      api("downloads_status").then((d) => { ptd.value = d.default; sd.value = d.seeds; }).catch(() => {});
      body.append(h("p", {}, "Where do your downloads go? PTorrent asks before it creates anything."),
        h("div", { class: "field" }, h("label", {}, "PTorrent folder (.ptorrent files)"), ptd), h("div", { class: "field" }, h("label", {}, "Seeds folder (the files they name)"), sd),
        h("label", {}, mk, " it is fine to create these folders if they do not exist"),
        h("p", { class: "note" }, `This device's settings live in ${WZ.info?.engine_dir || "~/.ptorrent"} (already created, with your permission, when the service was started). You can change both folders later in Settings.`),
        h("button", { onclick: async () => { try { await api("downloads_status", { method: "POST", json: { default: ptd.value.trim(), create: mk.checked } }); await api("downloads_status", { method: "POST", json: { seeds: sd.value.trim(), create: mk.checked } }); await DL.load(); toast("folders saved"); } catch (e) { toast(e.message, true); } } }, "Save folders"));
    } else if (title === "About you") {
      const nm = h("input", { type: "text", size: 40, maxlength: 200, "aria-label": "your name" });
      api("profile").then((d) => { nm.value = d.name || ""; WZ.profile = d; }).catch(() => {});
      body.append(h("p", {}, "What should your devices and peers call you? You can fill in the rest of your profile (ORCID, country, picture) later."), h("div", { class: "field" }, h("label", {}, "Name"), nm),
        h("button", { onclick: async () => { try { const d = WZ.profile || (await api("profile")); await api("profile", { method: "POST", json: { ...d, name: nm.value } }); PF.doc = null; toast("name saved"); } catch (e) { toast(e.message, true); } } }, "Save"),
        h("p", { class: "note" }, "Profile ▸ Edit has the full form. The profile is stored only on this device."));
    } else if (title === "Connect your devices") {
      wzTailscale(body, { primary: true });
      const n = WZ.info?.network || {}, t = WZ.info?.tailscale;
      body.append(h("h3", {}, "Let your other devices reach this machine"),
        h("div", { class: "note" }, "By default this daemon answers only on this machine. Turn this on and it also answers on this machine's Tailscale address, and nowhere else (not the local network, not the internet). Every request still needs a session token or an approved device."),
        h("label", {}, h("input", { type: "checkbox", checked: n.listen_tailscale ? "" : null, disabled: t?.running ? null : "disabled", onchange: async (e) => {
          try { const r = await api("wizard_api", { method: "POST", json: { action: "listen", enable: e.target.checked } }); await wzLoad();
            toast(r.restart_needed ? "saved: restart the daemon to apply (systemctl --user restart ptorrentd)" : "saved"); wzRender(); } catch (er) { toast(er.message, true); e.target.checked = !e.target.checked; } } }), " Answer on my Tailscale address too"),
        n.listening?.length ? h("div", { class: "note" }, span("LISTENING", "tag-ok"), ` on ${n.listening.join(", ")}`) : n.listen_tailscale ? h("div", { class: "note" }, "Saved. It takes effect when the daemon restarts: systemctl --user restart ptorrentd") : null);
    } else if (title === "Security") {
      body.append(h("p", {}, "Optional but recommended: a six-digit code from an authenticator app (Google Authenticator and the like). A new device must then give the current six digits to join."), totpCard());
    } else if (title === "Add a device") {
      body.append(h("p", {}, "Add your phone or another computer: set the address devices use, press New device QR, and scan it with that device (or save the QR as a picture and send it). Approve it here when it asks."), devicesCard());
    } else if (title === "Finish") {
      const i = WZ.info; body.append(h("p", {}, "That is the setup for your first machine."),
        h("dl", { class: "kv" }, [["This machine", i?.system?.hostname], ["Settings folder", i?.engine_dir], ["Tailscale", i?.tailscale?.running ? `connected (${i.tailscale.self.ip4})` : (i?.tailscale?.installed ? i.tailscale.state : "not installed")],
          ["Devices", String(i?.devices ?? "–")]].flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v || "–")])),
        h("p", { class: "note" }, "Tick “This machine is my primary machine” on the Profile page. File ▸ Setup wizard… runs this again whenever you like."));
    }
  } else {   // secondary
    if (title === "Connect to Tailscale") wzTailscale(body, { primary: false });
    else if (title === "Find your primary machine") {
      const addr = h("input", { type: "text", size: 46, placeholder: "100.x.y.z:8801 or the primary's Tailscale name", value: WZ.primaryAddr, "aria-label": "primary machine address" }), out = h("div", { class: "note" });
      const peers = (WZ.info?.tailscale?.peers || []);
      body.append(h("p", {}, "Where is your primary machine? Use its Tailscale address or name (the primary's wizard shows it), then check that PTorrent answers there."),
        peers.length ? h("div", { class: "note" }, "On your tailnet: ", ...peers.map((p) => h("button", { style: "margin:0 4px 4px 0", onclick: () => { addr.value = `${p.ip4}:8801`; } }, p.short))) : null,
        h("div", { class: "field" }, h("label", {}, "Primary machine"), addr,
          h("button", { onclick: async () => {
            out.textContent = "checking…"; WZ.primaryAddr = addr.value.trim();
            try { const r = await api("wizard_api", { method: "POST", json: { action: "probe", address: addr.value.trim() } }); WZ.probe = r; out.replaceChildren(span(r.ptorrent ? "✓ " : "✗ ", "", `color:${r.ptorrent ? "var(--ok)" : "var(--bad)"}`), r.detail, r.ptorrent ? "" : ". Is the primary running, on Tailscale, and listening on it (its wizard: “Answer on my Tailscale address too”)?"); }
            catch (e) { out.textContent = e.message; } } }, "Check")), out);
    } else if (title === "Join") {
      const a = WZ.probe?.address || "";
      body.append(h("p", {}, "Ask the primary machine for a QR code (Users & identity ▸ New device QR), then either scan it with this device's camera, or open a picture of it."), pictureJoinButton(),
        a ? h("p", {}, "Or open the primary machine's page and use its join screen: ", h("a", { href: a, target: "_blank", rel: "noopener" }, a)) : null,
        h("p", { class: "note" }, "If the primary asks for six digits, they come from the authenticator app you set up there."));
    } else if (title === "Finish") {
      body.append(h("p", {}, "Once the primary machine approves this device, open the primary machine's page from here whenever you want to watch or control your downloads."),
        WZ.probe?.address ? h("p", {}, "Your primary machine: ", h("a", { href: WZ.probe.address, target: "_blank", rel: "noopener" }, WZ.probe.address)) : null);
    }
  }
  main.replaceChildren(h("section", { class: "page" }, h("div", { class: "scrollbox" }, h("h2", {}, "Setup wizard"),
    WZ.role ? h("div", { class: "note" }, `${WZ.role === "primary" ? "First machine" : "Joining a primary machine"} · step ${WZ.i + 1} of ${steps.length}: `, h("b", {}, title)) : null, body,
    h("div", { style: "display:flex;gap:8px;margin:14px 0;flex-wrap:wrap" }, back, next, WZ.i > 0 ? h("button", { onclick: () => finish(true) }, "Skip the rest") : null))));
}
PAGES.wizard = { async mount() { WZ.i = 0; WZ.role = ""; await wzLoad(); wzRender(); }, refresh() {} };
async function maybeWizard() {
  try { const w = await api("wizard_api"); WZ.info = w; if (!w.state.completed && !w.state.skipped && new URLSearchParams(location.search).get("nowizard") !== "1") go("wizard"); } catch { /* the wizard is optional */ }
}

// A device that scanned a QR code: show the join screen, get its own credential, wait for a trusted device to approve it, then open the app.
async function enrolScreen(code) {
  const name = h("input", { type: "text", value: (navigator.userAgentData?.platform || navigator.platform || "device").slice(0, 40), size: 24, "aria-label": "device name" });
  const kind = h("select", {}, ["phone", "browser", "desktop"].map((k) => h("option", {}, k)));
  const otp = h("input", { type: "text", size: 8, maxlength: 7, inputmode: "numeric", placeholder: "123456", autocomplete: "one-time-code", "aria-label": "six-digit code" });
  const msg = h("p", { class: "note" }), btn = h("button", {}, "Request access");
  const wait = (cred) => {
    msg.textContent = "Waiting for a trusted device to approve this one…"; btn.disabled = true;
    const poll = async () => {
      try {
        const r = await api("device_enroll_status", { method: "POST", json: { id: cred.id, token: cred.token } });
        if (r.status === "active") { try { sessionStorage.setItem("ptorrent.token", cred.token); } catch {} location.replace(location.pathname + location.search); return; }
        if (r.status === "revoked") { msg.textContent = "This request was denied or revoked."; try { localStorage.removeItem("ptorrent.device"); } catch {} return; }
      } catch (e) { msg.textContent = `Cannot reach the daemon: ${e.message}`; }
      setTimeout(poll, 3000);
    };
    poll();
  };
  btn.onclick = async () => {
    try {
      const r = await api("device_enroll", { method: "POST", json: { code, name: name.value.trim(), kind: kind.value, otp: otp.value.trim() } });
      const cred = { id: r.device_id, token: r.token, daemon: r.daemon_id };
      try { localStorage.setItem("ptorrent.device", JSON.stringify(cred)); } catch { msg.textContent = "This browser cannot keep the credential (private window?): it will work for this tab only."; }
      wait(cred);
    } catch (e) { msg.textContent = e.message; }
  };
  $("#main").replaceChildren(h("div", { class: "scrollbox" }, h("h2", {}, "Join this PTorrent"),
    h("p", {}, "You scanned a QR code from a trusted device. This device gets its own credential; a trusted device then approves it."),
    h("div", { class: "field" }, h("label", {}, "Name this device"), name, kind),
    h("div", { class: "field" }, h("label", {}, "Six-digit code from your authenticator (if you set one up)"), otp), btn, msg));
}

(async () => {
  paintTheme(localTheme());                                   // the cached theme at once (no flash); the engine's ptorrent.settings is read as soon as the session token is known
  const fragp = new URLSearchParams(location.hash.slice(1));
  if (fragp.get("enroll")) { const code = fragp.get("enroll"); history.replaceState(null, "", location.pathname + location.search); return enrolScreen(code); }
  // A new token pasted into a tab that is already open only changes the #fragment, which does not reload the page: take it and reload.
  addEventListener("hashchange", () => {
    const f = new URLSearchParams(location.hash.slice(1));
    if (f.get("token")) { Session.init(); location.reload(); }
    else if (f.get("enroll")) location.reload();                 // an invite link opened in this tab (e.g. from a picture of its QR): the boot code shows the join screen
  });
  const haveToken = Session.init();
  if (Daemon.hosted && (!Daemon.base || !haveToken)) return connectScreen();               // the copy on GitHub Pages: ask which daemon is yours
  if (!haveToken) {
    $("#main").replaceChildren(h("div", { class: "scrollbox" }, h("h2", {}, "No session token"),
      h("p", {}, "Open this page as …/PTorrent/#token=<token>. The token is in ~/.config/ptorrent/ptorrentd.token on the machine running ptorrentd."),
      h("p", {}, "Or join from a QR code another device shows you:"), pictureJoinButton()));
    return;
  }
  loadSettings();
  startPresence({ onCounts: (c) => { People.unread = c.unread; People.incoming = c.incoming; renderSidebar(); } });
  if (fragp.get("signin")) { try { await orcidSignIn(await api("orcid_settings")); } catch (e) { toast(`ORCID sign-in: ${e.message}`, true); } return; }     // handed over from another origin (see orcidSignIn)
  try { await Store.refresh(); } catch (e) {
    if (e.code === 401) {                                            // a token the daemon does not accept: say what happened and the three ways out
      $("#main").replaceChildren(h("div", { class: "scrollbox help" }, h("h2", {}, "Your session token is missing or out of date"),
        h("p", {}, "The daemon (ptorrentd) accepts only the token it gave this session. A new token is made whenever it is started without ", h("code", {}, "--keep-token"), ", and this tab's old one was dropped."),
        h("ol", {},
          h("li", {}, "Open the address ptorrentd printed when it started: it ends in ", h("code", {}, "#token=…"), "."),
          h("li", {}, "Or, from the repository, run ", h("code", {}, "releases/web/tools/open_app.sh"), ": it reads the token file and opens this app in your browser with it (it does not print the token)."),
          h("li", {}, "Or open ", h("code", {}, "http://localhost/PTorrent/#token=") , " followed by the contents of ", h("code", {}, "~/.config/ptorrent/ptorrentd.token"), " (the service's token file).")),
        h("p", { class: "note" }, "The token is a password for this computer's PTorrent: it goes only in the address fragment (never sent to a server) and is kept for this tab only.")));
      return;
    }
    $("#main").replaceChildren(h("div", { class: "scrollbox" }, h("h2", {}, "Cannot reach the engine"), h("p", { class: "note gap" }, e.message))); return;
  }
  Store.on((why) => {
    renderStatus();
    if (why === "snapshot") { renderSidebar(); PAGES[UI.page].refresh?.(); DL.load(); }
    if (why === "event" && UI.page === "log") PAGES.log.refresh?.();
  });
  const back = await orcidReturn();
  loadProfile(); Store.connect();
  if (back) setTimeout(() => toast(back.ok ? `ORCID verified: ${back.r.orcid}${back.r.name ? " (" + back.r.name + ")" : ""}` : `ORCID sign-in failed: ${back.msg}`, !back.ok), 400);
  const [p, f] = (location.hash.slice(1) || "jobs").split("/");
  go(PAGES[p] ? p : "jobs", f || "all"); renderStatus();
  maybeWizard();
  if (new URLSearchParams(location.search).get("selftest") === "1") runSelftest();
})();

// Settings ▸ Google: the "Desktop app" client used to verify an email address. Paste the JSON Google's console downloads, or the id and secret.
async function googleSettings() {
  const g = (await api("google_settings").catch(() => null)) || {};
  const id = h("input", { type: "text", size: 60, value: g.client_id || "", placeholder: "…apps.googleusercontent.com" });
  const secret = h("input", { type: "password", size: 40, placeholder: g.secret_set ? "set (type to replace)" : "client secret" });
  return h("div", {}, h("div", { class: "field" }, h("label", {}, "Client id"), id), h("div", { class: "field" }, h("label", {}, "Client secret"), secret),
    h("button", { onclick: async () => {
      try { await api("google_settings", { method: "POST", json: { client_id: id.value.trim(), client_secret: secret.value.trim() } }); secret.value = ""; toast("Google client saved on this device"); }
      catch (e) { toast(`Google settings: ${e.message}`, true); }
    } }, "Save Google client"),
    h("div", { class: "note" }, "Google Cloud console ▸ Clients ▸ Create client ▸ Desktop app. Only your email address is requested. The secret stays on this device."));
}
