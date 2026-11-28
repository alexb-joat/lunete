"use strict";
/* Runs at the top of the page, before anything is drawn. It hides the page (html.wait, see index.html) until
   app.js has loaded the theme family's two font faces and lifts the class, so no text ever changes face on
   screen. The cap lifts it after 1500 ms whatever happens, so a font that fails or a script that breaks never
   leaves the page blank. (The next step applies the cached theme here too, so a reload never flashes another.) */
document.documentElement.classList.add("wait");
setTimeout(() => document.documentElement.classList.remove("wait"), 1500);
