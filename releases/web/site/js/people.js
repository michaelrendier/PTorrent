// people.js: the presence light, the Friends page, the chat window, and the verified-email marks (Cody 2026-12-01).
// Everything here only renders and calls the daemon (presence_api, friends_api, chat_api, email_api); the rules (who is a friend, what is shared, what is encrypted) live in ptorrentd/peers.py.
"use strict";
import { api, Daemon } from "./rpc.js";
import { $, h, span, toast } from "./dom.js";

const LABEL = { online: "ONLINE", passive: "PASSIVE", offline: "OFFLINE" };
const COLOR = { online: "green", passive: "yellow", offline: "red" };
const asTime = (iso) => (iso ? iso.replace("T", " ").slice(0, 16) : "");

// ── the light under the profile menu: green ONLINE, yellow PASSIVE, red OFFLINE; a click cycles red → yellow → green → automatic ──
export const Presence = { status: null, lastInput: Date.now(), counts: { unread: 0, incoming: 0 } };

export function startPresence({ onCounts } = {}) {
  const um = $("#usermenu")?.parentElement;
  if (!um || $("#presence")) return;
  const dot = h("i", { class: "light-dot" }), label = h("span", { id: "light-label" }, "OFFLINE");
  const btn = h("button", { id: "light", class: "light red", "aria-live": "polite" }, dot);
  const marks = h("div", { id: "idmarks" });
  const wrap = h("div", { id: "presence" }, btn, label, marks);
  um.append(wrap);
  const paint = (s) => {
    Presence.status = s;
    btn.className = `light ${s.color}${s.mode === "manual" ? " manual" : ""}`;
    label.textContent = s.label;
    btn.title = `${s.label} (${s.mode === "manual" ? "set by you" : "automatic"}). Click to change: red OFFLINE, yellow PASSIVE, green ONLINE, then automatic.` +
      ` Automatic: green while this window is focused and in use; yellow while it is open but not in use; red once the app has been closed for a while.`;
    btn.setAttribute("aria-label", btn.title);
  };
  btn.addEventListener("click", async () => { try { paint(await api("presence_api", { method: "POST", json: { action: "cycle" } })); } catch (e) { toast(`presence: ${e.message}`, true); } });
  for (const ev of ["pointerdown", "keydown", "wheel", "touchstart", "pointermove"]) addEventListener(ev, () => { Presence.lastInput = Date.now(); }, { passive: true });
  const beat = async () => {
    try {
      paint(await api("presence_api", { method: "POST", json: { action: "heartbeat", focused: document.hasFocus() && !document.hidden, idle_s: Math.round((Date.now() - Presence.lastInput) / 1000) } }));
      await paintMarks();
      const f = await api("friends_api");
      Presence.counts = { unread: f.friends.reduce((a, x) => a + (x.unread || 0), 0), incoming: f.friends.filter((x) => x.state === "incoming").length };
      if (onCounts) onCounts(Presence.counts);
    } catch { /* the daemon is not answering: the connection chip says so */ }
  };
  addEventListener("focus", beat); addEventListener("blur", beat); document.addEventListener("visibilitychange", beat);
  setInterval(beat, 30000); beat();
}

// ── the two marks under the light: an envelope only for a verified email, ORCID's iD icon only for an ORCID-signed verification (ORCID's icon is used unaltered and links to the record) ──
function envelope() {
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 20 16"); svg.setAttribute("width", "20"); svg.setAttribute("height", "16");
  for (const [tag, at] of [["rect", { x: 1, y: 1, width: 18, height: 14, rx: 2, fill: "#000", stroke: "#fff", "stroke-width": 1.5 }], ["path", { d: "M2 3l8 6 8-6", fill: "none", stroke: "#fff", "stroke-width": 1.5 }]]) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(at)) el.setAttribute(k, v);
    svg.append(el);
  }
  return svg;
}

export async function paintMarks() {
  const box = $("#idmarks");
  if (!box) return;
  const [email, orcid] = await Promise.all([api("email_api").catch(() => null), api("orcid_status").catch(() => null)]);
  const kids = [];
  if (email?.emails?.some((r) => r.verified)) kids.push(h("span", { class: "idmark", role: "img", title: "Email verified", "aria-label": "Email verified" }, envelope()));
  if (orcid?.state === "VERIFIED") kids.push(h("a", { class: "idmark", href: `https://orcid.org/${orcid.orcid}`, target: "_blank", rel: "noopener", title: `ORCID verified: https://orcid.org/${orcid.orcid}`, "aria-label": `View ORCID record - ${orcid.orcid}` },
    h("img", { src: "img/orcid-id.svg", alt: "ORCID iD", width: 16, height: 16 })));
  box.replaceChildren(...kids);
}

// ── verified email: the blue check, the ORCID cross-check, and the buttons that make them ──
export function emailMarks(list, status, { onChange } = {}) {
  const rows = Object.fromEntries((status?.emails || []).map((r) => [r.email.toLowerCase(), r]));
  if (!list.length) return "–";
  return h("div", {}, list.map((e) => {
    const r = rows[e.toLowerCase()];
    const kids = [span(e)];
    if (r?.verified) {
      kids.push(h("span", { class: "vcheck", title: r.method === "google" ? `Verified ${asTime(r.at)} by Google sign-in.` : `Verified ${asTime(r.at)}: you opened the one-time link sent to this address.` }, "✔"));
      kids.push(r.orcid_listed === true ? span("also on your ORCID record", "vnote ok")
        : r.orcid_listed === false ? h("span", { class: "vnote", title: "ORCID shows only emails their owner made public, so this means exactly that and no more." }, "not public on your ORCID record")
        : span("not cross-checked (sign in with ORCID)", "vnote"));
    } else {
      if (/@(gmail|googlemail)\.com$/i.test(e) || status?.google_ready) kids.push(h("button", { class: "vbtn", title: "Sign in with Google; Google confirms the address. No email is sent. Use a browser on the computer where PTorrent runs.", onclick: async () => {
        try { window.open((await api("google_begin", { method: "POST", json: { email: e } })).authorize_url, "_blank", "noopener"); }
        catch (er) { toast(er.message, true); }
      } }, "Verify with Google"));
      kids.push(h("button", { class: "vbtn", title: "Email a one-time link to this address; opening it marks the address verified.", onclick: async (ev) => {
        ev.target.disabled = true;
        try {
          const base = Daemon.hosted ? Daemon.base : location.origin + location.pathname.replace(/[^/]*$/, "");
          const r2 = await api("email_api", { method: "POST", json: { action: "start", email: e, base } });
          toast(r2.state === "sent" ? `A link was sent to ${e}. Open it on the computer where PTorrent runs; it works once, for 24 hours.`
            : `The message to ${e} is queued: ${r2.problems.join("; ") || "the mailer is not ready"}.`, r2.state !== "sent");
          if (onChange) onChange(true);
        } catch (er) { toast(er.message, true); ev.target.disabled = false; }
      } }, "Send link…"));
    }
    return h("div", { class: "email-row" }, kids);
  }));
}

// ── a dialog shell shared by chat and contact ──
function dialog(title, body, { wide } = {}) {
  const close = () => { back.remove(); document.removeEventListener("keydown", esc); };
  const esc = (e) => { if (e.key === "Escape") close(); };
  const back = h("div", { class: "dlg-back", role: "dialog", "aria-label": title, onclick: (e) => { if (e.target === back) close(); } },
    h("div", { class: "dlg", style: wide ? "width:min(560px,94vw)" : "" }, h("h2", {}, title), body, h("div", { style: "display:flex;justify-content:flex-end;margin-top:8px" }, h("button", { onclick: close }, "Close"))));
  document.addEventListener("keydown", esc); document.body.append(back);
  return { close, back };
}

export function contactDialog(f) {
  const body = h("div", {}, h("div", { class: "note" }, "asking their daemon…"));
  dialog(`${f.name || f.email}: what they let you see`, body);
  api("friends_api", { method: "POST", json: { action: "contact", id: f.id } }).then((r) => {
    const p = r.profile || {}, rows = Object.entries(p).filter(([, v]) => v && (!Array.isArray(v) || v.length));
    body.replaceChildren(...[
      h("div", { class: "note" }, r.shared ? "They ticked Share for you: this is their contact information." : "They have NOT shared their contact details with you: this is only their public profile."),
      h("dl", { class: "kv" }, rows.flatMap(([k, v]) => [h("dt", {}, k.replace("_", " ")), h("dd", {}, Array.isArray(v) ? v.map((x) => h("div", {}, x, (r.verified_emails || []).includes(String(x).toLowerCase()) ? h("span", { class: "vcheck", title: "They verified this address by link." }, "✔") : null)) : String(v))])),
      rows.length ? null : h("div", { class: "note" }, "Nothing there yet.")].flat().filter((x) => x != null));
  }).catch((e) => body.replaceChildren(h("div", { class: "note bad" }, e.message)));
}

// ── the chat window: text only, end to end encrypted, one per friend ──
export function chatDialog(f, refresh) {
  const log = h("div", { class: "chatlog", "aria-live": "polite" }), box = h("textarea", { rows: 2, maxlength: 4000, placeholder: "Write a message (Enter sends, Shift+Enter for a new line)", style: "width:100%" });
  const state = h("div", { class: "note" }, `End-to-end encrypted between your daemon and theirs. Safety code ${f.safety_code}: if you read it aloud and it matches theirs, nobody swapped a key.`);
  let since = 0, stopped = false, timer = null, first = true;
  const draw = (m) => log.append(h("div", { class: `msg ${m.dir}` }, h("div", { class: "bubble" }, m.text), h("div", { class: "meta" },
    asTime(m.ts), m.dir === "out" ? ` · ${m.state === "delivered" ? "delivered" : m.state === "expired" ? "EXPIRED: not delivered in 14 days" : "waiting: they are not reachable, it will be sent when they are"}` : "")));
  const pull = async () => {
    if (stopped) return;
    try {
      const r = await api(`chat_api?friend=${encodeURIComponent(f.id)}&since=0&read=1`);
      const stick = log.scrollTop + log.clientHeight >= log.scrollHeight - 30;
      log.replaceChildren(); r.messages.forEach(draw); since = r.next;
      if (stick || first) log.scrollTop = log.scrollHeight;
      first = false;
    } catch (e) { state.textContent = e.message; state.classList.add("bad"); }
    timer = setTimeout(pull, 3000);
  };
  const send = async () => {
    const text = box.value.trim(); if (!text) return;
    box.value = "";
    try { await api("chat_api", { method: "POST", json: { friend: f.id, text } }); clearTimeout(timer); first = true; pull(); }
    catch (e) { box.value = text; toast(e.message, true); }
  };
  box.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
  const d = dialog(`Chat with ${f.name || f.email}`, h("div", {}, state, log, box, h("div", { style: "margin-top:6px" }, h("button", { onclick: send }, "Send"))), { wide: true });
  new MutationObserver(() => { if (!d.back.isConnected) { stopped = true; clearTimeout(timer); if (refresh) refresh(); } }).observe(document.body, { childList: true });
  pull(); box.focus();
}

// ── the Friends page ──
const orcidSearch = (q) => window.open(`https://orcid.org/orcid-search/search?searchQuery=${encodeURIComponent(q)}`, "_blank", "noopener");

export const FriendsPage = {
  async mount(main, { onCounts } = {}) {
    const box = h("div", { class: "scrollbox" });
    main.replaceChildren(h("section", { class: "page" }, box));
    const lists = h("div", {});
    let data;
    try { data = await api("friends_api"); } catch (e) { box.append(h("h2", {}, "Friends"), h("div", { class: "note bad" }, e.message)); return; }
    const wz = await api("wizard_api").catch(() => null);
    const ts = wz?.tailscale, listening = !!wz?.network?.listen_tailscale;

    // my address: where a friend's daemon reaches mine
    const addr = h("input", { type: "text", size: 36, value: data.me.address || "", placeholder: "100.64.0.5:8801 or https://my-machine.example.ts.net", "aria-label": "my address" });
    const saveAddr = async () => {
      try { await api("settings_file", { method: "POST", json: { my_address: addr.value.trim() } }); toast(addr.value.trim() ? "address saved: friends' daemons will use it to reach yours" : "address cleared"); }
      catch (e) { toast(`address: ${e.message}`, true); }
    };
    const tsRow = ts?.running && ts.self?.ip4 ? h("div", { style: "margin:6px 0;display:flex;gap:8px;flex-wrap:wrap;align-items:center" },
      h("button", { onclick: () => { addr.value = `${ts.self.ip4}:8801`; saveAddr(); } }, `Use my Tailscale address ${ts.self.ip4}:8801`),
      listening ? span("this daemon is listening on the Tailscale address", "note")
        : h("button", { title: "ptorrentd then answers on the Tailscale address as well as on this machine (it restarts)", onclick: async () => {
          try { await api("wizard_api", { method: "POST", json: { action: "listen", enable: true } }); toast("saved: restart ptorrentd (systemctl --user restart ptorrentd) and it will listen on the Tailscale address"); } catch (e) { toast(e.message, true); }
        } }, "Also listen on the Tailscale address")) : null;

    // add a friend
    const f = { email: h("input", { type: "email", size: 30, placeholder: "name@university.edu", "aria-label": "friend's email" }), orcid: h("input", { type: "text", size: 22, placeholder: "0000-0002-1825-0097 (optional)", "aria-label": "friend's ORCID iD" }),
      name: h("input", { type: "text", size: 22, placeholder: "their name (optional)", "aria-label": "friend's name" }), addr: h("input", { type: "text", size: 36, placeholder: "their address: ip:port or https://…", "aria-label": "friend's address" }) };
    const add = async () => {
      try {
        const r = await api("friends_api", { method: "POST", json: { action: "add", email: f.email.value.trim(), orcid: f.orcid.value.trim(), name: f.name.value.trim(), address: f.addr.value.trim() } });
        toast(r.delivered ? "friend request sent: they must approve it" : `request saved but not delivered: ${r.error}`, !r.delivered);
        if (r.delivered) for (const k of Object.values(f)) k.value = "";
        load(false);
      } catch (e) { toast(e.message, true); }
    };

    const draw = (d) => {
      const by = (st) => d.friends.filter((x) => st.includes(x.state));
      const dot = (p) => h("span", { class: `pdot ${p ? p.color : "red"}`, title: p ? `${p.label}${p.reachable === false ? " (their daemon did not answer)" : ""}` : "OFFLINE" });
      const incoming = by(["incoming"]), friends = by(["friends"]), outgoing = by(["outgoing"]), past = by(["declined", "removed"]);
      const who = (x) => h("div", {}, h("b", {}, x.name || x.email), x.name ? span(` ${x.email}`, "note") : null,
        x.orcid ? h("a", { href: `https://orcid.org/${x.orcid}`, target: "_blank", rel: "noopener noreferrer", title: "An iD the sender typed: the daemon cannot prove it is theirs.", style: "margin-left:6px" }, `ORCID ${x.orcid} (claimed)`) : null);
      const doit = (action, x, ok) => async () => { try { await api("friends_api", { method: "POST", json: { action, id: x.id } }); if (ok) toast(ok); load(false); } catch (e) { toast(e.message, true); } };
      lists.replaceChildren(...[
        incoming.length ? h("div", {}, h("h3", {}, `Waiting for your answer (${incoming.length})`),
          incoming.map((x) => h("div", { class: "frow" }, who(x), h("div", { class: "note" }, `their daemon: ${x.address}`),
            h("div", { style: "display:flex;gap:6px;margin-top:4px" }, h("button", { onclick: doit("approve", x, "approved: you are friends") }, "Approve"), h("button", { onclick: doit("decline", x, "declined") }, "Decline"))))) : null,
        h("h3", {}, `Friends (${friends.length})`),
        friends.length ? friends.map((x) => {
          const share = h("input", { type: "checkbox", checked: x.share ? "" : null, "aria-label": "share my contact information with this friend" });
          share.addEventListener("change", async () => { try { await api("friends_api", { method: "POST", json: { action: "share", id: x.id, share: share.checked } }); toast(share.checked ? `${x.name || x.email} can now see your contact information` : "sharing switched off"); } catch (e) { share.checked = !share.checked; toast(e.message, true); } });
          const code = h("span", { class: "note" }, "");
          return h("div", { class: "frow" }, h("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap" }, dot(x.presence), span(x.presence ? x.presence.label : "…", "plabel"), who(x)),
            h("div", { style: "display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:4px" },
              h("button", { onclick: () => chatDialog(x, () => load(false)) }, x.unread ? `Chat (${x.unread} new)` : "Chat"),
              h("label", { title: "Ticked: this friend can read your emails, school mailboxes, phone numbers, links and bio. Unticked: only your public profile." }, share, " Share my contact info"),
              h("button", { onclick: () => contactDialog(x) }, "Their info"),
              h("button", { title: "Compare this code with your friend's, by voice or in person: if it is the same on both sides, nobody swapped a key.", onclick: () => { code.textContent = `safety code ${x.safety_code}`; } }, "Safety code"), code,
              h("button", { onclick: () => { if (confirm(`Remove ${x.name || x.email} from your friends? Chat with them stops.`)) doit("remove", x, "removed")(); } }, "Remove")),
            x.queued ? h("div", { class: "note" }, `${x.queued} message(s) waiting until they are reachable`) : null);
        }) : h("div", { class: "note" }, "No friends yet. Add one below: you need their email and the address of their daemon."),
        outgoing.length ? h("div", {}, h("h3", {}, "Requests you sent"),
          outgoing.map((x) => h("div", { class: "frow" }, who(x), h("div", { class: "note" }, x.last_error ? `not delivered: ${x.last_error}` : "waiting for them to approve"),
            h("div", { style: "display:flex;gap:6px;margin-top:4px" }, h("button", { onclick: doit("resend", x, "sent again") }, "Send again"), h("button", { onclick: doit("remove", x, "cancelled") }, "Cancel"))))) : null,
        past.length ? h("details", {}, h("summary", {}, `Declined or removed (${past.length}): kept on record`), past.map((x) => h("div", { class: "note" }, `${x.name || x.email}: ${x.state}${x.updated ? " " + asTime(x.updated) : ""}`))) : null].flat().filter((x) => x != null));
      if (onCounts) { Presence.counts = { unread: friends.reduce((a, x) => a + (x.unread || 0), 0), incoming: incoming.length }; onCounts(Presence.counts); }
    };
    const load = async (poll) => {
      try { const d = poll ? await api("friends_api", { method: "POST", json: { action: "presence" } }) : await api("friends_api"); draw(d); } catch (e) { lists.replaceChildren(h("div", { class: "note bad" }, e.message)); }
    };

    box.append(...[                                                              // native append() would print an empty slot as the word "null"
      h("h2", {}, "Friends"),
      h("div", { class: "note" }, "Researchers you know. A friend request must be approved by the other person. Messages go straight from your daemon to theirs, end-to-end encrypted: there is no server in the middle."),
      h("h3", {}, "My address"),
      data.me.problem ? h("div", { class: "note bad" }, data.me.problem) : null,
      h("div", { style: "display:flex;gap:6px;flex-wrap:wrap" }, addr, h("button", { onclick: saveAddr }, "Save")),
      tsRow,
      h("details", {}, h("summary", {}, "How do friends reach me?"), h("div", { class: "note" },
        "Your daemon is reached at the address above. If your computer has a public address and an open port, type it as ip:port. If it is behind a home or office network, use Tailscale: it punches a hole out of any network " +
        "so two computers can talk directly. Install Tailscale on both machines, sign in, and use the 100.x.y.z address it gives each of you (the button above fills it in). " +
        "Your friend does the same and sends you their address. This page, the address you give and the daemon never touch a relay.")),
      h("h3", {}, "Add a friend"),
      h("div", { style: "display:flex;gap:6px;flex-wrap:wrap;align-items:center" }, f.email, f.orcid,
        h("button", { title: "Opens orcid.org's search in a new tab. Copy the iD you find back here.", onclick: () => orcidSearch(f.name.value.trim() || f.email.value.trim() || f.orcid.value.trim() || "") }, "Search ORCID ↗"), f.name),
      h("div", { style: "display:flex;gap:6px;flex-wrap:wrap;margin:6px 0" }, f.addr, h("button", { onclick: add }, "Send friend request")),
      h("div", { class: "note" }, "Their email is what identifies them. An ORCID iD is optional and is only a claim: the app cannot prove it. Your own email and name are sent with the request; your contact details are not, unless you tick Share afterwards."),
      lists].flat().filter((x) => x != null));
    await load(true);
    const t = setInterval(() => { if (!box.isConnected) return clearInterval(t); load(false); }, 15000);
    const t2 = setInterval(() => { if (!box.isConnected) return clearInterval(t2); load(true); }, 60000);
  },
};

// ── the presence settings (on the Settings page) ──
export async function presenceSettings() {
  const s = await api("settings_file").catch(() => ({ presence_passive_after_s: 300, presence_offline_after_s: 300 }));
  const mk = (key, label, note) => {
    const inp = h("input", { type: "number", min: 0.5, max: 10080, step: 0.5, value: (s[key] || 300) / 60, style: "width:6em", "aria-label": label });
    const save = async () => { try { await api("settings_file", { method: "POST", json: { [key]: Math.round(parseFloat(inp.value) * 60) } }); toast(`${label} saved`); } catch (e) { toast(e.message, true); } };
    return h("div", { class: "field" }, h("label", {}, label), inp, span(" minutes ", "note"), h("button", { onclick: save }, "Save"), h("div", { class: "note" }, note));
  };
  return h("div", {}, h("h3", {}, "Presence (the light at the top right)"),
    mk("presence_passive_after_s", "Passive after", "Green while this window is focused and you touched it within this time. After it, or whenever another window has focus, the light is yellow (PASSIVE)."),
    mk("presence_offline_after_s", "Offline after", "Red (OFFLINE) when the page has not been heard from for this long, that is, the app is not open."));
}
