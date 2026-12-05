// rpc.js: the page's only door to the core. JSON-RPC 2.0 over api/rpc (RELATIVE URL: works at /PTorrent/ and :8801/),
// server-sent events over api/events (id = engine seq, so a reconnect replays), and a Store the views render from.
// The page never re-implements core behaviour: σ-faces, preflight, classification and j_expr all come from the core.
"use strict";

// Where the daemon is. A page the daemon itself serves (http://127.0.0.1:8801/, http://localhost/PTorrent/) calls it by RELATIVE address, as always. The copy on GitHub Pages
// (https://michaelrendier.github.io/PTorrent/app/) cannot: it calls the researcher's OWN daemon at the address kept here (a public ip:port, a Tailscale address, or https://name).
// The address is not a secret (localStorage); the session token is (sessionStorage only: every page under michaelrendier.github.io shares one localStorage).
export const Daemon = {
  hosted: /\.github\.io$/.test(location.hostname),
  get base() { try { return localStorage.getItem("ptorrent.daemon") || ""; } catch { return ""; } },
  set(addr) { try { if (addr) localStorage.setItem("ptorrent.daemon", Daemon.normalize(addr)); else localStorage.removeItem("ptorrent.daemon"); } catch { /* private mode: the page asks again */ } },
  url(path) { return Daemon.hosted ? Daemon.base + path : path; },
  /** "100.64.0.5:8801", "host:port" or "https://name[/prefix]" -> "scheme://host[:port][/prefix]/" (a bare host gets http and port 8801, like the daemon's own rule). */
  normalize(text) {
    let s = String(text || "").trim(); const bare = !/^[a-z]+:\/\//i.test(s);
    if (!s || /[\s\\]/.test(s)) throw new Error("an address like 100.64.0.5:8801 or https://my-machine.example.ts.net is required");
    const u = new URL(bare ? "http://" + s : s);
    if (!/^https?:$/.test(u.protocol) || !u.hostname) throw new Error("the address must be http:// or https:// (or just host:port)");
    if (u.username || u.password || u.search || u.hash) throw new Error("the address cannot contain a user name, password, query or #fragment");
    return `${u.protocol}//${u.host.includes(":") || !bare || u.port ? u.host : u.host + ":8801"}${u.pathname.replace(/\/+$/, "")}/`;
  },
  /** An http address that the browser will refuse to call from an https page (mixed content): everything except this machine itself. */
  blockedAsMixed(base) { try { const u = new URL(base); return location.protocol === "https:" && u.protocol === "http:" && !["localhost", "127.0.0.1", "[::1]"].includes(u.hostname); } catch { return false; } },
};

export const Session = {
  token: null,
  init() {
    const frag = new URLSearchParams(location.hash.slice(1));
    if (frag.get("daemon") && Daemon.hosted) { try { Daemon.set(frag.get("daemon")); } catch { /* a bad address in the link is ignored: the connect screen asks */ } }
    if (frag.get("token")) {                          // token arrives in the fragment (never sent to a server) ...
      sessionStorage.setItem("ptorrent.token", frag.get("token"));
      history.replaceState(null, "", location.pathname + location.search);   // ... and leaves the address bar at once
    }
    this.token = sessionStorage.getItem("ptorrent.token");
    if (!this.token) {                                 // a device enrolled by QR keeps its own long-lived credential in this browser
      try { const c = JSON.parse(localStorage.getItem("ptorrent.device") || "null"); if (c && typeof c.token === "string") this.token = c.token; } catch { /* no stored credential */ }
    }
    return !!this.token;
  },
};

export class RpcError extends Error {
  constructor(message, code, data) { super(message); this.code = code; this.data = data; }
}

let nextId = 1;
export async function rpc(method, params = {}) {
  const r = await fetch(Daemon.url("api/rpc"), {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-PTorrent-Token": Session.token || "" },
    body: JSON.stringify({ jsonrpc: "2.0", id: nextId++, method, params }),
  });
  let body;
  try { body = await r.json(); } catch { throw new RpcError(`HTTP ${r.status}: not JSON`, r.status); }
  if (r.status === 401) { try { sessionStorage.removeItem("ptorrent.token"); } catch { /* nothing to clear */ } throw new RpcError("session token missing or out of date", 401); }    // a stale token is dropped, not kept
  if (!r.ok) throw new RpcError(`HTTP ${r.status}: ${body.detail || body.error}`, r.status);
  if (body.error) throw new RpcError(body.error.message, body.error.code, body.error.data);
  return body.result;
}

// api(): the non-JSON-RPC endpoints (profile, avatar). Same token, same relative URL; JSON in/out unless `raw` is given.
export async function api(path, { method = "GET", json, raw, blob } = {}) {
  const headers = { "X-PTorrent-Token": Session.token || "" };
  let body;
  if (json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(json); }
  else if (raw !== undefined) { headers["Content-Type"] = "application/octet-stream"; body = raw; }
  const r = await fetch(Daemon.url("api/" + path), { method, headers, body });
  if (!r.ok) {
    let msg = `HTTP ${r.status}`;
    try { const e = await r.json(); msg = e.detail || e.error || msg; } catch {}
    throw new RpcError(msg, r.status);
  }
  return blob ? r.blob() : r.json();
}

// Store: one snapshot, then events folded in by seq. Views subscribe and re-render; nothing else holds state.
export const Store = {
  snap: null, seq: 0, events: [], listeners: new Set(), conn: "offline", maxEvents: 5000,
  on(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); },
  emit(why) { for (const fn of this.listeners) fn(why); },
  async refresh() {
    this.snap = await rpc("snapshot");
    this.emit("snapshot");
  },
  connect() {
    // named=0: every kind arrives at onmessage (named SSE events only reach listeners registered by exact name).
    // Start near the end of the event log (the Log page keeps maxEvents): replaying it all from 0 sent 87,215 events on every page load.
    if (!this.seq && this.snap?.events_seq) this.seq = Math.max(0, this.snap.events_seq - this.maxEvents);
    let es = null, heard = Date.now();
    let pending = null;                               // coalesce bursts: one snapshot refresh per 300 ms at most
    const soon = () => { if (!pending) pending = setTimeout(() => { pending = null; this.refresh().catch(() => {}); }, 300); };
    const onEvent = (ev) => {
      heard = Date.now();
      const data = JSON.parse(ev.data);
      if (data.kind === "STATE") return soon();       // the daemon's regular update: redraw, nothing to log
      this.seq = data.seq;
      this.events.push(data);
      if (this.events.length > this.maxEvents) this.events.splice(0, this.events.length - this.maxEvents);
      this.emit("event");
      soon();
    };
    const open = () => {
      es?.close(); heard = Date.now();
      es = new EventSource(Daemon.url(`api/events?since=${this.seq}&named=0&token=${encodeURIComponent(Session.token)}`));
      es.onmessage = onEvent;
      es.onopen = () => { this.conn = "live"; this.emit("conn"); soon(); };
      es.onerror = () => { this.conn = "reconnecting"; this.emit("conn"); };   // EventSource retries; Last-Event-ID replays
    };
    open();
    // The daemon speaks at least every 5 s.  Silence for 20 s means the stream is dead (EventSource gives up for good after some errors): open a new one.
    setInterval(() => { if (Date.now() - heard > 20000) { this.conn = "reconnecting"; this.emit("conn"); soon(); open(); } }, 5000);
    return es;
  },
};
