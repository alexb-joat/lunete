// SPDX-License-Identifier: AGPL-3.0-or-later
// Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"use strict";
/* Runs at the top of the page, before anything is drawn. It hides the page (html.wait, see index.html) until
   app.js has loaded the theme family's two font faces and lifts the class, so no text ever changes face on
   screen. The cap lifts it after 1500 ms whatever happens, so a font that fails or a script that breaks never
   leaves the page blank.
   It also puts on the look this browser showed last (app.js keeps it as lunete.look each time the settings in
   force are applied), so a reload never flashes another theme: the theme, with "system" read from the computer's
   light or dark setting right now, higher contrast, animations, text size and density. Once app.js has the
   settings from the server, those have the last word. */
(() => {
  const root = document.documentElement;
  root.classList.add("wait");
  setTimeout(() => root.classList.remove("wait"), 1500);
  let look = null;
  // Lunete 0.5 kept it as arcade.look; app.js copies that over on its first start, which comes after this.
  try { look = JSON.parse(localStorage.getItem("lunete.look") ?? localStorage.getItem("arcade.look")); } catch { return; }
  if (!look || typeof look.theme !== "string" || !/^[a-z]+$/.test(look.theme)) return;
  const dark = look.mode === "dark" || (look.mode === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  root.dataset.theme = `${look.theme}-${dark ? "dark" : "light"}`;
  if (look.contrast === true) root.dataset.contrast = "more";
  if (look.animations === false) root.classList.add("no-anim");
  if (Number.isFinite(look.font_size) && look.font_size > 0) root.style.setProperty("--fz", String(look.font_size / 16));
  if (["compact", "comfortable", "spacious"].includes(look.density)) root.classList.add("density-" + look.density);
})();
