// SPDX-License-Identifier: FSL-1.1-ALv2
// SPDX-FileCopyrightText: 2026 Alex Bubnov
"use strict";
/* Settings > Look > Brightness: puts the background, panels, wells, lines and control borders of Dawn or Dusk at a
   position from 0 to 100 on <html>, from brightness.js (written by tools/theme_contrast.py, loaded just before this
   file). At 50, the standard, it takes them off, so the theme blocks in index.html hold. Under Higher contrast the
   borders stay off too: index.html's Higher contrast block has one border for every position, so put
   data-contrast on <html> before calling this. app.js calls it too, so the first frame and every later change read
   one table. */
function wearBrightness(root, theme, position) {
  const table = typeof LUNETE_BRIGHTNESS === "object" ? LUNETE_BRIGHTNESS[theme] : null;
  const at = Math.round(Number(position));
  const off = !table || !Number.isFinite(at) || at === 50;
  for (const token of ["bg", "surface", "well", "line", "control"]) {
    if (off || !table[token] || (token === "control" && root.dataset.contrast === "more")) root.style.removeProperty("--" + token);
    else root.style.setProperty("--" + token, table[token][Math.min(100, Math.max(0, at))]);
  }
}
/* Runs at the top of the page, before anything is drawn. It hides the page (html.wait, see index.html) until
   app.js has loaded the two font faces and lifts the class, so no text ever changes face on screen. The cap lifts
   it after 1500 ms whatever happens, so a font that fails or a script that breaks never leaves the page blank.
   It also puts on the look this browser showed last (app.js keeps it as lunete.look each time the settings in
   force are applied), so a reload never flashes another theme: Dawn or Dusk, with "system" read from the
   computer's light or dark setting right now and "sun" from the place's sunrise and sunset, brightness, higher
   contrast, animations, text size and density, and the room for the sky strip when a place is known.
   Once app.js has the settings from the server, those have the last word. */
(() => {
  const root = document.documentElement;
  root.classList.add("wait");
  setTimeout(() => root.classList.remove("wait"), 1500);
  let look = null;
  // Lunete 0.5 kept it as arcade.look; app.js copies that over on its first start, which comes after this.
  try { look = JSON.parse(localStorage.getItem("lunete.look") ?? localStorage.getItem("arcade.look")); } catch { return; }
  if (!look || typeof look !== "object" || typeof look.mode !== "string") return;
  // "sun": the half for this moment at the place app.js kept (sun.js, loaded just before); with no place yet, the
  // computer's, as app.js does.
  const sun = look.mode === "sun" && typeof LuneteSun === "object" ? LuneteSun.state(Date.now(), look.lat, look.lon) : null;
  const computer = matchMedia("(prefers-color-scheme: dark)").matches;
  const dark = look.mode === "dark" || (look.mode === "system" && computer) || (look.mode === "sun" && (sun ? sun.half === "dusk" : computer));
  root.dataset.theme = dark ? "dusk" : "dawn";
  if (look.contrast === true) root.dataset.contrast = "more";
  wearBrightness(root, root.dataset.theme, look.brightness);
  // A place is known, so app.js will draw the sky strip: keep its room from the first frame (index.html, html.sky-on).
  if (typeof LuneteSun === "object" && LuneteSun.state(Date.now(), look.lat, look.lon)) root.classList.add("sky-on");
  if (look.animations === false) root.classList.add("no-anim");
  if (Number.isFinite(look.font_size) && look.font_size > 0) root.style.setProperty("--fz", String(look.font_size / 16));
  if (["compact", "comfortable", "spacious"].includes(look.density)) root.classList.add("density-" + look.density);
})();
