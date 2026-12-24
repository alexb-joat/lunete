// SPDX-License-Identifier: FSL-1.1-ALv2
// SPDX-FileCopyrightText: 2026 Alex Bubnov
"use strict";
/* Dashboard: everything your work leans on, one row each, with its state on the row (Alex's pick, 16 Dec: board rows).
   A row: a status mark and its word, the tool's name, up to three numbers, and the last hour of the first one as a line.
   A row that isn't OK says why and when it was last OK. Enter or a click opens its detail where that already lives
   (a program's card on Nodes). The server decides what exists (/api/dashboard, see board.py); this file only draws it.
   It asks again just after the next reading is due (the answer says how old its reading is), only while this tab is
   open and the window is visible, and keeps the row elements between reads so focus and tooltips stay put. */
(() => {
const D = { data: null, error: "", at: 0, timer: 0, seq: 0, rows: new Map(), lanes: new Map(), notes: null, came: 0, changed: [] };
/* Each state's status mark (icons.js), beside its word: they differ by shape, not only by colour. */
const MARKS = { ok: "ok", slow: "warn", down: "danger", nodata: "none" };
const SPARK = { w: 96, h: 28, pad: 3 };
const RETRY_MS = 5000;
const SVG_NS = "http://www.w3.org/2000/svg";
VIEWS.dashboard = { label: "Dashboard", tip: "Everything your work leans on, one row each: whether it is OK, its numbers, and the last hour as a line.", onShow };

/* ------------------------------------------------------------------ loading */
function onShow() { D.came = 0; render(); load(); }
function schedule(ms) { clearTimeout(D.timer); D.timer = setTimeout(() => { if (currentTab === "dashboard" && !document.hidden) load(); }, ms); }
async function load() {
  const seq = ++D.seq;
  clearTimeout(D.timer);
  try {
    const r = await fetch("/api/dashboard", { cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    const d = await r.json();
    if (seq !== D.seq) return;  // a newer read is on its way
    D.data = d; D.error = ""; D.at = Date.now();
    render();
    const every = Number(d.interval) || 10, age = Number(d.age) || 0;
    schedule(Math.min(every + 1, Math.max(1, every - age + 0.75)) * 1000);  // just after the next reading is taken
  } catch (e) {
    if (seq !== D.seq) return;
    D.error = mode === "demo" ? "demo" : e.message;
    render(); schedule(RETRY_MS);
  }
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && currentTab === "dashboard") load(); });

/* ------------------------------------------------------------------ helpers */
const svg = (tag, attrs) => { const e = document.createElementNS(SVG_NS, tag); for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v); return e; };
const clock = ts => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const hhmm = ts => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const bad = r => r.state === "slow" || r.state === "down";
const keyOf = (lane, r) => lane.id + "/" + r.id;
const opens = r => !!(r.open && VIEWS[r.open.view] && visibleViews().includes(r.open.view));
const lastOk = r => r.last_ok == null ? (r.never || "not OK since Lunete started") : `last OK ${hhmm(r.last_ok)} (${ago(r.last_ok)})`;
/* Put these children in el, unless they are there already in this order: moving an element drops its focus and hover. */
function keep(el, kids) {
  const now = el.children;
  if (kids.length !== now.length || kids.some((k, i) => now[i] !== k)) fill(el, ...kids);
}
const needs = n => n === 1 ? "1 needs a look" : `${n} need a look`;
function laneSum(lane) {
  const n = lane.rows.filter(bad).length;
  if (n) return { text: needs(n), bad: true };
  if (!lane.rows.length) return { text: "", bad: false };
  if (lane.rows.every(r => r.state === "nodata")) return { text: "no data yet", bad: false };
  return { text: "all OK", bad: false };
}

/* ------------------------------------------------------------------ the page */
function render() {
  const slot = $("#dashboard-slot");
  if (!slot) return;
  paintHead();
  const d = D.data;
  if (!d) {
    if (!D.error) { fill(slot, h("p", { class: "db-msg", role: "status", text: "Reading this computer…" })); return; }
    fill(slot, D.error === "demo"
      ? h("p", { class: "db-msg", role: "status", text: "This demo has no computer behind it, so there is nothing to read. Run Lunete on your computer to see the tools your work leans on here." })
      : h("p", { class: "db-msg warn", role: "alert" }, icon("warn"), h("span", { text: `Couldn't read the dashboard (${D.error}). Trying again every 5 s.` }),
          h("button", { type: "button", class: "btn small", text: "Try now", onclick: () => load() })));
    return;
  }
  const notes = [];
  if (D.error) notes.push(h("p", { class: "db-msg warn", role: "status" }, icon("warn"),
    h("span", { text: `Couldn't read just now (${D.error}). These rows are from ${clock(d.read_at)}; trying again every 5 s.` })));
  if (d.error) notes.push(h("p", { class: "db-msg warn", role: "status" }, icon("warn"),
    h("span", { text: `The last reading failed (${d.error}). These rows are from the one before it.` })));
  if (d.note) notes.push(h("p", { class: "db-msg", text: d.note }));
  D.notes = D.notes || h("div", { class: "db-notes" });
  fill(D.notes, ...notes);
  const seen = new Set();
  const lanes = d.lanes.map(lane => paintLane(lane, seen));
  for (const k of [...D.rows.keys()]) if (!seen.has(k)) D.rows.delete(k);
  for (const k of [...D.lanes.keys()]) if (!d.lanes.some(l => l.id === k)) D.lanes.delete(k);
  keep(slot, [D.notes, ...lanes]);
  drawIn(slot);
  for (const mark of D.changed.splice(0)) spring(mark, { transform: "scale(0.4)" }, { transform: "none" });
}
/* When the tab opens, each line draws itself from an hour ago to now, once. A read that lands on the way replaces the
   lines, so the new ones go on from where the old ones were. */
function drawIn(slot) {
  const now = performance.now(), all = msOf("--t-win");
  D.came = D.came || now;
  if (stillMotion() || now - D.came >= all) return;
  for (const s of slot.querySelectorAll(".spark:not(.empty)"))
    play(s, [{ clipPath: "inset(-4px 100% -4px -4px)" }, { clipPath: "inset(-4px)" }], all, { since: now - D.came }).finished.then(a => a.cancel(), () => {});
}
function paintHead() {
  const d = D.data, count = $("#db-count"), stamp = $("#db-stamp");
  if (!count || !stamp) return;
  if (!d) { count.textContent = "Dashboard"; stamp.textContent = ""; return; }
  const rows = d.lanes.flatMap(l => l.rows), n = rows.filter(bad).length;
  count.textContent = !rows.length ? "Nothing to show yet" : n ? `${needs(n)}, of ${rows.length}` : rows.every(r => r.state === "nodata") ? `${rows.length} found, no data yet` : `All ${rows.length} OK`;
  stamp.textContent = `Read at ${clock(d.read_at)} · a new reading every ${Math.round(d.interval)} s · each line is the last hour, kept in memory only`;
}
function paintLane(lane, seen) {
  let el = D.lanes.get(lane.id);
  if (!el) {
    const title = h("h3", { id: "db-lane-" + lane.id }), sum = h("span", { class: "sum" });
    el = { root: h("section", { class: "db-lane", "aria-labelledby": "db-lane-" + lane.id }), title, sum,
      head: h("div", { class: "db-lane-head" }, title, sum), list: h("ul", { class: "db-rows" }), empty: h("p", { class: "db-empty" }) };
    D.lanes.set(lane.id, el);
  }
  el.title.textContent = lane.title;
  const s = laneSum(lane);
  el.sum.textContent = s.text; el.sum.className = "sum" + (s.bad ? " bad" : "");
  if (!lane.rows.length) {
    el.empty.textContent = lane.empty || "Nothing here yet.";
    keep(el.root, [el.head, el.empty]);
    return el.root;
  }
  keep(el.list, lane.rows.map(r => {
    const k = keyOf(lane, r), b = paintRow(k, r); seen.add(k);
    return b.parentNode && b.parentNode.tagName === "LI" ? b.parentNode : h("li", {}, b);
  }));
  keep(el.root, [el.head, el.list]);
  return el.root;
}
function paintRow(k, r) {
  let b = D.rows.get(k);
  if (!b) {
    b = h("button", { type: "button", class: "db-row", "data-key": k, tip: () => rowTip(D.rows.get(k)) });
    b.addEventListener("click", () => {
      if (tapTouch && tipAtTap !== b) return;  // on a touch screen the first tap explains, the second opens
      const row = b._row; if (row && opens(row)) { hideTip(); VIEWS[row.open.view].openCard ? VIEWS[row.open.view].openCard(row.open.id) : showTab(row.open.view); }
    });
    D.rows.set(k, b);
  }
  const changed = b._row && b._row.state !== r.state;
  b._row = r;
  b.className = "db-row " + r.state;
  b.dataset.id = r.id;
  if (opens(r)) b.removeAttribute("aria-disabled"); else b.setAttribute("aria-disabled", "true");
  const nums = r.numbers.map(x => h("span", { class: "n" }, h("b", { text: x.text }), h("small", { text: x.label })));
  const why = bad(r) || r.state === "nodata"
    ? h("span", { class: "why" }, r.reason ? h("b", { text: r.reason }) : null, r.reason ? " · " : "", r.state === "nodata" && !r.reason ? "Nothing answered yet" : lastOk(r))
    : null;
  fill(b,  // fill() drops the missing parts; replaceChildren would write them as the word null
    h("span", { class: "mk " + r.state, "aria-hidden": "true" }, icon(MARKS[r.state] || "none")),
    h("span", { class: "name", text: r.name }),
    h("span", { class: "word " + r.state, text: r.word }),
    h("span", { class: "nums" }, ...nums),
    spark(r),
    why);
  if (changed) D.changed.push(b.firstChild);  // its mark
  return b;
}
function rowTip(b) {
  const r = b && b._row; if (!r) return null;
  const all = [...r.numbers, ...(r.more || [])].map(x => `${x.label}: ${x.text}`);
  return { title: r.name, kind: r.word, body: [r.role, ...all, r.state === "ok" ? "OK at the last reading." : lastOk(r)],
    where: opens(r) ? (touchy() ? "Tap again to open its card on Nodes." : "Click or press Enter to open its card on Nodes.") : null };
}
/* The last hour of the row's first number, drawn against time: a tool Lunete has watched for ten minutes has a line on
   the right sixth only. The scale is the line's own range; the tooltip and the numbers carry the values. */
function spark(r) {
  const t = r.trend, d = D.data, cls = "spark " + r.state;
  const s = svg("svg", { class: cls, viewBox: `0 0 ${SPARK.w} ${SPARK.h}`, preserveAspectRatio: "none" });
  if (!t || !t.points.length) { s.setAttribute("aria-hidden", "true"); s.classList.add("empty"); return s; }
  const end = d.read_at, span = d.window || 3600, pts = t.points.filter(p => p[0] > end - span);
  if (!pts.length) { s.setAttribute("aria-hidden", "true"); s.classList.add("empty"); return s; }
  const vs = pts.map(p => p[1]), lo = Math.min(...vs), hi = Math.max(...vs);
  const x = ts => SPARK.pad + (1 - (end - ts) / span) * (SPARK.w - 2 * SPARK.pad);
  const y = v => hi === lo ? SPARK.h / 2 : SPARK.h - SPARK.pad - (v - lo) / (hi - lo) * (SPARK.h - 2 * SPARK.pad);
  const xy = pts.map(p => `${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`);
  if (pts.length > 1) s.append(svg("polyline", { points: xy.join(" "), stroke: "currentColor", "vector-effect": "non-scaling-stroke" }));
  const last = pts[pts.length - 1];
  s.append(svg("circle", { cx: x(last[0]).toFixed(1), cy: y(last[1]).toFixed(1), r: 1.75, fill: "currentColor" }));
  const mins = Math.max(1, Math.round((end - pts[0][0]) / 60)), unit = t.unit ? " " + t.unit : "";
  s.setAttribute("role", "img");
  s.setAttribute("aria-label", pts.length > 1 ? `${t.label}, last ${mins} min: from ${vs[0]}${unit} to ${vs[vs.length - 1]}${unit}, lowest ${lo}, highest ${hi}` : `${t.label}: one reading so far`);
  return s;
}
})();
