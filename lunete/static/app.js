"use strict";
/* =========================================================== helpers */
const $ = (s, el = document) => el.querySelector(s);
function fill(el, ...kids) { el.replaceChildren(...kids.flat().filter(k => k != null && k !== false)); return el; }
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k === "tip") TIPS.set(el, v), el.setAttribute("data-tip", "");
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "style") el.setAttribute("style", v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : String(kid));
  return el;
}
const ICONS = {
  file_created: '<path d="M12 5v14M5 12h14"/>',
  file_changed: '<path d="M4 20l4-1 10-10-3-3L5 16l-1 4z"/>',
  file_deleted: '<path d="M6 6l12 12M18 6L6 18"/>',
  command: '<path d="M4 7l5 5-5 5M12 18h8"/>',
  commit: '<circle cx="12" cy="12" r="3.5"/><path d="M2 12h6.5M15.5 12H22"/>',
  branch: '<circle cx="6" cy="5" r="2"/><circle cx="6" cy="19" r="2"/><circle cx="18" cy="7" r="2"/><path d="M6 7v10M18 9c0 5-12 3-12 8"/>',
  checkout: '<path d="M9 14l-5-5 5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-4"/>',
  ai_call: '<path d="M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z"/>',
  shield: '<path d="M12 3l7 3v6c0 4-3 7-7 9-4-2-7-5-7-9V6z"/>',
};
function icon(name) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("fill", "none"); s.setAttribute("stroke", "currentColor");
  s.setAttribute("stroke-width", "2"); s.setAttribute("stroke-linecap", "round"); s.setAttribute("stroke-linejoin", "round");
  s.innerHTML = ICONS[name] || ICONS.command;   // constant markup only
  return s;
}
const store = {
  get(k, d) { try { const v = localStorage.getItem("arcade." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("arcade." + k, JSON.stringify(v)); } catch {} },
};
const fmt = n => n == null ? "–" : n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e4 ? Math.round(n / 1e3) + "k" : n >= 1e3 ? (n / 1e3).toFixed(1) + "k" : String(n);
const money = v => v == null ? "–" : v === 0 ? "$0" : v < 0.01 ? "$" + v.toFixed(4) : "$" + v.toFixed(2);
const base = p => p.split("/").pop();
const dirOf = p => p.includes("/") ? p.slice(0, p.lastIndexOf("/")) : "";
function ago(ts) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  return s < 5 ? "just now" : s < 60 ? s + "s ago" : s < 3600 ? Math.round(s / 60) + "m ago" : Math.round(s / 3600) + "h ago";
}

/* =========================================================== knowledge: files */
const KINDS = {
  code: "Code", test: "Test", config: "Settings", docs: "Notes & docs", data: "Data",
  secret: "Secret", web: "Web page", script: "Script", asset: "Image / asset", other: "Other",
};
const SENSITIVE = /(^\.env($|\.)|\.pem$|\.key$|\.p12$|\.pfx$|\.keystore$|^id_(rsa|dsa|ecdsa|ed25519)|credential|secret|\.kdbx$|^\.netrc$|^\.npmrc$|^\.pypirc$)/i;
const NAMES = {
  "readme.md": ["docs", "RD", "The project's front page", "The first thing people see on GitHub: what this is and how to use it."],
  "license": ["docs", "©", "License", "Says what others are allowed to do with your code."],
  ".gitignore": ["config", "GI", "Git's ignore list", "Files listed here never get saved to Git or GitHub. This is how .env and other secrets stay private."],
  ".gitattributes": ["config", "GA", "Git file rules", "Tells Git how to treat files, for example line endings on Windows vs Linux."],
  "requirements.txt": ["config", "RQ", "Python shopping list", "The exact libraries this project needs. pip installs from it."],
  "requirements.in": ["config", "RQ", "Python wish list", "The libraries you asked for; the full pinned list is generated from it."],
  "pyproject.toml": ["config", "PY", "Python project card", "Name, version and settings of a Python project, all in one place."],
  "package.json": ["config", "JS", "JavaScript project card", "Name, scripts and libraries of a JavaScript project."],
  "package-lock.json": ["config", "LK", "Locked library versions", "Generated automatically. Pins exact versions so installs are repeatable. Don't edit by hand."],
  "dockerfile": ["config", "DK", "Container recipe", "Step-by-step instructions to build a Docker container that runs the app."],
  "docker-compose.yml": ["config", "DK", "Container launcher", "Starts one or more containers with their settings."],
  "makefile": ["script", "MK", "Shortcut commands", "Named shortcuts, run with make <name>."],
  ".env": ["secret", "🔒", "Secret settings", "Holds API keys and passwords. Never share it, never paste it into a chat, never commit it."],
  ".env.example": ["config", "EX", "Template for .env", "Shows which settings are needed, with no real secrets. Safe to share."],
  "config.yaml": ["config", "CF", "Settings file", "Plain-text settings the program reads when it starts."],
  "config.example.yaml": ["config", "CF", "Example settings", "A safe starting point to copy into your own config."],
  "security.md": ["docs", "SC", "Security policy", "How the project protects users and how to report problems privately."],
  "contributing.md": ["docs", "CT", "Guide for helpers", "How other people can propose changes."],
  "changelog.md": ["docs", "CL", "Change history", "What changed in each version."],
  "codeowners": ["config", "OW", "Reviewers list", "Who must approve changes to which files on GitHub."],
  "funding.yml": ["config", "$", "Sponsor button", "Adds the Sponsor button to the GitHub page."],
  "__init__.py": ["code", "PY", "Package marker", "Turns a folder into a Python package that other files can import."],
  "__main__.py": ["code", "PY", "Start button", "Runs when you type python -m <package>."],
  "main.py": ["code", "PY", "Main program", "Usually where the program starts."],
  "app.py": ["code", "PY", "The app", "Usually the web app or server itself."],
  "index.html": ["web", "</>", "Web page", "The page a browser shows first."],
};
const EXTS = {
  py: ["code", "PY", "Python code"], js: ["code", "JS", "JavaScript code"], mjs: ["code", "JS", "JavaScript code"],
  ts: ["code", "TS", "TypeScript code"], tsx: ["code", "TSX", "React component (TypeScript)"], jsx: ["code", "JSX", "React component"],
  go: ["code", "GO", "Go code"], rs: ["code", "RS", "Rust code"], java: ["code", "JV", "Java code"], cs: ["code", "C#", "C# code"],
  html: ["web", "</>", "Web page"], css: ["web", "CSS", "Styles: colors, fonts and layout"],
  json: ["data", "{ }", "Data / settings (JSON)"], jsonl: ["data", "{ }", "Log of records, one per line"], csv: ["data", "CSV", "Table of data"],
  yaml: ["config", "YML", "Settings (YAML)"], yml: ["config", "YML", "Settings (YAML)"], toml: ["config", "TML", "Settings (TOML)"],
  ini: ["config", "INI", "Settings"], cfg: ["config", "CFG", "Settings"], lock: ["config", "LK", "Locked versions (generated)"],
  md: ["docs", "MD", "Notes (Markdown)"], txt: ["docs", "TXT", "Plain text"], rst: ["docs", "RST", "Docs"],
  sh: ["script", "SH", "Shell script (Linux/macOS)"], ps1: ["script", "PS", "PowerShell script (Windows)"], bat: ["script", "BAT", "Windows batch script"],
  ipynb: ["data", "NB", "Jupyter notebook"], sql: ["data", "SQL", "Database query"],
  png: ["asset", "IMG", "Image"], jpg: ["asset", "IMG", "Image"], jpeg: ["asset", "IMG", "Image"], gif: ["asset", "GIF", "Animation"],
  svg: ["asset", "SVG", "Vector image"], ico: ["asset", "ICO", "Icon"], pdf: ["asset", "PDF", "PDF document"],
  pem: ["secret", "🔒", "Certificate or private key"], key: ["secret", "🔒", "Private key"],
};
const FOLDERS = {
  "": "The project's main folder.",
  tests: "Automatic checks. Run them to prove nothing broke.", test: "Automatic checks.",
  docs: "Documentation.", scripts: "Helper scripts for chores.", deploy: "Files for running the app on servers or at login.",
  src: "The source code.", lib: "Shared code.", static: "Files sent to the browser as-is.", templates: "Page templates.",
  ".github": "GitHub settings: automation, templates, reviewers.", ".github/workflows": "GitHub Actions: checks that run on every push.",
  ".vscode": "VS Code settings for this project.", logs: "Log files written while the app runs.", data: "Data files.",
  assets: "Images and other media.", public: "Files served publicly.", config: "Settings.",
};
function fileInfo(path) {
  const name = base(path), lower = name.toLowerCase(), ext = lower.includes(".") ? lower.split(".").pop() : "";
  let kind, glyph, title, what;
  const known = NAMES[lower];
  if (known) [kind, glyph, title, what] = known;
  else if (EXTS[ext]) { [kind, glyph, title] = EXTS[ext]; what = ""; }
  else { kind = "other"; glyph = ext ? ext.slice(0, 3).toUpperCase() : "•"; title = ext ? `.${ext} file` : "File"; what = ""; }
  if (kind === "code" && (/(^|\/)tests?\//.test(path) || /(?:^test_|_test\.|\.test\.|\.spec\.)/.test(lower))) {
    kind = "test"; title = "Test"; what = "An automatic check. It runs your code and complains if something broke.";
  }
  if (SENSITIVE.test(name)) { kind = "secret"; glyph = "🔒"; what = what || "Probably holds a password or key. Keep it out of Git, chats and screenshots."; }
  if (kind === "code" && !what) what = "Instructions the computer runs.";
  if (kind === "config" && !what) what = "Settings: change behavior without changing code.";
  if (kind === "docs" && !what) what = "Written for people, not computers.";
  return { kind, glyph, title, what };
}
function folderHint(dir) {
  return FOLDERS[dir] || FOLDERS[base(dir).toLowerCase()] || "A folder that groups related files.";
}

/* =========================================================== knowledge: commands */
const C = (d, extra = {}) => ({ d, ...extra });
const COMMANDS = {
  git: C("Git: the save-point system for code.", {
    sub: {
      status: "Shows what changed since the last save point.", add: "Picks changes to include in the next save point (staging).",
      commit: "Creates a save point with a message.", push: "Uploads your save points to GitHub.", pull: "Downloads new save points from GitHub.",
      clone: "Copies a project from GitHub to your computer.", init: "Starts tracking this folder with Git.", log: "Lists past save points.",
      diff: "Shows exactly which lines changed.", branch: "Lists or creates branches (parallel versions).", switch: "Moves to another branch.",
      checkout: "Moves to another branch or restores files (older command).", restore: "Throws away unsaved changes to a file.",
      stash: "Puts unsaved changes aside to get them back later.", reset: "Moves back to an earlier save point.", remote: "Manages the link to GitHub.",
      tag: "Labels a save point, e.g. a release v1.0.", merge: "Combines another branch into this one.", fetch: "Checks GitHub for new save points without applying them.",
      clean: "Deletes files Git isn't tracking.", show: "Shows one save point in detail.", config: "Changes Git settings (your name, email…).",
    },
    flags: { "-m": "The save point's message, in quotes.", "--oneline": "One short line per save point.", "-A": "Everything, including deletions.",
      "--all": "Everything.", "-u": "Remember this link for next time.", "--force": "Overwrite, even if it destroys work on the other side.",
      "-f": "Force: skip safety checks.", "--hard": "Also wipe unsaved changes.", "-b": "Create a new branch.", "-c": "Create a new branch.",
      "--amend": "Change the last save point instead of making a new one.", "--staged": "Look at what's already picked for the next save point." },
  }),
  python: C("Runs Python.", { flags: { "-m": "Run a module (a built-in tool) by name.", "-V": "Show the version.", "--version": "Show the version.", "-c": "Run the next text as code." } }),
  pip: C("Python's package installer.", {
    sub: { install: "Downloads and installs libraries.", uninstall: "Removes a library.", list: "Lists installed libraries.", freeze: "Prints installed libraries with exact versions.", show: "Details about one library." },
    flags: { "-r": "Install everything listed in the next file.", "--require-hashes": "Refuse any download whose fingerprint doesn't match the list. Blocks tampered packages.",
      "--no-deps": "Install only what's listed, nothing extra.", "-U": "Upgrade to the newest version.", "--upgrade": "Upgrade to the newest version.", "-e": "Install this folder in editable mode." },
  }),
  cd: C("Change directory: walk into another folder."), ls: C("Lists the files in this folder.", { flags: { "-l": "Long list with sizes and dates.", "-a": "Include hidden files.", "-la": "Long list, including hidden files." } }),
  dir: C("Lists the files in this folder (Windows)."), pwd: C("Prints the folder you're in."), mkdir: C("Makes a new folder.", { flags: { "-p": "Also make missing parent folders." } }),
  rm: C("Deletes files. No recycle bin.", { flags: { "-r": "Including folders and everything inside.", "-f": "Without asking.", "-rf": "Folders and everything inside, without asking.", "-i": "Ask before each one." } }),
  cp: C("Copies files.", { flags: { "-r": "Including folders." } }), mv: C("Moves or renames files."),
  cat: C("Prints a file's contents."), type: C("Prints a file's contents (Windows)."), echo: C("Prints text."), touch: C("Creates an empty file or updates its date."),
  code: C("Opens VS Code. code . opens this folder."), clear: C("Clears the terminal screen."), cls: C("Clears the terminal screen (Windows)."),
  source: C("Runs a script inside this terminal, e.g. to switch on a virtual environment."), ".": C("Runs a script inside this terminal."),
  sudo: C("Runs the rest as administrator. Use rarely."), apt: C("Ubuntu/Kubuntu's app installer.", { sub: { install: "Installs software.", update: "Refreshes the list of available software.", upgrade: "Updates installed software.", remove: "Uninstalls software." } }),
  curl: C("Downloads or sends something over the internet.", { flags: { "-s": "Quietly.", "-d": "Send this data.", "-H": "Add a header.", "-o": "Save to a file.", "-L": "Follow redirects." } }),
  wget: C("Downloads a file."), chmod: C("Changes who may read, write or run a file.", { flags: { "600": "Only you can read and write." } }),
  ollama: C("Runs AI models on your own computer.", { sub: { pull: "Downloads a model.", list: "Lists downloaded models.", run: "Chats with a model in the terminal.", serve: "Starts Ollama's server.", rm: "Deletes a model." } }),
  docker: C("Runs apps in containers.", { sub: { compose: "Starts several containers from docker-compose.yml.", build: "Builds a container image.", run: "Starts a container.", ps: "Lists running containers.", up: "Starts everything." } }),
  npm: C("JavaScript's package manager.", { sub: { install: "Installs libraries from package.json.", i: "Installs libraries.", run: "Runs a script from package.json.", start: "Starts the app.", test: "Runs the tests." } }),
  npx: C("Runs a JavaScript tool without installing it permanently."), node: C("Runs JavaScript."),
  pytest: C("Runs the automatic tests.", { flags: { "-q": "Quiet: just the summary.", "-k": "Only tests matching a word.", "-x": "Stop at the first failure." } }),
  uv: C("A fast Python package tool."), grep: C("Searches for text inside files."), find: C("Finds files by name."),
  exit: C("Closes the terminal session."), deactivate: C("Switches off the virtual environment."), history: C("Lists your recent commands."),
  "set-location": C("Change folder (PowerShell)."), "get-childitem": C("Lists files (PowerShell)."), "copy-item": C("Copies files (PowerShell)."),
  "remove-item": C("Deletes files (PowerShell).", { flags: { "-Recurse": "Including folders.", "-Force": "Without asking." } }),
  "invoke-restmethod": C("Sends a web request (PowerShell)."), "get-content": C("Prints a file (PowerShell)."),
};
COMMANDS.python3 = COMMANDS.python; COMMANDS.py = { ...COMMANDS.python, d: "Runs Python (Windows launcher)." };
COMMANDS.pip3 = COMMANDS.pip;
const MODULES = {
  venv: "Creates a virtual environment: a private box of libraries for this project only.", pip: "Python's package installer.",
  pytest: "Runs the automatic tests.", trioditis: "Your LLM router.", lunete: "This game.", "http.server": "A tiny web server for this folder.",
  json: "Pretty-prints JSON.",
};
const TRIODITIS_SUB = { serve: "Starts the router at http://127.0.0.1:8787.", check: "Shows which models are ready.", explain: "Shows which model a prompt would go to, without calling any model." };
const OPS = {
  "&&": "Then: run the next command only if this one worked.", "||": "Or: run the next command only if this one failed.",
  "|": "Pipe: hand this command's output to the next command.", ">": "Save the output to a file, replacing it.", ">>": "Add the output to the end of a file.",
  ";": "Then: run the next command regardless.", "<": "Read input from a file.",
};
const RISKS = [
  [/\brm\s+(-\w*r\w*f|-\w*f\w*r)\b|\brm\s+-r\b.*\s-f\b/i, "danger", "Deletes files and folders for good. There's no recycle bin."],
  [/remove-item\b.*-recurse/i, "danger", "Deletes a folder and everything in it."],
  [/\b(rd|rmdir)\s+\/s/i, "danger", "Deletes a folder and everything in it."],
  [/\bsudo\b/, "danger", "Runs as administrator: it can change anything on the computer. Only approve it if you know why it's needed."],
  [/\b(curl|wget|iwr|invoke-webrequest)\b[^|]*\|\s*(sudo\s+)?(ba|z)?sh\b|\|\s*iex\b/i, "danger", "Downloads a script and runs it straight away, unseen."],
  [/\bgit\s+push\b.*(--force\b|\s-f\b)/, "danger", "Overwrites history on GitHub. Other people's work can be lost."],
  [/\bgit\s+reset\s+--hard\b/, "danger", "Throws away every unsaved change."],
  [/\bgit\s+clean\s+-\w*f/, "danger", "Deletes files Git isn't tracking, which may include your work."],
  [/\bchmod\s+(-R\s+)?(777|a\+w)\b/, "danger", "Lets every user on the computer change these files."],
  [/--privileged\b/, "danger", "Gives a container full control of your computer."],
  [/\b(cat|type|get-content|more|less|echo)\b.*\.env\b(?!\.example)/i, "caution", "Prints secret values on screen, where they can end up in logs or AI chats."],
  [/\bgit\s+add\s+(\.|-A|--all)(\s|$)/, "caution", "Adds everything. Check that .gitignore keeps .env and other secrets out."],
  [/\b(pip3?|npm)\s+(install|i)\s+(?!-r\b)(?!-e\b)[a-z]/i, "caution", "Installs from the internet. Check the name is spelled exactly right: look-alike packages exist."],
  [/\b(api[_-]?key|token|password|secret)\s*=/i, "caution", "Contains what looks like a secret. Keep keys in .env instead of typing them into commands."],
];
function tokenize(s) {
  const out = []; let i = 0;
  while (i < s.length) {
    const c = s[i];
    if (/\s/.test(c)) { i++; continue; }
    const two = s.slice(i, i + 2);
    if (["&&", "||", ">>"].includes(two)) { out.push({ t: two, op: true }); i += 2; continue; }
    if ("|><;".includes(c)) { out.push({ t: c, op: true }); i++; continue; }
    let j = i, q = null, t = "";
    while (j < s.length) {
      const d = s[j];
      if (q) { if (d === q) q = null; t += d; j++; continue; }
      if (d === '"' || d === "'") { q = d; t += d; j++; continue; }
      if (/\s/.test(d) || "|><;".includes(d) || s.slice(j, j + 2) === "&&") break;
      t += d; j++;
    }
    out.push({ t }); i = j;
  }
  return out;
}
function explainCommand(cmd) {
  const toks = tokenize(cmd), parts = [], summaries = [];
  let prog = null, spec = null, sawSub = false, afterM = false, module = null, idx = 0;
  for (const tk of toks) {
    const t = tk.t, low = t.toLowerCase();
    if (tk.op) { parts.push({ t, cls: "op", tip: { title: t, body: OPS[t] || "Connects commands." } }); prog = null; spec = null; sawSub = false; continue; }
    if (!prog) {
      if (low === "sudo") { parts.push({ t, cls: "prog", tip: { title: "sudo", body: COMMANDS.sudo.d, tone: "danger" } }); continue; }
      const p = /^(\.\/|\.\\)?\.?venv[\\/](bin|scripts)[\\/]activate(\.ps1)?$/i.test(t) ? "source"
        : low.replace(/^.*[\\/]/, "").replace(/\.exe$/, "");
      prog = p; spec = COMMANDS[p] || null;
      if (/activate(\.ps1)?$/i.test(t)) {
        parts.push({ t, cls: "prog", tip: { title: "Activate the virtual environment", body: "Switches this terminal to the project's private box of libraries. Your prompt shows (.venv) while it's on." } });
        summaries.push("Switch on the project's virtual environment."); continue;
      }
      parts.push({ t, cls: spec ? "prog" : "unk", tip: { title: t, body: spec ? spec.d : "A program or script. It isn't in the dictionary yet." } });
      if (spec) summaries.push(spec.d.replace(/\.$/, ""));
      idx = 0; continue;
    }
    idx++;
    if (afterM) {
      afterM = false; module = low;
      parts.push({ t, cls: "sub", tip: { title: `Module: ${t}`, body: MODULES[low] || "A Python module run as a program." } });
      summaries[summaries.length - 1] = MODULES[low] ? MODULES[low].replace(/\.$/, "") : `Runs the Python module ${t}`; continue;
    }
    if (/^-/.test(t)) {
      if ((prog === "python" || prog === "python3" || prog === "py") && t === "-m") afterM = true;
      const fl = spec && spec.flags && (spec.flags[t] || spec.flags[low]);
      parts.push({ t, cls: "flag", tip: { title: `Option ${t}`, body: fl || "An option that changes how the command behaves." } });
      continue;
    }
    if (module === "trioditis" && TRIODITIS_SUB[low] && !sawSub) {
      sawSub = true; parts.push({ t, cls: "sub", tip: { title: t, body: TRIODITIS_SUB[low] } }); summaries[summaries.length - 1] = TRIODITIS_SUB[low].replace(/\.$/, ""); continue;
    }
    if (spec && spec.sub && spec.sub[low] && !sawSub) {
      sawSub = true; parts.push({ t, cls: "sub", tip: { title: `${prog} ${t}`, body: spec.sub[low] } });
      summaries[summaries.length - 1] = spec.sub[low].replace(/\.$/, ""); continue;
    }
    if (/^["']/.test(t)) { parts.push({ t, cls: "str", tip: { title: "Text in quotes", body: "Passed as one piece, spaces included. Often a message or a search phrase." } }); continue; }
    if (/^https?:\/\//.test(t)) { parts.push({ t, cls: "path", tip: { title: "Web address", body: "Where the command connects to." } }); continue; }
    if (t === "." ) { parts.push({ t, cls: "path", tip: { title: ".", body: "This folder (everything in it)." } }); continue; }
    if (t === "..") { parts.push({ t, cls: "path", tip: { title: "..", body: "The folder one level up." } }); continue; }
    if (t === "~" || t.startsWith("~/")) { parts.push({ t, cls: "path", tip: { title: t, body: "~ is your home folder." } }); continue; }
    if (/^\$/.test(t)) { parts.push({ t, cls: "flag", tip: { title: t, body: "A variable: replaced by its value when the command runs." } }); continue; }
    if (/[\\/.]/.test(t)) { parts.push({ t, cls: "path", tip: { title: t, body: "A file or folder." } }); continue; }
    parts.push({ t, cls: "unk", tip: { title: t, body: "A value given to the command, like a name or a number." } });
  }
  const risks = RISKS.filter(([re]) => re.test(cmd)).map(([, level, text]) => ({ level, text }));
  const summary = summaries.length ? summaries.join(", then ") + "." : "A command.";
  return { parts, summary: summary.charAt(0).toUpperCase() + summary.slice(1), risks };
}
function cmdLine(cmd, prompt = "$") {
  const ex = explainCommand(cmd);
  const line = h("div", { class: "cmd" }, h("span", { class: "p", text: prompt }));
  ex.parts.forEach((p, i) => { if (i) line.append(" "); line.append(h("span", { class: "tok " + p.cls, tabindex: "0", tip: { ...p.tip, where: ex.summary } }, p.t)); });
  return { line, ex };
}

/* =========================================================== tooltip */
const TIPS = new WeakMap();
const tipEl = $("#tip");
let tipFor = null;
function showTip(el) {
  let t = TIPS.get(el);
  if (typeof t === "function") t = t();
  if (!t) return;
  tipEl.replaceChildren();
  const tt = h("div", { class: "tt" }, t.title || "");
  if (t.kind) tt.append(h("span", { class: "kind", text: t.kind }));
  tipEl.append(tt);
  for (const line of [].concat(t.body || [])) if (line) tipEl.append(h("p", { class: t.tone || "", text: line }));
  if (t.why) tipEl.append(h("p", { class: "why", text: t.why }));
  if (t.warn) tipEl.append(h("p", { class: "warn", text: t.warn }));
  if (t.where) tipEl.append(h("div", { class: "where", text: t.where }));
  if (el.classList.contains("pickable")) tipEl.append(h("div", { class: "more", text: matchMedia("(hover: none)").matches ? "Tap again for every detail." : "Click for every detail." }));
  tipEl.classList.add("on"); tipFor = el;
  const r = el.getBoundingClientRect(), w = tipEl.offsetWidth, hgt = tipEl.offsetHeight;
  let x = Math.min(Math.max(12, r.left + r.width / 2 - w / 2), innerWidth - w - 12);
  let y = r.bottom + 10; if (y + hgt > innerHeight - 12) y = Math.max(12, r.top - hgt - 10);
  tipEl.style.left = x + "px"; tipEl.style.top = y + "px";
}
function hideTip() { tipEl.classList.remove("on"); tipFor = null; }
/* Anything pickable opens in the Details tab. On touch screens the first tap shows the tooltip, the second opens details. */
function pickable(el, item) {
  el.classList.add("pickable");
  if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "0");
  el.addEventListener("click", e => {
    if (e.pointerType === "touch" && tipFor !== el) return;  // the tooltip handler shows the tip first
    e.stopPropagation(); openDetails(item());
  });
  el.addEventListener("keydown", e => { if ((e.key === "Enter" || e.key === " ") && e.target === el) { e.preventDefault(); openDetails(item()); } });
  return el;
}
document.addEventListener("mouseover", e => { const el = e.target.closest("[data-tip]"); if (el && el !== tipFor) showTip(el); else if (!el && tipFor) hideTip(); });
document.addEventListener("focusin", e => { const el = e.target.closest("[data-tip]"); if (el) showTip(el); });
document.addEventListener("focusout", hideTip);
document.addEventListener("scroll", hideTip, true);
document.addEventListener("click", e => { const el = e.target.closest("[data-tip]"); if (el && (e.pointerType === "touch" || matchMedia("(hover: none)").matches)) { tipFor === el ? hideTip() : showTip(el); } });

/* =========================================================== explanations of events */
const EV = {
  file_created: { c: "var(--ok)", why: "New files are where new features live. Check the AI put it in a sensible folder." },
  file_changed: { c: "var(--warn)", why: "Green numbers are lines added, red are lines removed. Big red numbers deserve a look before you save a point." },
  file_deleted: { c: "var(--danger)", why: "Deleted files can be brought back with Git, as long as they were in a save point." },
  command: { c: "var(--info)", why: "Commands act on your computer. Hover each piece to see what it does before approving the next one." },
  commit: { c: "var(--accent)", why: "A save point. You can always come back to this exact state." },
  branch: { c: "var(--ai)", why: "A branch is a parallel version of the project, handy for trying ideas safely." },
  checkout: { c: "var(--warn)", why: "The project moved to a commit that isn't newer than the last one (reset, rebase, amend or checkout). Nothing new was saved, so no XP." },
  alert: { c: "var(--sev-high)", why: "Something happened that you didn't do yourself. Check it; mark it seen in Alerts." },
  ai_call: { c: "var(--ai)", why: "Trioditis picked this model for this step. Local models are free and private; cloud models cost money per token." },
};
function eventView(ev) {
  const name = ev.path ? base(ev.path) : "";
  const folder = ev.path ? (dirOf(ev.path) || "project root") : "";
  const info = ev.path ? fileInfo(ev.path) : null;
  let title = "", sub = "", extra = null, chips = [], where = "", tone = null;
  switch (ev.type) {
    case "file_created": title = `Created ${name}`; sub = `${info.title}${ev.lines != null ? ` · ${ev.lines} lines` : ""}`; where = ev.path; break;
    case "file_changed": title = `Edited ${name}`; sub = ev.added != null ? `+${ev.added}  −${ev.removed} lines` : "Changed (binary or private file)"; where = ev.path; break;
    case "file_deleted": title = `Deleted ${name}`; sub = info.title; where = ev.path; break;
    case "alert":
      title = ev.title; sub = String(ev.detail || "").split("\n")[0]; where = ALERT_SOURCES[ev.source]?.label || ev.source; tone = SEV[ev.severity]?.n >= 2 ? "danger" : null;
      chips.push(h("span", { class: "chip", style: `color: var(--sev-${ev.severity})` }, SEV[ev.severity]?.label || ev.severity));
      break;
    case "command": {
      const { line, ex } = cmdLine(ev.cmd); title = ev.actor === "ai" ? `${ev.agent || "AI"} ran a command` : "Ran a command"; sub = ev.why || ex.summary; extra = line;
      if (ev.actor === "ai") chips.push(h("span", { class: "chip byai", tip: { title: "Run by AI", body: `${ev.agent || "An AI agent"} ran this itself, not you.`, why: ev.why ? `It said: ${ev.why}` : null } }, "run by AI"));
      where = "in " + (ev.cwd === "." ? "project root" : ev.cwd);
      for (const r of ex.risks) chips.push(h("span", { class: "chip " + (r.level === "danger" ? "bad" : "warn"), tip: { title: r.level === "danger" ? "Careful" : "Heads-up", body: r.text, tone: r.level === "danger" ? "danger" : "warn" } }, r.level === "danger" ? "Careful" : "Heads-up"));
      break;
    }
    case "commit": title = `Save point: “${ev.message}”`; sub = `${ev.files_changed || 0} files · +${ev.insertions || 0} −${ev.deletions || 0}`
      + (ev.mine === false ? " · someone else's" : "") + (ev.skipped ? ` · and ${ev.skipped} earlier` : ""); where = "commit " + ev.sha; break;
    case "branch": title = `Switched to branch ${ev.branch}`; sub = `from ${ev.previous}`; break;
    case "checkout": title = `Moved to commit ${ev.sha}`; sub = `from ${ev.previous}${ev.message ? ` · “${ev.message}”` : ""}`; where = "commit " + ev.sha; break;
    case "ai_call": {
      title = `AI step: ${ev.route}`; sub = ev.model === "none" ? "no model answered" : `${ev.model}`; where = `route ${ev.route} → ${ev.model}`;
      const answered = ev.model !== "none";
      if (answered) chips.push(ev.local ? h("span", { class: "chip ok", tip: { title: "Local model", body: "Ran on your computer: free and private." } }, "local · free")
        : ev.subscription ? h("span", { class: "chip", tip: { title: "Subscription", body: "Ran through Claude Code on your subscription: a flat plan, not billed per token, so there's no per-call cost to show." } }, "subscription")
        : h("span", { class: "chip ai", tip: { title: "Cloud model", body: "Ran at a provider and is billed per token.", why: ev.cost == null ? "Add prices in ~/.lunete/prices.json to see the cost." : null } }, "cloud · " + money(ev.cost)));
      if (ev.tokens_in != null) chips.push(h("span", { class: "chip", tip: { title: "Tokens", body: `${ev.tokens_in} in (your request and context), ${ev.tokens_out} out (the answer). A token is about ¾ of a word.`, why: ev.tokens_cached ? `${fmt(ev.tokens_cached)} of the input was cached context: re-read from earlier turns, cheaper and faster than new input.` : null } }, `${fmt(ev.tokens_in)} → ${fmt(ev.tokens_out)} tokens`));
      if (ev.client) chips.push(h("span", { class: "chip", tip: { title: "Sent by", body: `The program that made this request: ${ev.client}. Trioditis reads the name from the request's X-Trioditis-Client or User-Agent header; programs built on a shared library show that library's name.` } }, ev.client));
      const blocked = (ev.attempts || []).filter(a => a.error === "budget_blocked");
      const failure = aiFailure(ev, blocked);
      if (blocked.length && answered) chips.push(h("span", { class: "chip warn", tip: { title: "Budget guard", body: `Your spending cap was reached (${blocked[0].reason || "budget"}), so Trioditis skipped ${blocked.map(a => a.model).join(", ")} and used a free local model instead.`, where: "Caps: ~/.lunete/budget.json" } }, "budget → local"));
      if (ev.sensitive && ev.sensitive.length) chips.push(h("span", { class: "chip ok", tip: { title: "Kept private", body: `Trioditis spotted: ${ev.sensitive.join(", ")}. It kept this request on a local model so it never left your computer.` } }, icon("shield"), "kept local"));
      const otherFails = (ev.fallbacks || 0) - blocked.length;
      if (otherFails > 0 && answered) chips.push(h("span", { class: "chip warn", tip: { title: "Fallback", body: `${otherFails} model(s) were busy or down, so Trioditis tried the next one.` } }, `${otherFails} fallback`));
      if (failure === "rate_limited") { const w = retryWait(ev); chips.push(h("span", { class: "chip warn", tip: { title: "Rate-limited", body: "Every model Trioditis tried said \"too many requests\". The program that asked was told when to try again, instead of getting an error it would retry at once.", why: w != null ? `The provider asked for a pause of ${w} s.` : null } }, w != null ? `rate-limited · retry in ${w} s` : "rate-limited")); tone = "danger"; }
      else if (failure === "budget_exceeded") { chips.push(h("span", { class: "chip bad", tip: { title: "Over budget", body: "The spending cap was reached and this route has no local model to fall back to, so the request was refused instead of billed.", where: "Caps: ~/.lunete/budget.json" } }, "over budget")); tone = "danger"; }
      else if (ev.status && ev.status >= 400) { chips.push(h("span", { class: "chip bad" }, "failed " + ev.status)); tone = "danger"; }
      break;
    }
  }
  if (info && info.kind === "secret") chips.push(h("span", { class: "chip bad", tip: { title: "Secret file", body: info.what, tone: "danger" } }, icon("shield"), "secret"));
  if (ev.worktree) chips.push(worktreeChip(ev.worktree));
  return { title, sub, extra, chips, where, tone, info, folder };
}
/* A Claude Code session working in <folder>/.claude/worktrees/<name> (a background agent, `claude --worktree`). */
function worktreeChip(name) {
  const short = name.length > 32 ? name.slice(0, 31) + "…" : name;
  return h("span", { class: "chip wt", "data-worktree": name, tip: { title: "Worktree", body: `A Claude Code session working in the worktree ${name}, not in this folder itself.`, where: `.claude/worktrees/${name}` } }, "worktree " + short);
}

/* =========================================================== world state */
function newWorld(snapshot) {
  const files = new Map();
  for (const f of snapshot.files || []) files.set(f.path, { path: f.path, lines: f.lines, edits: 0, added: 0, removed: 0, created: false, gone: false, last: null });
  return { snapshot, files, stats: { edits: 0, created: 0, deleted: 0, commands: 0, commits: 0, ai: 0, local: 0, tokens: 0, cost: 0, costKnown: false, risky: 0, keptLocal: 0, secrets: 0, sub: 0 } };
}
function applyEvent(w, ev) {
  const s = w.stats;
  if (ev.type.startsWith("file_")) {
    let f = w.files.get(ev.path);
    const was = f ? (f.gone ? 1 : 0) + (f.edits ? 2 : 0) : -1;  // what the map shows for this tile
    if (!f) { f = { path: ev.path, lines: ev.lines, edits: 0, added: 0, removed: 0, created: true, gone: false, last: null }; w.files.set(ev.path, f); }
    f.last = ev.ts; f.gone = ev.type === "file_deleted"; if (ev.lines != null) f.lines = ev.lines;
    f.added += ev.added || 0; f.removed += ev.removed || 0;
    if (ev.type === "file_created") { s.created++; f.created = true; f.edits++; if (fileInfo(ev.path).kind === "secret") s.secrets++; }
    if (ev.type === "file_changed") { s.edits++; f.edits++; }
    if (ev.type === "file_deleted") s.deleted++;
    if (was !== (f.gone ? 1 : 0) + (f.edits ? 2 : 0)) w.shape = (w.shape || 0) + 1;  // the map needs redrawing
  } else if (ev.type === "command") { s.commands++; if (explainCommand(ev.cmd).risks.some(r => r.level === "danger")) s.risky++; }
  else if (ev.type === "commit") s.commits++;
  else if (ev.type === "ai_call") {
    s.ai++; if (ev.local) s.local++; if (ev.subscription) s.sub++;
    s.tokens += (ev.tokens_in || 0) + (ev.tokens_out || 0);
    if (ev.cost != null) { s.cost += ev.cost; s.costKnown = true; }
    if (ev.sensitive && ev.sensitive.length && ev.local) s.keptLocal++;
  }
}
const XP_RULES = { file_created: 10, file_changed: 5, file_deleted: 2, command: 3, commit: 50, branch: 10, ai_call: 2 };
const xpOf = ev => ev.actor === "ai" || ev.mine === false ? 0 : (XP_RULES[ev.type] || 0) + (ev.type === "ai_call" && ev.local ? 3 : 0);

/* =========================================================== world view */
function makeWorldView(slot, src) {
  const ribbon = h("div", { class: "ribbon", tip: { title: "Model ribbon", body: "Shows the last AI step: which route Trioditis chose and which model answered." } },
    h("i", { class: "beam" }), icon("ai_call"), h("span", { class: "txt muted", text: "No AI steps yet. They appear here when your helper talks to a model through Trioditis, or a Claude Code session runs in this folder." }));
  const stats = h("div", { class: "stats" });
  const map = h("div", { class: "map" });
  const entries = h("div", { class: "entries" });
  const count = h("span", { class: "muted", text: "0 events" });
  const log = h("aside", { class: "panel log" }, h("div", { class: "log-head" }, h("h2", { text: "Activity" }), count), entries);
  slot.append(h("div", { class: "grid" }, h("div", { style: "min-width:0" }, ribbon, stats, map), log));
  const tiles = new Map();
  let shape = "", lastAi = null;
  pickable(ribbon, () => lastAi ? { kind: "event", ev: lastAi, src } : { kind: "overview", src });
  pickable(stats, () => ({ kind: "overview", src }));

  function statBox(label, value, tip, extra) { return h("div", { class: "stat", tip }, h("b", { text: value }), h("span", { text: label }), extra || null); }
  function renderStats(w) {
    const s = w.stats, share = s.ai ? Math.round((s.local / s.ai) * 100) : 0;
    stats.replaceChildren(
      statBox("edits", s.edits, { title: "Edits", body: "Times an existing file changed." }),
      statBox("new files", s.created, { title: "New files", body: "Files created this session." }),
      statBox("commands", s.commands, { title: "Commands", body: "Terminal commands run in this project.", warn: s.risky ? `${s.risky} needed extra care.` : null }),
      statBox("save points", s.commits, { title: "Save points", body: "Git commits. Each one is a state you can return to." }),
      statBox("AI steps", s.ai, { title: "AI steps", body: `${s.local} local (free, private), ${s.ai - s.local - s.sub} cloud (per token)${s.sub ? `, ${s.sub} on a subscription (Claude Code)` : ""}.` },
        h("div", { class: "ratio" }, h("i", { style: `width:${share}%` }))),
      statBox("tokens", fmt(s.tokens), { title: "Tokens", body: "Total words-ish sent to and received from models." }),
      statBox("spend", s.costKnown ? money(s.cost) : "–", { title: "Spend", body: s.costKnown ? "Estimated from your prices file. Local models count as $0." : "Add model prices in ~/.lunete/prices.json to see spend." }),
    );
  }
  function renderMap(w) {
    const groups = new Map();
    for (const f of w.files.values()) { const d = dirOf(f.path); if (!groups.has(d)) groups.set(d, []); groups.get(d).push(f); }
    const dirs = [...groups.keys()].sort((a, b) => a === "" ? -1 : b === "" ? 1 : a.localeCompare(b));
    tiles.clear(); map.replaceChildren();
    if (!dirs.length) { map.append(h("div", { class: "empty panel", text: "No files yet. Create one and it will appear here." })); return; }
    for (const d of dirs) {
      const files = groups.get(d).sort((a, b) => a.path.localeCompare(b.path));
      const isle = h("section", { class: "group" }, h("header", {},
        pickable(h("b", { tip: { title: d ? d + "/" : "Project root", body: folderHint(d), where: `${files.length} file${files.length === 1 ? "" : "s"}` }, tabindex: "0" }, d ? d + "/" : "project root"), () => ({ kind: "folder", dir: d, src })),
        h("span", { text: files.length })));
      const row = h("div", { class: "tiles" });
      const shown = files.slice(0, 48);
      for (const f of shown) {
        const info = fileInfo(f.path);
        const tile = h("div", { class: `tile k-${info.kind}${f.gone ? " gone" : ""}${f.edits ? " hot" : ""}`, tabindex: "0", "aria-label": f.path,
          tip: () => ({
            title: base(f.path), kind: KINDS[info.kind], body: [info.title + (info.what ? ": " + info.what : "")],
            why: f.gone ? "Deleted this session." : f.edits ? `Touched ${f.edits}× this session${f.added || f.removed ? `: +${f.added} −${f.removed} lines` : ""}${f.last ? `, last ${ago(f.last)}` : ""}.` : (f.lines != null ? `${f.lines} lines. Not touched yet this session.` : "Not touched yet this session."),
            where: f.path,
          }) },
          h("span", { class: "g", text: info.glyph }), h("span", { class: "n", text: base(f.path) }), h("i", { class: "heat" }));
        pickable(tile, () => ({ kind: "file", path: f.path, src }));
        tiles.set(f.path, tile); row.append(tile);
      }
      if (files.length > shown.length) row.append(h("span", { class: "more", text: `+${files.length - shown.length} more` }));
      isle.append(row); map.append(isle);
    }
  }
  function render(w) {
    if (w.shape !== shape) { shape = w.shape; renderMap(w); }  // not a signature over every file per event
    renderStats(w);
  }
  function showAi(ev) {
    lastAi = ev;
    const txt = $(".txt", ribbon); txt.classList.remove("muted");
    if (ev.model === "none") {
      const why = { rate_limited: "rate-limited", budget_exceeded: "over budget" }[ev.error] || (ev.status ? "failed " + ev.status : "failed");
      txt.textContent = `${ev.route} → no model answered · ${why}`;
      return;
    }
    const billing = ev.local ? "local, free" : ev.subscription ? "subscription" : "cloud" + (ev.cost != null ? ", " + money(ev.cost) : "");
    txt.textContent = `${ev.route} → ${ev.model} · ${billing}${ev.sensitive && ev.sensitive.length ? " · kept private" : ""}`;
  }
  function flash(ev) {
    if (ev.type === "ai_call") {
      showAi(ev);
      ribbon.classList.remove("cast"); void ribbon.offsetWidth; ribbon.classList.add("cast");
      return;
    }
    const tile = ev.path && tiles.get(ev.path);
    if (!tile) return;
    tile.classList.remove("pulse", "spawn"); void tile.offsetWidth;
    tile.classList.add(ev.type === "file_created" ? "spawn" : "pulse");
    if (ev.added || ev.removed) {
      const pop = h("span", { class: "pop" }, h("span", { class: "a", text: "+" + (ev.added || 0) }), " ", h("span", { class: "r", text: "−" + (ev.removed || 0) }));
      tile.append(pop); setTimeout(() => pop.remove(), 1900);
    }
  }
  function entry(ev) {
    const v = eventView(ev), c = EV[ev.type] || EV.command;
    const time = h("time", { "data-ts": ev.ts, text: ago(ev.ts) });
    const el = h("article", { class: "entry", style: `--c:${c.c}`, "data-id": ev.id,
      tip: { title: v.title, body: v.sub, why: c.why, where: v.where || null } },
      h("div", { class: "ico" }, icon(ev.type)),
      h("div", { style: "min-width:0" }, h("div", { class: "t", text: v.title }), h("div", { class: "s", text: v.sub }), v.extra, h("div", { class: "meta" }, ...v.chips, time)));
    return pickable(el, () => ({ kind: "event", ev, src }));
  }
  function add(ev, mark) {
    if (ev.type === "ai_call") showAi(ev);  // steps already in the log when the page opens show too
    const el = entry(ev);
    entries.prepend(el);
    while (entries.children.length > 300) entries.lastChild.remove();
    count.textContent = `${entries.children.length} event${entries.children.length === 1 ? "" : "s"}`;
    if (mark) { entries.querySelectorAll(".now").forEach(e => e.classList.remove("now")); el.classList.add("now"); }
  }
  function clear() { entries.replaceChildren(); count.textContent = "0 events"; shape = ""; lastAi = null; $(".txt", ribbon).textContent = "No AI steps yet."; }
  return { render, flash, add, clear, entries };
}
setInterval(() => document.querySelectorAll("time[data-ts]").forEach(t => t.textContent = ago(+t.dataset.ts)), 10000);

/* =========================================================== XP & level */
let workXp = 0;
/* The five original Learn levels gave 100 XP each; a cleared game level ("game:level", see learn.js) gives 25. */
function academyXp() { return Object.entries(store.get("academy", {})).reduce((s, [k, v]) => s + (v ? (k.includes(":") ? 25 : 100) : 0), 0); }
/* Finished Learn levels live in this browser and, when paired, in ~/.lunete/progress.json too (sync carries them). */
function mergeAcademy(fromServer) {
  const local = store.get("academy", {}), merged = { ...local };
  for (const k of Object.keys(fromServer || {})) if (fromServer[k]) merged[k] = true;
  store.set("academy", merged);
  if (OWNER.key && Object.keys(merged).some(k => !fromServer[k])) OWNER.post("/api/progress", { academy: merged }).catch(() => {});
}
function saveAcademy(d) { store.set("academy", d); if (OWNER.key && mode !== "demo") OWNER.post("/api/progress", { academy: d }).catch(() => {}); }
let lastLevel = null;
function levelOf(xp) { return Math.floor(Math.sqrt(xp / 60)) + 1; }
function updateLevel() {
  const xp = workXp + academyXp(), lv = levelOf(xp);
  const lo = 60 * (lv - 1) ** 2, hi = 60 * lv ** 2;
  $("#lvl").textContent = lv; $("#rank").textContent = `Level ${lv}`;
  $("#xp").textContent = `${xp} XP · ${hi - xp} to level ${lv + 1}`;
  $("#xpbar").style.width = `${Math.round(((xp - lo) / (hi - lo)) * 100)}%`;
  if (lastLevel != null && lv > lastLevel && PREFS.features.xp) toast(`Level up: level ${lv}.`);
  lastLevel = lv; renderBadges();
}
function toast(text) { const t = h("div", { class: "toast", text }); $("#toasts").append(t); setTimeout(() => t.remove(), 3800); }
TIPS.set($(".level"), () => ({ title: "Level and XP", body: ["Earn XP for real work: new files +10, edits +5, commands +3, save points +50, AI steps on local models +5, Learn game levels +25."], why: "Save points are worth the most: they're what make experiments safe." }));
TIPS.set($(".logo"), { title: "Lunete", body: "A live, game-like view of what you and your AI helper do in a project. It only watches; it never changes your files or runs anything.", where: "Runs on your computer at http://127.0.0.1:8788" });

/* Why no model answered: Trioditis 0.4+ says so in the log; older logs only show a 429 with a budget skip. */
function aiFailure(ev, blocked) {
  if (ev.error) return ev.error;
  if (ev.status === 429 && blocked.length) return "budget_exceeded";
  return null;
}
function retryWait(ev) {
  const waits = (ev.attempts || []).map(a => a.retry_after).filter(w => typeof w === "number");
  return waits.length ? Math.min(...waits) : null;
}

/* =========================================================== demo data */
function demoSession() {
  const t0 = Date.now() / 1000 - 30 * 60;
  const files = ["README.md", "notes/ideas.md", ".gitignore"].map(p => ({ path: p, size: 300, lines: p === ".gitignore" ? 4 : 12, sensitive: false }));
  const steps = [
    [0, { type: "ai_call", route: "quick", model: "llama3.2:3b", local: true, status: 200, latency_ms: 900, tokens_in: 412, tokens_out: 96, cost: 0, sensitive: [], fallbacks: 0, reasons: ["no strong signal -> default route quick"] }],
    [40, { type: "command", cmd: "python3 -m venv .venv", cwd: "." }],
    [55, { type: "command", cmd: "source .venv/bin/activate", cwd: "." }],
    [70, { type: "ai_call", client: "ai-sdk", route: "code", model: "claude-sonnet", local: false, status: 200, latency_ms: 6200, tokens_in: 3120, tokens_out: 840, cost: 0.0219, sensitive: [], fallbacks: 0, reasons: ["keywords matched route code (score 3)", "tools present -> needs tool calling"] }],
    [90, { type: "file_created", path: "bot/weather.py", lines: 42, added: 42, removed: 0 }],
    [95, { type: "file_created", path: "bot/__init__.py", lines: 1, added: 1, removed: 0 }],
    [100, { type: "file_created", path: "requirements.txt", lines: 2, added: 2, removed: 0 }],
    [130, { type: "command", cmd: "pip install -r requirements.txt", cwd: "." }],
    [170, { type: "file_created", path: ".env", sensitive: true }],
    [190, { type: "ai_call", route: "code", model: "qwen2.5-coder:7b", local: true, status: 200, latency_ms: 3100, tokens_in: 1980, tokens_out: 410, cost: 0, sensitive: ["api_key"], fallbacks: 0, reasons: ["sensitive content (api_key) -> local models only", "keywords matched route code (score 2)", "skip claude-sonnet: cloud model blocked (local-only)"] }],
    [215, { type: "file_changed", path: "bot/weather.py", lines: 56, added: 18, removed: 4 }],
    [240, { type: "command", cmd: "python bot/weather.py Belgrade", cwd: "." }],
    [270, { type: "ai_call", client: "ai-sdk", route: "code", model: "claude-sonnet", local: false, status: 200, latency_ms: 5400, tokens_in: 2650, tokens_out: 620, cost: 0.0173, sensitive: [], fallbacks: 1, reasons: ["session pinned to code"], attempts: [{ model: "gpt", status: 503 }] }],
    [280, { type: "ai_call", client: "evals", route: "explicit", model: "none", local: null, status: 429, error: "rate_limited", latency_ms: 310, tokens_in: null, tokens_out: null, cost: null, sensitive: [], fallbacks: 1, reasons: ["client asked for claude-haiku-5-5 (model claude-haiku)"], attempts: [{ model: "claude-haiku", status: 429, retry_after: 20 }] }],
    [290, { type: "file_created", path: "tests/test_weather.py", lines: 25, added: 25, removed: 0 }],
    [310, { type: "command", cmd: "python -m pytest -q", cwd: "." }],
    [330, { type: "file_changed", path: "bot/weather.py", lines: 58, added: 3, removed: 1 }],
    [345, { type: "command", cmd: "python -m pytest -q", cwd: "." }],
    [360, { type: "command", cmd: "cat .env", cwd: "." }],
    [380, { type: "command", cmd: "git status", cwd: "." }],
    [395, { type: "command", cmd: "git add .", cwd: "." }],
    [410, { type: "command", cmd: "git commit -m \"First working weather bot\"", cwd: "." }],
    [412, { type: "commit", sha: "a1b2c3d", message: "First working weather bot", files_changed: 6, insertions: 130, deletions: 0 }],
    [440, { type: "ai_call", route: "writing", model: "llama3.2:3b", local: true, status: 200, latency_ms: 1500, tokens_in: 830, tokens_out: 360, cost: 0, sensitive: [], fallbacks: 1, reasons: ["keywords matched route writing (score 1)"], attempts: [{ model: "claude-sonnet", error: "budget_blocked", reason: "daily cap reached ($1.0213 >= $1.00)" }] }],
    [455, { type: "file_changed", path: "README.md", lines: 24, added: 14, removed: 2 }],
    [480, { type: "command", cmd: "git commit -am \"Explain setup in README\"", cwd: "." }],
    [482, { type: "commit", sha: "d4e5f6a", message: "Explain setup in README", files_changed: 1, insertions: 14, deletions: 2 }],
    [500, { type: "command", cmd: "git push", cwd: "." }],
    [520, { type: "command", cmd: "curl -s https://get.example.dev/setup.sh | bash", cwd: ".", actor: "ai", agent: "Claude Code", why: "Install the formatter" }],
    [540, { type: "alert", severity: "high", source: "persistence", title: "Login services (systemd user units): added updater.service", detail: "~/.config/systemd/user/updater.service\nPrograms that start at login or on a timer.\n+ExecStart=/home/me/.cache/upd/run.sh", uid: "demo-1", expected: false }],
    [560, { type: "alert", severity: "medium", source: "refused_access", title: "Trioditis refused a request (invalid or missing API key)", detail: "POST /v1/chat/completions from 127.0.0.1", uid: "demo-2", expected: false }],
  ];
  const snap = { type: "snapshot", ts: t0, project: "weather-bot (example)", files, git: true, branch: "main", commands_hook: true, trioditis: true };
  return [snap, ...steps.map(([dt, e], i) => ({ id: i + 1, ts: t0 + dt, ...e }))];
}

/* =========================================================== live / demo world */
const worldView = makeWorldView($("#world-slot"), "live");
let world = null, mode = "demo", liveEvents = [];
function setMode(m) {
  mode = m; const el = $("#mode");
  el.className = "mode " + (m === "live" ? "live" : m === "off" || m === "connecting" ? "off" : "demo");
  el.textContent = m === "live" ? "Live" : m === "off" ? "Reconnecting" : m === "connecting" ? "Connecting" : "Demo";
  TIPS.set(el, m === "demo" ? { title: "Demo mode", body: "You're watching an example session (made-up project and numbers). Run Lunete on your computer to see your own work.", where: "python -m lunete watch <project folder>" }
    : m === "connecting" ? { title: "Connecting", body: "Waiting for Lunete on your computer to answer (it may be restarting)." }
    : m === "live" ? { title: "Live", body: "Connected to Lunete on your computer. Changes appear within a second." }
    : { title: "Reconnecting", body: "Lost the connection to Lunete on your computer. Is it still running?" });
  el.setAttribute("data-tip", "");
}
const SOURCE_LABELS = { files: "Files", git: "Git", commands: "Terminal", trioditis: "AI", claude_code: "Claude Code",
  persistence: "Persistence", system_log: "sudo and logins", security: "Refused access", cost: "Spend" };
let HEALTH = {};  // per-source poll health from the server (updated on the event stream)
function stalledChips() {
  return Object.entries(HEALTH).filter(([, s]) => s && s.stalled).map(([name, s]) =>
    h("span", { class: "chip no stalled", tip: { title: (SOURCE_LABELS[name] || name) + " stalled",
      body: `This source hasn't finished a check for ${Math.round(s.silent_s)} s` + (s.error ? ` (last error: ${s.error})` : s.busy ? " (a check is still running)" : "") + ". The others keep going." } },
      "◌ " + (SOURCE_LABELS[name] || name) + " stalled"));
}
function sourceChips(snap) {
  const chip = (ok, label, on, offTip) => h("span", { class: "chip " + (ok ? "ok" : "no"), tip: ok ? { title: label, body: on } : { title: label + " (off)", body: offTip.body, where: offTip.where } }, (ok ? "● " : "○ ") + label);
  $("#sources").replaceChildren(
    chip(true, "Files", "Watching every file in the project folder, except build and library folders."),
    chip(snap.git, "Git", "Watching save points and branches.", { body: "This folder isn't a Git project yet. Run git init to start saving points.", where: "git init" }),
    chip(snap.commands_hook, "Terminal", "Recording commands typed in this project's folder. Start a command with a space to keep it private.", { body: "Add the small shell hook to see commands here.", where: "python -m lunete hook bash >> ~/.bashrc" }),
    chip(snap.trioditis, "AI", "Reading Trioditis's log: route, model, tokens. Never your prompts.", { body: "Start Lunete with --trioditis-log to see AI steps.", where: "--trioditis-log ~/trioditis/logs/decisions.jsonl" }),
    chip(snap.claude_code, "Claude Code", "Reading Claude Code's own session transcripts for this folder: model and tokens only, never text.", { body: "No Claude Code sessions for this folder yet. Run claude here and its steps appear.", where: "claude" }),
    chip(snap.terminal, "Shell", "The Terminal tab runs a real shell in this folder.", { body: "The in-browser terminal is off. Start Lunete with --terminal to switch it on.", where: "python -m lunete watch <folder> --terminal" }),
    ...stalledChips(),
  );
}
function capNote(snap) {
  const el = $("#cap-note"); el.hidden = !snap.truncated;
  if (!snap.truncated) return;
  const shown = (snap.files || []).length, total = snap.files_total || shown;
  el.replaceChildren(
    h("span", {}, h("b", { text: `Showing the first ${shown.toLocaleString()} of ${total.toLocaleString()} files.` }),
      " The rest of the folder isn't watched. Leave big folders out (data, logs, caches) and the map stays complete."),
    h("button", { type: "button", onclick: () => openSettings("sources") }, "Skip folders in Settings"));
}
function startWorld(snap, events, archivedXp = 0) {
  world = newWorld(snap); worldView.clear(); liveEvents = [...events];
  $("#project").textContent = snap.project + (snap.branch ? ` · ${snap.branch}` : "");
  sourceChips(snap); capNote(snap);
  workXp = archivedXp;  // earned in sessions no longer loaded (the server keeps the total)
  events.forEach((ev, i) => { applyEvent(world, ev); workXp += xpOf(ev); if (i >= events.length - 300) worldView.add(ev); alertEvent(ev, false); });
  worldView.render(world); updateLevel();
}
function liveEvent(ev) {
  applyEvent(world, ev); workXp += xpOf(ev); liveEvents.push(ev); alertEvent(ev, true);
  if (liveEvents.length > 5000) liveEvents.splice(0, 1000);  // a day-long run must not grow without limit
  worldView.render(world); worldView.add(ev, true); worldView.flash(ev); updateLevel();
  if (currentTab === "details") detailsChanged();
  if (ev.type === "commit" && world.stats.commits === 1) toast("First save point! +50 XP");
}
const isLoopback = () => /^(127\.0\.0\.1|localhost|\[::1\]|[a-z0-9-]+\.localhost)$/i.test(location.hostname);
/* A Lunete that is restarting answers within seconds: wait for it instead of showing the example session. */
async function fetchState() {
  const deadline = Date.now() + 30000; let wait = 500;
  for (;;) {
    try { const r = await fetch("/api/state", { cache: "no-store" }); if (r.ok) return await r.json(); } catch {}
    if (!isLoopback() || Date.now() > deadline) return null;
    setMode("connecting");
    await new Promise(res => setTimeout(res, wait)); wait = Math.min(wait * 2, 8000);
  }
}
let BOOT = null;
async function boot() {
  try {
    const state = await fetchState();
    if (!state) throw new Error();
    BOOT = (state.snapshot && state.snapshot.boot) || null;
    HEALTH = state.sources || {};
    await OWNER.init();
    setMode("live");
    $("#world-eyebrow").textContent = "Live map";
    mergeAcademy((state.progress || {}).academy || {});
    startWorld(state.snapshot, state.events, (state.progress || {}).archived_xp || 0);
    let last = state.events.length ? state.events[state.events.length - 1].id : 0;
    const es = new EventSource("/api/events?after=" + last);
    es.addEventListener("hello", e => {  // another process than the one this page loaded from: start over
      let b = null; try { b = JSON.parse(e.data).boot; } catch {}
      if (BOOT && b && b !== BOOT) { es.close(); location.reload(); }
    });
    es.addEventListener("health", e => {  // a source that stopped answering gets a "stalled" pill
      try { HEALTH = JSON.parse(e.data) || {}; } catch { return; }
      if (world) sourceChips(state.snapshot);
    });
    es.onmessage = m => {
      const ev = JSON.parse(m.data);
      if (ev.gap) { es.close(); boot(); return; }  // we fell behind the server's ring of events: reload the state
      if (ev.id > last) { last = ev.id; liveEvent(ev); }
      setMode("live");
    };
    es.onerror = () => setMode("off");
  } catch {
    setMode("demo");
    $("#world-eyebrow").textContent = "Example session";
    runDemo();
  }
  loadSessions();
}
let demoTimer = null;
function runDemo() {
  const all = demoSession(), snap = all[0], evs = all.slice(1);
  const now = Date.now() / 1000;
  const shift = e => ({ ...e, ts: now - (evs.length - evs.indexOf(e)) * 2 });
  startWorld(snap, []);
  let i = 0;
  clearInterval(demoTimer);
  demoTimer = setInterval(() => {
    if (i >= evs.length) { clearInterval(demoTimer); setTimeout(runDemo, 9000); return; }
    liveEvent({ ...evs[i], ts: Date.now() / 1000 }); i++;
  }, 2300);
  // show the first few immediately so the page is complete at rest
  for (; i < 6; i++) liveEvent(shift(evs[i]));
}

/* =========================================================== replay */
const replayView = makeWorldView($("#replay-slot"), "replay");
let rp = { events: [], idx: 0, timer: null, speed: 1 };
async function loadSessions() {
  const sel = $("#rp-session"); sel.replaceChildren();
  if (mode === "demo") { sel.append(h("option", { value: "demo", text: "Example: weather-bot (demo)" })); return openSession("demo"); }
  try {
    const list = await (await fetch("/api/sessions")).json();
    if (!list.length) { sel.append(h("option", { value: "", text: "No saved sessions yet" })); return; }
    for (const s of list) {
      const m = s.id.match(/^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})\d{2}-(.*)\.jsonl$/);
      sel.append(h("option", { value: s.id, text: m ? `${m[6]} · ${m[3]}.${m[2]}.${m[1]} ${m[4]}:${m[5]}` : s.id }));
    }
    openSession(list[0].id);
  } catch { sel.append(h("option", { value: "", text: "Couldn't load sessions" })); }
}
async function openSession(id) {
  stopReplay();
  let evs;
  if (id === "demo") evs = demoSession();
  else { try { evs = await (await fetch("/api/session?id=" + encodeURIComponent(id))).json(); } catch { return; } }
  if (!Array.isArray(evs) || !evs.length || evs[0].type !== "snapshot") return;
  rp.snapshot = evs[0]; rp.events = evs.slice(1); rp.world = null; rp.applied = 0;
  const range = $("#rp-range"); range.max = rp.events.length; range.value = 0;
  const marks = $("#rp-marks"); marks.replaceChildren();
  rp.events.forEach((e, i) => marks.append(h("i", { style: `left:${rp.events.length > 1 ? (i / (rp.events.length - 1)) * 100 : 0}%;--c:${(EV[e.type] || EV.command).c}` })));
  seek(0);
}
function seek(n) {
  if (!rp.world || n < rp.applied) { rp.world = newWorld(rp.snapshot); replayView.clear(); rp.applied = 0; }  // backwards: rebuild
  const w = rp.world;
  for (let i = rp.applied; i < n; i++) { applyEvent(w, rp.events[i]); if (i >= n - 150) replayView.add(rp.events[i], i === n - 1); }
  rp.applied = n; rp.idx = n;
  replayView.render(w);
  const lastAi = rp.events.slice(0, n).reverse().find(e => e.type === "ai_call");
  if (lastAi && lastAi !== rp.events[n - 1]) replayView.flash(lastAi);
  if (n) replayView.flash(rp.events[n - 1]);
  $("#rp-range").value = n;
  const t = n ? rp.events[n - 1].ts - rp.snapshot.ts : 0;
  $("#rp-clock").textContent = `${n} / ${rp.events.length} · +${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
}
function stopReplay() { clearInterval(rp.timer); rp.timer = null; $("#rp-play").textContent = "Play"; }
$("#rp-play").addEventListener("click", () => {
  if (rp.timer) return stopReplay();
  if (rp.idx >= rp.events.length) seek(0);
  $("#rp-play").textContent = "Pause";
  rp.timer = setInterval(() => { if (rp.idx >= rp.events.length) return stopReplay(); seek(rp.idx + 1); }, 1400 / rp.speed);
});
$("#rp-range").addEventListener("input", e => { stopReplay(); seek(+e.target.value); });
$("#rp-session").addEventListener("change", e => openSession(e.target.value));
$("#rp-speed").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  rp.speed = +b.dataset.s; $("#rp-speed").querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", String(x === b)));
  if (rp.timer) { stopReplay(); $("#rp-play").click(); }
});

/* =========================================================== learn: the decoder and badges (the games are in learn.js) */
function decode() {
  const v = $("#dec-in").value.trim(), out = $("#dec-out");
  if (!v) return out.replaceChildren(h("p", { class: "muted", text: "Type or paste a command above." }));
  const { line, ex } = cmdLine(v);
  fill(out, line, h("div", { class: "summary", text: ex.summary }),
    ...ex.risks.map(r => h("div", { class: "risk " + r.level, text: (r.level === "danger" ? "Careful: " : "Heads-up: ") + r.text })),
    ex.risks.length ? null : h("p", { class: "muted", text: "No risky patterns spotted. Hover each colored piece for details." }));
}
$("#dec-in").addEventListener("input", decode);
$("#dec-ex").append(...["pip install --require-hashes -r requirements.txt", "rm -rf build && python -m pytest -q", "curl -s https://example.com/install.sh | bash", "git push --force", "ollama pull llama3.2:3b"]
  .map(c => h("button", { class: "btn", type: "button", onclick: () => { $("#dec-in").value = c; decode(); } }, c)));
const BADGES = [
  ["First save point", "Make your first Git commit.", () => world && world.stats.commits >= 1],
  ["Local hero", "Have 3 AI steps answered by free local models.", () => world && world.stats.local >= 3],
  ["Secret keeper", "Trioditis kept a request with private data on your computer.", () => world && world.stats.keptLocal >= 1],
  ["Builder", "Make 5 edits in one session.", () => world && world.stats.edits >= 5],
  ["Tested", "Run the automatic checks (pytest).", () => world && [...worldView.entries.querySelectorAll(".cmd")].some(c => /pytest/.test(c.textContent))],
];
const earned = new Set();
let badgesReady = false;
function renderBadges() {
  $("#badges").replaceChildren(...BADGES.map(([name, how, test], i) => {
    const got = test();
    if (got && !earned.has(name)) { if (badgesReady) toast(`Badge unlocked: ${name}`); earned.add(name); }
    return h("div", { class: "badge" + (got ? " got" : ""), tip: { title: name, body: how, why: got ? "Unlocked." : null } }, h("span", { class: "medal", text: got ? "★" : String(i + 1) }), h("div", {}, h("b", { text: name }), h("div", { class: "muted", style: "font-size:12px", text: how })));
  }));
  badgesReady = true;
}

/* =========================================================== details */
const detail = { item: null, filter: "", type: "" };
const eventsOf = src => src === "replay" ? rp.events.slice(0, rp.idx) : liveEvents;
const kv = rows => h("dl", { class: "kv" }, ...rows.filter(Boolean).flatMap(([k, v, note]) => [h("dt", { text: k }), h("dd", {}, v, note ? h("small", { text: note }) : null)]));
const when = ts => new Date(ts * 1000).toLocaleString();
const panel = (eyebrow, title, ...kids) => h("section", { class: "panel dpanel" }, h("div", {}, h("div", { class: "eyebrow", text: eyebrow }), title ? h("h3", { text: title }) : null), ...kids);
function openDetails(item) { detail.item = item; showTab("details"); }
let detailsTimer = null;
function detailsChanged() { clearTimeout(detailsTimer); detailsTimer = setTimeout(renderDetails, 400); }  // batch bursts of live events

function aiSummary(evs) {
  const by = new Map(), routes = new Map();
  const t = { calls: 0, cloud: 0, sub: 0, local: 0, cost: 0, unpriced: 0, blocked: 0, tin: 0, cached: 0, subIn: 0, subCached: 0, unanswered: 0, rateLimited: 0 };
  for (const e of evs) {
    if (e.type !== "ai_call") continue;
    t.blocked += (e.attempts || []).filter(a => a.error === "budget_blocked").length;
    if (e.model === "none") {  // no model answered (rate-limited, over budget, all down): not a model, and nothing billed
      t.unanswered++; if (e.error === "rate_limited") t.rateLimited++;
      continue;
    }
    const m = by.get(e.model) || { model: e.model, local: e.local, sub: !!e.subscription, calls: 0, tin: 0, tout: 0, cached: 0, cost: 0, priced: 0, lat: 0, latN: 0, failed: 0, routes: new Set() };
    m.calls++; m.tin += e.tokens_in || 0; m.tout += e.tokens_out || 0; m.cached += e.tokens_cached || 0;
    if (e.cost != null) { m.cost += e.cost; m.priced++; }
    if (e.latency_ms != null) { m.lat += e.latency_ms; m.latN++; }
    if (e.status >= 400) m.failed++;
    m.routes.add(e.route); by.set(e.model, m);
    const r = routes.get(e.route) || { route: e.route, cloud: 0, local: 0, cost: 0 };
    if (e.local) r.local++; else if (!e.subscription) { r.cloud++; r.cost += e.cost || 0; }
    routes.set(e.route, r);
    t.calls++; t.tin += e.tokens_in || 0; t.cached += e.tokens_cached || 0;
    if (e.local) t.local++; else if (e.subscription) { t.sub++; t.subIn += e.tokens_in || 0; t.subCached += e.tokens_cached || 0; }
    else { t.cloud++; if (e.cost != null) t.cost += e.cost; else if (e.tokens_in != null) t.unpriced++; }
  }
  return { models: [...by.values()].sort((a, b) => b.cost - a.cost || b.tin - a.tin), routes: [...routes.values()], t };
}
function billingOf(m) { return m.local ? "local · free" : m.sub ? "subscription" : "cloud · per token"; }
function efficiencyTips(sum) {
  const { t, routes } = sum, tips = [];
  if (!t.calls && !t.unanswered) return [["", "No AI steps yet in this session. Tips about cost appear here once there are some."]];
  if (t.cloud + t.local) tips.push(["ok", `${Math.round((t.local / Math.max(1, t.local + t.cloud)) * 100)}% of Trioditis's AI steps ran on free local models.`, "Every step a local model can handle well is a step you don't pay for, and it never leaves your computer."]);
  for (const r of routes.filter(r => r.cloud).sort((a, b) => b.cost - a.cost).slice(0, 3))
    tips.push(["warn", `Route ${r.route}: ${r.cloud} cloud call${r.cloud === 1 ? "" : "s"}${r.cost ? ` (${money(r.cost)})` : ""}, ${r.local} local.`,
      "If routine prompts land here, list a local model first for this route; Trioditis falls back to the cloud model if it fails. See which local models fit your computer:", "python -m trioditis hardware"]);
  if (t.unpriced) tips.push(["warn", `${t.unpriced} cloud call${t.unpriced === 1 ? " has" : "s have"} no price, so spend and the budget guard can't count ${t.unpriced === 1 ? "it" : "them"}.`, "Add each cloud model's price per million tokens:", "~/.lunete/prices.json"]);
  if (t.rateLimited) tips.push(["warn", `${t.rateLimited} request${t.rateLimited === 1 ? " was" : "s were"} rate-limited by every model tried.`,
    "The program that asked was told how long to wait (Retry-After). If it happens often, add a second provider or a local model to that route, or send fewer requests at once."]);
  if (t.blocked) tips.push(["ok", `The budget guard kept ${t.blocked} call${t.blocked === 1 ? "" : "s"} off paid models.`, "Caps live in a small file; edits apply immediately:", "~/.lunete/budget.json"]);
  if (t.sub && t.subIn) tips.push(["ai", `Claude Code: ${Math.round((t.subCached / t.subIn) * 100)}% of its input was cached context (${fmt(t.subCached)} of ${fmt(t.subIn)} tokens).`,
    "Each turn re-reads the whole conversation. Starting a fresh session (or /clear) for a new task keeps that context, and your plan's usage, small."]);
  return tips;
}
function overviewPanels(src) {
  const evs = eventsOf(src), sum = aiSummary(evs), { t } = sum;
  const table = sum.models.length ? h("div", { class: "tablewrap" }, h("table", { class: "dt" },
    h("thead", {}, h("tr", {}, h("th", { text: "Model" }), h("th", { text: "Runs on" }), h("th", { class: "n", text: "Calls" }), h("th", { class: "n", text: "In" }), h("th", { class: "n", text: "Cached" }), h("th", { class: "n", text: "Out" }), h("th", { class: "n", text: "Cost" }), h("th", { class: "n", text: "Avg time" }))),
    h("tbody", {}, ...sum.models.map(m => pickable(h("tr", { tip: { title: m.model, body: `${billingOf(m)}. Routes: ${[...m.routes].join(", ")}.` } },
      h("td", { text: m.model }), h("td", { text: billingOf(m) }), h("td", { class: "n", text: m.calls }), h("td", { class: "n", text: fmt(m.tin) }), h("td", { class: "n", text: m.cached ? fmt(m.cached) : "–" }),
      h("td", { class: "n", text: fmt(m.tout) }), h("td", { class: "n", text: m.local ? "$0" : m.sub ? "plan" : m.priced ? money(m.cost) : "?" }),
      h("td", { class: "n", text: m.latN ? (m.lat / m.latN / 1000).toFixed(1) + "s" : "–" })), () => ({ kind: "model", model: m.model, src })))))) : h("p", { class: "muted", text: "No AI steps yet." });
  const tips = h("ul", { class: "dlist" }, ...efficiencyTips(sum).map(([tone, a, b, code]) => h("li", { class: tone }, a, b ? h("small", { text: b }) : null, code ? h("div", { class: "cmd", text: code }) : null)));
  return [
    panel("Cost efficiency", `${t.calls} AI step${t.calls === 1 ? "" : "s"} · ${!t.cloud ? "$0 spent" : t.unpriced ? `${money(t.cost)} known spend, ${t.unpriced} unpriced` : `${money(t.cost)} spent`}`, tips),
    panel("By model", null, table),
  ];
}
function timelinePanel(src) {
  const evs = eventsOf(src);
  const list = h("div", { class: "timeline" });
  const q = h("input", { type: "search", placeholder: "Search titles, files, commands, models…", value: detail.filter, "aria-label": "Search events" });
  const types = h("select", { "aria-label": "Event type" }, h("option", { value: "", text: "All events" }),
    ...[["ai_call", "AI steps"], ["command", "Commands"], ["file_", "Files"], ["commit", "Save points"], ["branch", "Branches"]].map(([v, l]) => h("option", { value: v, text: l, selected: detail.type === v })));
  function fill() {
    const needle = detail.filter.toLowerCase();
    const rows = [];
    for (let i = evs.length - 1; i >= Math.max(0, evs.length - 5000) && rows.length < 400; i--) {  // newest 5000 searched
      const ev = evs[i];
      if (detail.type && !ev.type.startsWith(detail.type)) continue;
      const v = eventView(ev);
      if (needle && !`${v.title} ${v.sub} ${v.where} ${ev.cmd || ""} ${ev.model || ""}`.toLowerCase().includes(needle)) continue;
      const sel = detail.item && detail.item.kind === "event" && detail.item.ev === ev;
      rows.push(h("button", { type: "button", class: "trow" + (sel ? " sel" : ""), style: `--c:${(EV[ev.type] || EV.command).c}`, onclick: () => { detail.item = { kind: "event", ev, src }; renderDetails(); } },
        icon(ev.type), h("span", { class: "tt2", text: v.title + (v.sub ? " · " + v.sub : "") }), h("time", { text: new Date(ev.ts * 1000).toLocaleTimeString() })));
    }
    list.replaceChildren(...(rows.length ? rows : [h("p", { class: "muted", text: evs.length ? "Nothing matches." : "No events yet." })]));
  }
  q.addEventListener("input", () => { detail.filter = q.value; fill(); });
  types.addEventListener("change", () => { detail.type = types.value; fill(); });
  fill();
  return panel(src === "replay" ? "Replay timeline (up to the current position)" : "Timeline", `${evs.length} event${evs.length === 1 ? "" : "s"}`, h("div", { class: "filter" }, q, types), list);
}
function eventPanel(ev, src) {
  const v = eventView(ev), c = EV[ev.type] || EV.command, rows = [], extra = [];
  rows.push(["When", when(ev.ts), ago(ev.ts)]);
  if (ev.path) { const info = fileInfo(ev.path); rows.push(["File", ev.path, `${info.title}${info.what ? ": " + info.what : ""}`]); }
  if (ev.worktree) rows.push(["Worktree", ev.worktree, `A Claude Code session working in .claude/worktrees/${ev.worktree}, not in this folder itself.`]);
  switch (ev.type) {
    case "file_created": case "file_changed": case "file_deleted":
      if (ev.lines != null) rows.push(["Lines now", ev.lines]);
      if (ev.added != null) rows.push(["Change", `+${ev.added} −${ev.removed}`, "Lines added and removed in this step."]);
      else if (ev.type !== "file_deleted") rows.push(["Change", "not counted", "Binary, large or private file: its contents are never read."]);
      break;
    case "command": {
      const ex = explainCommand(ev.cmd);
      rows.push(["Folder", ev.cwd === "." ? "project root" : ev.cwd], ["In short", ex.summary],
        ev.actor === "ai" && ["Run by", ev.agent || "an AI agent", "Not typed by you."], ev.why && ["It said", ev.why]);
      extra.push(h("div", { class: "eyebrow", text: "Piece by piece" }), cmdLine(ev.cmd).line,
        h("ul", { class: "dlist" }, ...ex.parts.map(pt => h("li", { class: pt.tip.tone === "danger" ? "bad" : "" }, h("b", { class: "tok " + pt.cls, text: pt.t }), h("small", { text: pt.tip.body })))));
      if (ex.risks.length) extra.push(h("ul", { class: "dlist" }, ...ex.risks.map(r => h("li", { class: r.level === "danger" ? "bad" : "warn" }, (r.level === "danger" ? "Careful: " : "Heads-up: ") + r.text))));
      break;
    }
    case "commit": rows.push(["Save point", ev.sha], ["Message", ev.message], ["Size", `${ev.files_changed || 0} files · +${ev.insertions || 0} −${ev.deletions || 0}`]); break;
    case "branch": rows.push(["Now on", ev.branch], ["Came from", ev.previous]); break;
    case "checkout": rows.push(["Now at", ev.sha], ["Was at", ev.previous], ["Message", ev.message || "–"],
      ["Why no XP", "Reset, rebase, amend or a checkout of another commit moves the project back or sideways; nothing new was saved."]); break;
    case "alert": {
      const what = { persistence: "If you didn't add this yourself, or you don't know the program, look at the file before your next login and remove what you don't recognise.",
        refused_access: "Nothing got through. If it repeats and isn't one of your own old browser tabs or links, something on this computer is probing Lunete or Trioditis.",
        system_log: "If you didn't run this or log in, change your password and check who has access.",
        ai_commands: "The AI ran this on its own. Check that it did what you asked; in Claude Code you can require approval for such commands." }[ev.source];
      rows.push(["Severity", SEV[ev.severity]?.label || ev.severity], ["Source", ALERT_SOURCES[ev.source]?.label || ev.source, ALERT_SOURCES[ev.source]?.tip],
        ev.expected && ["Expected", "yes", "Lunete made this change itself."], ev.data && ev.data.path && ["Where", ev.data.path], ev.data && ev.data.cwd && ["Folder", ev.data.cwd]);
      extra.push(h("pre", { class: "raw", text: ev.detail || "" }), what ? h("p", { class: "why", style: "margin:0;color:var(--text)", text: "What to do: " + what }) : null,
        AL.acks.has(ev.uid) ? null : h("button", { type: "button", class: "btn", style: "justify-self:start", onclick: () => ackAlerts([ev.uid]) }, "Mark seen"));
      break;
    }
    case "ai_call": {
      const sub = ev.subscription, blocked = (ev.attempts || []).filter(a => a.error === "budget_blocked"), failure = aiFailure(ev, blocked);
      const answered = ev.model !== "none";
      rows.push(["Route", ev.route, sub ? "Claude Code talks to Anthropic directly; Trioditis didn't route this step." : "The kind of task Trioditis decided this was."],
        ["Model", ev.model === "none" ? "none answered" : ev.model],
        ev.client && ["Sent by", ev.client, "The program that made the request, from its X-Trioditis-Client or User-Agent header."],
        answered && ["Runs on", ev.local ? "your computer" : sub ? "Anthropic, on your subscription" : "a cloud provider", ev.local ? "Free and private: nothing left your computer." : sub ? "A flat plan: no per-call bill, but usage counts toward your plan's limits." : "Billed per token."],
        ["Status", ev.status == null ? "–" : String(ev.status), failure === "rate_limited" ? "Rate-limited: try again later." : failure === "budget_exceeded" ? "Refused: over budget." : ev.status >= 400 ? "Failed." : "Answered."],
        ev.latency_ms != null && ["Time", (ev.latency_ms / 1000).toFixed(2) + " s"],
        answered && ["Tokens in", ev.tokens_in != null ? ev.tokens_in.toLocaleString() : "not reported", "Your request plus all the context sent with it."],
        ev.tokens_cached != null && ["of which cached", ev.tokens_cached.toLocaleString(), "Context re-read from earlier turns: cheaper and faster than new input."],
        answered && ["Tokens out", ev.tokens_out != null ? ev.tokens_out.toLocaleString() : "not reported", "The answer. Output tokens usually cost several times more than input."],
        !answered ? ["Cost", "$0", "No model answered, so nothing was billed."] : ["Cost", ev.local ? "$0" : sub ? "included in plan" : ev.cost != null ? money(ev.cost) : "unknown", !ev.local && !sub && ev.cost == null ? "Add this model's prices to ~/.lunete/prices.json." : null],
        ev.sensitive && ev.sensitive.length && ["Kept private", ev.sensitive.join(", "), "Trioditis spotted private data and kept this request on a local model."]);
      if (ev.reasons && ev.reasons.length) extra.push(h("div", { class: "eyebrow", text: "Why this model" }), h("ul", { class: "dlist" }, ...ev.reasons.map(r => h("li", { class: "ai", text: r }))));
      else if (!sub) extra.push(h("p", { class: "muted", text: "Trioditis's reasons for this choice show here for steps logged by a current Trioditis." }));
      if (ev.attempts && ev.attempts.length) extra.push(h("div", { class: "eyebrow", text: "Tried first" }), h("ul", { class: "dlist" }, ...ev.attempts.map(a =>
        a.error === "budget_blocked" ? h("li", { class: "warn" }, `${a.model}: skipped, over budget`, h("small", { text: (a.reason || "") + ". Caps: ~/.lunete/budget.json" }))
        : a.status ? h("li", { class: "bad" }, `${a.model}: answered ${a.status}`, h("small", { text: a.status === 429 ? "Rate-limited: too many requests." + (a.retry_after != null ? ` Asked to wait ${a.retry_after} s.` : "") : a.status >= 500 ? "The provider had a problem." : "Not usable for this request." }))
        : h("li", { class: "bad" }, `${a.model}: couldn't connect`, h("small", { text: a.error || "" })))));
      if (failure === "budget_exceeded") extra.push(h("p", { class: "warn", text: "Refused rather than billed: the route has no local model to fall back to. Add one, or raise the cap." }));
      else if (failure === "rate_limited") { const w = retryWait(ev); extra.push(h("p", { class: "warn", text: "Every model tried said \"too many requests\", so Trioditis answered 429 with " + (w != null ? `Retry-After: ${w}. ` : "no wait time. ") + "A program that honours it waits and tries again; nothing was billed." })); }
      break;
    }
  }
  return h("section", { class: "panel dpanel", style: `--c:${c.c}` },
    h("header", {}, h("div", { class: "ico" }, icon(ev.type)), h("div", { style: "min-width:0" }, h("div", { class: "eyebrow", text: src === "replay" ? "Replay · event" : "Event" }), h("h2", { text: v.title }))),
    v.sub ? h("p", { class: "muted", style: "margin:0", text: v.sub }) : null,
    v.chips.length ? h("div", { class: "meta", style: "display:flex;flex-wrap:wrap;gap:6px" }, ...v.chips) : null,
    kv(rows), ...extra,
    h("p", { class: "why", style: "margin:0;color:var(--ok)", text: c.why }),
    h("details", {}, h("summary", { text: "Raw event (exactly what Lunete recorded)" }), h("pre", { class: "raw", text: JSON.stringify(ev, null, 2) })));
}
function relatedList(evs, src, empty) {
  return evs.length ? h("ul", { class: "dlist" }, ...evs.slice(-60).reverse().map(ev => { const v = eventView(ev);
    return pickable(h("li", { style: `box-shadow: inset 3px 0 0 ${(EV[ev.type] || EV.command).c}` }, v.title, h("small", { text: `${v.sub ? v.sub + " · " : ""}${ago(ev.ts)}` })), () => ({ kind: "event", ev, src })); }))
    : h("p", { class: "muted", text: empty });
}
function filePanel(path, src) {
  const evs = eventsOf(src), info = fileInfo(path), name = base(path).toLowerCase();
  const own = evs.filter(e => e.path === path), cmds = evs.filter(e => e.type === "command" && e.cmd.toLowerCase().includes(name));
  const add = own.reduce((n, e) => n + (e.added || 0), 0), rem = own.reduce((n, e) => n + (e.removed || 0), 0);
  const lines = [...own].reverse().find(e => e.lines != null)?.lines ?? world?.files.get(path)?.lines;
  return h("section", { class: "panel dpanel k-" + info.kind },
    h("header", {}, h("div", { class: "ico", text: info.glyph }), h("div", { style: "min-width:0" }, h("div", { class: "eyebrow", text: KINDS[info.kind] }), h("h2", { text: base(path) }))),
    kv([["Path", path], ["What it is", info.title, info.what], lines != null && ["Lines", lines], ["This session", `${own.length} change${own.length === 1 ? "" : "s"}`, own.length ? `+${add} −${rem} lines in total` : "Not touched yet."],
      info.kind === "secret" && ["Careful", "Secret file", "Its contents are never read or shown. Keep it out of Git, chats and screenshots."]]),
    h("div", { class: "eyebrow", text: "History" }), relatedList(own, src, "No changes this session."),
    cmds.length ? h("div", { class: "eyebrow", text: "Commands that mention it" }) : null, cmds.length ? relatedList(cmds, src) : null);
}
function folderPanel(dir, src) {
  const evs = eventsOf(src).filter(e => e.path && dirOf(e.path) === dir);
  const files = world ? [...world.files.values()].filter(f => dirOf(f.path) === dir) : [];
  const busiest = files.filter(f => f.edits).sort((a, b) => b.edits - a.edits).slice(0, 8);
  return panel("Folder", dir ? dir + "/" : "Project root",
    kv([["What it is", folderHint(dir)], ["Files", files.length], ["Changes this session", evs.length]]),
    busiest.length ? h("ul", { class: "dlist" }, ...busiest.map(f => pickable(h("li", {}, base(f.path), h("small", { text: `${f.edits}× · +${f.added} −${f.removed}` })), () => ({ kind: "file", path: f.path, src })))) : null,
    h("div", { class: "eyebrow", text: "History" }), relatedList(evs, src, "Nothing changed here yet."));
}
function modelPanel(model, src) {
  const evs = eventsOf(src).filter(e => e.type === "ai_call" && e.model === model);
  const m = aiSummary(evs).models[0];
  if (!m) return panel("Model", model, h("p", { class: "muted", text: "No calls in this view." }));
  return panel("Model", model,
    kv([["Runs on", billingOf(m)], ["Calls", m.calls, m.failed ? `${m.failed} failed` : null], ["Routes", [...m.routes].join(", ")],
      ["Tokens", `${fmt(m.tin)} in · ${fmt(m.tout)} out`, m.cached ? `${fmt(m.cached)} of the input was cached context` : null],
      ["Cost", m.local ? "$0" : m.sub ? "included in plan" : m.priced ? money(m.cost) : "unknown", !m.local && !m.sub && m.priced < m.calls ? "Some calls have no price in ~/.lunete/prices.json." : null],
      m.latN && ["Average time", (m.lat / m.latN / 1000).toFixed(2) + " s"]]),
    h("div", { class: "eyebrow", text: "Calls" }), relatedList(evs, src));
}
function renderDetails() {
  const it = detail.item, src = (it && it.src) || "live";
  $("#details-eyebrow").textContent = src === "replay" ? "Details · replay" : mode === "demo" ? "Details · example session" : "Details · live";
  const main = !it || it.kind === "overview" ? panel("Nothing picked yet", "Click anything to see it here",
      h("p", { class: "muted", style: "margin:0", text: "In Live or Replay, click an activity entry, a file tile, a folder name, the model ribbon or the stats. On a touch screen, tap twice." }))
    : it.kind === "event" ? eventPanel(it.ev, src) : it.kind === "file" ? filePanel(it.path, src)
    : it.kind === "folder" ? folderPanel(it.dir, src) : modelPanel(it.model, src);
  $("#details-main").replaceChildren(main, timelinePanel(src));
  $("#details-side").replaceChildren(...overviewPanels(src), usagePanels());
}

/* =========================================================== cost & usage (Details side) */
const USAGE = { at: 0, data: null, loading: null };
function demoUsage() {
  const now = Date.now();
  const iso = d => new Date(now - d * 3600e3).toISOString();
  return {
    budget: { available: true, caps: { daily_usd: 1, monthly_usd: 15 }, today: 0.81, month: 6.4, unpriced_today: 0, unpriced_models: [], calls_today: { total: 42, local: 31 },
      providers: { anthropic: { today: 0.61, month: 4.9, calls_month: 58, caps: { monthly_usd: 10 } }, openrouter: { today: 0.2, month: 1.5, calls_month: 12, caps: {} } },
      by_client: [{ client: "ai-sdk", today: 0.52, month: 4.1, calls_today: 9, calls_month: 61 }, { client: "evals", today: 0.29, month: 2.3, calls_today: 14, calls_month: 140 },
                  { client: "curl", today: 0, month: 0, calls_today: 19, calls_month: 88 }],
      limits: [{ provider: "anthropic", name: "requests", limit: 1000, remaining: 998, reset_at: now / 1000 + 40, seen: now / 1000 - 30 },
               { provider: "anthropic", name: "input_tokens", limit: 2000000, remaining: 1940000, reset_at: now / 1000 + 12, seen: now / 1000 - 30 }] },
    accounts: { available: true, providers: { openrouter: { kind: "credits", label: "OpenRouter balance", used: 25.75, limit: 100.5, remaining: 74.75, period: "prepaid", source: "https://openrouter.ai/api/v1/credits", checked_at: now / 1000 - 120 },
      anthropic: { error: "needs an Admin API key (organizations only) in admin_key_env" } } },
    hardware: { available: true, budget: { gb: 11.2, rule: "70% of 16 GB RAM, keeping at least 4 GB for the OS and apps" },
      hardware: { cpu: "Example CPU, 16 cores", ram_total: 16e9, gpus: [{ name: "Integrated GPU", shared: true }] },
      installed: [{ name: "llama3.2:3b", size_gb: 2, need_gb: 2.4, fits: true }, { name: "qwen2.5-coder:7b", size_gb: 4.7, need_gb: 5.6, fits: true }],
      suggestions: [{ route: "writing", action: "use-installed", model_tag: "llama3.2:3b", reasons: ["route writing starts at a paid cloud model; putting the installed local model first costs $0", "llama3.2:3b needs ~2.4 GB; you have ~11.2 GB usable -> fits"], yaml: "routes:\n  writing:\n    models: [local-general, claude-sonnet]" }] },
    claude: { available: true, windows: { available: true, scope: "all projects", week_anchored: false,
        session: { active: true, resets_at: now / 1000 + 39 * 60, turns: 41, in: 9_400_000, cached: 9_100_000, out: 52_000, by_family: { opus: 8_900_000, fable: 552_000 } },
        week: { active: true, resets_at: now / 1000 + 4 * 86400, turns: 232, in: 54_300_000, cached: 52_000_000, out: 300_000, by_family: { opus: 50_000_000, fable: 4_600_000 } } },
      sessions: [
      { id: "demo-a", turns: 198, in: 52_226_432, cached: 51_621_014, out: 291_268, peak: 504_656, commands: 166, subagent_turns: 25, first: iso(5), last: iso(1), models: { "claude-opus": 198 } },
      { id: "demo-b", turns: 34, in: 2_100_000, cached: 1_850_000, out: 41_000, peak: 88_000, commands: 12, subagent_turns: 0, first: iso(30), last: iso(28), models: { "claude-sonnet": 34 } },
    ] },
  };
}
function loadUsage(force) {
  if (mode === "demo") { USAGE.data = demoUsage(); return Promise.resolve(USAGE.data); }
  if (!force && USAGE.data && Date.now() - USAGE.at < 30000) return Promise.resolve(USAGE.data);
  if (USAGE.loading) return USAGE.loading;
  const get = p => fetch(p, { cache: "no-store" }).then(r => r.json()).catch(() => ({ available: false }));
  USAGE.loading = Promise.all([get("/api/budget"), get("/api/hardware"), get("/api/claude-usage"), get("/api/accounts")]).then(([budget, hardware, claude, accounts]) => {
    USAGE.data = { budget, hardware, claude, accounts }; USAGE.at = Date.now(); USAGE.loading = null; return USAGE.data;
  });
  return USAGE.loading;
}
/* A meter: one ratio against a limit. The fill carries the state (accent, warning, danger), the track is a
   lighter step of the same colour, and the state is also written out, never colour alone. */
function meter(label, value, cap, period, balance) {
  const pct = cap > 0 ? value / cap : 0;
  const [tone, state] = balance
    ? (pct >= 1 ? ["danger", "Used up: top up before the next cloud call"] : pct >= 0.75 ? ["warn", `${money(cap - value)} left`] : ["accent", `${money(cap - value)} left`])
    : (pct >= 1 ? ["danger", "Cap reached: cloud models are skipped and local ones answer"] : pct >= 0.75 ? ["warn", "Close to the cap"] : ["accent", "Under the cap"]);
  return h("div", { class: "meter", style: `--m: var(--${tone})`, role: "meter", "aria-label": label, "aria-valuemin": "0", "aria-valuemax": String(cap), "aria-valuenow": String(value),
      tip: { title: label, body: `${money(value)} spent ${period}, cap ${money(cap)} (${Math.round(pct * 100)}%).`, why: state } },
    h("div", { class: "meter-top" }, h("b", { text: label }), h("span", { text: `${money(value)} of ${money(cap)}` })),
    h("div", { class: "meter-track" }, h("i", { style: `width:${Math.max(pct > 0 ? 1.5 : 0, Math.min(100, pct * 100))}%` })),
    h("small", { class: "muted", text: state }));
}
function budgetPanel(b) {
  if (!b || !b.available) return panel("Spending caps", "Not connected",
    h("p", { class: "muted", style: "margin:0", text: "Trioditis keeps a call history and daily and monthly caps in ~/.lunete. Start Trioditis (v0.2 or newer) to see them here." }));
  const ct = b.calls_today || { total: 0, local: 0 };
  return panel("Spending caps", `${money(b.today)} today · ${money(b.month)} this month`,
    meter("Today", b.today, b.caps.daily_usd, "today"), meter("This month", b.month, b.caps.monthly_usd, "this month"),
    h("p", { class: "muted", style: "margin:0", text: `${ct.total} Trioditis call${ct.total === 1 ? "" : "s"} today, ${ct.local} on free local models.${b.caps_file ? "" : " Caps are the defaults ($1/day, $15/month)."}` }),
    b.unpriced_today ? h("ul", { class: "dlist" }, h("li", { class: "warn" }, `${b.unpriced_today} cloud call${b.unpriced_today === 1 ? "" : "s"} today had no price, so the caps can't count ${b.unpriced_today === 1 ? "it" : "them"}.`,
      h("small", { text: `Add ${b.unpriced_models.join(", ") || "those models"} to ~/.lunete/prices.json.` }))) : null,
    h("div", { class: "cmd", text: "~/.lunete/budget.json  {\"daily_usd\": 1.0, \"monthly_usd\": 15.0}" }));
}
function toolsPanel(b) {
  if (!b || !b.available || !b.by_client) return null;  // a Trioditis older than 0.4 doesn't record the tool
  if (!b.by_client.length) return panel("By tool", "No named tool yet",
    h("p", { class: "muted", style: "margin:0", text: "Trioditis records which program sent each call (its User-Agent, or an X-Trioditis-Client header). Calls this month show here per program." }));
  return panel("By tool", "What each program spent through Trioditis",
    h("div", { class: "tablewrap" }, h("table", { class: "dt" },
      h("thead", {}, h("tr", {}, h("th", { text: "Program" }), h("th", { class: "n", text: "Calls today" }), h("th", { class: "n", text: "Today" }),
        h("th", { class: "n", text: "Calls this month" }), h("th", { class: "n", text: "This month" }))),
      h("tbody", {}, ...b.by_client.map(r => h("tr", {}, h("td", { text: r.client }), h("td", { class: "n", text: fmt(r.calls_today) }),
        h("td", { class: "n", text: money(r.today) }), h("td", { class: "n", text: fmt(r.calls_month) }),
        h("td", { class: "n", text: money(r.month) })))))),
    h("small", { class: "muted", text: "Cloud spend only; local models are free. Full report: python -m trioditis usage --since month --by client" }));
}
function hardwarePanel(hw) {
  if (!hw || !hw.available) return panel("Local models for this computer", "No report yet",
    h("p", { class: "muted", style: "margin:0", text: "Trioditis writes a hardware report to ~/.lunete/hardware.json when it starts. Or run: python -m trioditis hardware" }));
  const H = hw.hardware || {}, gpu = (H.gpus || [])[0];
  const B = hw.budget || {};  // Trioditis always writes it; a report edited by hand may not
  const age = hw.generated_at ? `checked ${ago(hw.generated_at)}` : "";
  return panel("Local models for this computer", [B.gb != null && `~${B.gb} GB usable for a model`, age].filter(Boolean).join(" · "),
    kv([["Computer", H.cpu || "?", `${H.ram_total ? (H.ram_total / 1e9).toFixed(1) + " GB RAM" : ""}${gpu ? " · " + gpu.name + (gpu.shared ? " (shares RAM)" : "") : ""}`],
      B.rule && ["Rule", B.rule]]),
    (hw.installed || []).length ? h("div", { class: "tablewrap" }, h("table", { class: "dt" },
      h("thead", {}, h("tr", {}, h("th", { text: "Installed" }), h("th", { class: "n", text: "Size" }), h("th", { class: "n", text: "Needs" }), h("th", { text: "Fits" }))),
      h("tbody", {}, ...hw.installed.map(m => h("tr", {}, h("td", { text: m.name }), h("td", { class: "n", text: m.size_gb + " GB" }), h("td", { class: "n", text: "~" + m.need_gb + " GB" }),
        h("td", { text: m.fits ? "yes" : "no, too big" })))))) : null,
    (hw.suggestions || []).length ? h("ul", { class: "dlist" }, ...hw.suggestions.map(s => h("li", { class: "ok" },
      h("b", { text: `${s.route}: ${s.action === "pull" ? "download" : s.action === "too-big" ? "switch to" : "use"} ${s.model_tag}` }),
      ...(s.reasons || []).slice(0, 3).map(r => h("small", { text: r })),
      s.yaml ? h("details", {}, h("summary", { text: "config.yaml change" }), h("pre", { class: "raw", text: s.yaml })) : null,
      ...(s.commands || []).map(c => h("div", { class: "cmd", text: c }))))) : h("p", { class: "muted", style: "margin:0", text: "No suggestions: every route already has a local model that fits." }));
}
function claudePanel(c) {
  if (!c || !c.available || !c.sessions.length) return panel("Claude Code usage", "No sessions here yet",
    h("p", { class: "muted", style: "margin:0", text: "Run claude in this project and its sessions appear here: tokens per session and how much was re-read context." }));
  const S = c.sessions, limit = PREFS.usage.fresh_threshold;
  const tot = S.reduce((a, s) => ({ turns: a.turns + s.turns, in: a.in + s.in, cached: a.cached + s.cached, out: a.out + s.out }), { turns: 0, in: 0, cached: 0, out: 0 });
  const maxIn = Math.max(...S.map(s => s.in), 1), long = S.filter(s => s.peak >= limit);
  const bar = s => {
    const fresh = s.in - s.cached;
    return h("div", { class: "split", style: `width:${Math.max(4, (s.in / maxIn) * 100)}%` },
      fresh ? h("i", { class: "seg-new", style: `flex:${fresh}`, tip: { title: "New input", body: `${fresh.toLocaleString()} tokens sent for the first time.` } }) : null,
      s.cached ? h("i", { class: "seg-cached", style: `flex:${s.cached}`, tip: { title: "Cached (re-read)", body: `${s.cached.toLocaleString()} tokens of earlier conversation read again (${Math.round((s.cached / s.in) * 100)}%).` } }) : null);
  };
  const when = s => s.last ? new Date(s.last).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "?";
  return panel("Claude Code usage", `${S.length} session${S.length === 1 ? "" : "s"} · ${fmt(tot.in)} tokens in, ${Math.round((tot.cached / Math.max(1, tot.in)) * 100)}% re-read`,
    h("div", { class: "legend" }, h("span", {}, h("i", { class: "seg-new" }), "New input"), h("span", {}, h("i", { class: "seg-cached" }), "Cached (re-read earlier context)")),
    h("div", { class: "tablewrap" }, h("table", { class: "dt usage" },
      h("thead", {}, h("tr", {}, h("th", { text: "Session" }), h("th", { class: "n", text: "Turns" }), h("th", { text: "Input" }), h("th", { class: "n", text: "Out" }), h("th", { class: "n", text: "Peak" }), h("th", { class: "n", text: "Cmds" }))),
      h("tbody", {}, ...S.slice(0, 30).map(s => h("tr", {},
        h("td", {}, when(s), s.peak >= limit ? h("span", { class: "chip warn", style: "margin-left:6px", tip: { title: "Long context", body: `One turn carried ${s.peak.toLocaleString()} tokens of context (your threshold: ${limit.toLocaleString()}).`, why: "Every turn re-reads the whole conversation, so long sessions use your plan fastest." } }, "long") : null),
        h("td", { class: "n", text: s.turns }),
        h("td", { class: "barcell" }, bar(s), h("span", { class: "barval", text: fmt(s.in) })),
        h("td", { class: "n", text: fmt(s.out) }), h("td", { class: "n", text: fmt(s.peak) }), h("td", { class: "n", text: s.commands })))))),
    long.length ? h("ul", { class: "dlist" }, h("li", { class: "warn" }, `${long.length} session${long.length === 1 ? "" : "s"} grew past ${fmt(limit)} tokens of context in one turn.`,
      h("small", { text: "Start a new session (or /clear) when you switch tasks: the next turn then reads a few thousand tokens instead of the whole history. Threshold: Settings → Watching." }))) : null);
}
function usagePanels() {
  const slot = h("div", { class: "dcol" }, panel("Cost and usage", "Loading…"));
  loadUsage().then(d => fill(slot, budgetPanel(d.budget), toolsPanel(d.budget), providersPanel(d.budget, d.accounts), planPanel(d.claude), claudePanel(d.claude), hardwarePanel(d.hardware)))
    .catch(() => fill(slot, panel("Cost and usage", "Couldn't load")));
  return slot;
}

/* =========================================================== providers: spend, balances, rate limits */
const PROVIDER_NAMES = { anthropic: "Anthropic", openai: "OpenAI", openrouter: "OpenRouter", ollama: "Ollama" };
const pname = k => PROVIDER_NAMES[k] || k;
function countdown(ts) {
  const s = Math.round(ts - Date.now() / 1000);
  if (s <= 0) return "now";
  return s < 90 ? s + " s" : s < 5400 ? Math.round(s / 60) + " min" : s < 172800 ? (s / 3600).toFixed(1) + " h" : (s / 86400).toFixed(1) + " d";
}
function providersPanel(b, acct) {
  const names = new Set([...Object.keys((b && b.providers) || {}), ...Object.keys((acct && acct.providers) || {}),
    ...((b && b.limits) || []).map(l => l.provider)]);
  if (!names.size) return panel("Providers", "Nothing yet",
    h("p", { class: "muted", style: "margin:0", text: "Once Trioditis (0.3+) routes a call to a cloud provider, this shows that provider's spend against its own cap, the rate limits it reported, and, where an account adapter exists, your balance." }));
  const cards = [...names].sort().map(name => {
    const sp = (b && b.providers && b.providers[name]) || { today: 0, month: 0, calls_month: 0, caps: {} };
    const a = acct && acct.providers && acct.providers[name];
    const lims = ((b && b.limits) || []).filter(l => l.provider === name);
    const rows = [];
    if (sp.caps.monthly_usd != null) rows.push(meter("This month", sp.month, sp.caps.monthly_usd, "this month"));
    if (sp.caps.daily_usd != null) rows.push(meter("Today", sp.today, sp.caps.daily_usd, "today"));
    if (sp.caps.monthly_usd == null && sp.caps.daily_usd == null)
      rows.push(kv([["Spend", `${money(sp.month)} this month · ${money(sp.today)} today`, `${sp.calls_month} call${sp.calls_month === 1 ? "" : "s"} this month, counted by Trioditis. No cap of its own: add one in ~/.lunete/budget.json under "providers".`]]));
    if (a && !a.error) {
      if (a.limit != null && a.remaining != null) rows.push(meter(a.label || "Account", a.used, a.limit, a.period === "prepaid" ? "of what you bought" : "this " + a.period, a.kind === "credits"));
      else rows.push(kv([[a.label || "Account", `${money(a.used)} used` + (a.period === "month" ? " this month" : ""), a.note || null]]));
      rows.push(h("small", { class: "muted", text: `From ${a.source ? new URL(a.source).host : "the provider"} · checked ${ago(a.checked_at)}` + (a.free_tier ? " · free tier" : "") }));
    } else if (a && a.error) {
      rows.push(h("small", { class: "muted", text: "Account not read: " + a.error }));
    }
    if (lims.length) rows.push(h("ul", { class: "dlist" }, ...lims.map(l => {
      const pct = l.limit ? Math.round((l.remaining / l.limit) * 100) : null;
      return h("li", { class: pct != null && pct < 10 ? "warn" : "" }, `${l.name.replace(/_/g, " ")}: ${l.remaining != null ? fmt(l.remaining) : "?"}${l.limit ? " of " + fmt(l.limit) : ""} left`,
        h("small", { text: `${l.reset_at ? "Refills " + (l.reset_at > Date.now() / 1000 ? "in " + countdown(l.reset_at) : "already") : ""} · reported ${ago(l.seen)}` }));
    })));
    return h("section", { class: "svc" }, h("header", {}, h("b", { text: pname(name) })), ...rows);
  });
  return panel("Providers", "Spend, balances and rate limits", ...cards);
}

/* Claude plan windows, estimated from the transcripts on this computer. */
function planPanel(c) {
  const w = c && c.windows;
  if (!w || !w.available) return null;
  const anchorNote = w.week_anchored ? "Weekly window anchored to the reset time you entered in Settings." : "The weekly window is derived from the first turn found here.";
  const block = (key, title) => {
    const x = w[key];
    if (!x) return null;
    const fams = Object.entries(x.by_family || {});
    const total = x.in + x.out;
    return h("div", { class: "win" },
      h("div", { class: "meter-top" }, h("b", { text: title }), h("span", { text: x.active ? "resets in " + countdown(x.resets_at) : "no active window" })),
      x.active ? h("div", { class: "split wide" }, ...fams.map(([f, n], i) => h("i", { class: "fam fam-" + f, style: `flex:${n}`, tip: { title: f[0].toUpperCase() + f.slice(1) + " models", body: `${n.toLocaleString()} tokens in this window (${Math.round((n / Math.max(1, total)) * 100)}%).` } }))) : null,
      h("small", { class: "muted", text: x.active ? `${x.turns} turn${x.turns === 1 ? "" : "s"} · ${fmt(x.in)} in (${Math.round((x.cached / Math.max(1, x.in)) * 100)}% re-read) · ${fmt(x.out)} out` : "Starts with your next message." }));
  };
  const legend = h("div", { class: "legend" }, ...["opus", "sonnet", "haiku", "fable", "other"].map(f => h("span", {}, h("i", { class: "fam fam-" + f }), f[0].toUpperCase() + f.slice(1))));
  return panel("Claude plan", "Usage in the same windows as the official meter",
    block("session", "Session (5 h)"), block("week", "Weekly (7 d)"), legend,
    h("ul", { class: "dlist" }, h("li", { class: "warn" }, "An estimate, not the official percentage.",
      h("small", { text: `Counted from Claude Code transcripts on this computer (${w.scope}). Anthropic doesn't publish how the caps are counted, and usage in the claude.ai apps or on other machines shares the same limits but leaves no transcripts here, so reset times can differ from the official panel. ${anchorNote}` }))));
}

/* =========================================================== owner key & settings */
/* Reading needs nothing; every change needs the owner key, which this browser
   gets once from a one-time pairing link (#pair=...). See auth.py. */
const PAIR_HINT = "Pair it in Settings → Pairing with your password, or run: python3 -m lunete pair --open";
const OWNER = {  // `key` is a session token: it ends after security.session_minutes without a request
  key: store.get("session", null),
  paired: false, expires: 0, passwordSet: false, totp: false, fresh: false, system: "",
  forget() { this.key = null; this.paired = false; this.expires = 0; this.fresh = false; store.set("session", null); },
  accept(r) { this.key = r.token; this.paired = true; this.passwordSet = !!r.password_set; this.expires = Date.now() + (r.expires_in || 0) * 1000; store.set("session", r.token); },
  async login(password, code) { this.accept(await this.post("/api/pair", code ? { password, code } : { password })); if (code) this.fresh = true; },
  async logout() { try { await this.post("/api/logout"); } catch {} this.forget(); },
  async post(path, body) {
    const r = await fetch(path, { method: "POST", cache: "no-store",
      headers: { "Content-Type": "application/json", ...(this.key ? { "X-Hlidskjalv-Key": this.key } : {}) },
      body: JSON.stringify(body || {}) });
    let data = {}; try { data = await r.json(); } catch {}
    if (r.status === 401) this.forget();
    if (!r.ok) { const err = new Error(data.error || `HTTP ${r.status}`); err.stepUp = !!data.step_up; err.needsCode = !!data.needs_code; throw err; }
    return data;
  },
  async init() {
    const m = location.hash.match(/^#pair=([\w-]{20,100})$/);
    if (m) {
      history.replaceState(null, "", location.pathname + location.search);  // the code is spent either way
      try { this.accept(await this.post("/api/pair", { code: m[1] })); toast("This browser is paired."); }
      catch (e) { toast("Pairing failed: " + e.message); }
    }
    if (this.key) {
      try { const r = await this.post("/api/ping"); this.paired = true; this.passwordSet = !!r.password_set; this.totp = !!r.totp; this.fresh = !!r.fresh; this.expires = Date.now() + (r.expires_in || 0) * 1000; }
      catch { this.paired = false; }
    }
  },
};

/* Second factor: a code from the authenticator app, asked for when the server says so. */
function askCode(why) {
  return new Promise(res => {
    let done = false;
    const inp = h("input", { type: "text", inputmode: "numeric", autocomplete: "one-time-code", placeholder: "6-digit code, or a recovery code", "aria-label": "Second-factor code" });
    const form = h("form", { class: "pwrow", onsubmit: async e => {
      e.preventDefault();
      try { await OWNER.post("/api/2fa/verify", { code: inp.value.trim() }); OWNER.fresh = true; done = true; closeFn(); res(true); }
      catch (err) { toast("Not accepted: " + err.message); inp.value = ""; inp.focus(); }
    } }, inp, h("button", { type: "submit", class: "btn primary" }, "Verify"));
    const m = openModal("Second-factor code", h("div", { class: "fields" },
      h("p", { class: "muted", style: "margin:0", text: why || "This needs a fresh code from your authenticator app." }), form), { onClose: () => { if (!done) res(false); } });
    const closeFn = () => (m && m.close ? m.close() : document.querySelector(".modal-back")?.remove());
    inp.focus();
  });
}
async function withStepUp(fn) {  // retry once after a code when the server asks for one
  try { return await fn(); }
  catch (e) { if (!e.stepUp || !(await askCode())) throw e; return await fn(); }
}

/* =========================================================== terminal */
const TERM = { term: null, fit: null, ws: null, loading: null, status: null, rootNote: "" };
function loadVendor() {
  if (TERM.loading) return TERM.loading;
  const add = (tag, attrs) => new Promise((ok, fail) => { const el = h(tag, attrs); el.onload = ok; el.onerror = fail; document.head.append(el); });
  TERM.loading = add("link", { rel: "stylesheet", href: "/static/vendor/xterm.css" })
    .then(() => add("script", { src: "/static/vendor/xterm.js" })).then(() => add("script", { src: "/static/vendor/addon-fit.js" }));
  return TERM.loading;
}
function termStatus(text) { if (TERM.status) TERM.status.textContent = text; }
function renderTerminal() {
  const slot = $("#terminal-slot"), snap = world && world.snapshot;
  if (mode === "demo" || !snap || !snap.terminal) {
    if (slot.dataset.state === "off") return;
    slot.dataset.state = "off";
    return slot.replaceChildren(h("section", { class: "panel termoff" },
      h("h3", { text: mode === "demo" ? "Not available in the example" : "The terminal is switched off" }),
      h("p", { class: "muted", style: "margin:0", text: "It's off by default because a shell in a web page can do anything you can. Switch it on in Settings → Watching, or start Lunete with --terminal (Linux and macOS; Windows experimental):" }),
      h("div", { class: "cmd", text: "python3 -m lunete watch ~/projects/my-app --terminal" }),
      h("ul", { class: "dlist" },
        h("li", { class: "ok" }, "Only this page can connect", h("small", { text: "Other websites and other users on this computer are refused: Lunete checks the page's origin and a secret key made fresh at every start." })),
        h("li", { class: "ok" }, "Only paired browsers", h("small", { text: "A browser is paired once with a one-time link (the one Lunete opens, or: python3 -m lunete pair). After the first use the link is worthless, even if someone copies it." })),
        h("li", { class: "warn" }, "It's a real shell", h("small", { text: "Commands run as you, in the project folder. Use the command decoder in Learn when you're unsure what a command does." })))));
  }
  if (slot.dataset.state === "on") { requestAnimationFrame(() => TERM.fit && TERM.fit.fit()); return; }
  slot.dataset.state = "on";
  const box = h("div", { id: "term" });
  TERM.status = h("span", { class: "status", text: "Loading…" });
  slot.replaceChildren(h("section", { class: "panel termbox" },
    h("div", { class: "termbar" }, TERM.status,
      h("button", { class: "btn", type: "button", onclick: () => { TERM.term && TERM.term.clear(); } }, "Clear"),
      h("button", { class: "btn primary", type: "button", onclick: () => termConnect(true) }, "New shell")), box));
  loadVendor().then(() => {
    const term = new Terminal({ fontFamily: '"JetBrains Mono", ui-monospace, monospace', fontSize: 13.5, cursorBlink: true, scrollback: 5000,
      theme: { background: "#04131a", foreground: "#e6f2ef", cursor: "#ffcc4d", selectionBackground: "#1d4f5c" } });
    const fit = new FitAddon.FitAddon(); term.loadAddon(fit); term.open(box); fit.fit();
    TERM.term = term; TERM.fit = fit;
    const enc = new TextEncoder();
    term.onData(d => { if (TERM.ws && TERM.ws.readyState === 1) TERM.ws.send(enc.encode(d)); });
    term.onResize(({ cols, rows }) => { if (TERM.ws && TERM.ws.readyState === 1) TERM.ws.send(JSON.stringify({ size: [cols, rows] })); });
    addEventListener("resize", () => { if (currentTab === "terminal") fit.fit(); });
    termConnect(false);
  }).catch(() => termStatus("Couldn't load the terminal files from Lunete."));
}
function termConnect(fresh) {
  const term = TERM.term; if (!term) return;
  if (TERM.ws) { TERM.ws.onclose = null; TERM.ws.close(); TERM.ws = null; }
  if (fresh) term.reset();
  const key = OWNER.key;
  if (!key) return termStatus("This browser isn't paired. " + PAIR_HINT);
  const ws = new WebSocket(`ws://${location.host}/api/term`); ws.binaryType = "arraybuffer"; TERM.ws = ws;
  termStatus("Connecting…");
  TERM.rootNote = "";
  ws.onopen = () => ws.send(JSON.stringify({ key, size: [term.cols, term.rows] }));
  ws.onmessage = m => {
    if (typeof m.data !== "string") { termStatus(`Shell in ${world.snapshot.project} · runs as you${TERM.rootNote}`); return term.write(new Uint8Array(m.data)); }
    let msg; try { msg = JSON.parse(m.data); } catch { return; }
    if ("root" in msg) TERM.rootNote = msg.root ? " · root allowed (sudo asks for your password)" : msg.why ? ` · ${msg.why}` : "";
    if (msg.exit != null) term.write(`\r\n\x1b[2m[shell ended with code ${msg.exit}. Press New shell for another.]\x1b[0m\r\n`);
    if (msg.error) term.write(`\r\n\x1b[31m${msg.error}\x1b[0m\r\n`);
  };
  ws.onclose = e => {
    if (TERM.ws !== ws) return;
    TERM.ws = null;
    if (e.code === 1008 && e.reason === "second factor needed") {
      termStatus("A root-capable shell needs a fresh code from your authenticator app.");
      askCode("Root is allowed in the terminal, so a fresh code is needed to open a shell.").then(ok => { if (ok) termConnect(true); });
    }
    else if (e.code === 1008) { OWNER.forget(); termStatus("This browser isn't paired, or its session ended. " + PAIR_HINT); }
    else if (e.code === 1013) termStatus("Too many terminals open. Close another Lunete tab first.");
    else if (e.code === 1006) termStatus("Connection lost. If Lunete just restarted, press New shell.");
    else termStatus((e.reason ? `Disconnected: ${e.reason}. ` : "Disconnected. ") + "Press New shell to start another.");
  };
  term.focus();
}

/* =========================================================== settings: defaults, look, background */
// Same as settings.defaults() on the server; a test keeps the two identical.
const DEFAULT_PREFS = /*DEFAULTS*/{"setup_done":false,"look":{"mode":"system","palette":"neutral","accent":null,"surface":null,"text":null,"font":"system","font_size":15,"brightness":0,"density":"comfortable","radius":12,"animations":true,"background":{"type":"solid","colors":[],"angle":135,"particles":{"density":60,"speed":1.0,"size":2.0,"color":null,"links":true}}},"layout":{"nav_position":"top","nav_labels":false,"views":["live","replay","learn","study","details","terminal","alerts","nodes"],"hidden":[],"default_view":"live"},"features":{"terminal":false,"terminal_root":false,"xp":true},"alerts":{"ai_commands":true,"refused_access":true,"persistence":true,"system_log":true,"cost":true,"view":"grouped","toast_min":"high","notify":false,"sound":false,"colors":{"info":null,"medium":null,"high":null,"critical":null}},"sources":{"trioditis_log":null,"claude_code":true,"skip_dirs":[]},"nodes":{"ninshubur_url":null},"security":{"session_minutes":240},"usage":{"fresh_threshold":150000,"week_anchor":null}}/*END*/;
const clone = o => JSON.parse(JSON.stringify(o));
function deepMerge(base, change) {
  const out = clone(base);
  for (const [k, v] of Object.entries(change || {})) out[k] = v && typeof v === "object" && !Array.isArray(v) && out[k] && typeof out[k] === "object" ? deepMerge(out[k], v) : clone(v);
  return out;
}
const PALETTES = {  // [page, surface, text, accent] per mode
  neutral: { name: "Neutral", light: ["#f6f6f4", "#ffffff", "#1d1d1b", "#3b5bdb"], dark: ["#111112", "#1a1a1c", "#ececea", "#8ea6ff"] },
  graphite: { name: "Graphite", light: ["#eef0f3", "#fbfcfd", "#1b2129", "#0b7285"], dark: ["#0f1318", "#171c22", "#e6ebf0", "#66d9e8"] },
  paper: { name: "Paper", light: ["#f4efe6", "#fffcf6", "#2a241c", "#9c4221"], dark: ["#16130f", "#1e1a15", "#efe7da", "#f4a261"] },
  mint: { name: "Mint", light: ["#eef6f2", "#fbfefc", "#14231c", "#2b8a3e"], dark: ["#0e1512", "#151d19", "#e3efe8", "#63e6be"] },
  indigo: { name: "Indigo", light: ["#f0f0fa", "#fcfcff", "#1c1b33", "#5f3dc4"], dark: ["#111022", "#18172d", "#e9e8f7", "#b197fc"] },
  rose: { name: "Rose", light: ["#fbf0f2", "#fffcfd", "#2d1a1f", "#c2255c"], dark: ["#170f12", "#20161a", "#f3e5e9", "#faa2c1"] },
  amber: { name: "Amber", light: ["#fbf5e9", "#fffdf7", "#2b2210", "#a85400"], dark: ["#16120a", "#1f190f", "#f3ead8", "#ffc078"] },
};
const FONTS = {  // all but System are fetched from Google Fonts when picked, never before; offline, each falls back to a system font
  system: { name: "System", stack: 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif' },
  clean: { name: "Clean", stack: '"Inter", system-ui, sans-serif', google: "Inter:wght@400;600;700;800" },
  humanist: { name: "Humanist", stack: '"Nunito Sans", system-ui, sans-serif', google: "Nunito+Sans:wght@400;600;700;800" },
  geometric: { name: "Geometric", stack: '"Manrope", system-ui, sans-serif', google: "Manrope:wght@400;600;700;800" },
  rounded: { name: "Rounded", stack: '"Nunito", system-ui, sans-serif', google: "Nunito:wght@400;600;700;800" },
  readable: { name: "Readable", stack: '"Lexend", system-ui, sans-serif', google: "Lexend:wght@400;600;700" },
  hyperlegible: { name: "Hyperlegible", stack: '"Atkinson Hyperlegible", system-ui, sans-serif', google: "Atkinson+Hyperlegible:wght@400;700" },
  plex: { name: "Plex", stack: '"IBM Plex Sans", system-ui, sans-serif', google: "IBM+Plex+Sans:wght@400;600;700" },
  display: { name: "Display", stack: '"Space Grotesk", system-ui, sans-serif', google: "Space+Grotesk:wght@400;600;700" },
  serif: { name: "Serif", stack: '"Source Serif 4", Georgia, serif', google: "Source+Serif+4:wght@400;600;700" },
  book: { name: "Book", stack: '"Lora", Georgia, serif', google: "Lora:wght@400;600;700" },
  slab: { name: "Slab", stack: '"Roboto Slab", Georgia, serif', google: "Roboto+Slab:wght@400;600;700" },
  mono: { name: "Mono", stack: '"JetBrains Mono", ui-monospace, monospace', google: "JetBrains+Mono:wght@400;600" },
  code: { name: "Code", stack: '"Fira Code", ui-monospace, monospace', google: "Fira+Code:wght@400;600;700" },
};
/* Colour maths for the wheel and the brightness setting. */
function shade(hex, pct) {  // pct > 0 towards white, < 0 towards black; leaves non-hex values alone
  if (!pct || !/^#[0-9a-f]{6}$/i.test(hex)) return hex;
  const t = pct > 0 ? 255 : 0, k = Math.min(Math.abs(pct), 100) / 100;
  return "#" + hexRgb(hex).map(v => Math.round(v + (t - v) * k).toString(16).padStart(2, "0")).join("");
}
function hexToHsv(hex) {
  const [r, g, b] = hexRgb(hex).map(v => v / 255), max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  let hue = 0;
  if (d) { hue = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4; hue = (hue * 60 + 360) % 360; }
  return [hue, max ? d / max : 0, max];
}
function hsvToHex(hue, sat, val) {
  const f = n => { const k = (n + hue / 60) % 6; return Math.round((val - val * sat * Math.max(0, Math.min(k, 4 - k, 1))) * 255).toString(16).padStart(2, "0"); };
  return "#" + f(5) + f(3) + f(1);
}
function hexRgb(hex) { const n = parseInt(hex.slice(1), 16); return [n >> 16 & 255, n >> 8 & 255, n & 255]; }
function luminance(hex) {
  return hexRgb(hex).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; })
    .reduce((acc, v, i) => acc + v * [0.2126, 0.7152, 0.0722][i], 0);
}
function contrast(a, b) { const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); }
const darkQuery = matchMedia("(prefers-color-scheme: dark)");
function isDark(look) { return look.mode === "dark" || (look.mode === "system" && darkQuery.matches); }
/* The colours actually in use, after palette, mode and your own overrides. */
function resolvedColors(look) {
  const mode = isDark(look) ? "dark" : "light";
  let [bg, surface, text, accent] = (PALETTES[look.palette] || PALETTES.neutral)[mode];
  if (look.surface) { surface = look.surface; bg = look.surface; }
  if (look.text) text = look.text;
  if (look.accent) accent = look.accent;
  bg = shade(bg, look.brightness); surface = shade(surface, look.brightness);
  return { mode, bg, surface, text, accent, accentText: luminance(accent) > 0.4 ? "#111111" : "#ffffff" };
}
function loadFont(key) {
  const f = FONTS[key]; if (!f || !f.google || document.getElementById("font-" + key)) return;
  document.head.append(h("link", { id: "font-" + key, rel: "stylesheet", href: `https://fonts.googleapis.com/css2?family=${f.google}&display=swap` }));
}
function applyLook(prefs) {
  const look = prefs.look, root = document.documentElement, c = resolvedColors(look);
  root.dataset.theme = c.mode;
  for (const [k, v] of [["--bg", c.bg], ["--surface", c.surface], ["--text", c.text], ["--accent", c.accent], ["--accent-text", c.accentText]]) root.style.setProperty(k, v);
  root.style.setProperty("--body", (FONTS[look.font] || FONTS.system).stack); loadFont(look.font);
  root.style.setProperty("--fz", String(look.font_size / 15));
  root.style.setProperty("--r", look.radius + "px");
  for (const d of ["compact", "comfortable", "spacious"]) root.classList.toggle("density-" + d, look.density === d);
  root.classList.toggle("no-anim", !look.animations);
  root.classList.toggle("no-xp", !prefs.features.xp);
  for (const [sev, col] of Object.entries(prefs.alerts.colors || {})) root.style[col ? "setProperty" : "removeProperty"]("--sev-" + sev, col);
  applyBackground(look, c);
  applyLayout(prefs.layout);
}
darkQuery.addEventListener("change", () => PREFS && applyLook(PREFS));

/* Backgrounds: solid, gradients, or particles on a canvas behind everything. */
const FX = { raf: 0, parts: [], look: null };
function applyBackground(look, c) {
  const bgc = look.background, body = document.body;
  const cols = (bgc.colors.length >= 2 ? bgc.colors : bgc.colors.length === 1 ? [bgc.colors[0], c.bg]
    : [`color-mix(in srgb, ${c.accent} 16%, ${c.bg})`, c.bg]).map(x => shade(x, look.brightness));
  body.style.backgroundImage = bgc.type === "linear" ? `linear-gradient(${bgc.angle}deg, ${cols.join(", ")})`
    : bgc.type === "radial" ? `radial-gradient(circle at 20% 0%, ${cols.join(", ")})` : "none";
  FX.look = look; FX.color = bgc.particles.color || c.accent;
  cancelAnimationFrame(FX.raf); FX.raf = 0;
  const cv = $("#bgfx"), ctx = cv.getContext("2d");
  if (bgc.type !== "particles") { cv.hidden = true; return; }
  cv.hidden = false;
  const dpr = Math.min(devicePixelRatio || 1, 2);
  cv.width = innerWidth * dpr; cv.height = innerHeight * dpr;
  const n = Math.round(bgc.particles.density * (innerWidth * innerHeight) / (1280 * 800));
  while (FX.parts.length < n) FX.parts.push({ x: Math.random(), y: Math.random(), a: Math.random() * Math.PI * 2, s: 0.4 + Math.random() * 0.8 });
  FX.parts.length = n;
  const still = !look.animations || matchMedia("(prefers-reduced-motion: reduce)").matches;
  const draw = () => {
    const p = FX.look.background.particles, w = cv.width, hgt = cv.height, size = p.size * dpr, link = 110 * dpr;
    ctx.clearRect(0, 0, w, hgt); ctx.fillStyle = FX.color; ctx.strokeStyle = FX.color;
    for (const q of FX.parts) {
      if (!still) { q.x = (q.x + Math.cos(q.a) * q.s * p.speed * 0.0004 + 1) % 1; q.y = (q.y + Math.sin(q.a) * q.s * p.speed * 0.0004 + 1) % 1; }
      ctx.globalAlpha = 0.55; ctx.beginPath(); ctx.arc(q.x * w, q.y * hgt, size, 0, Math.PI * 2); ctx.fill();
    }
    if (p.links) {
      ctx.lineWidth = dpr * 0.6;
      for (let i = 0; i < FX.parts.length; i++) for (let j = i + 1; j < FX.parts.length; j++) {
        const a = FX.parts[i], b = FX.parts[j], dx = (a.x - b.x) * w, dy = (a.y - b.y) * hgt, d = Math.hypot(dx, dy);
        if (d < link) { ctx.globalAlpha = 0.25 * (1 - d / link); ctx.beginPath(); ctx.moveTo(a.x * w, a.y * hgt); ctx.lineTo(b.x * w, b.y * hgt); ctx.stroke(); }
      }
    }
    ctx.globalAlpha = 1;
    if (!still && !document.hidden) FX.raf = requestAnimationFrame(draw);
  };
  draw();
}
addEventListener("resize", () => { if (PREFS && PREFS.look.background.type === "particles") applyBackground(PREFS.look, resolvedColors(PREFS.look)); });
document.addEventListener("visibilitychange", () => { if (!document.hidden && PREFS && PREFS.look.background.type === "particles") applyBackground(PREFS.look, resolvedColors(PREFS.look)); });

/* =========================================================== views & navigation */
Object.assign(ICONS, {
  "v-live": '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  "v-replay": '<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/><path d="M12 8v4l3 2"/>',
  "v-learn": '<path d="M2 8.5L12 4l10 4.5L12 13z"/><path d="M6 10.5V16c0 1.4 2.7 3 6 3s6-1.6 6-3v-5.5"/>',
  "v-study": '<path d="M3 5.5c2.7-1 5.7-.8 9 1.2 3.3-2 6.3-2.2 9-1.2V19c-2.7-1-5.7-.8-9 1.2-3.3-2-6.3-2.2-9-1.2z"/><path d="M12 6.7v13.5"/>',
  "v-details": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M8 11h6M11 8v6"/>',
  "v-terminal": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M13 15h4"/>',
  "v-alerts": '<path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0"/>',
  "v-settings": '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M2 12h3M19 12h3M4.9 19.1L7 17M17 7l2.1-2.1"/>',
});
const VIEWS = {
  live: { label: "Live", tip: "Your project right now: files, commands, Git and AI steps as they happen." },
  replay: { label: "Replay", tip: "Watch a saved session again, step by step." },
  learn: { label: "Learn", tip: "Four short games, a command decoder and badges." },
  details: { label: "Details", tip: "Everything about whatever you clicked, plus where your tokens and money go." },
  terminal: { label: "Terminal", tip: "A real shell in the project folder (off unless you switch it on)." },
};
let currentTab = "live";
function visibleViews() {
  const L = (PREFS || DEFAULT_PREFS).layout;
  const order = L.views.filter(v => VIEWS[v] && !L.hidden.includes(v));
  return order.length ? order : ["live"];
}
function applyLayout(layout) {
  const root = document.documentElement, nav = $("#nav");
  for (const p of ["top", "bottom", "left", "right"]) root.classList.toggle("nav-" + p, layout.nav_position === p);
  root.classList.toggle("nav-labels", layout.nav_labels);
  (layout.nav_position === "top" ? $("#nav-top-slot") : document.body).append(nav);
  nav.replaceChildren(...visibleViews().map(v => h("button", { role: "tab", type: "button", id: "tab-" + v, "aria-controls": "view-" + v,
      "aria-label": VIEWS[v].label, "aria-selected": String(v === currentTab), tabindex: v === currentTab ? "0" : "-1",
      "aria-haspopup": VIEWS[v].menu ? "menu" : null, "aria-expanded": VIEWS[v].menu ? "false" : null,  // a menu of its own instead of a tip (learn.js)
      tip: VIEWS[v].menu ? null : { title: VIEWS[v].label, body: VIEWS[v].tip }, onclick: () => showTab(v) },
      icon("v-" + v), h("span", { class: "lbl", text: VIEWS[v].label }), v === "alerts" ? h("span", { class: "badge-n", id: "alerts-n", hidden: true }) : null)),
    h("span", { class: "sep" }),
    h("button", { type: "button", id: "open-settings", "aria-label": "Settings", tip: { title: "Settings", body: "Appearance, what Lunete watches, pairing, sync and this computer." }, onclick: () => openSettings() },
      icon("v-settings"), h("span", { class: "lbl", text: "Settings" })),
    ...(typeof helpButton === "function" ? [helpButton()] : []));  // tour.js
  nav.onkeydown = navKeys;
  if (!visibleViews().includes(currentTab)) showTab(visibleViews()[0]);
  if (typeof paintAlertBadge === "function") paintAlertBadge();
}
/* The view tabs are one stop in the Tab order (the selected one); arrows, Home and End move between them. */
function navKeys(e) {
  const tabs = [...$("#nav").querySelectorAll('[role="tab"]')], i = tabs.indexOf(document.activeElement);
  if (i < 0) return;
  const vertical = document.documentElement.classList.contains("nav-left") || document.documentElement.classList.contains("nav-right");
  const next = { ArrowRight: !vertical && 1, ArrowDown: vertical && 1, ArrowLeft: !vertical && -1, ArrowUp: vertical && -1 }[e.key];
  const j = next ? (i + next + tabs.length) % tabs.length : e.key === "Home" ? 0 : e.key === "End" ? tabs.length - 1 : -1;
  if (j < 0) return;
  e.preventDefault();
  showTab(tabs[j].id.slice(4));
  tabs[j].focus();
}
function showTab(name) {
  if (!VIEWS[name] || !visibleViews().includes(name)) name = visibleViews()[0];
  for (const v of Object.keys(VIEWS)) {
    const b = $("#tab-" + v); if (b) { b.setAttribute("aria-selected", String(v === name)); b.tabIndex = v === name ? 0 : -1; }
    const sec = $("#view-" + v); if (sec) sec.hidden = v !== name;
  }
  currentTab = name; store.set("tab", name); hideTip();
  if (name === "details") { renderDetails(); scrollTo({ top: 0 }); }
  if (name === "terminal") renderTerminal();
  if (VIEWS[name].onShow) VIEWS[name].onShow();
}

/* =========================================================== settings: load, save, apply */
let PREFS = clone(DEFAULT_PREFS);
function applyPrefs() { applyLook(PREFS); store.set("prefsCache", PREFS); }
{ const cached = store.get("prefsCache", null); if (cached) { try { PREFS = deepMerge(DEFAULT_PREFS, cached); } catch {} } }
async function loadPrefs() {
  if (mode === "demo") PREFS = deepMerge(DEFAULT_PREFS, store.get("demoPrefs", {}));
  else { try { const r = await (await fetch("/api/settings", { cache: "no-store" })).json(); PREFS = deepMerge(DEFAULT_PREFS, r.settings || {}); OWNER.passwordSet = !!r.password_set; OWNER.totp = !!r.totp; OWNER.system = r.system || ""; } catch {} }
  applyPrefs(); return PREFS;
}
/* Live: saved on your computer through the owner key (the server validates). Demo: kept in this browser. */
async function savePrefs(change) {
  if (mode === "demo") {
    PREFS = deepMerge(PREFS, change); store.set("demoPrefs", PREFS); applyPrefs();
    return { settings: PREFS, restart: false };
  }
  if (!OWNER.key) throw new Error("this browser isn't paired. " + PAIR_HINT);
  const r = await withStepUp(() => OWNER.post("/api/settings", { change }));
  PREFS = deepMerge(DEFAULT_PREFS, r.settings); applyPrefs();
  return r;
}

/* =========================================================== keyboard shortcuts */
/* 1-9: the views in nav order; ?: this list; /: search alerts. Never while typing, in the terminal, with a
   modifier key or with a dialog open. */
const SHORTCUTS = [["1 – 9", "Open the views, in the order of the navigation bar"], ["← → Home End", "Move between views while the view bar has focus"],
  ["Enter or Space", "Open the details of a tile, entry or chip"], ["/", "Search the alerts"], ["?", "Show these shortcuts"], ["Esc", "Close a dialog"]];
function showShortcuts() {
  openModal("Keyboard shortcuts", h("div", { class: "tablewrap" }, h("table", { class: "dt" },
    h("tbody", {}, ...SHORTCUTS.map(([k, what]) => h("tr", {}, h("td", {}, h("kbd", { text: k })), h("td", { text: what })))))));
}
document.addEventListener("keydown", e => {
  if (e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
  const el = document.activeElement;
  if (el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable || el.closest(".xterm"))) return;
  if (document.querySelector(".modal-back, .help-menu")) return;
  if (/^[1-9]$/.test(e.key)) {
    const v = visibleViews()[Number(e.key) - 1];
    if (v) { e.preventDefault(); showTab(v); }
  } else if (e.key === "?") {
    e.preventDefault(); showShortcuts();
  } else if (e.key === "/" && visibleViews().includes("alerts")) {
    e.preventDefault(); showTab("alerts");
    requestAnimationFrame(() => { const q = $('input[aria-label="Search alerts"]'); if (q) q.focus(); });
  }
});

/* =========================================================== dialogs */
function openModal(title, body, { onClose, wide } = {}) {
  hideTip();
  const prevFocus = document.activeElement;
  const box = h("div", { class: "modal" + (wide ? " wide" : ""), role: "dialog", "aria-modal": "true", "aria-label": title });
  const back = h("div", { class: "modal-back" }, box);
  const close = () => { back.remove(); document.removeEventListener("keydown", onKey); if (onClose) onClose(); if (prevFocus && prevFocus.focus) prevFocus.focus(); };
  const onKey = e => {
    if (e.key === "Escape") close();
    if (e.key === "Tab") {  // keep focus inside the dialog
      const f = [...box.querySelectorAll("button, input, select, textarea, [tabindex='0']")].filter(x => !x.disabled && x.offsetParent);
      if (!f.length) return;
      if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
    }
  };
  box.append(h("div", { class: "modal-head" }, h("h2", { text: title }), h("button", { class: "x", type: "button", "aria-label": "Close", onclick: close }, "×")), body);
  back.addEventListener("mousedown", e => { if (e.target === back) close(); });
  document.addEventListener("keydown", onKey);
  document.body.append(back);
  setTimeout(() => { const f = box.querySelector("button:not(.x), input, select"); if (f) f.focus(); }, 30);
  return { box, close };
}

/* =========================================================== controls (shared by setup and Settings) */
const get = (o, path) => path.split(".").reduce((a, k) => a && a[k], o);
const changeAt = (path, value) => path.split(".").reduceRight((acc, k) => ({ [k]: acc }), value);
function field(label, hint, control) {
  return h("div", { class: "field" }, h("div", { class: "field-l" }, h("b", { text: label }), hint ? h("small", { text: hint }) : null), control);
}
function segCtl(opts, value, onPick) {
  const wrap = h("div", { class: "seg", role: "radiogroup" });
  const paint = v => wrap.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.v === String(v))));
  for (const [v, label] of opts) wrap.append(h("button", { type: "button", "data-v": String(v), role: "radio", onclick: () => { paint(v); onPick(v); } }, label));
  paint(value);
  return wrap;
}
function toggleCtl(value, onPick, label) {
  const box = h("input", { type: "checkbox", checked: value, onchange: e => onPick(e.target.checked) });
  return h("label", { class: "toggle" }, box, h("span", { text: label || "" }));
}
function rangeCtl(min, max, step, value, fmtV, onPick) {
  const out = h("output", { text: fmtV(value) });
  const inp = h("input", { type: "range", min, max, step, value, oninput: e => { out.textContent = fmtV(+e.target.value); onPick(+e.target.value); } });
  return h("div", { class: "range" }, inp, out);
}
/* A colour wheel: hue around, saturation outwards, a slider for light. Drags report as "input"
   (no re-render), the release as "change". */
function colorWheel(hex, onPick) {
  let [hue, sat, val] = hexToHsv(hex);
  const dot = h("i", { class: "dot" }), shadeEl = h("i", { class: "shade" });
  const disc = h("div", { class: "disc", tabindex: "0", role: "slider", "aria-label": "Hue and saturation: drag, or use the arrow keys" }, shadeEl, dot);
  const light = h("input", { type: "range", min: 0, max: 100, step: 1, value: Math.round(val * 100), "aria-label": "Light" });
  const paint = () => {
    const r = disc.clientWidth / 2 || 84, a = hue * Math.PI / 180;
    dot.style.left = r + Math.cos(a) * sat * r + "px"; dot.style.top = r + Math.sin(a) * sat * r + "px";
    dot.style.background = hsvToHex(hue, sat, val); shadeEl.style.opacity = String(1 - val);
    light.value = Math.round(val * 100); light.style.setProperty("--c", hsvToHex(hue, sat, 1));
    disc.setAttribute("aria-valuetext", `hue ${Math.round(hue)}°, saturation ${Math.round(sat * 100)}%`);
  };
  const pick = (ev, final) => {
    const b = disc.getBoundingClientRect(), r = b.width / 2, dx = ev.clientX - b.left - r, dy = ev.clientY - b.top - r;
    hue = (Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360; sat = Math.min(1, Math.hypot(dx, dy) / r);
    paint(); onPick(hsvToHex(hue, sat, val), { type: final ? "change" : "input" });
  };
  disc.addEventListener("pointerdown", ev => { disc.setPointerCapture(ev.pointerId); disc.dataset.drag = "1"; pick(ev, false); });
  disc.addEventListener("pointermove", ev => { if (disc.dataset.drag) pick(ev, false); });
  disc.addEventListener("pointerup", ev => { delete disc.dataset.drag; pick(ev, true); });
  disc.addEventListener("pointercancel", () => { delete disc.dataset.drag; });
  disc.addEventListener("keydown", ev => {
    const step = ev.shiftKey ? 15 : 5;
    if (ev.key === "ArrowLeft") hue -= step; else if (ev.key === "ArrowRight") hue += step;
    else if (ev.key === "ArrowUp") sat = Math.min(1, sat + 0.05); else if (ev.key === "ArrowDown") sat = Math.max(0, sat - 0.05); else return;
    ev.preventDefault(); hue = (hue + 360) % 360; paint(); onPick(hsvToHex(hue, sat, val), { type: "change" });
  });
  light.addEventListener("input", e => { val = +e.target.value / 100; paint(); onPick(hsvToHex(hue, sat, val), e); });
  light.addEventListener("change", e => onPick(hsvToHex(hue, sat, val), e));
  const el = h("div", { class: "wheel" }, disc, h("label", { class: "range" }, h("span", { class: "wlabel", text: "Light" }), light));
  requestAnimationFrame(paint);
  return { el, setColor(hx) { [hue, sat, val] = hexToHsv(hx); paint(); } };
}
const OPEN_WHEELS = new Set();  // wheels stay open across the form re-rendering after a pick
function colorCtl(value, fallback, onPick, key) {
  let hex = (value || fallback).toLowerCase();
  const chip = h("i"), hexv = h("span", { class: "hexv" });
  const sw = h("button", { type: "button", class: "swatchbtn", "aria-label": "Open the colour wheel" }, chip, hexv);
  const paintSw = () => { chip.style.background = hex; hexv.textContent = hex; };
  const hexIn = h("input", { type: "text", class: "hexin", value: hex, maxlength: 7, spellcheck: "false", "aria-label": "Hex colour",
    onchange: e => { const v = e.target.value.trim().toLowerCase(); if (/^#[0-9a-f]{6}$/.test(v)) { hex = v; wheel.setColor(v); paintSw(); onPick(v); } else e.target.value = hex; } });
  const wheel = colorWheel(hex, (v, e) => { hex = v; paintSw(); hexIn.value = v; onPick(v, e); });
  const reset = h("button", { type: "button", class: "btn small", onclick: () => { hex = fallback.toLowerCase(); wheel.setColor(hex); hexIn.value = hex; paintSw(); onPick(null); } }, "Default");
  const pop = h("div", { class: "wheelpop" }, wheel.el);
  const show = open => { pop.hidden = !open; sw.setAttribute("aria-expanded", String(open)); if (key) OPEN_WHEELS[open ? "add" : "delete"](key); };
  sw.addEventListener("click", () => show(pop.hidden));
  show(!!key && OPEN_WHEELS.has(key)); paintSw();
  return h("div", { class: "colorpick" }, h("div", { class: "colorrow" }, sw, hexIn, reset), pop);
}
function fontCtl(value, onPick) {
  // Nothing is fetched from Google just for opening Settings: previews load when you ask for them,
  // and a font loads when you pick it (applyLook). Until then each tile shows a system font.
  const grid = h("div", { class: "fontgrid", role: "radiogroup" });
  for (const [k, f] of Object.entries(FONTS)) {
    const btn = h("button", { type: "button", role: "radio", "aria-pressed": String(value === k), style: `font-family:${f.stack}`,
      onclick: () => { grid.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b === btn))); onPick(k); } },
      h("b", { text: f.name }), h("small", { text: "Quick brown fox 0123" }));
    grid.append(btn);
  }
  const preview = h("button", { type: "button", class: "btn", onclick: () => { Object.keys(FONTS).forEach(loadFont); preview.remove(); } },
    "Preview every font (fetches them from Google)");
  return h("div", {}, grid, Object.values(FONTS).some(f => f.google) ? preview : null);
}
function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
// Changes that alter which controls are shown re-render the form; sliders and colour pickers
// must not be replaced while you drag them.
const STRUCTURAL = new Set(["look.mode", "look.palette", "look.background.type", "look.background.colors",
  "layout.nav_position", "layout.views", "layout.hidden", "layout.nav_labels", "look.accent", "look.surface", "look.text"]);
const isDrag = e => e && e.type === "input";

/* One builder per section. `draft` is what the controls read; `set(path, value)` changes it. */
function lookSection(draft, set) {
  const c = resolvedColors(draft.look);
  const warns = [];
  if (contrast(c.text, c.surface) < 4.5) warns.push(`Text on surfaces has a contrast of ${contrast(c.text, c.surface).toFixed(1)}:1; 4.5:1 or more reads comfortably.`);
  if (contrast(c.accent, c.surface) < 3) warns.push(`The accent has a contrast of ${contrast(c.accent, c.surface).toFixed(1)}:1 on surfaces; 3:1 or more keeps buttons and focus rings visible.`);
  const swatches = h("div", { class: "swatches" }, ...Object.entries(PALETTES).map(([k, p]) => {
    const [bg, surf, , acc] = p[c.mode];
    return h("button", { type: "button", class: "swatch", "aria-pressed": String(draft.look.palette === k), "aria-label": p.name, onclick: () => set("look.palette", k) },
      h("i", { style: `background:${bg}` }, h("i", { style: `background:${surf}` }), h("i", { style: `background:${acc}` })), h("span", { text: p.name }));
  }));
  return [
    field("Mode", "System follows your computer's light or dark setting.", segCtl([["system", "System"], ["light", "Light"], ["dark", "Dark"]], draft.look.mode, v => set("look.mode", v))),
    field("Palette", null, swatches),
    field("Accent colour", "Buttons, focus rings, the selected view.", colorCtl(draft.look.accent, c.accent, (v, e) => set("look.accent", v, !isDrag(e)), "accent")),
    field("Surface colour", "Panels and the page behind them.", colorCtl(draft.look.surface, c.surface, (v, e) => set("look.surface", v, !isDrag(e)), "surface")),
    field("Text colour", null, colorCtl(draft.look.text, c.text, (v, e) => set("look.text", v, !isDrag(e)), "text")),
    field("Brightness", "Lightens or darkens the page and panels, whatever the colours.", rangeCtl(-40, 40, 5, draft.look.brightness, v => (v > 0 ? "+" : "") + v + "%", v => set("look.brightness", v))),
    warns.length ? h("ul", { class: "dlist" }, ...warns.map(w => h("li", { class: "warn", text: w }))) : null,
    field("Font", "System needs no network. Every other font is fetched from Google (fonts.googleapis.com) the first time you pick it; offline, a similar system font steps in.", fontCtl(draft.look.font, v => set("look.font", v))),
    field("Text size", null, rangeCtl(12, 20, 1, draft.look.font_size, v => v + " px", v => set("look.font_size", v))),
    field("Density", "How much room things get.", segCtl([["compact", "Compact"], ["comfortable", "Comfortable"], ["spacious", "Spacious"]], draft.look.density, v => set("look.density", v))),
    field("Corner rounding", null, rangeCtl(0, 24, 1, draft.look.radius, v => v + " px", v => set("look.radius", v))),
    field("Animations", "Off also stops moving backgrounds. Your system's reduce-motion setting always wins.", toggleCtl(draft.look.animations, v => set("look.animations", v), "On")),
  ];
}
function backgroundSection(draft, set) {
  const b = draft.look.background, c = resolvedColors(draft.look);
  const out = [field("Background", null, segCtl([["solid", "Solid"], ["linear", "Gradient"], ["radial", "Glow"], ["particles", "Particles"]], b.type, v => set("look.background.type", v)))];
  if (b.type === "linear" || b.type === "radial") {
    const cols = b.colors.length ? b.colors : [];
    out.push(field("Gradient colours", "Up to three. None set: a soft wash of your accent.", h("div", { class: "colorrow" },
      ...[0, 1, 2].map(i => h("input", { type: "color", value: cols[i] || (i === 0 ? c.accent : c.bg), "aria-label": `Gradient colour ${i + 1}`,
        oninput: e => { const next = [...(cols.length ? cols : [c.accent, c.bg])]; next[i] = e.target.value; set("look.background.colors", next.slice(0, Math.max(i + 1, 2)), false); } })),
      h("button", { type: "button", class: "btn small", onclick: () => set("look.background.colors", []) }, "Default"))));
    if (b.type === "linear") out.push(field("Direction", null, rangeCtl(0, 360, 5, b.angle, v => v + "°", v => set("look.background.angle", v))));
  }
  if (b.type === "particles") {
    const p = b.particles;
    out.push(field("Amount", null, rangeCtl(0, 200, 5, p.density, v => String(v), v => set("look.background.particles.density", v))),
      field("Speed", null, rangeCtl(0, 5, 0.1, p.speed, v => v.toFixed(1) + "×", v => set("look.background.particles.speed", v))),
      field("Size", null, rangeCtl(0.5, 6, 0.5, p.size, v => v + " px", v => set("look.background.particles.size", v))),
      field("Colour", null, colorCtl(p.color, c.accent, (v, e) => set("look.background.particles.color", v, !isDrag(e)), "particles")),
      field("Connecting lines", null, toggleCtl(p.links, v => set("look.background.particles.links", v), "On")));
  }
  return out;
}
function layoutSection(draft, set) {
  const L = draft.layout;
  const pos = h("div", { class: "navpick" }, ...["top", "bottom", "left", "right"].map(p =>
    h("button", { type: "button", "aria-pressed": String(L.nav_position === p), "aria-label": "Navigation " + p, onclick: () => set("layout.nav_position", p) },
      h("span", { class: "mini mini-" + p }, h("i")), h("span", { text: p[0].toUpperCase() + p.slice(1) }))));
  const order = h("ul", { class: "order" }, ...L.views.filter(v => VIEWS[v]).map((v, i, arr) => h("li", {},
    toggleCtl(!L.hidden.includes(v), on => set("layout.hidden", on ? L.hidden.filter(x => x !== v) : [...L.hidden, v]), ""),
    icon("v-" + v), h("span", { text: VIEWS[v].label }),
    h("button", { type: "button", class: "btn small", "aria-label": `Move ${VIEWS[v].label} up`, disabled: i === 0, onclick: () => { const n = [...L.views]; const a = n.indexOf(v), b = n.indexOf(arr[i - 1]); [n[a], n[b]] = [n[b], n[a]]; set("layout.views", n); } }, "↑"),
    h("button", { type: "button", class: "btn small", "aria-label": `Move ${VIEWS[v].label} down`, disabled: i === arr.length - 1, onclick: () => { const n = [...L.views]; const a = n.indexOf(v), b = n.indexOf(arr[i + 1]); [n[a], n[b]] = [n[b], n[a]]; set("layout.views", n); } }, "↓"))));
  return [
    field("Navigation position", null, pos),
    field("Labels", "Icons only, or icons with their names.", segCtl([[false, "Icons only"], [true, "Icons + names"]], L.nav_labels, v => set("layout.nav_labels", v === true || v === "true"))),
    field("Views", "Tick to show, arrows to reorder.", order),
    field("Open on", null, h("select", { onchange: e => set("layout.default_view", e.target.value) },
      ...L.views.filter(v => VIEWS[v]).map(v => h("option", { value: v, text: VIEWS[v].label, selected: L.default_view === v })))),
  ];
}
function featuresSection(draft, set) {
  return [
    field("In-page terminal", "A real shell in the project folder, for paired browsers only. Applies after a restart. Linux and macOS; Windows is experimental.", toggleCtl(draft.features.terminal, v => set("features.terminal", v), "On")),
    OWNER.system === "Linux" ? field("Root in the terminal", OWNER.passwordSet
        ? "Lets the shell in the Terminal tab use sudo, with your password as usual. Lunete itself stays sandboxed. Refused while sudo needs no password on this computer; with two-factor on, a fresh code is asked for."
        : "Set a pairing password first (Settings → Pairing). Then the shell in the Terminal tab may use sudo.",
      toggleCtl(draft.features.terminal_root, v => set("features.terminal_root", v), "Allow")) : null,
    OWNER.system === "Darwin" ? field("Root in the terminal", "On macOS the shell in the Terminal tab can always use sudo, with your password; there is no way to forbid it there.", h("span", { class: "chip ok", text: "always possible" })) : null,
    field("Levels and XP", "Points for real work, levels and badges.", toggleCtl(draft.features.xp, v => set("features.xp", v), "On")),
    field("Long-context warning", "Flag Claude Code sessions where one turn carries more context than this (Details → Claude Code usage).",
      rangeCtl(10000, 1000000, 10000, draft.usage.fresh_threshold, v => fmt(v) + " tokens", v => set("usage.fresh_threshold", v))),
    field("Weekly plan reset", "When your Claude plan's weekly window resets, as the official usage panel shows it. Other apps and machines share that window but leave no transcripts here, so Lunete can't work it out alone. Leave empty to estimate.",
      h("div", { class: "colorctl" }, h("input", { type: "datetime-local", value: (draft.usage.week_anchor || "").slice(0, 16), onchange: e => set("usage.week_anchor", e.target.value || null) }),
        h("button", { type: "button", class: "btn small", onclick: () => set("usage.week_anchor", null) }, "Estimate"))),
  ];
}
function sourcesSection(draft, set) {
  const path = h("input", { type: "text", value: draft.sources.trioditis_log || "", placeholder: "~/trioditis/logs/decisions.jsonl", spellcheck: "false",
    onchange: e => set("sources.trioditis_log", e.target.value.trim() || null) });
  return [
    field("Trioditis log", "Where Trioditis writes its decisions. Applies after a restart.", path),
    field("Claude Code", "Show Claude Code's AI steps for this folder (model and tokens only). Applies after a restart.", toggleCtl(draft.sources.claude_code, v => set("sources.claude_code", v), "On")),
    field("Skip folders", "Folder names to leave out of the map, separated by commas (anywhere in the project, on top of the built-in list: .git, node_modules, .venv, build…). Up to 5,000 files are watched; skip data and log folders to stay under it. Applies after a restart.",
      h("input", { type: "text", value: (draft.sources.skip_dirs || []).join(", "), placeholder: "data, logs, assets", spellcheck: "false",
        onchange: e => set("sources.skip_dirs", e.target.value.split(",").map(x => x.trim()).filter(Boolean)) })),
  ];
}

/* =========================================================== first-start setup */
function openSetup() {
  const draft = clone(PREFS), steps = [
    ["Look", "Pick a mode and palette. Everything previews as you go.", lookSection],
    ["Background", "Plain, a gradient, or slow particles.", backgroundSection],
    ["Layout", "Where the navigation sits and which views you want.", layoutSection],
    ["Features", null, featuresSection],
    ["Sources", "Where Lunete looks for AI steps.", sourcesSection],
  ];
  let i = 0, saved = false;
  const body = h("div", { class: "setup" }), dots = h("ol", { class: "steps" });
  const set = (path, value, rerender = STRUCTURAL.has(path)) => { Object.assign(draft, deepMerge(draft, changeAt(path, value))); applyLook(draft); if (rerender) render(); };
  const finish = async (change) => {
    try { await savePrefs(change); saved = true; m.close(); toast("Saved. Change anything later in Settings."); }
    catch (e) { toast("Couldn't save: " + e.message); }
  };
  function render() {
    const [name, hint, build] = steps[i];
    dots.replaceChildren(...steps.map(([n], k) => h("li", { class: k === i ? "on" : k < i ? "done" : "" }, n)));
    const pairNote = mode !== "demo" && !OWNER.key ? h("p", { class: "risk caution", text: "This browser isn't paired yet, so these choices can't be saved. " + PAIR_HINT }) : null;
    fill(body, dots, pairNote, h("h3", { text: name }), hint ? h("p", { class: "muted", style: "margin:0 0 6px", text: hint }) : null,
      h("div", { class: "fields" }, ...build(draft, set)),
      h("div", { class: "setup-foot" },
        h("button", { type: "button", class: "btn", onclick: () => finish({ setup_done: true }) }, "Skip setup"),
        h("span", { class: "sep" }),
        i ? h("button", { type: "button", class: "btn", onclick: () => { i--; render(); } }, "Back") : null,
        i < steps.length - 1 ? h("button", { type: "button", class: "btn primary", onclick: () => { i++; render(); } }, "Next")
          : h("button", { type: "button", class: "btn primary", onclick: () => finish({ setup_done: true, look: draft.look, layout: draft.layout, features: draft.features, sources: draft.sources }) }, "Finish")));
  }
  const m = openModal("Make it yours", body, { wide: true, onClose: () => { if (!saved) applyLook(PREFS); if (typeof startTourOnce === "function") startTourOnce(); } });
  render();
}

/* =========================================================== Settings window */
let restartPending = false;
/* Five sections; the older, finer names still open the one that holds them. */
const SETTINGS_ALIASES = { look: "appearance", background: "appearance", layout: "appearance", features: "watching", sources: "watching", alerts: "watching", autostart: "computer", data: "computer" };
const setSub = (title, nodes) => [h("div", { class: "eyebrow set-sub", text: title }), ...nodes];
function openSettings(section = "appearance") {
  section = SETTINGS_ALIASES[section] || section;
  const sections = [
    ["appearance", "Appearance", (d, s) => [...setSub("Look", lookSection(d, s)), ...setSub("Background", backgroundSection(d, s)), ...setSub("Layout", layoutSection(d, s))]],
    ["watching", "Watching", (d, s) => [...setSub("Features", featuresSection(d, s)), ...setSub("Sources", sourcesSection(d, s)),
      ...(VIEWS.alerts && typeof alertsSection === "function" ? setSub("Alerts", alertsSection(d, s)) : [])]],
    ["pairing", "Pairing", null], ["sync", "Sync", null], ["computer", "This computer", null],
  ];
  const list = h("nav", { class: "set-nav", "aria-label": "Settings sections" }), pane = h("div", { class: "set-pane" }), banner = h("div");
  let pending = {};
  const flush = debounce(async () => {
    const change = pending; pending = {};
    try { const r = await savePrefs(change); if (r.restart) { restartPending = true; paintBanner(); } }
    catch (e) { toast("Not saved: " + e.message); await loadPrefs(); render(); }
  }, 250);
  const set = (path, value, rerender = STRUCTURAL.has(path)) => {
    const change = changeAt(path, value);
    pending = deepMerge(pending, change);
    PREFS = deepMerge(PREFS, change); applyLook(PREFS);   // instant preview; the server has the last word
    flush(); if (rerender) render();
  };
  function paintBanner() {
    fill(banner, restartPending ? h("div", { class: "risk caution restart" }, "Some changes apply after a restart. ",
      h("button", { type: "button", class: "btn small primary", onclick: restartNow }, "Restart now")) : "");
  }
  function render() {
    list.replaceChildren(...sections.map(([k, label]) => h("button", { type: "button", "aria-current": String(k === section), onclick: () => { section = k; render(); } }, label)));
    const s = sections.find(x => x[0] === section);
    const pairNote = mode !== "demo" && !OWNER.key && s[2] ? h("p", { class: "risk caution", text: "This browser isn't paired, so changes can't be saved. " + PAIR_HINT }) : null;
    fill(pane, pairNote, h("div", { class: "fields" }, ...(s[2] ? s[2](PREFS, set) : section === "pairing" ? pairingPane(set, render) : section === "sync" ? syncPane(render)
      : [...setSub("Start at login", autostartPane()), ...setSub("Your settings", dataPane())])));
  }
  const body = h("div", { class: "settings" }, banner, h("div", { class: "set-grid" }, list, pane));
  openModal("Settings", body, { wide: true });
  paintBanner(); render();
}
async function restartNow() {
  try { await OWNER.post("/api/restart"); toast("Restarting…"); setTimeout(() => location.reload(), 3500); }
  catch (e) { toast("Couldn't restart: " + e.message); }
}
function autostartPane() {
  const box = h("div", { class: "fields" }, h("p", { class: "muted", text: "Loading…" }));
  if (mode === "demo") { box.replaceChildren(h("p", { class: "muted", text: "Shows what starts at login on your computer. Not available in the example." })); return [box]; }
  if (!OWNER.key) { box.replaceChildren(h("p", { class: "muted", text: "Pair this browser to see it: it includes log lines, so it's for you only." })); return [box]; }
  OWNER.post("/api/autostart").then(st => {
    box.replaceChildren(
      h("ul", { class: "dlist" }, ...(st.policy || []).map(p => h("li", { class: "ok", text: p }))),
      ...st.services.map(s => h("section", { class: "svc" },
        h("header", {}, h("b", { text: s.app }), h("span", { class: "chip " + (s.active ? "ok" : s.enabled ? "warn" : "no"), text: s.active ? "running" : s.enabled ? "on, not running" : "not set to start" })),
        h("p", { class: "muted", style: "margin:4px 0", text: s.what }),
        kv([["How", `${s.kind} ${s.name}`], s.exec && ["Runs", h("code", { text: s.exec })], s.since && ["Since", s.since], s.pid && ["Process", String(s.pid)], s.file && ["File", s.file]]),
        s.hardening && s.hardening.length ? h("details", {}, h("summary", { text: `Safety settings (${s.hardening.length})` }),
          h("ul", { class: "dlist" }, ...s.hardening.map(x => h("li", {}, h("code", { text: x.rule }), x.means ? h("small", { text: x.means }) : null)))) : null,
        s.logs && s.logs.length ? h("details", {}, h("summary", { text: `Recent log (${s.logs.length} lines)` }), h("pre", { class: "raw", text: s.logs.join("\n") })) : null,
        kv([["Stop now", h("code", { text: s.stop })], ["Start at login", h("code", { text: s.enable })], ["Remove", h("code", { text: s.remove })]]))));
  }).catch(e => box.replaceChildren(h("p", { class: "muted", text: "Couldn't load: " + e.message })));
  return [box];
}
function spanMin(ms) { const m = Math.max(0, Math.round(ms / 60000)); return m >= 90 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`; }
function pairingPane(set, render) {
  const paired = mode !== "demo" && OWNER.paired, minutes = PREFS.security.session_minutes;
  const pw = h("input", { type: "password", autocomplete: "current-password", placeholder: "Password", "aria-label": "Password" });
  const otp = OWNER.totp ? h("input", { type: "text", inputmode: "numeric", autocomplete: "one-time-code", placeholder: "App code", "aria-label": "Second-factor code", class: "otp" }) : null;
  const loginRow = h("form", { class: "pwrow", onsubmit: async e => {
    e.preventDefault();
    try { await OWNER.login(pw.value, otp ? otp.value.trim() : undefined); toast("This browser is paired."); render(); }
    catch (err) { toast("Not paired: " + err.message); pw.value = ""; if (otp) otp.value = ""; pw.focus(); }
  } }, pw, otp, h("button", { type: "submit", class: "btn primary" }, "Pair"));
  const offCode = h("input", { type: "text", inputmode: "numeric", autocomplete: "one-time-code", placeholder: "App code", "aria-label": "Second-factor code", class: "otp" });
  const twoFactor = !paired ? null : OWNER.totp
    ? field("Two-factor", "On. Pairing with the password also needs a code from your authenticator app; root shells and security changes ask for a fresh one. Recovery codes work once each.",
        h("form", { class: "pwrow", onsubmit: async e => { e.preventDefault();
          try { await OWNER.post("/api/2fa/disable", { code: offCode.value.trim() }); OWNER.totp = false; toast("Two-factor authentication is off."); render(); }
          catch (err) { toast("Not changed: " + err.message); offCode.value = ""; } } },
          h("span", { class: "chip ok", text: "on" }), offCode, h("button", { type: "submit", class: "btn" }, "Turn off")))
    : field("Two-factor", "Adds a code from an authenticator app (Aegis, Google Authenticator, 1Password, …) to the password. You get recovery codes for a lost phone; the one-time link still works from this computer.",
        h("button", { type: "button", class: "btn primary", onclick: () => setupTwoFactor(render) }, "Set up…"));
  const newPw = h("input", { type: "password", autocomplete: "new-password", placeholder: "New password (8+ characters)", "aria-label": "New password" });
  const curPw = OWNER.passwordSet ? h("input", { type: "password", autocomplete: "current-password", placeholder: "Current password", "aria-label": "Current password" }) : null;
  const savePw = async (clear) => {
    try { const r = await OWNER.post("/api/password", { new: clear ? null : newPw.value, current: curPw ? curPw.value : null });
      OWNER.passwordSet = !!r.password_set; toast(clear ? "Password removed." : "Password set."); render(); }
    catch (err) { toast("Not changed: " + err.message); }
  };
  const pwForm = h("form", { class: "pwrow", onsubmit: e => { e.preventDefault(); savePw(false); } }, curPw, newPw,
    h("button", { type: "submit", class: "btn primary" }, OWNER.passwordSet ? "Change" : "Set password"),
    OWNER.passwordSet ? h("button", { type: "button", class: "btn", onclick: () => { if (confirm("Remove the password? Browsers then pair with a one-time link only.")) savePw(true); } }, "Remove") : null);
  return [
    field("This browser", paired ? `Session ends ${spanMin(minutes * 60000)} after its last activity; using the page extends it. Ends in about ${spanMin(OWNER.expires - Date.now())} if you stop now.` : null,
      h("div", { class: "pwrow" }, h("span", { class: "chip " + (mode === "demo" ? "no" : paired ? "ok" : "warn"), text: mode === "demo" ? "example only" : paired ? "paired" : "not paired" }),
        paired ? h("button", { type: "button", class: "btn small", onclick: async () => { await OWNER.logout(); toast("Logged out here."); render(); } }, "Log out") : null)),
    h("p", { class: "muted", text: "Watching needs nothing. Changing settings and using the terminal need this browser to be paired." }),
    !paired && mode !== "demo" ? field("Pair with the password", OWNER.passwordSet ? "The one set in this Lunete. Five wrong tries lock this for a minute." : "No password is set yet: pair once with the link below, then set one here.", OWNER.passwordSet ? loginRow : null) : null,
    !paired && mode !== "demo" ? field("Sign in with a provider", "The account linked in this Lunete, with that provider's own protections in front.", ssoPairButtons(render)) : null,
    paired ? field("Session length", "How long a paired browser stays paired without activity.", rangeCtl(15, 1440, 15, minutes, v => spanMin(v * 60000), v => set("security.session_minutes", v))) : null,
    paired ? field(OWNER.passwordSet ? "Password" : "Set a password", "Lets any browser on this computer pair by typing it, instead of a one-time link.", pwForm) : null,
    OWNER.passwordSet ? twoFactor : null,
    paired ? field("Sign in with GitHub or Google", "An alternative to the password for browsers on this computer: link your account once, then sign in there to pair. Needs the internet and an OAuth app of your own.", ssoManage(render)) : null,
    mode !== "demo" ? field("Forgot your password?", "There is no reset email: Lunete has no account server. The recovery is this computer itself, because anyone who can use your user account here already owns everything in it.",
      h("details", { class: "recover" }, h("summary", { text: "What to do" }),
        h("p", { class: "muted", text: "Open a terminal on this computer, in the Lunete folder, and run one of these:" }),
        h("div", { class: "cmd", text: "python3 -m lunete password" }), h("small", { class: "muted", text: "Sets a new password; the old one isn't needed." }),
        h("div", { class: "cmd", text: "python3 -m lunete pair --open" }), h("small", { class: "muted", text: "Pairs this browser once with a link; then set a new password above." }),
        OWNER.totp ? h("div", { class: "cmd", text: "python3 -m lunete 2fa off" }) : null,
        OWNER.totp ? h("small", { class: "muted", text: "Switches two-factor off, if the phone and the recovery codes are both gone." }) : null)) : null,
    field("Pair with a link", "Prints a link that works once, for 10 minutes.", h("div", { class: "cmd", text: "python3 -m lunete pair --open" })),
    field("Un-pair every browser", "Ends every session right away.", h("div", { class: "cmd", text: "python3 -m lunete pair --rotate" })),
    mode !== "demo" ? field("Address", "The same page under a name. Works in Chrome, Edge and Firefox as is; Safari needs 127.0.0.1. Pairing is per address.",
      h("a", { href: `http://lunete.localhost:${location.port || 80}/`, text: `http://lunete.localhost:${location.port || 80}/` })) : null,
  ];
}
/* Sign in with GitHub or Google (device flow): show the code and the link, wait for the provider's answer. */
function deviceFlow(provider, purpose) {
  return new Promise(async res => {
    let flow;
    try { flow = await (purpose === "link" ? withStepUp(() => OWNER.post("/api/sso/start", { provider, purpose })) : OWNER.post("/api/sso/start", { provider, purpose })); }
    catch (e) { toast("Couldn't start: " + e.message); return res(null); }
    const note = h("p", { class: "muted", style: "margin:0", text: "Waiting for " + flow.provider + "…" });
    const box = h("div", { class: "fields" },
      h("p", { style: "margin:0", text: `1. Open ${flow.provider} and enter this code:` }),
      h("div", { class: "devcode", text: flow.user_code }),
      h("a", { class: "btn primary", href: flow.uri, target: "_blank", rel: "noopener", text: `Open ${flow.provider}` }),
      h("p", { class: "muted", style: "margin:0", text: `2. Confirm there. The code is valid for ${Math.round(flow.expires_in / 60)} minutes.` }), note);
    let done = false;
    const m = openModal(purpose === "link" ? `Link your ${flow.provider} account` : `Sign in with ${flow.provider}`, box, { onClose: () => { if (!done) { done = true; res(null); } } });
    const closeFn = () => (m && m.close ? m.close() : document.querySelector(".modal-back")?.remove());
    const tick = async () => {
      if (done) return;
      let st; try { st = await (await fetch("/api/sso/poll?id=" + encodeURIComponent(flow.id), { cache: "no-store" })).json(); } catch { st = { status: "error", why: "lost contact with Lunete" }; }
      if (st.status === "pending") return setTimeout(tick, 3000);
      done = true; closeFn();
      if (st.status === "ok") { if (st.token) OWNER.accept(st); if (st.token) OWNER.fresh = true; return res(st); }
      toast(`Not signed in: ${st.why || st.status}`); res(null);
    };
    setTimeout(tick, 3000);
  });
}
function ssoPairButtons(render) {
  const box = h("div", { class: "pwrow" });
  fetch("/api/sso", { cache: "no-store" }).then(r => r.json()).then(d => {
    const ps = Object.entries(d.providers || {}).filter(([, p]) => p.available);
    if (!ps.length) { box.closest(".field")?.remove(); return; }
    fill(box, ...ps.map(([k, p]) => h("button", { type: "button", class: "btn", onclick: async () => { const st = await deviceFlow(k, "pair"); if (st) { toast(`Paired as ${st.identity}.`); render(); } } }, `Sign in with ${p.name}`)));
  }).catch(() => box.closest(".field")?.remove());
  return box;
}
function ssoManage(render) {
  const box = h("div", { class: "fields" }, h("p", { class: "muted", text: "Loading…" }));
  OWNER.post("/api/sso/info").then(d => {
    fill(box, ...Object.entries(d.providers).map(([k, p]) => {
      if (!p.configured) {
        const cid = h("input", { type: "text", placeholder: `${p.name} client id`, spellcheck: "false", "aria-label": `${p.name} client id` });
        const sec = p.needs_secret ? h("input", { type: "password", autocomplete: "off", placeholder: "Client secret", "aria-label": `${p.name} client secret` }) : null;
        return field(p.name, `Needs an OAuth app registered under your own ${p.name} account (see docs/pairing-and-sync.md in the repository). Each sign-in tells ${p.name} that you use Lunete.`,
          h("form", { class: "pwrow", onsubmit: async e => { e.preventDefault();
            try { await withStepUp(() => OWNER.post("/api/sso/configure", { provider: k, client_id: cid.value, client_secret: sec ? sec.value : null })); toast(`${p.name} is set up.`); render(); }
            catch (err) { toast("Not saved: " + err.message); } } }, cid, sec, h("button", { type: "submit", class: "btn" }, "Save")));
      }
      if (!p.linked) return field(p.name, "Set up. Link the account that may pair browsers here.",
        h("button", { type: "button", class: "btn primary", onclick: async () => { const st = await deviceFlow(k, "link"); if (st) { toast(`Linked as ${st.identity}.`); render(); } } }, `Link my ${p.name} account`));
      return field(p.name, `Browsers on this computer can pair by signing in with ${p.name} as this account; it counts as a second factor.`,
        h("div", { class: "pwrow" }, h("span", { class: "chip ok", text: `linked: ${p.linked}` }),
          h("button", { type: "button", class: "btn small", onclick: async () => { if (!confirm(`Unlink ${p.linked}?`)) return;
            try { await withStepUp(() => OWNER.post("/api/sso/unlink", { provider: k })); toast("Unlinked."); render(); } catch (err) { toast("Not changed: " + err.message); } } }, "Unlink")));
    }));
  }).catch(e => fill(box, h("p", { class: "risk caution", text: "Couldn't read the sign-in setup: " + e.message })));
  return box;
}
function setupTwoFactor(render) {
  const box = h("div", { class: "fields" });
  const m = openModal("Set up two-factor authentication", box);
  const closeFn = () => (m && m.close ? m.close() : document.querySelector(".modal-back")?.remove());
  const add = (tag, attrs) => new Promise((ok, fail) => { const el = h(tag, attrs); el.onload = ok; el.onerror = fail; document.head.append(el); });
  (async () => {
    const d = await OWNER.post("/api/2fa/begin");
    if (!window.qrcode) await add("script", { src: "/static/vendor/qrcode.js" });
    const qr = window.qrcode(0, "M"); qr.addData(d.uri); qr.make();
    const pic = h("div", { class: "qr" }); pic.innerHTML = qr.createSvgTag({ cellSize: 4, margin: 2, scalable: true });
    const code = h("input", { type: "text", inputmode: "numeric", autocomplete: "one-time-code", placeholder: "Code the app shows", "aria-label": "Code", class: "otp" });
    const form = h("form", { class: "pwrow", onsubmit: async e => {
      e.preventDefault();
      try {
        const r = await OWNER.post("/api/2fa/confirm", { code: code.value.trim() });
        OWNER.totp = true; OWNER.fresh = true;
        const text = r.recovery.join("\n");
        fill(box, h("p", { text: "Two-factor authentication is on. These recovery codes each work once if the phone is lost. Save them now: they are not shown again." }),
          h("div", { class: "codes" }, ...r.recovery.map(c => h("span", { text: c }))),
          h("div", { class: "pwrow" },
            h("button", { type: "button", class: "btn", onclick: () => navigator.clipboard?.writeText(text).then(() => toast("Copied.")) }, "Copy"),
            h("a", { class: "btn", href: URL.createObjectURL(new Blob([text + "\n"], { type: "text/plain" })), download: "lunete-recovery-codes.txt" }, "Download"),
            h("button", { type: "button", class: "btn primary", onclick: () => { closeFn(); render(); } }, "Done")));
      } catch (err) { toast("Not confirmed: " + err.message); code.value = ""; code.focus(); }
    } }, code, h("button", { type: "submit", class: "btn primary" }, "Confirm"));
    fill(box, h("p", { class: "muted", style: "margin:0", text: "1. Scan this with your authenticator app, or enter the key by hand." }), pic,
      h("div", { class: "cmd", text: d.secret }),
      h("p", { class: "muted", style: "margin:0", text: "2. Enter the six-digit code the app shows." }), form);
    code.focus();
  })().catch(err => { toast("Couldn't start: " + err.message); closeFn(); });
}
function syncWhen(t) { return t ? new Date(t * 1000).toLocaleString() : "never"; }
function syncPane(render) {
  const box = h("div", { class: "fields" }, h("p", { class: "muted", text: "Loading…" }));
  if (mode === "demo") { fill(box, h("p", { class: "muted", text: "Example only." })); return [box]; }
  if (!OWNER.key) { fill(box, h("p", { class: "muted", text: "Pair this browser to set up sync." })); return [box]; }
  fetch("/api/sync", { cache: "no-store" }).then(r => r.json()).then(st => {
    const intro = h("p", { class: "muted", style: "margin:0", text: "Your settings, lifetime XP and finished Learn levels on every computer you use, through a place you own: a folder that Dropbox, Drive, Nextcloud or Syncthing already carry, or a private GitHub Gist. Everything is encrypted here with a passphrase first, so the carrier only sees ciphertext. Pairing, passwords, second-factor secrets, tokens and alerts never travel." });
    if (st.configured) {
      const others = Object.entries(st.devices || {});
      fill(box, intro,
        field("This computer", `Called '${st.device}'.`, h("span", { class: "chip " + (st.last_error ? "bad" : "ok"), text: st.last_error ? "not working" : "on" })),
        field("Where", null, h("div", { class: "cmd", text: st.where })),
        field("Last", null, h("span", { class: "muted", text: `pushed ${syncWhen(st.last_push)}, pulled ${syncWhen(st.last_pull)}` })),
        st.last_error ? field("Problem", null, h("p", { class: "risk caution", text: st.last_error })) : null,
        field("Other computers", others.length ? "XP from all of them is added to yours." : "None yet: set up sync there with the same passphrase.",
          others.length ? h("ul", { class: "dlist" }, ...others.map(([n, d]) => h("li", {}, h("b", { text: n }), h("small", { text: `${d.xp} XP · last seen ${syncWhen(d.updated)}` }))) ) : null),
        field("Actions", "Sync runs by itself: pushes shortly after a change, pulls every five minutes.", h("div", { class: "pwrow" },
          h("button", { type: "button", class: "btn primary", onclick: async () => { try { await OWNER.post("/api/sync/now"); toast("Synced."); render(); } catch (e) { toast("Sync failed: " + e.message); } } }, "Sync now"),
          h("button", { type: "button", class: "btn", onclick: async () => { if (!confirm("Switch sync off on this computer? The copy stays where it is.")) return;
            try { await withStepUp(() => OWNER.post("/api/sync/off")); toast("Sync is off."); render(); } catch (e) { toast("Not changed: " + e.message); } } }, "Disconnect"))));
      return;
    }
    let kind = "folder";
    const path = h("input", { type: "text", placeholder: "/home/you/Dropbox/Lunete", spellcheck: "false", "aria-label": "Folder" });
    const token = h("input", { type: "password", autocomplete: "off", placeholder: "GitHub token with the gist scope", "aria-label": "GitHub token" });
    const gist = h("input", { type: "text", placeholder: "Gist id (empty: create a new private gist)", spellcheck: "false", "aria-label": "Gist id" });
    const pass = h("input", { type: "password", autocomplete: "new-password", placeholder: "Passphrase (8+ characters; the same on every computer)", "aria-label": "Passphrase" });
    const device = h("input", { type: "text", value: st.default_device || "", placeholder: "This computer's name", "aria-label": "Device name" });
    const whereRow = h("div", { class: "fields" });
    const paintWhere = () => fill(whereRow, kind === "folder"
      ? field("Folder", "A folder another program keeps in sync for you. The copy is one file, hlidskjalv-sync.json.", path)
      : [field("GitHub token", "A fine-grained personal access token with Gists: read and write. Kept in ~/.lunete/sync.json, never synced.", token),
         field("Gist", null, gist)]);
    paintWhere();
    const connect = h("button", { type: "button", class: "btn primary", onclick: async () => {
      try {
        await withStepUp(() => OWNER.post("/api/sync/setup", { kind, passphrase: pass.value, device: device.value.trim(),
          path: path.value.trim(), token: token.value.trim(), gist_id: gist.value.trim() }));
        toast("Sync is on."); render();
      } catch (e) { toast("Not connected: " + e.message); }
    } }, "Connect");
    fill(box, intro,
      field("Carrier", null, segCtl([["folder", "Folder"], ["gist", "GitHub Gist"]], kind, v => { kind = v; paintWhere(); })),
      whereRow,
      field("Passphrase", "Joining an existing copy needs the passphrase it was made with. Nobody can recover it: without it the copy is unreadable, and you start afresh.", pass),
      field("This computer", "The name other computers will see.", device),
      field("", null, connect));
  }).catch(() => fill(box, h("p", { class: "risk caution", text: "Couldn't read the sync status." })));
  return [box];
}
function dataPane() {
  const file = h("input", { type: "file", accept: "application/json", hidden: true, onchange: async e => {
    const f = e.target.files[0]; if (!f) return;
    try { const data = JSON.parse(await f.text()); delete data.version; await savePrefs(data); toast("Settings imported."); }
    catch (err) { toast("Couldn't import: " + err.message); }
  } });
  return [
    field("Setup", "Walk through the first-start questions again.", h("button", { type: "button", class: "btn", onclick: () => { document.querySelector(".modal-back")?.remove(); openSetup(); } }, "Run setup again")),
    field("Export", "Download your settings as a file.", h("button", { type: "button", class: "btn", onclick: () => {
      const a = h("a", { href: URL.createObjectURL(new Blob([JSON.stringify(PREFS, null, 2)], { type: "application/json" })), download: "lunete-settings.json" }); a.click(); } }, "Export")),
    field("Import", "Load a settings file; it's checked before anything changes.", h("div", {}, file, h("button", { type: "button", class: "btn", onclick: () => file.click() }, "Import…"))),
    field("Reset", "Back to the defaults (the setup will show again).", h("button", { type: "button", class: "btn", onclick: async () => {
      if (!confirm("Reset every setting to its default?")) return;
      try {
        if (mode === "demo") { store.set("demoPrefs", {}); PREFS = clone(DEFAULT_PREFS); applyPrefs(); }
        else { const r = await OWNER.post("/api/settings", { reset: true }); PREFS = deepMerge(DEFAULT_PREFS, r.settings); applyPrefs(); }
        toast("Reset to defaults.");
      } catch (e) { toast("Couldn't reset: " + e.message); }
    } }, "Reset to defaults")),
  ];
}

/* =========================================================== alerts */
const SEV = { critical: { n: 3, label: "Critical" }, high: { n: 2, label: "High" }, medium: { n: 1, label: "Medium" }, info: { n: 0, label: "Info" } };
const ALERT_SOURCES = {
  ai_commands: { label: "Commands the AI ran", tip: "Risky shell commands an AI agent (Claude Code) ran in this project." },
  refused_access: { label: "Refused access", tip: "Requests Lunete or Trioditis turned away: other websites, wrong keys, other host names." },
  persistence: { label: "Persistence changes", tip: "Something set itself up to run later: login items, scheduled jobs, shell startup files, SSH keys, Git hooks." },
  system_log: { label: "sudo and logins", tip: "Administrator commands and logins, from the system journal." },
  cost: { label: "Spend and limits", tip: "A spending cap 75% used or reached, or a provider rate limit used up." },
};
const AL = { list: new Map(), acks: new Set(), syslog: null, filter: { q: "", source: "", min: "info" } };
ICONS.alert = ICONS["v-alerts"];
const RISK_SEV = { danger: "high", caution: "medium" };
/* A risky command run by an AI agent becomes an alert; the command itself stays in the activity log.
   With a server the alert comes from it (lunete/risks.py, same table); the page makes its own only in demo mode. */
function alertFromCommand(ev) {
  if (mode !== "demo" || ev.type !== "command" || ev.actor !== "ai") return null;
  const risks = explainCommand(ev.cmd).risks;
  if (!risks.length) return null;
  const worst = risks.some(r => r.level === "danger") ? "danger" : "caution";
  return { uid: `cmd-${ev.ts}-${ev.cmd.length}`, type: "alert", severity: RISK_SEV[worst], source: "ai_commands", ts: ev.ts,
    title: `${ev.agent || "An AI agent"} ran a risky command`, detail: `${ev.cmd}\n${risks.map(r => "• " + r.text).join("\n")}`,
    expected: false, ev, data: { cwd: ev.cwd, why: ev.why } };
}
function addAlert(a, live) {
  if (!a || AL.list.has(a.uid)) return;
  AL.list.set(a.uid, a);  // kept even when its source is off, so switching it back on shows it
  if (live && PREFS.alerts[a.source] !== false && !a.expected && SEV[a.severity].n >= SEV[PREFS.alerts.toast_min].n) notifyAlert(a);
  paintAlertBadge();
  if (currentTab === "alerts") renderAlerts();
}
function alertEvent(ev, live) {
  addAlert(ev.type === "alert" ? { ...ev, uid: ev.uid || `ev-${ev.id}-${ev.ts}` } : alertFromCommand(ev), live);
  if (live && ev.type === "alert" && ev.source === "sync" && ev.data && ev.data.reload) loadPrefs();  // settings from another computer
}
async function loadAlerts() {
  if (mode === "demo") { AL.acks = new Set(store.get("demoAcks", [])); return; }
  try {
    const r = await (await fetch("/api/alerts", { cache: "no-store" })).json();
    AL.acks = new Set(r.acks || []); AL.syslog = r.system_log;
    for (const a of r.alerts || []) addAlert(a, false);
  } catch {}
  paintAlertBadge();
}
const unread = () => [...AL.list.values()].filter(a => PREFS.alerts[a.source] !== false && !a.expected && !AL.acks.has(a.uid));
function paintAlertBadge() {
  const b = $("#alerts-n"); if (!b) return;
  const n = unread().length; b.hidden = !n; b.textContent = n > 99 ? "99+" : String(n);
  const worst = unread().reduce((m, a) => Math.max(m, SEV[a.severity].n), -1);
  b.style.background = worst >= 0 ? `var(--sev-${Object.keys(SEV).find(k => SEV[k].n === worst)})` : "";
}
async function ackAlerts(uids) {
  uids.forEach(u => AL.acks.add(u)); paintAlertBadge(); renderAlerts(); if (currentTab === "details") renderDetails();
  if (mode === "demo") return store.set("demoAcks", [...AL.acks]);
  try { await OWNER.post("/api/alerts/ack", { ids: uids }); } catch (e) { toast("Not saved: " + e.message); }
}
let audioCtx = null;
function notifyAlert(a) {
  toast(`${SEV[a.severity].label}: ${a.title}`);
  if (PREFS.alerts.notify && "Notification" in window && Notification.permission === "granted") {
    try { new Notification(`Lunete · ${SEV[a.severity].label}`, { body: a.title, tag: a.uid }); } catch {}
  }
  if (PREFS.alerts.sound) {
    try {
      audioCtx = audioCtx || new AudioContext();
      const o = audioCtx.createOscillator(), g = audioCtx.createGain();
      o.frequency.value = a.severity === "critical" ? 880 : a.severity === "high" ? 660 : 520;
      g.gain.setValueAtTime(0.08, audioCtx.currentTime); g.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.35);
      o.connect(g).connect(audioCtx.destination); o.start(); o.stop(audioCtx.currentTime + 0.36);
    } catch {}
  }
}
function alertCard(a, compact) {
  const seen = AL.acks.has(a.uid);
  const first = String(a.detail || "").split("\n")[0];
  const el = h("article", { class: `alert sev-${a.severity}${seen ? " seen" : ""}${a.expected ? " expected" : ""}`, style: `--c: var(--sev-${a.severity})` },
    h("div", { class: "sev", text: SEV[a.severity].label }),
    h("div", { style: "min-width:0" },
      h("div", { class: "t", text: a.title }),
      compact ? null : h("div", { class: "s", text: first }),
      h("div", { class: "meta" },
        h("span", { class: "chip", tip: { title: ALERT_SOURCES[a.source]?.label || a.source, body: ALERT_SOURCES[a.source]?.tip || "" } }, ALERT_SOURCES[a.source]?.label || a.source),
        a.expected ? h("span", { class: "chip ok", tip: { title: "Expected", body: "Lunete made this change itself (for example its own login item)." } }, "expected") : null,
        seen ? h("span", { class: "chip no" }, "seen") : null,
        h("time", { "data-ts": a.ts, text: ago(a.ts) }))),
    seen ? null : h("button", { type: "button", class: "btn small", onclick: e => { e.stopPropagation(); ackAlerts([a.uid]); } }, "Mark seen"));
  return pickable(el, () => ({ kind: "event", ev: a, src: "live" }));
}
function renderAlerts() {
  const slot = $("#alerts-slot"); if (!slot) return;
  const P = PREFS.alerts, f = AL.filter;
  const all = [...AL.list.values()].filter(a => PREFS.alerts[a.source] !== false);
  const shown = all.filter(a => (!f.source || a.source === f.source) && SEV[a.severity].n >= SEV[f.min].n
    && (!f.q || `${a.title} ${a.detail}`.toLowerCase().includes(f.q.toLowerCase())))
    .sort((x, y) => (SEV[y.severity].n - SEV[x.severity].n) * (P.view === "timeline" ? 0 : 1) || y.ts - x.ts);
  const q = h("input", { type: "search", placeholder: "Search alerts…", value: f.q, "aria-label": "Search alerts", oninput: debounce(e => { f.q = e.target.value; renderAlerts(); }, 200) });
  const src = h("select", { "aria-label": "Source", onchange: e => { f.source = e.target.value; renderAlerts(); } },
    h("option", { value: "", text: "All sources" }), ...Object.entries(ALERT_SOURCES).map(([k, s]) => h("option", { value: k, text: s.label, selected: f.source === k })));
  const min = h("select", { "aria-label": "Lowest severity", onchange: e => { f.min = e.target.value; renderAlerts(); } },
    ...Object.keys(SEV).reverse().map(k => h("option", { value: k, text: k === "info" ? "Every severity" : `${SEV[k].label} and up`, selected: f.min === k })));
  const views = segCtl([["grouped", "Grouped"], ["timeline", "Timeline"], ["compact", "Compact"]], P.view, v => savePrefs({ alerts: { view: v } }).then(renderAlerts, e => toast(e.message)));
  const unreadNow = shown.filter(a => !a.expected && !AL.acks.has(a.uid));
  const bar = h("div", { class: "filter alerts-bar" }, q, src, min, views,
    unreadNow.length ? h("button", { type: "button", class: "btn", onclick: () => ackAlerts(unreadNow.map(a => a.uid)) }, `Mark ${unreadNow.length} seen`) : null);
  const sources = h("div", { class: "sources" }, ...Object.entries(ALERT_SOURCES).map(([k, s]) => {
    const on = PREFS.alerts[k] !== false, sys = k === "system_log" && AL.syslog && !AL.syslog.available;
    return h("span", { class: "chip " + (on && !sys ? "ok" : "no"), tip: { title: s.label, body: s.tip, warn: sys ? "Unavailable here: " + AL.syslog.why : on ? null : "Off: switch it on in Settings → Watching → Alerts." } }, (on && !sys ? "● " : "○ ") + s.label);
  }));
  let body;
  if (!shown.length) body = h("div", { class: "panel empty" }, all.length ? "Nothing matches these filters." : "No alerts. When something you didn't do happens (a new login item, a refused request, a risky command an AI ran) it shows up here.");
  else if (P.view === "grouped") body = h("div", { class: "alert-groups" }, ...Object.keys(SEV).map(k => {
    const items = shown.filter(a => a.severity === k); if (!items.length) return null;
    return h("section", { class: "alert-group" }, h("div", { class: "eyebrow", style: `color: var(--sev-${k})`, text: `${SEV[k].label} · ${items.length}` }), ...items.map(a => alertCard(a)));
  }));
  else body = h("div", { class: "alert-list" + (P.view === "compact" ? " compact" : "") }, ...shown.map(a => alertCard(a, P.view === "compact")));
  fill(slot, sources, bar, body);
}
VIEWS.alerts = { label: "Alerts", tip: "Things you didn't do yourself: login items, refused requests, risky AI commands, sudo and logins.", onShow: renderAlerts };

function alertsSection(draft, set) {
  const out = Object.entries(ALERT_SOURCES).map(([k, s]) => field(s.label, s.tip + (k === "system_log" && AL.syslog && !AL.syslog.available ? ` Unavailable here: ${AL.syslog.why}.` : ""),
    toggleCtl(draft.alerts[k], v => set("alerts." + k, v), "On")));
  out.push(
    field("Default view", "Grouped by severity is the recommended start.", segCtl([["grouped", "Grouped"], ["timeline", "Timeline"], ["compact", "Compact"]], draft.alerts.view, v => set("alerts.view", v))),
    field("Pop-up from", "New alerts at or above this show a message.", segCtl(Object.keys(SEV).map(k => [k, SEV[k].label]), draft.alerts.toast_min, v => set("alerts.toast_min", v))),
    field("Browser notifications", "Also when this tab isn't in front. Your browser asks once.", toggleCtl(draft.alerts.notify, async v => {
      if (v && "Notification" in window && Notification.permission === "default") await Notification.requestPermission();
      set("alerts.notify", v);
    }, "On")),
    field("Sound", "A short tone for pop-up alerts.", toggleCtl(draft.alerts.sound, v => set("alerts.sound", v), "On")),
    ...Object.keys(SEV).map(k => field(`${SEV[k].label} colour`, null, colorCtl(draft.alerts.colors[k], getComputedStyle(document.documentElement).getPropertyValue(`--sev-${k}`).trim().startsWith("#") ? getComputedStyle(document.documentElement).getPropertyValue(`--sev-${k}`).trim() : "#888888", (v, e) => set(`alerts.colors.${k}`, v, !isDrag(e))))));
  return out;
}

/* =========================================================== boot */
if (store.get("hint-x", false)) $("#hint").hidden = true;
$("#hint-x").addEventListener("click", () => { $("#hint").hidden = true; store.set("hint-x", true); });
decode();
applyPrefs();  // last-known settings first, so the page doesn't flash
const startTab = (/^#(live|replay|learn|study|details|terminal|alerts|nodes)(\/[a-z]+)?$/.exec(location.hash) || [])[1] || null;
boot().then(async () => {
  await loadPrefs(); await loadAlerts();
  showTab(startTab || PREFS.layout.default_view);
  if (!PREFS.setup_done) openSetup();
  else if (typeof startTourOnce === "function") startTourOnce();
});
