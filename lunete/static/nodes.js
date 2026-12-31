// SPDX-License-Identifier: FSL-1.1-ALv2
// SPDX-FileCopyrightText: 2026 Alex Bubnov
"use strict";
/* Nodes: the programs connected to Lunete, what each one is running, and what travels between them.
   Every node is a circle; a click opens it in place into its card (services, a switch each, its numbers).
   The lines are drawn from the circles' and cards' own edges, so they stay attached while one grows.
   The server decides what exists (/api/nodes, see nodes.py); this file only draws it. A switch asks for a
   preview first (/api/nodes/switch), then confirms with the token the preview returned. */
(() => {
const N = { data: null, error: null, open: new Set(store.get("nodes.open", [])), prev: {}, said: {}, sub: null, sig: "",
  els: {}, stage: null, svg: null, labels: null, sentences: null, timer: null, raf: 0, loaded: false, over: null, at: null };
const DESIGN_W = 1240, DESIGN_H = 800, LIST_BELOW = 1120;
const CARD_W = { hub: 330, node: 300, out: 180 };  // an open card's width
// Where each circle sits on the map (centre, in a 1240 x 780 drawing), and how big it is closed. Unknown nodes get a row below.
const SLOTS = {
  ninshubur: { x: 500, y: 430, d: 150 }, euboulia: { x: 500, y: 110, d: 116 }, lunete: { x: 900, y: 110, d: 116 },
  trioditis: { x: 900, y: 430, d: 132 }, ollama: { x: 500, y: 720, d: 116 },
  web: { x: 100, y: 430, d: 100 }, "claude-code": { x: 1150, y: 260, d: 96 }, cloud: { x: 1150, y: 620, d: 96 },
};
const ORDER = ["ninshubur", "euboulia", "lunete", "trioditis", "ollama", "web", "claude-code", "cloud"];
// Which side of each circle a line leaves and enters: r(ight), l(eft), t(op), b(ottom).
const SIDES = {
  "web-ninshubur": ["r", "l"], "ninshubur-euboulia": ["t", "b"], "euboulia-trioditis": ["r", "l"], "trioditis-lunete": ["t", "b"],
  "ninshubur-trioditis": ["r", "l"], "ninshubur-ollama": ["b", "t"], "trioditis-ollama": ["b", "r"],
  "claude-code-trioditis": ["b", "r"], "trioditis-cloud": ["b", "l"],
};
const WORD = { on: "on", stopped: "stopped", attention: "needs a look", unknown: "can't see" };
const NUMWORDS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"];
// Whatever changes a card's size (opening, a preview, a font arriving late) redraws the lines from where the cards really are.
// While cards spring (N.raf), every frame already draws them.
const watch = new ResizeObserver(() => { if (!N.raf && !N.drawQueued) { N.drawQueued = true; requestAnimationFrame(() => { N.drawQueued = false; draw(); }); } });
const svgEl = (tag, attrs) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v); return e; };
const ticks = text => String(text).split(/`([^`]+)`/).map((t, i) => (i % 2 ? h("code", { text: t }) : t));  // `like this` is a unit name or a command: shown as code
const hhmm = ts => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/* Each state's status mark (icons.js), beside its word: they differ by shape, not only by colour. */
const STATE_ICONS = { on: "ok", stopped: "danger", attention: "warn", unknown: "none" };
VIEWS.nodes = { label: "Nodes", tip: "The programs connected to Lunete: what each one is running, what travels between them, and a switch for the services you may turn on or off.", onShow, openCard };

/* ------------------------------------------------------------------ loading */
async function load() {
  try {
    const r = await fetch("/api/nodes", { cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    const d = await r.json();
    N.error = null; N.loaded = true;
    const sig = JSON.stringify({ ...d, read_at: 0, stale: 0 });
    const same = sig === N.sig; N.sig = sig; N.data = d;
    if (!same) render(); else paintStamp();
  } catch (e) {
    N.error = "Couldn't read the nodes: " + e.message;
    if (!N.data) render(); else paintStamp();
  }
}
function startPolling() { stopPolling(); N.timer = setInterval(() => { if (currentTab === "nodes" && !document.hidden) load(); }, 8000); }
function stopPolling() { if (N.timer) clearInterval(N.timer); N.timer = null; }
function subOf(hash) { return /^#nodes\/ninshubur\/?$/.test(hash || "") ? "ninshubur" : null; }
/* Another tab (the Dashboard) opens one program's card: open it, show Nodes, and put the focus on it. */
function openCard(id) {
  if (!N.open.has(id)) { N.open.add(id); persist(); }
  N.focus = id;
  if (/^#nodes\//.test(location.hash)) history.replaceState(null, "", "#nodes");  // the map, not Ninshubur's own page
  showTab("nodes");
}
function onShow() {
  N.sub = subOf(location.hash);
  if (!N.sub && /^#nodes\//.test(location.hash)) history.replaceState(null, "", "#nodes");  // an address that isn't a page here
  render(); load(); startPolling();
}
addEventListener("hashchange", () => {
  if (!/^#nodes(\/|$)/.test(location.hash)) return;
  if (currentTab !== "nodes") return showTab("nodes");
  N.sub = subOf(location.hash); render();
});
addEventListener("resize", () => { if (currentTab === "nodes") { if (N.sub) fitFrame(); else layout(false); } });
document.addEventListener("visibilitychange", () => { if (!document.hidden && currentTab === "nodes") load(); });

/* ------------------------------------------------------------------ the page */
function render() {
  const slot = $("#nodes-slot"), intro = $("#nodes-intro");
  if (!slot) return;
  intro.hidden = !!N.sub;
  if (N.sub) return renderPage(slot);
  N.frame = null;
  if (!N.stage || !slot.contains(N.stage)) buildStage(slot);
  const d = N.data;
  if (!d) { paintHead(); N.stage.classList.add("empty"); N.stage.firstChild.textContent = N.error || "Reading the machine…"; return; }
  N.stage.classList.remove("empty"); N.stage.firstChild.textContent = "";
  const nodes = d.nodes.slice().sort((a, b) => (ORDER.indexOf(a.id) + 1 || 99) - (ORDER.indexOf(b.id) + 1 || 99));
  for (const id of Object.keys(N.els)) if (!nodes.some(n => n.id === id)) { N.els[id].root.remove(); delete N.els[id]; }
  for (const n of nodes) paintNode(n);
  const roots = nodes.map(n => N.els[n.id].root), now = N.stage.querySelectorAll(":scope > .nd");
  if (roots.some((r, i) => r !== now[i])) N.stage.append(...roots);  // the Tab order is the reading order; moved only when it changed, because a moved element loses the focus
  N.stage.append(N.legend);
  paintHead(); layout(false);
  const want = N.focus && N.els[N.focus];
  if (want) { N.focus = null; want.toggle.focus({ preventScroll: true }); want.root.scrollIntoView({ block: "nearest" }); }
}
function buildStage(slot) {
  N.els = {};
  N.stage = h("div", { class: "nodes-stage" }, h("p", { class: "nodes-msg", role: "status" }));
  N.svg = svgEl("svg", { class: "nodes-lines", "aria-hidden": "true" });
  N.labels = h("div", { class: "nodes-labels" });
  N.sentences = h("ul", { class: "nodes-sentences", "aria-label": "What travels between the nodes" });
  N.legend = legend();
  N.stage.append(N.svg, N.labels, N.sentences);
  slot.replaceChildren(N.stage);
  N.stage.addEventListener("keydown", e => {
    if (e.key !== "Escape") return;
    const root = e.target.closest && e.target.closest(".nd"); if (!root) return;
    const id = root.dataset.id;
    if (N.prev[id]) { dropPreview(id); e.stopPropagation(); return; }
    if (N.open.has(id)) { setOpen(id, false); N.els[id].toggle.focus(); e.stopPropagation(); }
  });
  N.over = N.at = null;
  const over = id => { N.over = id; pointAt(); }, nodeOf = t => { const root = t && t.closest && t.closest(".nd"); return root ? root.dataset.id : null; };
  N.stage.addEventListener("pointerover", e => { if (e.pointerType !== "touch") over(nodeOf(e.target)); });
  N.stage.addEventListener("pointerleave", () => over(null));
  N.stage.addEventListener("focusin", pointAt);
  N.stage.addEventListener("focusout", () => requestAnimationFrame(pointAt));
}
/* Pointing at a node, or reaching it with the keyboard, keeps the lines it has and fades the rest. The words on them stay. */
function pointAt() {
  const f = document.activeElement, root = f && f.matches(":focus-visible") && f.closest(".nd");
  N.at = N.over || (root && N.stage && N.stage.contains(root) ? root.dataset.id : null);
  if (N.svg) for (const p of N.svg.children) p.classList.toggle("dim", dimmed(p.dataset));
}
const dimmed = k => !!N.at && !!N.els[N.at] && k.from !== N.at && k.to !== N.at;
function paintHead() {
  const d = N.data, nodes = d ? d.nodes.filter(n => !n.outside) : [];
  $("#nodes-count").textContent = d ? `${NUMWORDS[nodes.length] || nodes.length} node${nodes.length === 1 ? "" : "s"} on this machine` : "Nodes";
  const all = $("#nodes-all"); const ids = d ? d.nodes.map(n => n.id) : [];
  const allOpen = ids.length > 0 && ids.every(i => N.open.has(i));
  all.textContent = allOpen ? "Fold all" : "Open all"; all.disabled = !ids.length; all.setAttribute("aria-pressed", String(allOpen));
  const note = $("#nodes-note");
  note.textContent = d && d.systemd_note ? d.systemd_note : "";
  note.hidden = !(d && d.systemd_note);
  paintStamp();
}
function paintStamp() {
  const d = N.data, el = $("#nodes-stamp");
  el.textContent = !d ? "" : N.error ? `Couldn't refresh the nodes. What you see is from ${hhmm(d.read_at)}.`
    : `services read ${hhmm(d.read_at)}${d.stale ? " (refreshing)" : ""}`;
  el.classList.toggle("warn", !!(d && N.error));
}
$("#nodes-all").addEventListener("click", () => {
  if (!N.data) return;
  const ids = N.data.nodes.map(n => n.id), allOpen = ids.every(i => N.open.has(i)), fresh = ids.filter(i => !N.open.has(i));
  for (const id of ids) setOpen(id, !allOpen, true);
  persist(); paintHead(); layout(true); fresh.forEach(comeIn);
});

/* ------------------------------------------------------------------ one node */
function legend() {
  const ln = (cls, dash, arrow) => { const s = svgEl("svg", { width: 40, height: 12, "aria-hidden": "true" });
    s.append(svgEl("path", { d: "M2,6 H" + (arrow ? 30 : 38), class: cls, "stroke-width": 3, fill: "none", ...(dash ? { "stroke-dasharray": "7 6" } : {}) }));
    if (arrow) s.append(svgEl("path", { d: "M30,1 L38,6 L30,11 Z", class: cls + " fillit" })); return s; };
  const mk = s => h("span", { class: "key" }, h("span", { class: "mk " + s, "aria-hidden": "true" }, icon(STATE_ICONS[s])), " " + WORD[s]);
  const out = svgEl("svg", { width: 40, height: 14, "aria-hidden": "true" });
  out.append(svgEl("rect", { x: 2, y: 2, width: 36, height: 10, rx: 3, fill: "none", class: "dashbox", "stroke-dasharray": "4 3" }));
  return h("div", { class: "nodes-legend" },
    h("div", {}, ln("l-auto", false, true), "information travels this way, automatically"),
    h("div", {}, ln("l-hand", true, true), "by hand, when you ask for it ", actorMark({ kind: "person", name: "You" })),
    h("div", {}, ln("l-both", false, false), "calls both ways (prompt out, answer back)"),
    h("div", {}, out, "outside this machine"),
    h("div", { class: "keys" }, mk("on"), mk("stopped"), mk("attention"), mk("unknown")),
    h("div", {}, h("span", { class: "sw locked static", "aria-hidden": "true" }, h("i"), ""), "dashed switch = locked; the note beside it says why"));
}
/* Nodes that are AI agents, marked with the page's one AI mark (app.js actorMark) inside their card. */
const AI_NODES = { "claude-code": "Claude Code" };
function parts(id) {
  if (N.els[id]) return N.els[id];
  const root = h("div", { class: "nd", "data-id": id });
  const toggle = h("button", { type: "button", class: "nd-toggle", "aria-expanded": "false", "aria-controls": "nd-body-" + id, onclick: () => { setOpen(id, !N.open.has(id)); persist(); paintHead(); layout(true); if (N.open.has(id)) comeIn(id); } });
  const openA = h("a", { class: "nd-open", href: "#nodes/" + id }, "Open", icon("arrow"));
  const body = h("div", { class: "nd-body", id: "nd-body-" + id, role: "region" });
  const svc = h("ul", { class: "nd-svc" }), nums = h("p", { class: "nd-num" }), note = h("p", { class: "nd-note" });
  const prev = h("div", { class: "nd-prev", "aria-live": "polite" });
  body.append(svc, nums, note, prev);
  const links = h("ul", { class: "nd-links" });
  root.append(toggle, openA, body, links);
  watch.observe(root);
  return (N.els[id] = { root, toggle, openA, body, svc, nums, note, prev, links, sig: "" });
}
function paintNode(n) {
  const e = parts(n.id), open = N.open.has(n.id);
  e.root.classList.toggle("hub", n.id === "ninshubur"); e.root.classList.toggle("out", !!n.outside);
  e.root.dataset.state = n.state;
  // The state is a mark (shape and colour) and always a word: dot = on, square = stopped, triangle = needs a look, ring = can't see.
  e.toggle.replaceChildren(h("span", { class: "disc", "aria-hidden": "true" }, h("span", { class: "mk " + n.state }, icon(STATE_ICONS[n.state]))),
    // The space keeps name and role apart in the button's accessible name ("Trioditis LLM router", not "TrioditisLLM router").
    h("span", { class: "nt" }, h("span", { class: "nm", text: n.name }), n.role ? " " : null, n.role ? h("span", { class: "rl", text: n.role }) : null),
    h("span", { class: "state" }, h("span", { class: "mk " + n.state, "aria-hidden": "true" }, icon(STATE_ICONS[n.state])), n.outside ? "outside" : WORD[n.state]));
  e.body.setAttribute("aria-label", n.name + " details");
  e.openA.hidden = !n.page;
  e.openA.setAttribute("aria-label", "Open " + n.name + "'s page");
  const sig = JSON.stringify([n.services, n.numbers, n.note, !!N.data.systemd_note]);
  if (sig !== e.sig) {
    e.sig = sig;
    const focused = document.activeElement && e.body.contains(document.activeElement) ? document.activeElement.dataset.key : null;
    fill(e.svc, ...n.services.map(s => serviceRow(n, s)));
    e.nums.textContent = n.numbers.map(x => `${x.value} ${x.label}`).join(" · "); e.nums.hidden = !n.numbers.length;
    fill(e.note, AI_NODES[n.id] ? [actorMark({ kind: "ai", name: AI_NODES[n.id] }), " "] : null, n.outside ? n.note : "");
    e.note.hidden = !(n.outside && n.note) && !AI_NODES[n.id];
    if (focused) { const f = e.body.querySelector(`[data-key="${focused}"]`); if (f) f.focus(); }
  }
  setOpenClass(n.id, open);
  paintResult(n.id);
}
function setOpenClass(id, open) {
  const e = N.els[id]; if (!e) return;
  e.root.classList.toggle("open", open); e.toggle.setAttribute("aria-expanded", String(open));
}
function setOpen(id, open, batch) {
  if (open) N.open.add(id); else { N.open.delete(id); dropPreview(id, true); }
  setOpenClass(id, open);
  if (!batch) { /* the caller persists and lays out */ }
}
/* The words of a card that was just opened come down into it. */
function comeIn(id) { spring(N.els[id].body, { opacity: 0, transform: `translateY(${-2 * msOf("--travel")}px)` }, { opacity: 1, transform: "none" }); }
function persist() { store.set("nodes.open", [...N.open]); }

const running = s => s.state === "on" || /^(running|starting|restarting|stopping|reloading)/.test(s.detail || "");
function serviceRow(n, s) {
  const bits = [s.detail];
  if (s.next) bits.push("next " + hhmm(s.next));
  if (s.note && !String(s.detail).includes(s.note)) bits.push(s.note);
  if (s.unit && s.locked) bits.push(s.locked);
  const li = h("li", {}, h("span", { class: "u", text: s.label }));
  if (s.unit) li.append(switchFor(n, s));
  li.append(h("small", {}, h("span", { class: "st" }, h("span", { class: "mk " + s.state, "aria-hidden": "true" }, icon(STATE_ICONS[s.state])), " " + WORD[s.state]), bits.filter(Boolean).flatMap(b => [" · ", ...ticks(b)])));
  return li;
}
function switchFor(n, s) {
  const on = running(s), locked = !s.switch;
  const b = h("button", { type: "button", class: "sw" + (on ? " on" : "") + (locked ? " locked" : ""), role: "switch", "aria-checked": String(on),
    "aria-label": `${s.label}: ${on ? "on" : "off"}${locked ? " (locked: " + s.locked + ")" : ""}`, "data-key": `${n.id}/${s.id}`,
    "aria-disabled": locked ? "true" : null }, h("i", { "aria-hidden": "true" }), on ? "on" : "off");
  b.addEventListener("click", () => { if (!locked) askSwitch(n, s, on ? "stop" : "start", b); });
  return b;
}

/* ------------------------------------------------------------------ switches: preview, then confirm */
async function askSwitch(n, s, action, btn) {
  if (N.prev[n.id] && N.prev[n.id].service === s.id) return dropPreview(n.id);  // a second press on the same switch closes the question
  N.said[n.id] = null;
  try {
    const p = await OWNER.post("/api/nodes/switch", { node: n.id, service: s.id, action });
    N.prev[n.id] = { service: s.id, action, p, key: btn.dataset.key };
  } catch (e) { N.prev[n.id] = null; N.said[n.id] = { bad: true, text: e.message + (/paired|session/.test(e.message) ? ". " + PAIR_HINT : "") }; }
  paintPreview(n.id); layout(true);
  const keep = N.els[n.id].prev.querySelector("[data-keep]"); if (keep) keep.focus();
}
function paintPreview(id) {
  const e = N.els[id], pv = N.prev[id];
  e.prev.replaceChildren();
  e.root.classList.toggle("confirming", !!pv);  // on the map the question takes the place of the service list, so the card doesn't grow into the lines and labels around it
  if (pv) {
    const p = pv.p;
    e.prev.append(h("div", { class: "preview" },
      h("p", {}, h("span", {}, ticks(p.text)), p.touches.length ? h("span", { class: "touches" }, " Also touches: " + p.touches.join("; ") + ".") : null),
      h("div", { class: "pv-btns" },
        h("button", { type: "button", class: "btn small", "data-keep": "", text: p.keep, onclick: () => { dropPreview(id); focusSwitch(id, pv.key); } }),
        h("button", { type: "button", class: "btn small " + (pv.action === "stop" ? "danger" : "primary"), text: p.confirm, onclick: () => confirmSwitch(id) }))));
  }
  paintResult(id);
}
function paintResult(id) {
  const e = N.els[id]; if (!e) return;
  e.prev.querySelectorAll(".said").forEach(x => x.remove());
  const said = N.said[id];
  if (said) e.prev.append(h("p", { class: "said" + (said.bad ? " bad" : ""), role: "status", text: said.text }));
}
function dropPreview(id, quiet) {
  if (!N.prev[id] && !N.said[id]) return;
  N.prev[id] = null; N.said[id] = null;
  if (N.els[id]) { paintPreview(id); if (!quiet) layout(true); }
}
function focusSwitch(id, key) { const b = N.els[id] && N.els[id].body.querySelector(`[data-key="${key}"]`); if (b) b.focus(); }
async function confirmSwitch(id) {
  const pv = N.prev[id]; if (!pv) return;
  const p = pv.p;
  try {
    const r = await withStepUp(() => OWNER.post("/api/nodes/switch", { node: id, service: pv.service, action: pv.action, token: p.token }));
    N.said[id] = { bad: !r.ok, text: r.message };
  } catch (e) { N.said[id] = { bad: true, text: e.message }; }
  N.prev[id] = null; paintPreview(id);
  await load(); focusSwitch(id, pv.key); layout(true);
}

/* ------------------------------------------------------------------ layout: circles, cards, lines */
function layout(animate) {
  const st = N.stage; if (!st || !N.data) return;
  const W = st.clientWidth, list = W < LIST_BELOW;
  st.classList.toggle("list", list);
  N.sentences.hidden = list;  // the list below spells each link out under its node; the map gets the same words for a screen reader
  paintSentences();
  if (list) {
    for (const e of Object.values(N.els)) e.root.removeAttribute("style");
    st.classList.remove("anim");  // its rules size a card on the map
    st.style.height = ""; N.svg.replaceChildren(); N.labels.replaceChildren();
    return;
  }
  const k = Math.min(1, W / DESIGN_W), off = Math.max(0, (W - DESIGN_W) / 2);
  st.style.height = DESIGN_H + "px";
  const slots = N.data.nodes.filter(n => !SLOTS[n.id]); let spare = 0;
  const go = animate && !stillMotion(), last = msOf("--t-win") + 80;
  st.classList.toggle("anim", go);
  for (const n of N.data.nodes) {
    const e = N.els[n.id], open = N.open.has(n.id);
    const slot = SLOTS[n.id] || { x: 100 + 220 * spare++, y: 820, d: 100 };
    const cx = off + slot.x * k, cy = slot.y;
    let w = slot.d, hgt = slot.d;
    if (open) {
      const was = [e.root.style.left, e.root.style.top, e.root.style.width, e.root.style.height];
      e.root.style.transition = "none"; w = n.outside ? CARD_W.out : n.id === "ninshubur" ? CARD_W.hub : CARD_W.node; e.root.style.width = w + "px"; e.root.style.height = "auto";
      hgt = e.root.offsetHeight;
      e.root.style.setProperty("--inner", e.root.clientWidth + "px");  // the words are laid out for the open card from the start, so they don't wrap anew on every frame
      [e.root.style.left, e.root.style.top, e.root.style.width, e.root.style.height] = was; void e.root.offsetWidth; e.root.style.transition = "";
    }
    const left = Math.min(Math.max(cx - w / 2, 0), Math.max(0, W - w)), top = Math.min(Math.max(cy - hgt / 2, 0), Math.max(0, DESIGN_H - hgt));
    Object.assign(e.root.style, { left: left + "px", top: top + "px", width: w + "px", height: hgt + "px" });
  }
  if (slots.length) st.style.height = (DESIGN_H + 120) + "px";
  N.svg.setAttribute("width", W); N.svg.setAttribute("height", parseFloat(st.style.height));
  draw();
  if (go) { cancelAnimationFrame(N.raf); const t0 = performance.now(); const tick = t => { draw(); N.raf = t - t0 < last ? requestAnimationFrame(tick) : 0; }; N.raf = requestAnimationFrame(tick); }
}

function rectOf(id) {
  const s = N.stage.getBoundingClientRect(), r = N.els[id].root.getBoundingClientRect();
  return { x: r.left - s.left, y: r.top - s.top, w: r.width, h: r.height, circle: !N.open.has(id) };
}
function anchor(r, side, o) {
  const cx = r.x + r.w / 2, cy = r.y + r.h / 2;
  if (r.circle) {
    // A circle still growing in (under 12 px across) keeps its lines inside it rather than off a negative root.
    const rad = r.w / 2, lim = Math.max(0, rad - 6), c = Math.max(-lim, Math.min(lim, o)), d = Math.sqrt(rad * rad - c * c);
    return { r: [cx + d, cy + c], l: [cx - d, cy + c], t: [cx + c, cy - d], b: [cx + c, cy + d] }[side];
  }
  const cl = (v, m) => Math.max(-m + 14, Math.min(m - 14, v));
  return { r: [r.x + r.w, cy + cl(o, r.h / 2)], l: [r.x, cy + cl(o, r.h / 2)], t: [cx + cl(o, r.w / 2), r.y], b: [cx + cl(o, r.w / 2), r.y + r.h] }[side];
}
const horiz = s => s === "l" || s === "r";
const outward = { r: [1, 0], l: [-1, 0], t: [0, -1], b: [0, 1] };
function route(P, sp, Q, sq, lane) {
  const near = (a, b) => Math.abs(a - b) < 2;
  if (horiz(sp) && horiz(sq)) {
    if (near(P[1], Q[1])) return [P, Q];
    const xm = Q[0] + outward[sq][0] * (36 + 22 * lane); return [P, [xm, P[1]], [xm, Q[1]], Q];
  }
  if (!horiz(sp) && !horiz(sq)) {
    if (near(P[0], Q[0])) return [P, Q];
    const ym = Q[1] + outward[sq][1] * (36 + 22 * lane); return [P, [P[0], ym], [Q[0], ym], Q];
  }
  return horiz(sp) ? [P, [Q[0], P[1]], Q] : [P, [P[0], Q[1]], Q];
}
function rounded(pts, rad) {
  let d = `M${pts[0][0]},${pts[0][1]}`;
  for (let i = 1; i < pts.length - 1; i++) {
    const [a, b, c] = [pts[i - 1], pts[i], pts[i + 1]], l1 = Math.hypot(b[0] - a[0], b[1] - a[1]), l2 = Math.hypot(c[0] - b[0], c[1] - b[1]);
    const r = Math.min(rad, l1 / 2, l2 / 2), p1 = [b[0] + (a[0] - b[0]) * r / l1, b[1] + (a[1] - b[1]) * r / l1], p2 = [b[0] + (c[0] - b[0]) * r / l2, b[1] + (c[1] - b[1]) * r / l2];
    d += ` L${p1[0]},${p1[1]} Q${b[0]},${b[1]} ${p2[0]},${p2[1]}`;
  }
  const z = pts[pts.length - 1]; return d + ` L${z[0]},${z[1]}`;
}
function arrow(tip, from, cls) {  // a small filled triangle at `tip`, pointing away from `from`
  const dx = tip[0] - from[0], dy = tip[1] - from[1], l = Math.hypot(dx, dy) || 1, ux = dx / l, uy = dy / l, s = 9;
  const bx = tip[0] - ux * s, by = tip[1] - uy * s, px = -uy * s * 0.55, py = ux * s * 0.55;
  return svgEl("path", { d: `M${tip[0]},${tip[1]} L${bx + px},${by + py} L${bx - px},${by - py} Z`, class: cls + " fillit" });
}
function draw() {
  if (!N.stage || N.stage.classList.contains("list") || !N.data) return;
  if (!N.stage.clientWidth) return;  // the view was just hidden (the resize watcher fires as its boxes go to zero)
  const links = N.data.links.filter(k => N.els[k.from] && N.els[k.to]);
  const rects = {}; for (const n of N.data.nodes) rects[n.id] = rectOf(n.id);
  // Several lines on one side of a node are spread along it, ordered by where the other end is, so they don't cross there.
  const ends = {};
  for (const k of links) {
    const [sp, sq] = SIDES[k.id] || autoSides(rects[k.from], rects[k.to]);
    (ends[k.from + sp] ||= []).push({ k, other: k.to, end: "from" }); (ends[k.to + sq] ||= []).push({ k, other: k.from, end: "to" });
  }
  const slotOf = {};
  for (const [key, list] of Object.entries(ends)) {
    const side = key.slice(-1), id = key.slice(0, -1);
    list.sort((a, b) => horiz(side) ? rectOf(a.other).y - rectOf(b.other).y : rectOf(a.other).x - rectOf(b.other).x);
    list.forEach((x, i) => { slotOf[x.k.id + x.end] = { o: (i - (list.length - 1) / 2) * 24, lane: i, side }; });
  }
  const paths = [], tips = [], lab = [];
  for (const k of links) {
    const a = slotOf[k.id + "from"], b = slotOf[k.id + "to"];
    const P = anchor(rects[k.from], a.side, a.o), Q = anchor(rects[k.to], b.side, b.o);
    const pts = route(P, a.side, Q, b.side, b.lane);
    const outside = N.data.nodes.find(n => n.id === k.from).outside || N.data.nodes.find(n => n.id === k.to).outside;
    const cls = (outside ? "l-out " : "") + (k.style === "auto" ? "l-auto" : k.style === "hand" ? "l-hand" : "l-both");
    const mine = tips.length;
    paths.push(svgEl("path", { d: rounded(pts, 12), class: cls, fill: "none", "stroke-width": 3, ...(k.style === "hand" ? { "stroke-dasharray": "7 6" } : {}) }));
    if (k.style !== "both") tips.push(arrow(pts[pts.length - 1], pts[pts.length - 2], cls));
    else { tips.push(arrow(pts[pts.length - 1], pts[pts.length - 2], cls)); tips.push(arrow(pts[0], pts[1], cls)); }
    for (const p of [paths[paths.length - 1], ...tips.slice(mine)]) { Object.assign(p.dataset, { link: k.id, from: k.from, to: k.to }); p.classList.toggle("dim", dimmed(k)); }
    lab.push([k, { ...labelAt(pts), below: b.o > 0 }]);  // of two lines ending on one side, the lower one keeps its label under it
  }
  N.svg.replaceChildren(...paths, ...tips);
  paintLabels(lab);
}
function autoSides(a, b) {
  const dx = b.x + b.w / 2 - (a.x + a.w / 2), dy = b.y + b.h / 2 - (a.y + a.h / 2);
  return Math.abs(dx) >= Math.abs(dy) ? (dx > 0 ? ["r", "l"] : ["l", "r"]) : (dy > 0 ? ["b", "t"] : ["t", "b"]);
}
function labelAt(pts) {  // the middle of the longest straight piece, and whether it runs sideways
  let best = null;
  for (let i = 0; i < pts.length - 1; i++) {
    const [a, b] = [pts[i], pts[i + 1]], l = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (!best || l > best.l) best = { l, x: (a[0] + b[0]) / 2, y: (a[1] + b[1]) / 2, flat: Math.abs(b[1] - a[1]) < Math.abs(b[0] - a[0]), seg: [a, b] };
  }
  return best;
}
function paintLabels(lab) {
  const have = new Map([...N.labels.children].map(el => [el.dataset.id, el]));
  const keep = new Set(), placed = [];
  for (const [k, at] of lab) {
    keep.add(k.id);
    let el = have.get(k.id);
    if (!el) {
      const from = N.data.nodes.find(n => n.id === k.from).name, to = N.data.nodes.find(n => n.id === k.to).name;
      el = h("button", { type: "button", class: "ln-label", "data-id": k.id, "aria-label": `${k.label}: ${from} to ${to}. ${k.detail} Found in ${k.found_in}.`,
        tip: { title: `${k.label}: ${from} to ${to}`, body: [`${k.detail}${k.style === "hand" ? " By hand, when you ask." : ""}`, `Found in ${k.found_in}`] }, text: k.label });
      N.labels.append(el);
    }
    el.classList.toggle("flat", at.flat); const short = at.flat && at.l < 120; el.classList.toggle("above", short && !at.below); el.classList.toggle("below", short && at.below);  // on a short line the label sits above it, so the arrowhead shows
    el.style.left = at.x + "px"; el.style.top = at.y + "px";
    el.style.maxWidth = (at.flat ? Math.max(64, at.l - 10) : 150) + "px";  // a label wraps rather than reach over the cards at either end
    placed.push({ el, at, x: at.x, y: at.y });
  }
  for (const [id, el] of have) if (!keep.has(id)) el.remove();
  spread(placed);
}
// Two lines that run close together (both into Trioditis, say) would put their labels on top of each other. Each pair that
// touches is pulled apart by the smallest slide of one label along its own line, staying clear of the line's ends; only when
// neither can slide far enough does one step off its line, sideways. A label that touches a card (one grown by an open
// question, say, or text set larger) moves off it the same way, and the card stays put.
function spread(items) {
  const s = N.labels.getBoundingClientRect(), gap = 4, end = 10;
  const rel = r => ({ l: r.left - s.left, t: r.top - s.top, r: r.right - s.left, b: r.bottom - s.top });
  const box = it => rel(it.el.getBoundingClientRect());
  const hit = (a, c) => a.l < c.r + gap && c.l < a.r + gap && a.t < c.b + gap && c.t < a.b + gap;
  const bx = items.map(box), cards = Object.values(N.els).map(e => rel(e.root.getBoundingClientRect()));
  const along = (me, c) => {  // slides of label `me` along its line that clear box c
    const it = items[me], a = bx[me], [p, q] = it.at.seg, ax = it.at.flat ? 0 : 1, out = [];
    const half = ax ? (a.b - a.t) / 2 : (a.r - a.l) / 2, lo = Math.min(p[ax], q[ax]) + half + end, hi = Math.max(p[ax], q[ax]) - half - end;
    for (const d of ax ? [c.b + gap - a.t, c.t - gap - a.b] : [c.r + gap - a.l, c.l - gap - a.r]) { const v = (ax ? it.y : it.x) + d; if (v >= lo && v <= hi) out.push({ me, d, ax, cost: Math.abs(d) }); }
    return out;
  };
  const across = (me, c) => {  // off the line, whichever way is shorter
    const a = bx[me], ax = items[me].at.flat ? 1 : 0;
    return (ax ? [c.b + gap - a.t, c.t - gap - a.b] : [c.r + gap - a.l, c.l - gap - a.r]).map(d => ({ me, d, ax, cost: Math.abs(d) + 1000 }));
  };
  const clear = t => {  // the label's box after the slide touches no other label and no card
    const a = bx[t.me], n = t.ax ? { ...a, t: a.t + t.d, b: a.b + t.d } : { ...a, l: a.l + t.d, r: a.r + t.d };
    return bx.every((o, k) => k === t.me || !hit(n, o)) && cards.every(c => !hit(n, c));
  };
  const move = tries => {  // the shortest slide that lands clear, else the shortest
    tries.sort((m, n) => m.cost - n.cost);
    const t = tries.find(clear) || tries[0], it = items[t.me];
    if (t.ax) { it.y += t.d; it.el.style.top = it.y + "px"; } else { it.x += t.d; it.el.style.left = it.x + "px"; }
    bx[t.me] = box(it);
  };
  for (let pass = 0; pass < 12; pass++) {
    let moved = false;
    for (let i = 0; i < items.length; i++) for (let j = i + 1; j < items.length; j++) {
      if (!hit(bx[i], bx[j])) continue;
      const tries = [...along(i, bx[j]), ...along(j, bx[i])];
      move(tries.length ? tries : across(j, bx[i])); moved = true;  // the later label steps across
    }
    for (let i = 0; i < items.length; i++) for (const c of cards) {
      if (!hit(bx[i], c)) continue;
      const tries = along(i, c);
      move(tries.length ? tries : across(i, c)); moved = true;
    }
    if (!moved) break;
  }
}
function paintSentences() {
  const d = N.data, name = id => (d.nodes.find(n => n.id === id) || {}).name || id;
  const sentence = (k, me) => {
    const by = k.style === "hand" ? " By hand, when you ask." : "";
    if (k.style === "both") return `Calls ${name(me === k.from ? k.to : k.from)} and gets the answer back (${k.label}).`;
    return (me === k.from ? `Sends ${k.label} to ${name(k.to)}.` : `Gets ${k.label} from ${name(k.from)}.`) + by;
  };
  for (const n of d.nodes) {
    const mine = d.links.filter(k => k.from === n.id || k.to === n.id);
    fill(N.els[n.id].links, ...mine.map(k => h("li", { text: sentence(k, n.id) })));
  }
  fill(N.sentences, ...d.links.map(k => h("li", { text: `${name(k.from)} to ${name(k.to)}: ${k.label}${k.style === "hand" ? " (by hand)" : ""}.` })));
}

/* ------------------------------------------------------------------ Nodes, then Ninshubur's page */
function frameSrc(base) {
  const parent = location.origin + location.pathname + "#nodes", theme = document.documentElement.dataset.theme === "dusk" ? "dark" : "light";
  return `${base}?parent=${encodeURIComponent(parent)}&theme=${theme}`;
}
function renderPage(slot) {
  N.stage = null;
  const d = N.data;
  if (!d) { slot.replaceChildren(h("p", { class: "nodes-msg", role: "status", text: N.error || "Reading the machine…" })); return; }
  const ns = d.ninshubur;
  if (!ns.up) {
    N.frame = null;
    slot.replaceChildren(h("div", { class: "nodes-down panel" },
      h("h2", { text: "Ninshubur's page isn't running" }),
      h("p", { class: "muted" }, "Lunete asked ", h("code", { text: ns.url }), " and got no answer. Start it in a terminal with:"),
      h("pre", { class: "cmd", text: "ninshubur serve" }),
      h("p", { class: "muted", text: "It listens on 127.0.0.1:8790 unless you set another address (nodes.ninshubur_url in settings.json). This page checks again by itself." }),
      h("div", { class: "row" },
        h("button", { type: "button", class: "btn primary", text: "Check again", onclick: () => load() }),
        h("a", { class: "btn", href: "#nodes" }, icon("back"), "Back to Nodes"))));
    return;
  }
  const src = frameSrc(ns.url);
  if (N.frame && N.frame.dataset.base === ns.url && slot.contains(N.frame)) return;  // keep the page you're on while the state refreshes
  N.frame = h("iframe", { class: "nodes-frame", title: "Ninshubur", src, "data-base": ns.url, referrerpolicy: "no-referrer",
    sandbox: "allow-scripts allow-same-origin allow-forms allow-popups allow-top-navigation-by-user-activation" });
  slot.replaceChildren(N.frame); fitFrame();
}
function fitFrame() { if (N.frame) N.frame.style.height = Math.max(420, innerHeight - N.frame.getBoundingClientRect().top - 12) + "px"; }
new MutationObserver(() => { if (N.frame && N.frame.isConnected) N.frame.src = frameSrc(N.frame.dataset.base); })
  .observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
})();
