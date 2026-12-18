// SPDX-License-Identifier: FSL-1.1-ALv2
// SPDX-FileCopyrightText: 2026 Alex Bubnov
"use strict";
/* Lunete's icons: one drawn set on one grid with one stroke, the only source of icons on the page.
   The rules (the design board's ICON_RULES): a 24 px grid, a 3 px margin, stroke 1.5, corner radius 2, outline only,
   round caps and joins. Dots are zero-length strokes (`h.01`) or tiny stroked circles, never fills.
   "board" icons keep the design board's path data exactly; "new" ones were drawn here to the same rules.
   tests/test_icons.py checks every rule, and that every name the page asks for is in this set. */
const ICON_RULES = { grid: 24, margin: 3, stroke: 1.5, corner: 2 };
const ICONS = {
  // tabs
  activity: '<circle cx="12" cy="12" r="2.5"/><path d="M21.02 10.61A9.25 6.25 0 1 1 17.01 6.75"/><circle cx="19.58" cy="8.42" r="0.8"/>',  // board: Orbit, level (the Live tab, named Activity in 3c)
  replay: '<path d="M4 12a8 8 0 1 0 2.34-5.66L4 8.5"/><path d="M4 4v4.5h4.5"/><path d="M10.5 9.25v5.5l4.25-2.75z"/>',  // board
  details: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M9.5 4.5v15"/><path d="M12.5 9h5M12.5 12.5h5M12.5 16h3"/>',  // board
  terminal: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M7.5 9.5l3 2.5-3 2.5"/><path d="M13 14.5h3.5"/>',  // board
  review: '<path d="M6 20.5v-16"/><path d="M6 5h12.5l-3 4.25 3 4.25H6"/>',  // board: the flag (the Alerts tab, named Review in 3c)
  nodes: '<circle cx="6.5" cy="6.5" r="2.75"/><circle cx="17.5" cy="10" r="2.75"/><circle cx="8.5" cy="17.5" r="2.75"/><path d="M9.12 7.33l5.76 1.84M15.39 11.76l-4.78 3.98M6.99 9.21l1.02 5.58"/>',  // board
  log: '<circle cx="5" cy="6.5" r="1.75"/><path d="M5 10.25L6.75 12 5 13.75 3.25 12z"/><circle cx="5" cy="17.5" r="1.75"/><path d="M10 6.5h10.5M10 12h10.5M10 17.5h6.5"/>',  // board (the Log tab, 3d)
  dashboard: '<path d="M4.64 18a8.5 8.5 0 1 1 14.72 0"/><path d="M12.88 12.87l3.37-3.37"/><circle cx="12" cy="13.75" r="1.25"/>',  // new: a gauge (the Dashboard tab)
  settings: '<path d="M3.5 8H11M16 8h4.5M3.5 16H7M12 16h8.5"/><circle cx="13.5" cy="8" r="2.5"/><circle cx="9.5" cy="16" r="2.5"/>',  // board
  help: '<circle cx="12" cy="12" r="8.5"/><path d="M9.75 9.75a2.25 2.25 0 1 1 3.1 2.08c-.5.22-.85.7-.85 1.25v.67"/><path d="M12 16.5h.01"/>',  // new
  // who did it
  human: '<circle cx="12" cy="8.25" r="3.75"/><path d="M4.75 20c.9-3.6 3.7-5.75 7.25-5.75s6.35 2.15 7.25 5.75"/>',  // board
  ai: '<path d="M12 3.25L20.75 12 12 20.75 3.25 12z"/><circle cx="12" cy="12" r="2"/>',  // board: AI only, also the AI status
  // status: each its own shape, so they differ without colour; always shown with their word
  ok: '<path d="M4.5 12.75l5 5L19.5 6.75"/>',  // board
  info: '<rect x="3.75" y="3.75" width="16.5" height="16.5" rx="2"/><path d="M12 11v5.5M12 7.5h.01"/>',  // board
  warn: '<path d="M12 3.75l9 15.5H3z"/><path d="M12 10v4.5M12 17h.01"/>',  // board
  danger: '<path d="M8.4 3.5h7.2l4.9 4.9v7.2l-4.9 4.9H8.4l-4.9-4.9V8.4z"/><path d="M9.25 9.25l5.5 5.5M14.75 9.25l-5.5 5.5"/>',  // board
  none: '<circle cx="12" cy="12" r="7.75"/>',  // new: off, or nothing to read (an empty ring)
  // controls
  chevron: '<path d="M7.5 10l4.5 4.5 4.5-4.5"/>',  // board: a fold, closed points down, open points up
  play: '<path d="M8.5 5.5v13l10-6.5z"/>',  // board
  pause: '<path d="M9 6v12M15 6v12"/>',  // new
  arrow: '<path d="M5 12h14M13.5 6.5L19 12l-5.5 5.5"/>',  // board: becomes, open, the Right arrow key
  back: '<path d="M19 12H5M10.5 6.5L5 12l5.5 5.5"/>',  // board
  up: '<path d="M12 19V5M6.5 10.5L12 5l5.5 5.5"/>',  // new: the board's arrow turned a quarter
  down: '<path d="M12 5v14M17.5 13.5L12 19l-5.5-5.5"/>',  // new: the board's arrow turned a quarter
  close: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',  // board
  // what happened in the project
  file: '<path d="M13.5 3.5h-6a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2v-10z"/><path d="M13.5 3.5v5h5"/>',  // new
  "file-new": '<path d="M13.5 3.5h-6a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2v-10z"/><path d="M13.5 3.5v5h5"/><path d="M12 11.75v5.5M9.25 14.5h5.5"/>',  // new: + as in a plan
  "file-edit": '<path d="M13.5 3.5h-6a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2v-10z"/><path d="M13.5 3.5v5h5"/><path d="M8.75 14.75c.9-1.25 2.35-1.25 3.25 0s2.35 1.25 3.25 0"/>',  // new: ~ as in a plan
  "file-gone": '<path d="M13.5 3.5h-6a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2v-10z"/><path d="M13.5 3.5v5h5"/><path d="M9.25 14.5h5.5"/>',  // new: − as in a plan
  command: '<path d="M5.5 7l5.5 5-5.5 5"/><path d="M13 17h5.5"/>',  // new: the terminal's prompt without its frame
  commit: '<circle cx="12" cy="12" r="3.25"/><path d="M3.5 12h5.25M15.25 12h5.25"/>',  // new
  branch: '<circle cx="7" cy="5.75" r="2.25"/><circle cx="7" cy="18.25" r="2.25"/><circle cx="17" cy="7.75" r="2.25"/><path d="M7 8v8"/><path d="M17 10c0 4.5-10 3.5-10 6"/>',  // new
  checkout: '<path d="M9.5 14.5L5 10l4.5-4.5"/><path d="M5 10h9.5a4.5 4.5 0 0 1 0 9H11"/>',  // new: back to an earlier point
  // the sky: the header's Dawn or Dusk label, and sunrise and sunset on the sky strip
  sun: '<circle cx="12" cy="12" r="3.75"/><path d="M12 3.5v2M12 18.5v2M3.5 12h2M18.5 12h2M6 6l1.4 1.4M16.6 16.6L18 18M6 18l1.4-1.4M16.6 7.4L18 6"/>',  // new
  moon: '<path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a7.75 7.75 0 1 0 10 10z"/>',  // new
  sunrise: '<path d="M3.5 19.5h17"/><path d="M12 15.5v-11"/><path d="M7.5 9L12 4.5 16.5 9"/>',  // new: up from the horizon
  sunset: '<path d="M3.5 19.5h17"/><path d="M12 4.5v11"/><path d="M7.5 11l4.5 4.5 4.5-4.5"/>',  // new: down to the horizon
  lock: '<rect x="5.5" y="10.5" width="13" height="10" rx="2"/><path d="M8.5 10.5v-3a3.5 3.5 0 0 1 7 0v3"/><path d="M12 15v1.5"/>',  // new: secret, kept private
};
/* An icon as an <svg>. Decorative by default (the word beside it says what it means); give `label` when the icon
   stands alone, and it is announced as that. An unknown name draws nothing and says so in the console. */
function icon(name, label) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("class", "ic");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("fill", "none"); s.setAttribute("stroke", "currentColor");
  s.setAttribute("stroke-width", String(ICON_RULES.stroke)); s.setAttribute("stroke-linecap", "round"); s.setAttribute("stroke-linejoin", "round");
  if (label) { s.setAttribute("role", "img"); s.setAttribute("aria-label", label); } else s.setAttribute("aria-hidden", "true");
  if (Object.hasOwn(ICONS, name)) s.innerHTML = ICONS[name];   // constant markup only
  else console.error("Lunete: no icon named " + name);
  return s;
}
