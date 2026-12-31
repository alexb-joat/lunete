// SPDX-License-Identifier: FSL-1.1-ALv2
// SPDX-FileCopyrightText: 2026 Alex Bubnov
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
/* This browser's own settings, as lunete.* keys. Lunete 0.5 and older kept them as arcade.* keys: on the
   first start after the upgrade each of those is copied once, unless a lunete.* twin already exists, so
   the pairing session, the look and the open tab carry over. The old keys stay for one release, so going
   back to 0.5 finds its settings where it left them. (first-paint.js, which runs before this, reads the
   look under either name.) */
const STORE = "lunete.", STORE_MOVED = STORE + "moved-from-arcade";
(function copyOldSettings() {
  try {
    if (localStorage.getItem(STORE_MOVED)) return;
    const old = "arcade.";  // the only place in app.js the old prefix is named
    for (const k of Object.keys(localStorage)) {
      if (k.startsWith(old) && localStorage.getItem(STORE + k.slice(old.length)) == null)
        localStorage.setItem(STORE + k.slice(old.length), localStorage.getItem(k));
    }
    localStorage.setItem(STORE_MOVED, "1");
  } catch {}  // storage off (private mode, a policy): nothing to carry over
})();
const store = {
  get(k, d) { try { const v = localStorage.getItem(STORE + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(STORE + k, JSON.stringify(v)); } catch {} },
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
  "license": ["docs", "LIC", "License", "Says what others are allowed to do with your code."],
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
  ".env": ["secret", "", "Secret settings", "Holds API keys and passwords. Never share it, never paste it into a chat, never commit it."],
  ".env.example": ["config", "EX", "Template for .env", "Shows which settings are needed, with no real secrets. Safe to share."],
  "config.yaml": ["config", "CF", "Settings file", "Plain-text settings the program reads when it starts."],
  "config.example.yaml": ["config", "CF", "Example settings", "A safe starting point to copy into your own config."],
  "security.md": ["docs", "SC", "Security policy", "How the project protects users and how to report problems privately."],
  "contributing.md": ["docs", "CT", "Guide for helpers", "How other people can propose changes."],
  "changelog.md": ["docs", "CL", "Change history", "What changed in each version."],
  "codeowners": ["config", "OW", "Reviewers list", "Who must approve changes to which files on GitHub."],
  "funding.yml": ["config", "SP", "Sponsor button", "Adds the Sponsor button to the GitHub page."],
  "__init__.py": ["code", "PY", "Package marker", "Turns a folder into a Python package that other files can import."],
  "__main__.py": ["code", "PY", "Start button", "Runs when you type python -m <package>."],
  "main.py": ["code", "PY", "Main program", "Usually where the program starts."],
  "app.py": ["code", "PY", "The app", "Usually the web app or server itself."],
  "index.html": ["web", "HTM", "Web page", "The page a browser shows first."],
};
const EXTS = {
  py: ["code", "PY", "Python code"], js: ["code", "JS", "JavaScript code"], mjs: ["code", "JS", "JavaScript code"],
  ts: ["code", "TS", "TypeScript code"], tsx: ["code", "TSX", "React component (TypeScript)"], jsx: ["code", "JSX", "React component"],
  go: ["code", "GO", "Go code"], rs: ["code", "RS", "Rust code"], java: ["code", "JV", "Java code"], cs: ["code", "C#", "C# code"],
  html: ["web", "HTM", "Web page"], css: ["web", "CSS", "Styles: colors, fonts and layout"],
  json: ["data", "JSON", "Data / settings (JSON)"], jsonl: ["data", "JSON", "Log of records, one per line"], csv: ["data", "CSV", "Table of data"],
  yaml: ["config", "YML", "Settings (YAML)"], yml: ["config", "YML", "Settings (YAML)"], toml: ["config", "TML", "Settings (TOML)"],
  ini: ["config", "INI", "Settings"], cfg: ["config", "CFG", "Settings"], lock: ["config", "LK", "Locked versions (generated)"],
  md: ["docs", "MD", "Notes (Markdown)"], txt: ["docs", "TXT", "Plain text"], rst: ["docs", "RST", "Docs"],
  sh: ["script", "SH", "Shell script (Linux/macOS)"], ps1: ["script", "PS", "PowerShell script (Windows)"], bat: ["script", "BAT", "Windows batch script"],
  ipynb: ["data", "NB", "Jupyter notebook"], sql: ["data", "SQL", "Database query"],
  png: ["asset", "IMG", "Image"], jpg: ["asset", "IMG", "Image"], jpeg: ["asset", "IMG", "Image"], gif: ["asset", "GIF", "Animation"],
  svg: ["asset", "SVG", "Vector image"], ico: ["asset", "ICO", "Icon"], pdf: ["asset", "PDF", "PDF document"],
  pem: ["secret", "", "Certificate or private key"], key: ["secret", "", "Private key"],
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
  else { kind = "other"; glyph = ext ? ext.slice(0, 3).toUpperCase() : ""; title = ext ? `.${ext} file` : "File"; what = ""; }
  if (kind === "code" && (/(^|\/)tests?\//.test(path) || /(?:^test_|_test\.|\.test\.|\.spec\.)/.test(lower))) {
    kind = "test"; title = "Test"; what = "An automatic check. It runs your code and complains if something broke.";
  }
  if (SENSITIVE.test(name)) { kind = "secret"; glyph = ""; what = what || "Probably holds a password or key. Keep it out of Git, chats and screenshots."; }
  if (kind === "code" && !what) what = "Instructions the computer runs.";
  if (kind === "config" && !what) what = "Settings: change behavior without changing code.";
  if (kind === "docs" && !what) what = "Written for people, not computers.";
  // A glyph is letters (PY, JSON); a secret file shows the lock and a file with no extension the page instead.
  return { kind, glyph, icon: kind === "secret" ? "lock" : glyph ? null : "file", title, what };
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
/* A force push overwrites what GitHub has, so its sentence says so: "uploads your save points" alone left that out. */
const FORCE_PUSH = "Replaces what is on GitHub with your copy. Save points that were only there can be lost.";
const FORCE_FLAG = /^(--force(-with-lease)?(=.*)?|-[A-Za-z]*f[A-Za-z]*|\+\S+)$/;
/* {branch} of the first force push in a command ("" when it names none), or null. */
function forcePush(cmd) {
  const toks = tokenize(asTheShellReadsIt(cmd), true);
  for (let i = 0; i + 1 < toks.length; i++) {
    if (!/(^|[\\/])git(\.exe)?$/.test(toks[i].t) || toks[i + 1].t !== "push") continue;
    const rest = [];
    for (let j = i + 2; j < toks.length && !toks[j].op; j++) rest.push(toks[j].t);
    if (!rest.some(t => FORCE_FLAG.test(t))) continue;
    const ref = rest.filter(t => !t.startsWith("-"))[1] || "";
    const branch = ref.replace(/^\+/, "").split(":").pop();
    return { branch: branch === "HEAD" ? "" : branch };
  }
  return null;
}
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
  [/\brm\b(?:(?=.*\s(?:-[^\Wr]*r\w*|--recursive)(?:\s|$))(?=.*\s(?:-[^\Wf]*f\w*|--force)(?:\s|$))|(?=(?:[^;&|\n\"'\\>]|\"[^\"]*\"|'[^']*'|\\[^\n]|>(?!&)|>&|&>)*\s(?:-[^\Wr]*r\w*|--recursive)(?:[\s;&|)`]|$))(?=(?:[^;&|\n\"'\\>]|\"[^\"]*\"|'[^']*'|\\[^\n]|>(?!&)|>&|&>)*\s(?:-[^\Wf]*f\w*|--force)(?:[\s;&|)`]|$)))/i, "danger", "Deletes files and folders for good. There's no recycle bin."],
  [/remove-item\b.*-recurse/i, "danger", "Deletes a folder and everything in it."],
  [/\b(rd|rmdir)(\s+\/s|\b[^;&|\n]*\s(\/{1,2}\w)*\/{1,2}s\b(?!\/\w{2}))/i, "danger", "Deletes a folder and everything in it."],
  [/\bsudo\b/, "danger", "Runs as administrator: it can change anything on the computer. Only approve it if you know why it's needed."],
  [/\b(curl|wget|iwr|invoke-webrequest)\b[^|]*\|&?\s*(sudo\s+(-\S+\s+)*)?(([a-z_][a-z0-9_]*=(\"[^\"]*\"|'[^']*'|\\[^\n|]|[^\s\"'\\|])*\s+)*(\S*\/)?env\s+(-\S+\s+)*)?([a-z_][a-z0-9_]*=(\"[^\"]*\"|'[^']*'|\\[^\n|]|[^\s\"'\\|])*\s+)*(\S*\/)?((ba|z|da|k|mk|a)?sh|fish)\b|\b((ba|z|da|k|mk|a)?sh|fish|source)\s+(-\S+\s+)*[\"']?[<$]\(\s*(curl|wget|iwr|invoke-webrequest)\b|\|\s*iex\b/i, "danger", "Downloads a script and runs it straight away, unseen."],
  [/\bgit\s+push\b[^;&|\n]*\s(--force\b|-\w*f|\+\S)/, "danger", "Overwrites history on GitHub. Other people's work can be lost."],
  [/\bgit\s+reset\b[^;&|\n]*\s--hard\b/, "danger", "Throws away every unsaved change."],
  [/\bgit\s+clean\b[^;&|\n]*\s(-\w*f|--force\b)/, "danger", "Deletes files Git isn't tracking, which may include your work."],
  [/\bchmod\s+(-\S+\s+)*([0-7]?[0-7]{2}[2367]|(\S*,)?[ug]*[ao][ugoa]*[+=][rxXst]*w[rwxXst]*)\b/, "danger", "Lets every user on the computer change these files."],
  [/--privileged\b/, "danger", "Gives a container full control of your computer."],
  [/^(?=[\s\S]*?\b(?:psql|mysql|mariadb|sqlite3|mongosh|mongo|cqlsh|clickhouse-client|sqlcmd)\b(?![-.\/]))(?=[\s\S]*?(?:\bdrop\s+(?:table|database|schema|keyspace|view|materialized\s+view)\b|\btruncate\s+(?!-)[\w.]|\bdelete\s+from\b|\bupdate\s+[\w.]+\s+set\b|\.(?:dropDatabase|dropCollection|drop|deleteMany|remove)\s*\())/i, "danger", "Deletes or rewrites data in a database. Lunete can't tell a test database from the real one."],
  [/(?:^|[;&|(\n`{]|\b(?:do|then|else|exec|xargs|nohup|time|sudo|env|npx|bunx|run|yarn|pnpm)[ \t]|[ \t](?:-c|--)[ \t]|\btimeout[ \t]+[^\s;&|]{1,40}[ \t]|\bssh[ \t]+(?:-[^\s;&|]{1,100}[ \t]+){0,8}[^\s;&|-][^\s;&|]{0,200}[ \t])[ \t]*(?:\w+=[^\s;&|]{0,200}[ \t]+){0,8}(?:[\w.~-]*\/)*(?:dropdb\b|mysqladmin\b[^;&|\n]*[ \t]drop\b|redis-cli\b[^;&|\n]*[ \t](?:flushall|flushdb)\b)/i, "danger", "Deletes or rewrites data in a database. Lunete can't tell a test database from the real one."],
  [/(?:^|[;&|(\n`{]|\b(?:do|then|else|exec|xargs|nohup|time|sudo|env|npx|bunx|run|yarn|pnpm)[ \t]|[ \t](?:-c|--)[ \t]|\btimeout[ \t]+[^\s;&|]{1,40}[ \t]|\bssh[ \t]+(?:-[^\s;&|]{1,100}[ \t]+){0,8}[^\s;&|-][^\s;&|]{0,200}[ \t])[ \t]*(?:\w+=[^\s;&|]{0,200}[ \t]+){0,8}(?:[\w.~-]*\/)*(?:(?:php|sail)[ \t]+(?:[\w.~-]*\/)*)?artisan[ \t]+(?:migrate:(?:fresh|reset)|db:wipe)\b/i, "danger", "Deletes or rewrites data in a database. Lunete can't tell a test database from the real one."],
  [/(?:^|[;&|(\n`{]|\b(?:do|then|else|exec|xargs|nohup|time|sudo|env|npx|bunx|run|yarn|pnpm)[ \t]|[ \t](?:-c|--)[ \t]|\btimeout[ \t]+[^\s;&|]{1,40}[ \t]|\bssh[ \t]+(?:-[^\s;&|]{1,100}[ \t]+){0,8}[^\s;&|-][^\s;&|]{0,200}[ \t])[ \t]*(?:\w+=[^\s;&|]{0,200}[ \t]+){0,8}(?:[\w.~-]*\/)*(?:rails|rake)\b[^;&|\n]*[ \t]db:(?:drop|reset|purge)\b/, "danger", "Deletes or rewrites data in a database. Lunete can't tell a test database from the real one."],
  [/(?:^|[;&|(\n`{]|\b(?:do|then|else|exec|xargs|nohup|time|sudo|env|npx|bunx|run|yarn|pnpm)[ \t]|[ \t](?:-c|--)[ \t]|\btimeout[ \t]+[^\s;&|]{1,40}[ \t]|\bssh[ \t]+(?:-[^\s;&|]{1,100}[ \t]+){0,8}[^\s;&|-][^\s;&|]{0,200}[ \t])[ \t]*(?:\w+=[^\s;&|]{0,200}[ \t]+){0,8}(?:[\w.~-]*\/)*(?:(?:python[\d.]*|poetry|uv)[ \t]+(?:[\w.~-]*\/)*)?(?:manage\.py|django-admin)[ \t]+(?:flush|reset_db)\b/, "danger", "Deletes or rewrites data in a database. Lunete can't tell a test database from the real one."],
  [/(?:^|[;&|(\n`{]|\b(?:do|then|else|exec|xargs|nohup|time|sudo|env|npx|bunx|run|yarn|pnpm)[ \t]|[ \t](?:-c|--)[ \t]|\btimeout[ \t]+[^\s;&|]{1,40}[ \t]|\bssh[ \t]+(?:-[^\s;&|]{1,100}[ \t]+){0,8}[^\s;&|-][^\s;&|]{0,200}[ \t])[ \t]*(?:\w+=[^\s;&|]{0,200}[ \t]+){0,8}(?:[\w.~-]*\/)*(?:prisma\b(?:[^;&|\n]*[ \t]migrate[ \t]+reset\b|(?=[^;&|\n]*[ \t]db[ \t]+push\b)(?=[^;&|\n]*--(?:force-reset|accept-data-loss)))|drizzle-kit[ \t]+push\b[^;&|\n]*--force|(?:sequelize|sequelize-cli|typeorm)\b[^;&|\n]*[ \t](?:db:drop|schema:drop)\b|supabase\b[^;&|\n]*[ \t]db[ \t]+reset\b|flyway\b[^;&|\n]*[ \t]clean\b|liquibase\b[^;&|\n]*[ \t]drop-?all\b|alembic\b[^;&|\n]*[ \t]downgrade[ \t]+base\b)/i, "danger", "Deletes or rewrites data in a database. Lunete can't tell a test database from the real one."],
  [/(?:^|[;&|(\n`{]|\b(?:do|then|else|exec|xargs|nohup|time|sudo|env|npx|bunx|run|yarn|pnpm)[ \t]|[ \t](?:-c|--)[ \t]|\btimeout[ \t]+[^\s;&|]{1,40}[ \t]|\bssh[ \t]+(?:-[^\s;&|]{1,100}[ \t]+){0,8}[^\s;&|-][^\s;&|]{0,200}[ \t])[ \t]*(?:\w+=[^\s;&|]{0,200}[ \t]+){0,8}(?:[\w.~-]*\/)*(?:terraform|tofu|terragrunt)\b(?:[ \t]+-[^\s=;&|]{1,100}(?:(?:=|[ \t]+)[^-\s=;&|][^\s;&|]{0,200})?){0,12}(?:[ \t]+run-all|[ \t]+run)?[ \t]+(?:destroy\b|apply\b[^;&|\n]*[ \t]--?(?:destroy|auto-approve)\b|state[ \t]+rm\b|workspace[ \t]+delete\b)/, "danger", "Destroys or changes real infrastructure without asking again."],
  [/(?:^|[;&|(\n`{]|\b(?:do|then|else|exec|xargs|nohup|time|sudo|env|npx|bunx|run|yarn|pnpm)[ \t]|[ \t](?:-c|--)[ \t]|\btimeout[ \t]+[^\s;&|]{1,40}[ \t]|\bssh[ \t]+(?:-[^\s;&|]{1,100}[ \t]+){0,8}[^\s;&|-][^\s;&|]{0,200}[ \t])[ \t]*(?:\w+=[^\s;&|]{0,200}[ \t]+){0,8}(?:[\w.~-]*\/)*(?:pulumi\b(?:[ \t]+-[^\s=;&|]{1,100}(?:(?:=|[ \t]+)[^-\s=;&|][^\s;&|]{0,200})?){0,12}[ \t]+(?:destroy|stack[ \t]+rm)\b|(?:cdk|cdktf|vagrant)\b(?:[ \t]+-[^\s=;&|]{1,100}(?:(?:=|[ \t]+)[^-\s=;&|][^\s;&|]{0,200})?){0,12}[ \t]+destroy\b|(?:serverless|sls)[ \t]+remove\b|nomad[ \t]+job[ \t]+stop\b[^;&|\n]*[ \t]-purge\b|ansible(?:-playbook)?\b[^;&|\n]*[ \t]state=absent\b)/, "danger", "Destroys or changes real infrastructure without asking again."],
  [/(?:^|[;&|(\n`{]|\b(?:do|then|else|exec|xargs|nohup|time|sudo|env|npx|bunx|run|yarn|pnpm)[ \t]|[ \t](?:-c|--)[ \t]|\btimeout[ \t]+[^\s;&|]{1,40}[ \t]|\bssh[ \t]+(?:-[^\s;&|]{1,100}[ \t]+){0,8}[^\s;&|-][^\s;&|]{0,200}[ \t])[ \t]*(?:\w+=[^\s;&|]{0,200}[ \t]+){0,8}(?:[\w.~-]*\/)*aws\b(?:[ \t]+-[^\s=;&|]{1,100}(?:(?:=|[ \t]+)[^-\s=;&|][^\s;&|]{0,200})?){0,12}[ \t]+(?:s3[ \t]+(?:rm\b|rb\b|sync\b[^;&|\n]*[ \t]--delete\b)|[\w-]+[ \t]+(?:delete|terminate)(?:-[\w-]+)?(?![\w-]))/, "danger", "Deletes or destroys something outside this computer, such as a server, a bucket or a project."],
  [/(?:^|[;&|(\n`{]|\b(?:do|then|else|exec|xargs|nohup|time|sudo|env|npx|bunx|run|yarn|pnpm)[ \t]|[ \t](?:-c|--)[ \t]|\btimeout[ \t]+[^\s;&|]{1,40}[ \t]|\bssh[ \t]+(?:-[^\s;&|]{1,100}[ \t]+){0,8}[^\s;&|-][^\s;&|]{0,200}[ \t])[ \t]*(?:\w+=[^\s;&|]{0,200}[ \t]+){0,8}(?:[\w.~-]*\/)*(?:gcloud|gsutil|az|fly|flyctl|doctl|vercel|railway|wrangler|firebase|supabase)\b(?:[ \t]+[^\s;&|]+){0,7}?(?:[ \t]+|:)(?:delete|destroy|remove|rm|rb|purge)(?![\w=.\/-])/, "danger", "Deletes or destroys something outside this computer, such as a server, a bucket or a project."],
  [/(?:^|[;&|(\n`{]|\b(?:do|then|else|exec|xargs|nohup|time|sudo|env|npx|bunx|run|yarn|pnpm)[ \t]|[ \t](?:-c|--)[ \t]|\btimeout[ \t]+[^\s;&|]{1,40}[ \t]|\bssh[ \t]+(?:-[^\s;&|]{1,100}[ \t]+){0,8}[^\s;&|-][^\s;&|]{0,200}[ \t])[ \t]*(?:\w+=[^\s;&|]{0,200}[ \t]+){0,8}(?:[\w.~-]*\/)*(?:heroku\b(?:[ \t]+[^\s;&|]+){0,3}?(?:[ \t]+|:)(?:reset|destroy|delete)(?![\w=.\/-])|firebase\b[^;&|\n]*:disable\b|gh[ \t]+(?:repo|release|secret|variable|ssh-key|gist|project)[ \t]+delete\b)/, "danger", "Deletes or destroys something outside this computer, such as a server, a bucket or a project."],
  [/(?:^|[;&|(\n`{]|\b(?:do|then|else|exec|xargs|nohup|time|sudo|env|npx|bunx|run|yarn|pnpm)[ \t]|[ \t](?:-c|--)[ \t]|\btimeout[ \t]+[^\s;&|]{1,40}[ \t]|\bssh[ \t]+(?:-[^\s;&|]{1,100}[ \t]+){0,8}[^\s;&|-][^\s;&|]{0,200}[ \t])[ \t]*(?:\w+=[^\s;&|]{0,200}[ \t]+){0,8}(?:[\w.~-]*\/)*(?:kubectl|oc)\b(?:[ \t]+-[^\s=;&|]{1,100}(?:(?:=|[ \t]+)[^-\s=;&|][^\s;&|]{0,200})?){0,12}[ \t]+(?:delete(?![\w-])(?![ \t]+(?:pods?|po)(?![\w-])(?![^;&|\n]*--all))|drain\b)/, "danger", "Deletes or destroys something outside this computer, such as a server, a bucket or a project."],
  [/(?:^|[;&|(\n`{]|\b(?:do|then|else|exec|xargs|nohup|time|sudo|env|npx|bunx|run|yarn|pnpm)[ \t]|[ \t](?:-c|--)[ \t]|\btimeout[ \t]+[^\s;&|]{1,40}[ \t]|\bssh[ \t]+(?:-[^\s;&|]{1,100}[ \t]+){0,8}[^\s;&|-][^\s;&|]{0,200}[ \t])[ \t]*(?:\w+=[^\s;&|]{0,200}[ \t]+){0,8}(?:[\w.~-]*\/)*helm\b(?:[ \t]+-[^\s=;&|]{1,100}(?:(?:=|[ \t]+)[^-\s=;&|][^\s;&|]{0,200})?){0,12}[ \t]+(?:uninstall|delete)\b/, "danger", "Deletes or destroys something outside this computer, such as a server, a bucket or a project."],
  [/\b(?:curl|gh[ \t]+api|wget)\b[^;|\n]*[ \t](?:-X|--request|--method)[ \t=]*DELETE\b/i, "danger", "Deletes or destroys something outside this computer, such as a server, a bucket or a project."],
  [/^(?=[\s\S]*?\b(?:curl|gh[ \t]+api)\b)(?=[\s\S]*?\bmutation\b[\s\S]{0,200}?(?:delete|destroy)\w{0,40}\s*\()/i, "danger", "Deletes or destroys something outside this computer, such as a server, a bucket or a project."],
  [/(?:^|[;&|(\n`{]|\b(?:do|then|else|exec|xargs|nohup|time|sudo|env|npx|bunx|run|yarn|pnpm)[ \t]|[ \t](?:-c|--)[ \t]|\btimeout[ \t]+[^\s;&|]{1,40}[ \t]|\bssh[ \t]+(?:-[^\s;&|]{1,100}[ \t]+){0,8}[^\s;&|-][^\s;&|]{0,200}[ \t])[ \t]*(?:\w+=[^\s;&|]{0,200}[ \t]+){0,8}(?:[\w.~-]*\/)*(?:docker(?:-compose|[ \t]+compose)\b(?=([^;&|\n]*?[ \t]down\b))\1[^;&|\n]*[ \t](?:-v|--volumes)\b|docker\b(?=[^;&|\n]*[ \t]system[ \t]+prune\b)(?=[^;&|\n]*[ \t]--volumes\b)|docker\b[^;&|\n]*[ \t]volume[ \t]+(?:rm|prune)\b)/, "danger", "Deletes Docker volumes: the data in them, such as a database, is gone."],
  [/\bgit\s+restore\b(?!(?![^;&|\n]*[ \t](?:--worktree|-W)\b)[^;&|\n]*[ \t](?:--staged|-S)\b)/, "danger", "Throws away work that isn't committed. Git can't bring it back."],
  [/\bgit\s+checkout\b[^;&|\n]*[ \t](?:--[ \t]+[^\s;&|]|\.\/?(?=$|[\s;&|)])|(?:-f|--force)(?![\w-]))/, "danger", "Throws away work that isn't committed. Git can't bring it back."],
  [/\bgit\s+(?:switch\b[^;&|\n]*[ \t](?:-f|--force|--discard-changes)(?![\w-])|stash[ \t]+(?:drop|clear)\b|worktree[ \t]+remove\b[^;&|\n]*[ \t](?:-f|--force)(?![\w-]))/, "danger", "Throws away work that isn't committed. Git can't bring it back."],
  [/\b(cat|type|get-content|more|less|echo)\b.*\.env\b(?!\.example)/i, "caution", "Prints secret values on screen, where they can end up in logs or AI chats."],
  [/\bgit\s+add\s+(\.|-A|--all)(\s|$)/, "caution", "Adds everything. Check that .gitignore keeps .env and other secrets out."],
  [/\b(pip3?|npm)\s+(install|i)\s+(?!-r\b)(?!-e\b)[a-z]/i, "caution", "Installs from the internet. Check the name is spelled exactly right: look-alike packages exist."],
  [/\b(api[_-]?key|token|password|secret)\s*=/i, "caution", "Contains what looks like a secret. Keep keys in .env instead of typing them into commands."],
];
/* The shell takes quotes, backslashes and line continuations out of a word before it runs it, so `r''m -rf x` and
   `rm "-rf" x` are `rm -rf x`. The risk flag reads a command as written and again as the shell would see it, with the
   server's patterns (risks.py _as_the_shell_reads_it; a test keeps them the same). */
const SHELL_CONTINUED = /\\\r?\n/g;
const SHELL_DOLLAR_QUOTE = /\$(?=['\"])/g;  // $'..' and $".." are quotes too
const SHELL_ESCAPED = /\\([\s\S])/g;
// The options git takes before its subcommand; how a value is read is explained in risks.py
const SHELL_GIT_OPTIONS = /\bgit(?:[ \t]+(?:(?:-[Cc]|--shallow-file)[ \t]+(?:"[^"]*"|'[^']*'|\\[ \t](?![ \t-]|(?:add|clean|push|reset)\b)|\\(?!["'])|[^\s"'\\])+|--(?:git-dir|work-tree|namespace|config-env|attr-source)(?:=|[ \t]+)(?:"[^"]*"|'[^']*'|\\[ \t](?![ \t-]|(?:add|clean|push|reset)\b)|\\(?!["'])|[^\s"'\\])+|--exec-path=(?:"[^"]*"|'[^']*'|\\[ \t](?![ \t-]|(?:add|clean|push|reset)\b)|\\(?!["'])|[^\s"'\\])+|-[pP]|--(?:no-pager|paginate|bare|no-replace-objects|no-lazy-fetch|no-optional-locks|no-advice|(?:no-)?literal-pathspecs|(?:no)?glob-pathspecs|icase-pathspecs)))+(?=[ \t])/g;
const SHELL_COMMAND_INSIDE = /`[^`]*`|\$?\([^()]*\)/g;  // $(…) or backticks: part of one word, whatever spaces it holds
function commandsAsWords(cmd) {
  for (let turn = 0, before = null; turn < 5 && cmd !== before; turn++) {
    before = cmd; cmd = cmd.replace(SHELL_COMMAND_INSIDE, "_");
  }
  return cmd;
}
// Every step from the inside out, for a risky command that stands in brackets or backticks itself; explained in risks.py
const SHELL_BRACKETS_INSIDE = /\$?\([^()`]*\)/g;
const SHELL_BACKTICKS_INSIDE = /`[^`]*`/g;
const SHELL_BRACKETS_AROUND = /\$?\([^()]*\)/g;
function fromTheInsideOut(cmd) {
  const five = re => Array(5).fill(re);
  return [...five(SHELL_BRACKETS_INSIDE), SHELL_BACKTICKS_INSIDE, ...five(SHELL_BRACKETS_AROUND)].map(re => cmd = cmd.replace(re, "_"));
}
function asTheShellReadsIt(cmd) {
  cmd = cmd.replace(SHELL_CONTINUED, " ").replace(SHELL_DOLLAR_QUOTE, "").replace(SHELL_GIT_OPTIONS, "git");
  return cmd.replace(SHELL_ESCAPED, "$1").replace(/['"]/g, "").replace(SHELL_GIT_OPTIONS, "git");
}
function risksOf(cmd) {
  if (cmd.length > 20_000 && [...cmd].length > 20_000)  // risks.py MAX_CHECKED, in characters: JS counts an emoji as two
    return [{ level: "danger", text: "Too long for Lunete to check, so it is held. Read it before you approve it." }];
  const inner = new Set([cmd, commandsAsWords(cmd), ...fromTheInsideOut(cmd)]);
  const texts = [...new Set([cmd, ...[...inner].map(asTheShellReadsIt)])];
  return RISKS.filter(([re]) => texts.some(t => re.test(t))).map(([, level, text]) => ({ level, text }));
}
/* Where the text that $( opens ends: the index after its ")". Quotes, comments and heredocs inside are stepped over, so a
   ")" or an apostrophe in them ends nothing. s[i] is the "(". */
function insideEnd(s, i) {
  let depth = 0, q = null; const docs = [], math = s[i + 1] === "(";  // in $(( )) and (( )), << shifts a number
  for (let j = i; j < s.length; j++) {
    const c = s[j];
    if (c === "\\" && q !== "'") { j++; continue; }
    if (q) { if (c === q) q = null; continue; }
    if (c === '"' || c === "'" || c === "`") q = c;
    else if (c === "#" && /\s/.test(s[j - 1])) { while (j + 1 < s.length && s[j + 1] !== "\n") j++; }
    else if (c === "<" && s[j + 1] === "<") {
      if (s[j + 2] === "<") { j += 2; continue; }  // <<< hands over a word, not lines
      const dash = s[j + 2] === "-", end = endWord(s.slice(j + (dash ? 3 : 2)));
      if (!math && end.word !== null) docs.push({ dash, ...end });
      j++;  // the word itself is read on as any other, so its quotes pair up
    } else if (c === "\n" && docs.length) {
      for (const doc of docs.splice(0)) {
        const lines = s.slice(j + 1).split("\n"), end = docEnd(lines, doc, true);
        if (end < 0) break;
        j += lines.slice(0, end).join("\n").length + (end ? 1 : 0) + lines[end].indexOf(doc.word) + doc.word.length;
      }
    } else if (c === "(") depth++;
    else if (c === ")" && !--depth) return j + 1;
  }
  return s.length;
}
/* The end word of a here-document, read as bash reads it: quotes and backslashes come out of it and nothing in it is
   expanded. `s` is what follows << or <<-. `word` is null where the reading isn't certain; `literal` says it was quoted. */
function endWord(s) {
  let i = 0, word = "", literal = false, sure = true, q = null;
  while (s[i] === " " || s[i] === "\t") i++;
  for (; i < s.length; i++) {
    const c = s[i];
    if (!q && " \t\n;&|<>()".includes(c)) break;
    if (c === "\\" && q !== "'") {
      const n = s[i + 1] || "";
      if (n === "\n") { i++; continue; }  // a split line: bash joins it, and the word stays unquoted
      if (!q || '"\\$`'.includes(n)) { word += n; literal = true; i++; continue; }
    }
    if (c === q) { q = null; continue; }
    if (!q && (c === "'" || c === '"')) { sure = sure && !word.endsWith("$"); q = c; literal = true; continue; }  // $'..' is rewritten
    word += c;
  }
  // "(" after the word belongs to it, as in $(x). A carriage return, a space, a bracket or a letter outside ASCII is not guessed at.
  sure = sure && !q && s[i] !== "(" && /^[\w.,:+@%\/=$!^~*?-][\w.,:+@%\/=$!^~*?#-]*$/.test(word);
  return { word: sure ? word : null, literal };
}
/* Which of `lines` ends the here-document, or -1 where that isn't certain: none does, or a line before it ends in a
   backslash, which joins two lines when the word was not quoted. Inside $( ) the ")" may follow the word. */
function docEnd(lines, doc, inside = false) {
  const end = lines.findIndex(l => {
    const line = doc.dash ? l.replace(/^\t+/, "") : l;
    return line === doc.word || inside && line.startsWith(`${doc.word})`);
  });
  if (end < 0 || !doc.literal && lines.slice(0, end).some(l => /(^|[^\\])(\\\\)*\\$/.test(l))) return -1;
  return end;
}
/* Where the backtick that s[i] opens is closed; an escaped one closes nothing. */
function backEnd(s, i) {
  for (let j = i + 1; j < s.length; j++) if (s[j] === "\\") j++; else if (s[j] === "`") return j;
  return -1;
}
/* Inside $[ ], ${ } or a subscript, << shifts a number and starts no here-document. */
function inBrackets(before) {
  let square = 0, brace = 0;
  for (const [m] of before.replace(/\\[\s\S]|'[^']*'|"(\\.|[^"\\])*"|(^|\s)#[^\n]*/g, " ").matchAll(/\$\{|[[\]}]/g))
    if (m === "[") square++; else if (m === "]") square = Math.max(0, square - 1);
    else if (m === "${") brace++; else brace = Math.max(0, brace - 1);
  return square > 0 || brace > 0;
}
/* The words of a command as the shell splits them. A space or a tab ends a word and a new line ends a command, so both are
   kept: `gap` is what stood before a word, `nl` a line break, `comment` and `doc` the text the shell doesn't run as words.
   `plain` reads a text whose quotes were already taken out (asTheShellReadsIt): there a "#" or "$(" may have been quoted,
   so nothing is read as a comment, a heredoc or a command inside. */
function tokenize(s, plain = false) {
  const out = [], docs = []; let i = 0, gap = "";
  const push = (t, more) => { out.push({ t, gap, ...more }); gap = ""; };
  while (i < s.length) {
    const c = s[i];
    if (c === "\n") {
      const last = out[out.length - 1];
      push("\n", { nl: true, op: true, cont: !!(last && last.cont) }); i++;
      /* A heredoc's lines follow the line that names it. Where its closing line isn't certain they are read as commands,
         never hidden, each by itself so that a quote in one can't take in the next; `unsure` makes the card say so. */
      for (const doc of last && last.cont ? [] : docs.splice(0)) {  // a split line isn't over yet
        const lines = s.slice(i).split("\n"), end = doc.word === null ? -1 : docEnd(lines, doc);
        if (end < 0) {
          lines.forEach((line, n) => {
            if (n) push("\n", { nl: true, op: true });
            out.push(...tokenize(line));
          });
          out.unsure = true;
          return out;
        }
        lines.slice(0, end + 1).forEach((line, n) => {
          if (n) push("\n", { nl: true, cont: true });
          if (line) push(line, { doc: true, literal: doc.literal || n === end });
          i += line.length + (n < end ? 1 : 0);
        });
      }
      continue;
    }
    if (c === " " || c === "\t" || c === "\r") { gap += c; i++; continue; }
    const joins = ch => !!ch && !/[\s;&|()<>]/.test(ch);
    if (s.startsWith("\\\n", i)) {
      if (joins(s[i - 1]) && joins(s[i + 2])) out.split = true;  // one word over two lines: it is read here as two
      push("\\", { cont: true }); i++; continue;
    }
    if (c === "#" && !plain && !(s.startsWith("\\\n", i - 2) && joins(s[i - 3]))) {  // a#b is no comment, split or not
      const end = s.indexOf("\n", i), t = s.slice(i, end < 0 ? s.length : end);
      push(t, { comment: true }); i += t.length; continue;
    }
    const rest = s.slice(i);
    const op = !/^[<>]\(/.test(rest) && !rest.startsWith("((")
      && /^(&&|\|\||\|&|;;|&>>|&>|(\d+(?=[<>]))?(<<<|<<-|<<|>>|>&|<&|>\||<>|>|<)|\||&|;|\(|\))/.exec(rest);
    if (op) {
      if (!plain && /^\d*<<-?$/.test(op[0])) {
        const end = endWord(s.slice(i + op[0].length)), open = inBrackets(s.slice(0, i));
        docs.push({ dash: op[0].endsWith("-"), literal: end.literal, word: open ? null : end.word });
      }
      push(op[0], { op: true, redirect: /[<>]/.test(op[0]) }); i += op[0].length; continue;
    }
    let j = i, q = null;
    if (rest.startsWith("((")) j = insideEnd(s, i);
    while (j < s.length) {
      const d = s[j];
      if (d === "\\" && q !== "'") { if (!q && s[j + 1] === "\n") break; j += 2; continue; }
      if (!plain && q !== "'" && q !== "$'") {
        if (d === "`") { const end = backEnd(s, j); j = end < 0 ? s.length : end + 1; continue; }
        if (s[j + 1] === "(" && (d === "$" || (!q && (d === "<" || d === ">")))) { j = insideEnd(s, j + 1); continue; }
      }
      if (q) { if (d === q.slice(-1)) q = null; j++; continue; }
      if (d === '"' || d === "'") { q = d === "'" && s[j - 1] === "$" ? "$'" : d; j++; continue; }
      if (" \t\r\n|<>;".includes(d) || (d === "&") || (d === "(" || d === ")") && !plain) break;
      j++;
    }
    j = Math.min(Math.max(j, i + 1), s.length);
    push(s.slice(i, j)); i = j;
  }
  return out;
}
/* The commands inside $( ), backticks and <( ): each runs although it stands inside a word of another. */
function commandsInside(text, quoted = true) {
  const found = []; let q = null;
  for (let j = 0; j < text.length; j++) {
    const c = text[j];
    if (c === "\\" && q !== "'") { j++; continue; }
    if (q === "'") { if (c === "'") q = null; continue; }
    if (quoted && c === "'" && !q) { q = c; continue; }
    if (quoted && c === '"') { q = q ? null : c; continue; }
    if (c === "`") {
      const end = backEnd(text, j);
      found.push(text.slice(j + 1, end < 0 ? text.length : end).replace(/\\([`\\$])/g, "$1")); j = end < 0 ? text.length : end;
    } else if (text[j + 1] === "(" && (c === "$" || (!q && (c === "<" || c === ">")))) {
      const end = insideEnd(text, j + 1), inner = text.slice(j + 2, text[end - 1] === ")" ? end - 1 : end);
      // $(( )) is arithmetic only when its two brackets close together: $((a) | b) runs a
      if (c === "$" && inner.startsWith("(") && insideEnd(inner, 0) === inner.length) found.push(...commandsInside(inner));
      else found.push(inner);
      j = end - 1;
    }
  }
  return found;
}
/* The shell's own words: the command follows them. */
const KEYWORDS = new Set(["if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "{", "}", "time", "esac"]);
const LISTS = new Set(["for", "case", "select"]);  // what follows them is a list of values, not a command
/* Programs that run what a heredoc hands them. */
const RUNS_INPUT = /^(ba|z|da|k)?sh$|^(python[0-9.]*|py|node|perl|ruby|ssh|fish|pwsh|powershell)$/;
const SCRIPT_RUNNERS = /^((ba|z|da|k)?sh|python[0-9.]*|py|node|perl|ruby)$/;
const capital = s => s.charAt(0).toUpperCase() + s.slice(1);
/* What the card can't follow: programs that run a command handed to them, a shell given one as text, and `case` inside
   $( ), whose ")" looks like the end. It then says that it couldn't read all of the command. */
const RUNS_OTHERS = /^(eval|trap|coproc|function|xargs|env|command|builtin|exec|nohup|nice|ionice|timeout|stdbuf|setsid|watch|flock|parallel|chroot|unshare|su|doas|strace|ltrace|ssh)$|[$`]/;
const SHELLS = /^(ba|z|da|k)?sh$/;
const CASE_INSIDE = /(^|[;&|(\n{!]|\b(then|do|else|elif|if|while|until|time)\s)\s*case\s/;
/* Every command in the text: {name, says}, the parts to show, and the names of the commands inside others. */
function readCommand(cmd, depth = 0) {
  const toks = tokenize(cmd), parts = [], said = [], inside = [];
  let prog = null, spec = null, sawSub = false, afterM = false, module = null, idx = 0;
  let target = false, list = false, sets = [], script = false, fed = 0, unsure = !!toks.unsure;
  let partly = !!toks.split, piped = false;
  const say = text => { if (said.length) said[said.length - 1].says = text; };
  const look = text => {
    const found = commandsInside(...text);
    if (depth > 3) { partly = partly || found.length > 0; return; }
    for (const c of found) {
      const r = readCommand(c, depth + 1); inside.push(...r.said.map(x => x.name), ...r.inside);
      unsure = unsure || r.unsure; partly = partly || r.partly || CASE_INSIDE.test(c);
    }
  };
  const end = () => {
    if (prog) { if (piped && !script && SHELLS.test(prog)) partly = true; piped = false; }  // a shell that reads a pipe
    if (!prog && sets.length) said.push({ name: sets.join(", "), says: `Sets ${sets.join(", ")}` });
    prog = null; spec = null; sawSub = false; afterM = false; module = null; list = false; sets = []; script = false; target = false;
  };
  for (const tk of toks) {
    const t = tk.t, low = t.toLowerCase(), add = (cls, tip) => parts.push({ t, gap: tk.gap, cls, tip });
    if (tk.nl) { parts.push({ t, nl: true }); if (!tk.cont) end(); continue; }
    if (tk.comment) { add("note", { title: "Comment", body: "The shell ignores it, up to the end of this line. The next line still runs." }); continue; }
    if (tk.doc) {
      add("str", { title: "Input text", body: "Handed to the command that asked for it with <<. A shell or a language runs it as code." });
      if (!tk.literal) look([t, false]);
      continue;
    }
    if (tk.cont) { add("op", { title: "\\", body: "The command goes on in the next line." }); continue; }
    if (tk.op) {
      add("op", { title: t, body: OPS[t] || (tk.redirect ? "Redirects input or output." : t === "&" ? "Runs what is before it in the background and goes on." : "Connects commands.") });
      if (!tk.redirect) { end(); piped = piped || t === "|" || t === "|&"; continue; }
      target = true;
      if (t.endsWith("<<<") && RUNS_INPUT.test(prog || "")) partly = true;
      if (/<<-?$/.test(t) && !/<<<$/.test(t) && RUNS_INPUT.test(prog || "")) fed++;
      continue;
    }
    look([t]);
    if (target) { target = false; add("path", { title: t, body: "Where the input comes from or the output goes." }); continue; }
    if (list) { add("unk", { title: t, body: "A value in the list the commands run over." }); continue; }
    if (!prog) {
      if (KEYWORDS.has(low)) { add("op", { title: t, body: "A word of the shell itself: it decides whether or how often commands run." }); continue; }
      if (LISTS.has(low)) { list = true; add("op", { title: t, body: "Runs the commands that follow for each value or case." }); continue; }
      if (/^\{[A-Za-z_]\w*\}$/.test(t)) { add("op", { title: t, body: "A name for the file that the redirect after it opens." }); continue; }
      if (/^-/.test(t)) { partly = true; add("flag", { title: `Option ${t}`, body: "An option of the word before it." }); continue; }  // sudo -E, time -p
      const set = /^([A-Za-z_]\w*)\+?=/.exec(t);
      if (set) { sets.push(t); add("flag", { title: t, body: `Sets ${set[1]}. With a command after it, only that command sees it, and it can change what the command runs.` }); continue; }
      if (low === "sudo") { add("prog", { title: "sudo", body: COMMANDS.sudo.d, tone: "danger" }); continue; }
      const p = /^(\.\/|\.\\)?\.?venv[\\/](bin|scripts)[\\/]activate(\.ps1)?$/i.test(t) ? "source"
        : low.replace(/^.*[\\/]/, "").replace(/\.exe$/, "");
      prog = p; spec = COMMANDS[p] || null; idx = 0;
      if (RUNS_OTHERS.test(p)) partly = true;
      if (/activate(\.ps1)?$/i.test(t)) {
        add("prog", { title: "Activate the virtual environment", body: "Switches this terminal to the project's private box of libraries. Your prompt shows (.venv) while it's on." });
        said.push({ name: t, says: "Switch on the project's virtual environment", set: sets }); continue;
      }
      add(spec ? "prog" : "unk", { title: t, body: spec ? spec.d : "A program or script. It isn't in the dictionary yet." });
      said.push({ name: t, says: spec ? spec.d.replace(/\.$/, "") : `Runs ${t}`, set: sets }); continue;
    }
    idx++;
    if (afterM) {
      afterM = false; module = low; script = true;
      add("sub", { title: `Module: ${t}`, body: MODULES[low] || "A Python module run as a program." });
      say(MODULES[low] ? MODULES[low].replace(/\.$/, "") : `Runs the Python module ${t}`); continue;
    }
    if (/^-/.test(t)) {
      if ((prog === "python" || prog === "python3" || prog === "py") && t === "-m") afterM = true;
      if (t === "-c" || t === "-e") script = true;
      if (SHELLS.test(prog) && /^-[A-Za-z]*c[A-Za-z]*$/.test(t)) partly = true;
      if (prog === "find" && /^-(exec|execdir|ok|okdir)$/.test(t)) partly = true;
      const fl = spec && spec.flags && (spec.flags[t] || spec.flags[low]);
      add("flag", { title: `Option ${t}`, body: fl || "An option that changes how the command behaves." });
      continue;
    }
    if (module === "trioditis" && TRIODITIS_SUB[low] && !sawSub) {
      sawSub = true; add("sub", { title: t, body: TRIODITIS_SUB[low] }); say(TRIODITIS_SUB[low].replace(/\.$/, "")); continue;
    }
    if (spec && spec.sub && spec.sub[low] && !sawSub) {
      const says = prog === "git" && low === "push" && forcePush(cmd) ? FORCE_PUSH : spec.sub[low];
      sawSub = true; add("sub", { title: `${prog} ${t}`, body: says }); say(says.replace(/\.$/, "")); continue;
    }
    /* The script an interpreter is given is named: "Runs Python" alone doesn't say which program. */
    if (!script && SCRIPT_RUNNERS.test(prog) && !/^["'$]/.test(t)) { script = true; said[said.length - 1].file = t; }
    if (/^["']/.test(t)) { add("str", { title: "Text in quotes", body: "Passed as one piece, spaces included. Often a message or a search phrase." }); continue; }
    if (/^https?:\/\//.test(t)) { add("path", { title: "Web address", body: "Where the command connects to." }); continue; }
    if (t === "." ) { add("path", { title: ".", body: "This folder (everything in it)." }); continue; }
    if (t === "..") { add("path", { title: "..", body: "The folder one level up." }); continue; }
    if (t === "~" || t.startsWith("~/")) { add("path", { title: t, body: "~ is your home folder." }); continue; }
    if (/^\$/.test(t)) { add("flag", { title: t, body: "A variable: replaced by its value when the command runs." }); continue; }
    if (/[\\/.]/.test(t)) { add("path", { title: t, body: "A file or folder." }); continue; }
    add("unk", { title: t, body: "A value given to the command, like a name or a number." });
  }
  end();
  return { parts, said, inside, fed, unsure, partly };
}
/* How many commands are described in full; the rest are counted and named. */
const DESCRIBED = 5;
function explainCommand(cmd) {
  const { parts, said, inside, fed, unsure, partly } = readCommand(cmd);
  const phrase = c => c.says.replace(/\.$/, "") + (c.file ? ` (${c.file})` : "") + (c.set && c.set.length ? `, with ${c.set.join(", ")} set for it` : "") + ".";
  const shown = said.length > DESCRIBED ? said.slice(0, DESCRIBED - 1) : said;
  let summary = !said.length ? "A command." : said.length === 1 ? capital(phrase(said[0]))
    : `${said.length} commands. ` + shown.map((c, i) => `${i + 1}) ${capital(phrase(c))}`).join(" ");
  if (shown.length < said.length) summary += ` And ${said.length - shown.length} more, not described here: ${[...new Set(said.slice(shown.length).map(c => c.name))].join(", ")}.`;
  if (inside.length) summary += ` Contains a command inside $( ) or backticks, which runs too: ${[...new Set(inside)].join(", ")}.`;
  if (fed) summary += " The lines after << are run as code and aren't described here.";
  if (partly && !unsure) summary = `This card couldn't read all of it. Read the whole command shown here. ${summary}`;
  if (unsure) summary =`This card can't tell for sure where the text after << ends, so it shows those lines as commands. Read the whole command. ${summary}`;
  return { parts, summary, risks: risksOf(cmd) };
}
/* A card cut to a beginning and an end describes no command: what stands in the middle isn't there to be read. */
const cardSummary = (ex, cut) => cut ? "This command is too long to describe here. Read both its beginning and its end before you answer." : ex.summary;
/* A run of a right-to-left script (Hebrew, Arabic and others) reorders what is around it, so two names swap places on
   screen. Each run is set apart, and words and paths stay in the order the shell takes them. */
const RTL_RUN = /((?:[\p{Script=Hebrew}\p{Script=Arabic}\p{Script=Syriac}\p{Script=Thaana}\p{Script=Nko}\p{Script=Samaritan}\p{Script=Mandaic}\p{Script=Adlam}]\p{M}*)+)/u;
const inOrder = text => String(text).split(RTL_RUN).map((part, i) => i % 2 ? h("bdi", {}, part) : part);
/* The blanks before a word, as they are. A very long run would push what follows it out of sight, so it is counted instead. */
const shownGap = gap => gap.length > 40 ? h("span", { class: "muted", text: ` (${gap.length} spaces or tabs) ` }) : gap;
function cmdLine(cmd, prompt = "$", cut = false) {
  const ex = explainCommand(cmd);
  /* One row for each line of the command, so a wrapped row (indented) never looks like a new command. A long run of empty
     rows is counted instead of shown: it could push the next command out of sight. */
  const rows = [[]];
  for (const p of ex.parts) if (p.nl) rows.push([]); else rows[rows.length - 1].push(p);
  /* The whole command is one Tab stop, so one Tab leads on to the buttons; the arrow keys walk its words. */
  const words = [];
  const line = h("div", { class: "cmd",
    onfocusin: e => { if (words.includes(e.target)) for (const w of words) w.setAttribute("tabindex", w === e.target ? "0" : "-1"); },
    onkeydown: e => {
      const i = words.indexOf(e.target), to = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: words.length - 1 }[e.key];
      if (i < 0 || to === undefined || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault(); words[Math.max(0, Math.min(words.length - 1, to))].focus();
    } });
  let empty = 0;
  const flush = () => {
    if (empty > 2) line.append(h("div", { class: "ln gone", text: `(${empty} empty lines)` }));
    else for (; empty; empty--) line.append(h("div", { class: "ln" }, h("br")));
    empty = 0;
  };
  rows.forEach((row, n) => {
    if (n && !row.length) { empty++; return; }
    flush();
    const el = h("div", { class: rows.length > 1 ? "ln" : "ln one" }, n ? null : h("span", { class: "p", text: prompt }));
    row.forEach((p, i) => {
      if (i || n) el.append(shownGap(p.gap || ""));
      const word = h("span", { class: "tok " + p.cls, tabindex: words.length ? "-1" : "0", tip: { ...p.tip, where: cardSummary(ex, cut) } }, ...inOrder(p.t));
      words.push(word); el.append(word);
    });
    line.append(el);
  });
  flush();
  return { line, ex };
}

/* =========================================================== tooltip */
const TIPS = new WeakMap();
const tipEl = $("#tip");
let tipFor = null;
/* A tap fires pointerdown and pointerup, then the browser's stand-in mouse events (mouseover, focus) and click.
   Safari's WebKit reports that click as a mouse click, and sends no click at all on a plain element such as a chip.
   So a tap is judged on pointerup by what the finger found when it touched down: the tip open at that moment tells
   the first tap (explain) from the second (close the tip, or open the details of something pickable). */
let tapTouch = false, tipAtTap = null;
document.addEventListener("pointerdown", e => { tapTouch = e.pointerType === "touch"; tipAtTap = tipFor; }, true);
document.addEventListener("pointerup", e => {
  if (e.pointerType !== "touch") return;
  const el = e.target.closest("[data-tip]");
  if (!el) hideTip();                                         // a tap elsewhere closes the tip
  else if (tipAtTap !== el) showTip(el);                      // first tap: explain
  else if (!el.classList.contains("pickable")) hideTip();     // second tap on a plain tip closes it; a pickable one opens on click
});
/* Wording for the input in hand: "tap" on a touch screen, "hover" and "click" with a mouse. */
const touchy = () => tapTouch || matchMedia("(hover: none)").matches;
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
  if (el.matches(".tok:focus-visible") && el.closest(".cmd").querySelectorAll(".tok").length > 1)
    tipEl.append(h("div", { class: "more", text: "Arrow keys move to the other words." }));
  if (el.classList.contains("pickable")) tipEl.append(h("div", { class: "more", text: touchy() ? "Tap again for every detail." : "Click for every detail." }));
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
    if (tapTouch && tipAtTap !== el) return;  // first tap: the pointerup handler above shows the explanation
    e.stopPropagation(); openDetails(item());
  });
  el.addEventListener("keydown", e => { if ((e.key === "Enter" || e.key === " ") && e.target === el) { e.preventDefault(); openDetails(item()); } });
  return el;
}
/* Hover tips follow real pointer moves only: a tap's stand-in mouseover events (Chromium sends another one after
   the click) carry no pointer event, so listening to pointerover keeps them from closing the tip a tap just opened. */
document.addEventListener("pointerover", e => { if (e.pointerType === "touch") return; const el = e.target.closest("[data-tip]"); if (el && el !== tipFor) showTip(el); else if (!el && tipFor) hideTip(); });
document.addEventListener("focusin", e => { const el = e.target.closest("[data-tip]"); if (el) showTip(el); });
document.addEventListener("focusout", e => { if (tipFor && tipFor.contains(e.target)) hideTip(); });  // only the tip of what lost focus: a tap on a chip moves focus away from another element
document.addEventListener("scroll", hideTip, true);

/* =========================================================== explanations of events */
const EV = {
  file_created: { c: "var(--ok)", why: "New files are where new features live. Check the AI put it in a sensible folder." },
  file_changed: { c: "var(--warn)", why: "Green numbers are lines added, red are lines removed. Big red numbers deserve a look before you save a point." },
  file_deleted: { c: "var(--danger)", why: "Deleted files can be brought back with Git, as long as they were in a save point." },
  command: { c: "var(--info)", get why() { return `Commands act on your computer. ${touchy() ? "Tap" : "Hover over"} each piece to see what it does before approving the next one.`; } },
  commit: { c: "var(--accent)", why: "A save point. You can always come back to this exact state." },
  branch: { c: "var(--ai)", why: "A branch is a parallel version of the project, handy for trying ideas safely." },
  checkout: { c: "var(--warn)", why: "The project moved to a commit that isn't newer than the last one (reset, rebase, amend or checkout). Nothing new was saved." },
  alert: { c: "var(--sev-high)", why: "Something happened that you didn't do yourself. Check it; mark it seen in Review." },
  ai_call: { c: "var(--ai)", why: "Trioditis picked this model for this step. Local models are free and private; cloud models cost money per token." },
  gate: { c: "var(--sev-high)", why: "A risky command was held until a person answered. Waiting ones are at the top of Review; answered ones are in the Log." },
};
/* The one mark for who did something: a person, an AI (with its model when known), a connector, or Lunete itself. Every
   place that says who did a thing draws it with this, so the AI mark looks the same everywhere. `who` is
   { kind: "person" | "ai" | "connector" | "store", name, model? }; `why` (optional) is what the actor said it was doing. */
const ACTOR = {
  person: { icon: "human", title: "Done by a person", body: "A person did this." },
  ai: { icon: "ai", title: "Done by AI", body: "" },
  connector: { icon: "nodes", title: "Done by a connector", body: "A connector did this: a program that brings in items from elsewhere." },
  store: { icon: "info", title: "Done by Lunete", body: "Lunete did this itself." },
};
function actorMark(who, why) {
  const kind = who && ACTOR[who.kind] ? who.kind : "store", a = ACTOR[kind], ai = kind === "ai";
  const name = ai ? (who.name && who.name !== "AI" ? who.name : "") : (who && who.name) || "";
  const label = ai ? ["AI", name, who.model].filter(Boolean).join(" · ") : name || (kind === "person" ? "A person" : "Lunete");
  const body = ai ? `${name || "An AI agent"} did this itself, not a person. ` + (who.model ? `Model: ${who.model}.` : "Its model wasn't recorded.") : a.body;
  return h("span", { class: `chip mark ${ai ? "byai" : "by-" + kind}`, "data-actor": kind, tip: { title: a.title, body, why: why ? `It said: ${why}` : null } },
    icon(a.icon), h("span", { text: label }));
}
/* Who did an event, when the event says: an AI's command or step (with its model when known), a command typed in your
   shell, your own commit, an alert for something you or an AI did. File changes don't say who made them, and a commit
   someone else made only says it isn't yours, so those carry no mark. */
function whoOf(ev) {
  const agent = ev.route && ev.route.startsWith("claude-code") ? "Claude Code" + ev.route.slice(11) : ev.client || "";
  switch (ev.type) {
    case "command": return ev.actor === "ai" ? { kind: "ai", name: ev.agent || "", model: ev.model } : { kind: "person", name: "You" };
    case "ai_call": return { kind: "ai", name: agent, model: ev.model && ev.model !== "none" ? ev.model : null };
    case "commit": return ev.mine === true ? { kind: "person", name: "You" } : null;
    case "alert": return ev.data && ev.data.actor && ACTOR[ev.data.actor.kind] ? ev.data.actor
      : ev.source === "ai_commands" ? { kind: "ai", name: (ev.ev && ev.ev.agent) || "", model: ev.ev && ev.ev.model } : null;
    case "gate": return ev.action === "request" || ev.action === "next" ? { kind: "ai", name: "Claude Code" }
      : ev.action === "allowed" || ev.action === "denied" ? { kind: "person", name: "You" } : null;
    default: return null;
  }
}
/* What each approval event says, in one line (see isGate: the feed doesn't draw them, but a title is never missing). */
const GATE_LINES = {
  request: "A risky command is waiting for you in Review", next: "A risky command is waiting for you in Review",
  allowed: "You allowed a risky command", denied: "You denied a risky command",
  "no answer": "A risky command went unanswered", gone: "A waiting command was withdrawn", "no page": "A risky command came while no page was open",
};
function eventView(ev) {
  const name = ev.path ? base(ev.path) : "";
  const folder = ev.path ? (dirOf(ev.path) || "project root") : "";
  const info = ev.path ? fileInfo(ev.path) : null;
  let title = "", sub = "", extra = null, chips = [], where = "", tone = null;
  switch (ev.type) {
    case "file_created": title = `Created ${name}`; sub = `${info.title}${ev.lines != null ? ` · ${ev.lines} line${ev.lines === 1 ? "" : "s"}` : ""}`; where = ev.path; break;
    case "file_changed": title = `Edited ${name}`; sub = ev.added != null ? `+${ev.added}  −${ev.removed} lines` : "Changed (binary or private file)"; where = ev.path; break;
    case "file_deleted": title = `Deleted ${name}`; sub = info.title; where = ev.path; break;
    case "alert":
      title = ev.title; sub = String(ev.detail || "").split("\n")[0]; where = ALERT_SOURCES[ev.source]?.label || ev.source; tone = SEV[ev.severity]?.n >= 2 ? "danger" : null;
      chips.push(h("span", { class: "chip", style: `color: var(--sev-${ev.severity})` }, SEV[ev.severity]?.label || ev.severity));
      break;
    case "command": {
      const { line, ex } = cmdLine(ev.cmd); title = ev.actor === "ai" ? `${ev.agent || "AI"} ran a command` : "Ran a command"; sub = ev.why || ex.summary; extra = line;
      where = "in " + (ev.cwd === "." ? "project root" : ev.cwd);
      for (const r of ex.risks) chips.push(h("span", { class: "chip " + (r.level === "danger" ? "bad" : "warn"), tip: { title: r.level === "danger" ? "Careful" : "Heads-up", body: r.text, tone: r.level === "danger" ? "danger" : "warn" } }, r.level === "danger" ? "Careful" : "Heads-up"));
      break;
    }
    case "gate": title = GATE_LINES[ev.action] || "A risky command was asked about"; sub = ev.item && ev.item.command ? ev.item.command : ""; where = "Approval"; break;
    case "commit": title = `Save point: “${ev.message}”`; sub = `${ev.files_changed || 0} files · +${ev.insertions || 0} −${ev.deletions || 0}`
      + (ev.mine === false ? " · someone else's" : "") + (ev.skipped ? ` · and ${ev.skipped} earlier` : ""); where = "commit " + ev.sha; break;
    case "branch": title = `Switched to branch ${ev.branch}`; sub = `from ${ev.previous}`; break;
    case "checkout": title = `Moved to commit ${ev.sha}`; sub = `from ${ev.previous}${ev.message ? ` · “${ev.message}”` : ""}`; where = "commit " + ev.sha; break;
    case "ai_call": {
      title = `AI step: ${ev.route}`; sub = ev.model === "none" ? "no model answered" : `${ev.model}`; where = `route ${ev.route} to ${ev.model}`;
      const answered = ev.model !== "none";
      if (answered) chips.push(ev.local ? h("span", { class: "chip ok", tip: { title: "Local model", body: "Ran on your computer: free and private." } }, "local · free")
        : ev.subscription ? h("span", { class: "chip", tip: { title: "Subscription", body: "Ran through Claude Code on your subscription: a flat plan, not billed per token, so there's no per-call cost to show." } }, "subscription")
        : isCodex(ev) ? h("span", { class: "chip ai", tip: { title: "Codex", body: "Codex's log gives tokens but no price, and doesn't say here whether a plan or an API key paid." } }, "cloud")
        : h("span", { class: "chip ai", tip: { title: "Cloud model", body: "Ran at a provider and is billed per token.", why: ev.cost == null ? "Add prices in " + tri("prices.json") + " to see the cost." : null } }, "cloud · " + money(ev.cost)));
      if (ev.tokens_in != null) chips.push(h("span", { class: "chip", tip: { title: "Tokens", body: `${ev.tokens_in} in (your request and context), ${ev.tokens_out} out (the answer). A token is about ¾ of a word.`, why: ev.tokens_cached ? `${fmt(ev.tokens_cached)} of the input was cached context: re-read from earlier turns, cheaper and faster than new input.` : null } }, fmt(ev.tokens_in), icon("arrow", "to"), `${fmt(ev.tokens_out)} tokens`));
      if (ev.client && !isCodex(ev)) chips.push(h("span", { class: "chip", tip: { title: "Sent by", body: `The program that made this request: ${ev.client}. Trioditis reads the name from the request's X-Trioditis-Client or User-Agent header; programs built on a shared library show that library's name.` } }, ev.client));
      const blocked = (ev.attempts || []).filter(a => a.error === "budget_blocked");
      const failure = aiFailure(ev, blocked);
      if (blocked.length && answered) chips.push(h("span", { class: "chip warn", tip: { title: "Budget guard", body: `Your spending cap was reached (${blocked[0].reason || "budget"}), so Trioditis skipped ${blocked.map(a => a.model).join(", ")} and used a free local model instead.`, where: "Caps: " + tri("budget.json") } }, "budget", icon("arrow", "to"), "local"));
      if (ev.sensitive && ev.sensitive.length) chips.push(h("span", { class: "chip ok", tip: { title: "Kept private", body: `Trioditis spotted: ${ev.sensitive.join(", ")}. It kept this request on a local model so it never left your computer.` } }, icon("lock"), "kept local"));
      const otherFails = (ev.fallbacks || 0) - blocked.length;
      if (otherFails > 0 && answered) chips.push(h("span", { class: "chip warn", tip: { title: "Fallback", body: `${otherFails} model(s) were busy or down, so Trioditis tried the next one.` } }, `${otherFails} fallback`));
      if (failure === "rate_limited") { const w = retryWait(ev); chips.push(h("span", { class: "chip warn", tip: { title: "Rate-limited", body: "Every model Trioditis tried said \"too many requests\". The program that asked was told when to try again, instead of getting an error it would retry at once.", why: w != null ? `The provider asked for a pause of ${w} s.` : null } }, w != null ? `rate-limited · retry in ${w} s` : "rate-limited")); tone = "danger"; }
      else if (failure === "budget_exceeded") { chips.push(h("span", { class: "chip bad", tip: { title: "Over budget", body: "The spending cap was reached and this route has no local model to fall back to, so the request was refused instead of billed.", where: "Caps: " + tri("budget.json") } }, "over budget")); tone = "danger"; }
      else if (failure === "refused") { chips.push(h("span", { class: "chip bad", tip: { title: "Refused by Trioditis", body: "Trioditis turned this request down itself, before asking any model, so nothing was billed.", why: (ev.reasons || []).slice(-1)[0] || null } }, "refused" + (ev.status ? " " + ev.status : ""))); tone = "danger"; }
      else if (failure === "stream_broken") { chips.push(h("span", { class: "chip bad", tip: { title: "Answer broke off", body: `${ev.model} started answering, then the stream ended before the answer was complete. The program that asked got part of an answer.` } }, "broke off")); tone = "danger"; }
      else if (ev.status && ev.status >= 400) { chips.push(h("span", { class: "chip bad" }, "failed " + ev.status)); tone = "danger"; }
      break;
    }
  }
  const who = whoOf(ev);
  if (who) chips.unshift(actorMark(who, ev.why));
  if (info && info.kind === "secret") chips.push(h("span", { class: "chip bad", tip: { title: "Secret file", body: info.what, tone: "danger" } }, icon("lock"), "secret"));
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
  return { snapshot, files, ran: new Map(), stats: { edits: 0, created: 0, deleted: 0, commands: 0, commits: 0, ai: 0, local: 0, tokens: 0, cost: 0, costKnown: false, risky: 0, keptLocal: 0, secrets: 0, sub: 0 } };
}
/* The page also holds what earlier runs of Lunete saved, up to 7 days of it: then "this session" would not be true. */
const span = src => src !== "replay" && mode !== "demo" && world?.earlier ? "in the last 7 days" : "this session";
function applyEvent(w, ev) {
  if (ev.ts < w.snapshot.ts - 1) w.earlier = true;
  const s = w.stats;
  if (ev.type.startsWith("file_")) {
    let f = w.files.get(ev.path);
    if (!f) { f = { path: ev.path, lines: ev.lines, edits: 0, added: 0, removed: 0, created: true, gone: false, last: null }; w.files.set(ev.path, f); }
    f.last = ev.ts; f.gone = ev.type === "file_deleted"; if (ev.lines != null) f.lines = ev.lines;
    f.added += ev.added || 0; f.removed += ev.removed || 0;
    if (ev.type === "file_created") { s.created++; f.created = true; f.edits++; if (fileInfo(ev.path).kind === "secret") s.secrets++; }
    if (ev.type === "file_changed") { s.edits++; f.edits++; }
    if (ev.type === "file_deleted") s.deleted++;
    w.shape = (w.shape || 0) + 1;  // the changed-files list needs redrawing: its order and counts moved
  } else if (ev.type === "command") { w.ran.set(actorName(ev), (w.ran.get(actorName(ev)) || 0) + 1); s.commands++; if (explainCommand(ev.cmd).risks.some(r => r.level === "danger")) s.risky++; }
  else if (ev.type === "commit") s.commits++;
  else if (ev.type === "ai_call") {
    s.ai++; if (ev.local) s.local++; if (ev.subscription) s.sub++;
    s.tokens += (ev.tokens_in || 0) + (ev.tokens_out || 0);
    if (ev.cost != null) { s.cost += ev.cost; s.costKnown = true; }
    if (ev.sensitive && ev.sensitive.length && ev.local) s.keptLocal++;
  }
}

/* Who ran a command, in words. A subagent counts with its agent. */
const agentName = name => String(name || "").replace(/ \(subagent\)$/, "") || "An AI agent";
const actorName = ev => ev.actor === "ai" ? agentName(ev.agent) : "You";
const many = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
/* One sentence for what happened. Only commands say who ran them: a changed file and a save point don't say who made
   them, so the sentence doesn't either. */
function summaryOf(w) {
  const rank = name => name === "You" ? 2 : name === "An AI agent" ? 1 : 0;
  const parts = [...w.ran].sort((a, b) => rank(a[0]) - rank(b[0]) || b[1] - a[1])
    .map(([name, n]) => `${name} ran ${many(n, "command")}`);
  const files = [...w.files.values()].filter(f => f.edits || f.gone).length, commits = w.stats.commits;
  if (files) parts.push(`${many(files, "file")} changed`);
  if (commits) parts.push(`${many(commits, "save point")} ${commits === 1 ? "was" : "were"} made`);
  if (!parts.length) return "No files have changed and no commands have run yet.";
  const said = parts.map((p, i) => i ? p.replace(/^(An|You) /, m => m.toLowerCase()) : p);
  const text = said.length === 1 ? said[0] : said.slice(0, -1).join(", ") + " and " + said[said.length - 1];
  return text.charAt(0).toUpperCase() + text.slice(1) + ".";
}
/* Steps the grouped list leaves to "Show every step": routine AI steps, file edits (Changed files shows them) and the
   alert for a risky command, whose command line is already in the list. Anything that failed or is unusual stays. */
function isRoutine(ev) {
  if (ev.type === "ai_call") return ev.model !== "none" && !ev.error && !(ev.status >= 400) && !(ev.attempts || []).some(a => a.error === "budget_blocked");
  if (ev.type === "file_created" || ev.type === "file_changed") return fileInfo(ev.path).kind !== "secret";
  return ev.type === "alert" && ev.source === "ai_commands";
}

/* =========================================================== world view */
/* `more` is the Activity view's folded box: given, the view is the grouped one (one sentence, commands in a row under
   one heading) with the model ribbon and the counts in that box. Replay passes none and shows every step. */
function makeWorldView(slot, src, extras) {
  const calm = !!extras;
  const ribbon = h("div", { class: "ribbon", tip: { title: "Model ribbon", body: "Shows the last AI step: which route Trioditis chose and which model answered." } },
    h("i", { class: "beam" }), icon("ai"), h("span", { class: "txt muted", text: "No AI steps yet. They appear here when your helper talks to a model through Trioditis, or a Claude Code session runs in this folder." }));
  const stats = h("div", { class: "stats" });
  const changed = h("ol", { class: "cfiles" }), ccount = h("span", { class: "muted" });
  const more = h("button", { type: "button", class: "btn small cmore", hidden: true, "aria-expanded": "false", onclick: () => { showAll = !showAll; renderChanged(lastW); } });
  const changedPanel = h("section", { class: "panel changed" }, h("div", { class: "log-head" }, h("h2", { text: "Changed files" }), ccount), changed, more);
  const entries = h("div", { class: "entries" });
  let every = !calm || store.get("everyStep", false), steps = [];
  const summary = calm ? h("p", { class: "summary", tabindex: "-1" }) : null;
  const everyBtn = calm ? h("button", { type: "button", class: "btn small every", "aria-pressed": String(every), hidden: true,
    onclick: () => { every = !every; store.set("everyStep", every); everyBtn.setAttribute("aria-pressed", String(every)); redraw(); } }, "Show every step") : null;
  const count = h("span", { class: "muted", text: "0 events" });
  const log = h("aside", { class: "panel log" }, h("div", { class: "log-head" }, h("h2", { text: "Activity" }), calm ? everyBtn : count), entries);
  if (calm) { extras.append(ribbon, stats); slot.append(summary); }
  slot.append(h("div", { class: "grid" }, h("div", { style: "min-width:0" }, calm ? null : ribbon, calm ? null : stats, changedPanel), log));
  const rows = new Map(), ROWS = 12;
  let shape = "", lastAi = null, lastW = null, showAll = false;
  pickable(ribbon, () => lastAi ? { kind: "event", ev: lastAi, src } : { kind: "overview", src });
  pickable(stats, () => ({ kind: "overview", src }));

  function statBox(label, value, tip, extra) { return h("div", { class: "stat", tip }, h("b", { text: value }), h("span", { text: label }), extra || null); }
  function renderStats(w) {
    const s = w.stats, share = s.ai ? Math.round((s.local / s.ai) * 100) : 0;
    stats.replaceChildren(
      statBox("edits", s.edits, { title: "Edits", body: "Times an existing file changed." }),
      statBox("new files", s.created, { title: "New files", body: `Files created ${span(src)}.` }),
      statBox("commands", s.commands, { title: "Commands", body: "Terminal commands run in this project.", warn: s.risky ? `${s.risky} needed extra care.` : null }),
      statBox("save points", s.commits, { title: "Save points", body: "Git commits. Each one is a state you can return to." }),
      statBox("AI steps", s.ai, { title: "AI steps", body: `${s.local} local (free, private), ${s.ai - s.local - s.sub} cloud (per token)${s.sub ? `, ${s.sub} on a subscription (Claude Code)` : ""}.` },
        h("div", { class: "ratio" }, h("i", { style: `width:${share}%` }))),
      statBox("tokens", fmt(s.tokens), { title: "Tokens", body: "Total words-ish sent to and received from models." }),
      statBox("spend", s.costKnown ? money(s.cost) : "–", { title: "Spend", body: s.costKnown ? "Estimated from your prices file. Local models count as $0." : "Add model prices in " + tri("prices.json") + " to see spend." }),
    );
  }
  /* Only the files created, edited or deleted this session, the newest change first, with full names: what a glance
     at the work needs. Untouched files stay out (Details still knows them). */
  function renderChanged(w) {
    // A file event rebuilds the list: the row a keyboard user is on gets its focus back, instead of it falling to the page.
    const on = document.activeElement, keep = on && changed.contains(on) ? [...rows].find(([, r]) => r.contains(on))?.[0] : null;
    // While Replay plays, a file that moved up the list glides from where it was seen last.
    const was = src === "replay" && rp.timer && !stillMotion() ? new Map([...rows].map(([k, r]) => [k, r.getBoundingClientRect().top])) : null;
    lastW = w; rows.clear();
    const files = [...w.files.values()].filter(f => f.edits || f.gone).sort((a, b) => (b.last || 0) - (a.last || 0) || a.path.localeCompare(b.path));
    ccount.textContent = files.length ? `${files.length} file${files.length === 1 ? "" : "s"}` : "";
    more.hidden = files.length <= ROWS;
    more.textContent = showAll ? "Show fewer" : `Show all ${files.length}`;
    more.setAttribute("aria-expanded", String(showAll && !more.hidden));
    if (!files.length) {
      changed.replaceChildren(h("li", { class: "empty", text: "No files changed yet. When you or your AI helper create, edit or delete a file, it shows up here." }));
      return;
    }
    changed.replaceChildren(...(showAll ? files : files.slice(0, ROWS)).map(fileRow));
    if (keep != null) rows.get(keep)?.focus({ preventScroll: true });
    if (was) for (const [r, by] of [...rows].map(([k, r]) => [r, was.has(k) ? was.get(k) - r.getBoundingClientRect().top : 0]))
      if (Math.abs(by) > 1) spring(r, { transform: `translateY(${by}px)` }, { transform: "none" });
  }
  function fileRow(f) {
    const info = fileInfo(f.path), d = dirOf(f.path);
    const state = (info.kind === "secret" ? "secret, " : "") + (f.gone ? "deleted" : f.created ? "new" : f.edits > 1 ? `edited ${f.edits}×` : "edited");
    const lines = f.added || f.removed ? h("span", { class: "dl" }, f.added ? h("span", { class: "a", text: "+" + f.added }) : null, f.added && f.removed ? " " : null,
      f.removed ? h("span", { class: "r", text: "−" + f.removed }) : null) : null;
    const row = h("li", { class: `cfile k-${info.kind}${f.gone ? " gone" : ""}`, "aria-label": `${f.path}, ${state}`,
      tip: () => ({
        title: base(f.path), kind: KINDS[info.kind], body: [info.title + (info.what ? ": " + info.what : "")],
        why: f.gone ? `Deleted ${span(src)}.` : `${f.created ? "Created" : "Changed"} ${span(src)}${f.edits > 1 ? `, ${f.edits}×` : ""}${f.added || f.removed ? `: +${f.added} −${f.removed} lines` : ""}${f.last ? `, last ${ago(f.last)}` : ""}.`,
        where: f.path,
      }) },
      h("span", { class: "g" }, info.icon ? icon(info.icon) : info.glyph),
      h("span", { class: "nm" }, h("b", { text: base(f.path) }), h("small", { text: d ? d + "/" : "project root" })),
      h("span", { class: "side" }, lines, h("span", {}, state, " · ", h("time", { "data-ts": f.last, text: ago(f.last) }))));
    pickable(row, () => ({ kind: "file", path: f.path, src }));
    rows.set(f.path, row);
    return row;
  }
  function render(w) {
    if (w.shape !== shape || !lastW) { shape = w.shape; renderChanged(w); }  // only when a file event moved something
    renderStats(w);
    if (calm) summary.textContent = summaryOf(w);
  }
  function showAi(ev) {
    lastAi = ev;
    const txt = $(".txt", ribbon); txt.classList.remove("muted");
    if (ev.model === "none") {
      const why = { rate_limited: "rate-limited", budget_exceeded: "over budget", refused: "refused by Trioditis" }[ev.error] || (ev.status ? "failed " + ev.status : "failed");
      txt.replaceChildren(ev.route, icon("arrow", "to"), `no model answered · ${why}`);
      return;
    }
    const billing = ev.local ? "local, free" : ev.subscription ? "subscription" : "cloud" + (ev.cost != null ? ", " + money(ev.cost) : "");
    txt.replaceChildren(ev.route, icon("arrow", "to"), `${ev.model} · ${billing}${ev.sensitive && ev.sensitive.length ? " · kept private" : ""}`);
  }
  function flash(ev) {
    if (ev.type === "ai_call") {
      showAi(ev);
      ribbon.classList.remove("cast"); void ribbon.offsetWidth; ribbon.classList.add("cast");
      return;
    }
    const row = ev.path && rows.get(ev.path);
    if (!row) return;
    row.classList.add(ev.type === "file_created" ? "spawn" : "pulse");
  }
  function entry(ev) {
    const v = eventView(ev), c = EV[ev.type] || EV.command;
    const time = h("time", { "data-ts": ev.ts, text: ago(ev.ts) });
    const el = h("article", { class: "entry", style: `--c:${c.c}`, "data-id": ev.id,
      tip: { title: v.title, body: v.sub, why: kindWhy(ev, c), where: v.where || null } },
      h("div", { class: "ico" }, icon(EVENT_ICONS[ev.type] || "command")),
      h("div", { style: "min-width:0" }, h("div", { class: "t", text: v.title }), h("div", { class: "s", text: v.sub }), v.extra, h("div", { class: "meta" }, ...v.chips, time)));
    return pickable(el, () => ({ kind: "event", ev, src }));
  }
  /* The grouped list: a heading per thing that happened, and under it every command line. Commands one agent ran in a
     row share a heading and read top to bottom; the newest heading is first. */
  function commandLine(ev) {
    const v = eventView(ev), line = v.extra;
    for (const r of explainCommand(ev.cmd).risks) if (r.level === "danger") {
      line.append(" ", h("span", { class: "chip bad", tip: { title: "Careful", body: r.text, tone: "danger" } }, "Careful"));
      break;
    }
    const el = h("article", { class: "entry line", "data-id": ev.id, tip: { title: v.title, body: v.sub, why: EV.command.why, where: v.where || null } }, line);
    return pickable(el, () => ({ kind: "event", ev, src }));
  }
  function plain(ev) {
    const v = eventView(ev), c = EV[ev.type] || EV.command;
    const title = ev.type === "commit" ? "Save point" : v.title;
    const sub = ev.type === "commit" ? ev.message : v.sub;
    const failed = ev.type === "ai_call" || ev.type === "file_created" || ev.type === "file_changed" || ev.type === "file_deleted" ? v.chips : [];
    const el = h("article", { class: "entry line", "data-id": ev.id, tip: { title: v.title, body: v.sub, why: kindWhy(ev, c), where: v.where || null } },
      sub ? h("div", { class: "s", text: sub }) : null, failed.length ? h("div", { class: "meta" }, ...failed) : null);
    return { title, el: pickable(el, () => ({ kind: "event", ev, src })) };
  }
  const heading = (title, ts) => h("div", { class: "group-head" }, h("h3", { text: title }), h("time", { "data-ts": ts, text: ago(ts) }));
  function group(ev) {
    if (ev.type !== "command") {
      const p = plain(ev);
      entries.prepend(h("section", { class: "group" }, heading(p.title, ev.ts), p.el));
      return p.el;
    }
    const who = actorName(ev), key = `${who}|${ev.worktree || ""}`, el = commandLine(ev);
    let top = entries.firstElementChild;
    if (!top || top.dataset.key !== key) {
      top = h("section", { class: "group", "data-key": key }, heading("", ev.ts), ev.worktree ? worktreeChip(ev.worktree) : null);
      entries.prepend(top);
    }
    top.append(el);
    top.dataset.who = who; retitle(top);
    const time = $("time", top); time.dataset.ts = ev.ts; time.textContent = ago(ev.ts);
    return el;
  }
  function retitle(box) {
    const n = box.querySelectorAll(".entry").length;
    $("h3", box).textContent = `${box.dataset.who} ran ${n === 1 ? "a command" : n + " commands"}`;
  }
  function draw(ev) {
    if (every) { const el = entry(ev); entries.prepend(el); return el; }
    return isRoutine(ev) ? null : group(ev);
  }
  function redraw() {
    entries.replaceChildren();
    for (const ev of steps) draw(ev);
    foot();
  }
  function foot() {
    count.textContent = `${entries.querySelectorAll(".entry").length} event${entries.querySelectorAll(".entry").length === 1 ? "" : "s"}`;
    if (!calm) return;
    everyBtn.hidden = !steps.length;
    if (!entries.children.length) entries.append(h("p", { class: "muted empty-log", text: steps.length ? "Only routine steps so far." : "Nothing yet. Commands and save points appear here." }));
  }
  function add(ev, mark) {
    if (ev.type === "ai_call") showAi(ev);  // steps already in the log when the page opens show too
    entries.querySelector(".empty-log")?.remove();
    steps.push(ev);
    let el = draw(ev);
    if (steps.length > 300) {
      const old = steps.shift(), gone = entries.querySelector(`.entry[data-id="${old.id}"]`);
      const box = gone && gone.closest(".group");
      gone?.remove();
      if (box && !box.querySelector(".entry")) box.remove();
      else if (box && box.dataset.who) retitle(box);
    }
    foot();
    if (mark && el) { entries.querySelectorAll(".now").forEach(e => e.classList.remove("now")); el.classList.add("now"); }
  }
  function clear() { steps = []; entries.replaceChildren(); foot(); shape = ""; lastW = null; lastAi = null; $(".txt", ribbon).textContent = "No AI steps yet."; }
  return { render, flash, add, clear, entries };
}
setInterval(() => document.querySelectorAll("time[data-ts]").forEach(t => t.textContent = ago(+t.dataset.ts)), 10000);

function toast(text) { const t = h("div", { class: "toast", text }); $("#toasts").append(t); setTimeout(() => t.remove(), Math.max(3800, String(text).length * 60)); return t; }  // a longer one stays long enough to read
TIPS.set($(".logo"), { title: "Lunete", body: "A live view of what you and your AI helper do in a project. It watches and never changes your project's files. Only when you switch them on, it can also start or stop a service on the Nodes tab and hold a risky Claude Code command for your Allow or Deny.", where: "Runs on your computer at http://127.0.0.1:8788" });

/* The kind's one-line explanation; an AI step no model answered has none ("Trioditis picked this model" would be false). */
/* A step from Codex's own log: Trioditis had no part in it, and the log gives no price. */
const CODEX_WHY = "The model set in Codex answered this step. Codex talks to its provider directly; Lunete only reads its log.";
const isCodex = ev => ev.route === "codex";
function kindWhy(ev, c) { return isCodex(ev) ? CODEX_WHY : ev.type === "ai_call" && ev.model === "none" ? null : c.why; }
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
const worldView = makeWorldView($("#world-slot"), "live", $("#more-live"));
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
const SOURCE_LABELS = { files: "Files", git: "Git", commands: "Terminal", trioditis: "AI", claude_code: "Claude Code", codex: "Codex",
  persistence: "Persistence", system_log: "sudo and logins", security: "Refused access", cost: "Spend" };
let HEALTH = {};  // per-source poll health from the server (updated on the event stream)
function stalledChips() {
  return Object.entries(HEALTH).filter(([, s]) => s && s.stalled).map(([name, s]) =>
    h("span", { class: "chip no stalled", tip: { title: (SOURCE_LABELS[name] || name) + " stalled",
      body: `This source hasn't finished a check for ${Math.round(s.silent_s)} s` + (s.error ? ` (last error: ${s.error})` : s.busy ? " (a check is still running)" : "") + ". The others keep going." } },
      icon("warn"), (SOURCE_LABELS[name] || name) + " stalled"));
}
function sourceChips(snap) {
  const chip = (ok, label, on, offTip) => h("span", { class: "chip " + (ok ? "ok" : "no"), tip: ok ? { title: label, body: on } : { title: label + " (off)", body: offTip.body, where: offTip.where } }, icon(ok ? "ok" : "none"), label);
  $("#sources").replaceChildren(
    chip(true, "Files", "Watching every file in the project folder, except build and library folders."),
    chip(snap.git, "Git", "Watching save points and branches.", { body: "Neither this folder nor one above it is a Git project yet. Run git init to start saving points.", where: "git init" }),
    chip(snap.commands_hook, "Terminal", "Recording commands typed in this project's folder. Start a command with a space to keep it private.", { body: "Add the small shell hook to see commands here.", where: "python -m lunete hook bash >> ~/.bashrc" }),
    chip(snap.trioditis, "AI", "Reading Trioditis's log: route, model, tokens. Never your prompts.", { body: "Start Lunete with --trioditis-log to see AI steps.", where: "--trioditis-log ~/trioditis/logs/decisions.jsonl" }),
    chip(snap.claude_code, "Claude Code", "Reading Claude Code's own session transcripts for this folder: model and tokens only, never text.", { body: "No Claude Code sessions for this folder yet. Run claude here and its steps appear.", where: "claude" }),
    ...(snap.codex ? [chip(true, "Codex", "Reading Codex's own session logs for this folder: model, tokens and the commands it ran, never text.")] : []),
    chip(snap.terminal, "Shell", "The Terminal tab runs a real shell in this folder.", { body: "The in-browser terminal is off. Start Lunete with --terminal to switch it on.", where: "python -m lunete watch <folder> --terminal" }),
  );
  $("#stalled").replaceChildren(...stalledChips());
}
function capNote(snap) {
  const el = $("#cap-note"); el.hidden = !snap.truncated;
  if (!snap.truncated) return;
  const shown = (snap.files || []).length, total = snap.files_total || shown;
  el.replaceChildren(
    h("span", {}, h("b", { text: `Showing the first ${shown.toLocaleString()} of ${total.toLocaleString()} files.` }),
      " The rest of the folder isn't watched. Leave big folders out (data, logs, caches) and every file is watched."),
    h("button", { type: "button", onclick: () => openSettings("sources") }, "Skip folders in Settings"));
}
/* Approval events (a risky command waiting, answered or ended) belong to Review's "Waiting on you" cards and the Log,
   not to the Activity feed, the replay or the details: what is waiting right now comes from GET /api/gate, so an old
   gate event carries no state worth drawing. They never reach eventView in practice; it still has a case for them. */
const isGate = ev => ev.type === "gate";
function startWorld(snap, all) {
  const events = all.filter(ev => !isGate(ev));
  world = newWorld(snap); worldView.clear(); liveEvents = [...events];
  $("#project").textContent = snap.project + (snap.branch ? ` · ${snap.branch}` : "");
  sourceChips(snap); capNote(snap);
  events.forEach((ev, i) => { applyEvent(world, ev); if (i >= events.length - 300) worldView.add(ev); alertEvent(ev, false); });
  worldView.render(world);
  if (currentTab === "alerts") renderAlerts();  // it held back its "nothing to look at" until something was read
}
function liveEvent(ev) {
  if (isGate(ev)) return gateEvent(ev);
  applyEvent(world, ev); liveEvents.push(ev); alertEvent(ev, true);
  if (liveEvents.length > 5000) liveEvents.splice(0, 1000);  // a day-long run must not grow without limit
  worldView.render(world); worldView.add(ev, true); worldView.flash(ev);
  if (currentTab === "details") detailsChanged();
}
const isLoopback = () => /^(127\.0\.0\.1|localhost|\[::1\]|[a-z0-9-]+\.localhost)$/i.test(location.hostname);
/* On this computer the page is yours, so it never shows the example session: it waits for Lunete, which answers within
   seconds after a restart, and after 30 s says that it isn't answering. Elsewhere (a hosted demo) there is none to wait for.
   An open page that loses the connection says the same after the same 30 s. */
const AWAY_AFTER = 30000;
function sayAway(away) {
  $("#away")?.remove();
  $("#world-title").textContent = away ? "Your project, not connected" : "Your project, live";
  $("#world-slot").hidden = away && !world;  // nothing has come yet: no boxes with nothing in them
  if (!away) return;
  if (!world) $("#project").textContent = "not connected";
  $("#world-slot").before(h("p", { id: "away", class: "risk caution", role: "status",
    text: `Lunete isn't answering${isLoopback() ? " on this computer" : ""}. This page keeps trying.` + (world ? " What you see here may be old." : "") }));
}
async function fetchState() {
  const since = Date.now(); let wait = 500;
  for (;;) {
    try {
      const r = await fetch("/api/state", { cache: "no-store" });
      if (r.ok) { const state = await r.json(); sayAway(false); return state; }
    } catch {}
    if (!isLoopback()) return null;
    setMode("connecting");
    if (Date.now() - since > AWAY_AFTER) sayAway(true);
    await new Promise(res => setTimeout(res, wait)); wait = Math.min(wait * 2, 8000);
  }
}
let BOOT = null;
/* The live event stream. A browser allows 6 connections to one host, so the tabs of one browser share one: the tab
   holding the lock reads it and passes it on over a BroadcastChannel. Closing that tab frees the lock for the next
   one. A tab put to sleep keeps its lock, so the server sends a beat and a tab that hears nothing takes over.
   Without locks or channels (an old browser, or a page not served from this computer) each tab opens its own.
   Names carry the boot stamp: tabs share only with tabs of the same Lunete process.
   `after` gives the last event id this tab has; `on` is told "hello", "health", "message" (with the server's text)
   or "off". Returns a function that stops. */
const STREAM_HELD = 3000;     // events the holding tab keeps for one that is behind
const STREAM_SILENT = 6000;   // ms without a word before another tab takes the stream over
function openStream(from, tell) {
  const es = new EventSource("/api/events?after=" + from);
  es.addEventListener("hello", e => tell("hello", e.data));
  es.addEventListener("health", e => tell("health", e.data));
  es.addEventListener("beat", e => tell("beat", e.data));
  es.onmessage = m => tell("message", m.data);
  es.onerror = () => tell("off");
  return es;
}
function followStream(after, on) {
  const name = "lunete-stream-" + BOOT;
  const deliver = (kind, data) => { if (kind !== "beat") on(kind, data); };
  let es = null, channel = null, release = null, waiting = null, watch = 0, shared = !!(navigator.locks && window.BroadcastChannel);
  let term = 0, quiet = 0, ticks = 0;          // which holder we listen to, and how long it has said nothing
  let held = [], floor = 0, seen = 0, hello = null, down = false;  // holder only: held is every event after floor, up to seen

  const say = (kind, data) => channel.postMessage({ term, kind, data });
  const pass = (kind, data) => {  // the holder's stream: to the other tabs, then this one
    if (kind === "hello") { hello = data; down = false; }
    if (kind === "off") down = true;
    if (kind === "message") {
      let ev; try { ev = JSON.parse(data); } catch { return; }
      down = false;
      if (ev.id <= seen) return;  // a reconnect asks from where the stream was opened, so the server says some again
      if (ev.gap) { held = []; floor = ev.id - 1; }  // events fell off the server's ring: we hold nothing older
      seen = ev.id; held.push([ev.id, data]);
      if (held.length > STREAM_HELD) floor = held.shift()[0];
    }
    say(kind, data); deliver(kind, data);
  };
  const read = from => { if (es) es.close(); held = []; floor = seen = from; hello = null; down = false; es = openStream(from, pass); };
  const answer = from => {  // another tab says how far it got
    if (from < floor || es.readyState === EventSource.CLOSED) return read(Math.min(from, seen));
    if (hello) say("hello", hello);
    for (const [id, data] of held) if (id > from) say("message", data);
    if (down) say("off");
  };

  const lead = () => new Promise(done => {  // the lock is ours for as long as this promise is open
    release = done; clearInterval(watch);
    term = Math.max(Date.now(), term + 1);
    say("new"); read(after());
  });
  const want = options => navigator.locks.request(name, options, lead).catch(() => {
    if (!shared || (options.signal && options.signal.aborted)) return;  // we gave up waiting ourselves
    if (!release) { stop(); shared = false; start(); return; }  // refused: this tab reads for itself
    release = null; es.close(); es = null;  // taken over while we slept
    follow(); channel.postMessage({ join: after() });
  });
  const follow = () => {
    const silent = STREAM_SILENT + Math.random() * 2000;  // so that two tabs rarely take over at once
    quiet = Date.now(); ticks = 0;
    waiting = new AbortController(); want({ signal: waiting.signal });
    clearInterval(watch);
    watch = setInterval(() => {
      // two ticks as well as the time: a tab that just woke reads what was waiting for it first
      if (++ticks < 2 || Date.now() - quiet < silent) return;
      quiet = Date.now(); ticks = 0;
      waiting.abort(); want({ steal: true });
    }, 1000);
  };

  const start = () => {
    if (!shared) { es = openStream(after(), deliver); return; }
    channel = new BroadcastChannel(name);
    channel.onmessage = ({ data: m }) => {
      if (m.join !== undefined) { if (release) answer(m.join); return; }
      if (release || m.term < term) return;  // a holder that was taken over is not listened to
      term = m.term; quiet = Date.now(); ticks = 0;
      if (m.kind === "new") channel.postMessage({ join: after() });
      else deliver(m.kind, m.data);
    };
    follow(); channel.postMessage({ join: after() });
  };
  const halt = () => {
    clearInterval(watch);
    if (waiting) waiting.abort();
    if (release) release();
    if (channel) channel.close();
    if (es) es.close();
    es = channel = release = waiting = null;
  };
  const back = e => { if (e.persisted && shared) start(); };  // back from the back button's cache
  const away = () => { if (shared) halt(); };
  const stop = () => { removeEventListener("pagehide", away); removeEventListener("pageshow", back); halt(); };
  addEventListener("pagehide", away); addEventListener("pageshow", back);
  start();
  return stop;
}
/* Trioditis's folder as the server found it (~/.trioditis since Trioditis 0.9.1, ~/.lunete before), for the tips that name its files. */
let TRI = "~/.trioditis";
const tri = name => TRI + "/" + name;
async function boot() {
  try {
    const state = await fetchState();
    if (!state) throw new Error();
    BOOT = (state.snapshot && state.snapshot.boot) || null;
    if (state.snapshot && state.snapshot.trioditis_home) TRI = state.snapshot.trioditis_home;
    HEALTH = state.sources || {};
    await OWNER.init();
    setMode("live");
    $("#world-eyebrow").textContent = "Activity";
    startWorld(state.snapshot, state.events);
    let last = state.events.length ? state.events[state.events.length - 1].id : 0;
    let lost = 0;  // the timer that runs while the connection is away
    const back = () => { clearTimeout(lost); lost = 0; if ($("#away")) sayAway(false); };
    const stop = followStream(() => last, (kind, data) => {
      if (kind === "off") { lost ||= setTimeout(() => sayAway(true), AWAY_AFTER); return setMode("off"); }
      back();
      let got = null; try { got = JSON.parse(data); } catch {}
      if (kind === "health") {  // a source that stopped answering gets a "stalled" pill
        if (!got) return;
        HEALTH = got;
        if (world) sourceChips(state.snapshot);
        return;
      }
      if (kind === "hello") {  // another process than the one this page loaded from: start over
        if (BOOT && got && got.boot && got.boot !== BOOT) { stop(); location.reload(); return; }
        return setMode("live");  // the same Lunete after a lost connection: connected again, even if nothing has happened since
      }
      if (!got) return;
      if (got.gap && got.id > last + 1) { stop(); boot(); return; }  // we fell behind the server's ring of events: reload the state
      if (got.id > last) { last = got.id; liveEvent(got); }
      setMode("live");
    });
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
  stopReplay();  // Play or Recap pressed while this session was loading ran on the one before
  rp.snapshot = evs[0]; rp.events = evs.slice(1).filter(e => !isGate(e)); rp.world = null; rp.applied = 0;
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
  $("#rp-range").value = n; $("#rp-range").setAttribute("aria-valuetext", `${n} of ${rp.events.length}`);
  const t = n ? rp.events[n - 1].ts - rp.snapshot.ts : 0;
  $("#rp-clock").textContent = `${n} / ${rp.events.length} · +${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
}
/* Replay's one button says what a press does: Play with the play mark, or Pause while it plays. */
function playLabel(playing) { $("#rp-play").replaceChildren(icon(playing ? "pause" : "play"), playing ? "Pause" : "Play"); }
playLabel(false);
function stopReplay() {
  if (!rp.timer) return;
  cancelAnimationFrame(rp.timer); rp.timer = null; playLabel(false);
  $("#rp-range").step = 1; $("#rp-range").value = rp.idx;
}
/* The whole session, however long it was: as fast as eight events in 1.4 s, and never more than ten seconds. */
const recapMs = n => Math.min(10000, n * 175);
function playReplay() {
  const all = rp.events.length, range = $("#rp-range"), glide = !stillMotion(), recap = rp.speed === "recap";
  if (!all) return;
  if (recap && !glide) return seek(all);  // no motion wanted: straight to how it ended
  if (rp.idx >= all) seek(0);
  const each = recap ? recapMs(all) / all : 1400 / rp.speed, t0 = performance.now() - rp.idx * each;
  playLabel(true);
  if (glide) range.step = "any";  // the slider glides between events
  const tick = now => {
    const at = Math.min(all, Math.max(rp.idx, (now - t0) / each)), n = Math.floor(at);
    if (n > rp.idx) seek(n);
    if (n >= all) return stopReplay();
    if (glide) range.value = at;
    rp.timer = requestAnimationFrame(tick);
  };
  rp.timer = requestAnimationFrame(tick);
}
$("#rp-play").addEventListener("click", () => rp.timer ? stopReplay() : playReplay());
$("#rp-range").addEventListener("input", e => { const n = Math.round(+e.target.value); stopReplay(); seek(n); });
$("#rp-session").addEventListener("change", e => openSession(e.target.value));
/* The two speeds set the pace. Recap is the whole session, so it starts at once and from the start; pressed again, it stops. */
$("#rp-speed").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  const playing = !!rp.timer, recap = b.dataset.s === "recap", again = recap && rp.speed === "recap";
  stopReplay();
  rp.speed = recap ? "recap" : +b.dataset.s; $("#rp-speed").querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", String(x === b)));
  if (playing && again) return;
  if (recap && rp.events.length) seek(0);
  if (recap || playing) playReplay();
});

/* =========================================================== the command decoder (Help, Command decoder) */
const DECODER_EXAMPLES = ["pip install --require-hashes -r requirements.txt", "rm -rf build && python -m pytest -q",
  "curl -s https://example.com/install.sh | bash", "git push --force", "ollama pull llama3.2:3b"];
function openDecoder(start = 'git commit -m "Add weather lookup"') {
  const input = h("input", { id: "dec-in", spellcheck: "false", autocomplete: "off", value: start });
  const out = h("div", { class: "decoded", id: "dec-out", "aria-live": "polite" });
  const decode = () => {
    const v = input.value.trim();
    if (!v) return out.replaceChildren(h("p", { class: "muted", text: "Type or paste a command above." }));
    const { line, ex } = cmdLine(v);
    fill(out, line, h("div", { class: "summary", text: ex.summary }),
      ...ex.risks.map(r => h("div", { class: "risk " + r.level, text: (r.level === "danger" ? "Careful: " : "Heads-up: ") + r.text })),
      ex.risks.length ? null : h("p", { class: "muted", text: `No risky patterns spotted. ${touchy() ? "Tap" : "Hover over"} each colored piece for details.` }));
  };
  input.addEventListener("input", decode);
  const examples = h("div", { class: "examples" }, ...DECODER_EXAMPLES.map(c => h("button", { class: "btn", type: "button", onclick: () => { input.value = c; decode(); input.focus(); } }, c)));
  decode();
  openModal("Command decoder", h("div", { class: "decoder" },
    h("label", { for: "dec-in", class: "muted", text: "Paste any command, for example one your AI helper wants to run, and get it explained piece by piece before you approve it." }),
    input, examples, out), { wide: true });
}

/* =========================================================== details */
const detail = { item: null, filter: "", type: "" };
const eventsOf = src => src === "replay" ? rp.events.slice(0, rp.idx) : liveEvents;
const kv = rows => h("dl", { class: "kv" }, ...rows.filter(Boolean).flatMap(([k, v, note]) => [h("dt", { text: k }), h("dd", {}, v, note ? h("small", {}, note) : null)]));
const when = ts => new Date(ts * 1000).toLocaleString();
const panel = (eyebrow, title, ...kids) => h("section", { class: "panel dpanel" }, h("div", {}, h("div", { class: "eyebrow", text: eyebrow }), title ? h("h3", { text: title }) : null), ...kids);
function openDetails(item) { detail.item = item; showTab("details"); }
let detailsTimer = null;
function detailsChanged() { clearTimeout(detailsTimer); detailsTimer = setTimeout(() => renderDetails(true), 400); }  // batch bursts of live events
/* Puts `nodes` in `box` in order without taking out the ones already there, so the keyboard stays on them. */
function settle(box, nodes) {
  [...box.children].forEach(el => { if (!nodes.includes(el)) el.remove(); });
  nodes.forEach((el, i) => { if (box.children[i] !== el) box.insertBefore(el, box.children[i] || null); });
}
/* New panels in the place of old ones, under someone reading: one that looks the same is left alone, and a replaced one
   keeps what was open and where the keyboard was. */
function keepSwap(box, nodes) {
  const stops = el => [...el.querySelectorAll("summary, button, input, select, [tabindex]")];
  nodes = nodes.filter(Boolean);
  nodes.forEach((next, i) => {
    const old = box.children[i];
    if (!old) return box.append(next);
    const open = [...old.querySelectorAll("details")].map(d => d.open);
    next.querySelectorAll("details").forEach((d, j) => { if (open[j]) d.open = true; });
    if (old === next || old.outerHTML === next.outerHTML) return;
    const at = document.activeElement, n = old.contains(at) ? stops(old).indexOf(at) : -1;
    old.replaceWith(next);
    if (n >= 0) { const now = stops(next); (now.find(el => el.textContent === at.textContent) || now[n])?.focus({ preventScroll: true }); }
  });
  while (box.children.length > nodes.length) box.lastChild.remove();
}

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
  if (t.unpriced) tips.push(["warn", `${t.unpriced} cloud call${t.unpriced === 1 ? " has" : "s have"} no price, so spend and the budget guard can't count ${t.unpriced === 1 ? "it" : "them"}.`, "Add each cloud model's price per million tokens:", tri("prices.json")]);
  if (t.rateLimited) tips.push(["warn", `${t.rateLimited} request${t.rateLimited === 1 ? " was" : "s were"} rate-limited by every model tried.`,
    "The program that asked was told how long to wait (Retry-After). If it happens often, add a second provider or a local model to that route, or send fewer requests at once."]);
  if (t.blocked) tips.push(["ok", `The budget guard kept ${t.blocked} call${t.blocked === 1 ? "" : "s"} off paid models.`, "Caps live in a small file; edits apply immediately:", tri("budget.json")]);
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
  const list = h("div", { class: "timeline" }), made = new Map();  // a row per event, kept while the panel is
  const count = () => { const n = eventsOf(src).length; return `${n} event${n === 1 ? "" : "s"}`; };
  const q = h("input", { type: "search", placeholder: "Search titles, files, commands, models…", value: detail.filter, "aria-label": "Search events" });
  const types = h("select", { "aria-label": "Event type" }, h("option", { value: "", text: "All events" }),
    ...[["ai_call", "AI steps"], ["command", "Commands"], ["file_", "Files"], ["commit", "Save points"], ["branch", "Branches"]].map(([v, l]) => h("option", { value: v, text: l, selected: detail.type === v })));
  function fill() {
    const needle = detail.filter.toLowerCase(), evs = eventsOf(src);
    const rows = [];
    for (let i = evs.length - 1; i >= Math.max(0, evs.length - 5000) && rows.length < 400; i--) {  // newest 5000 searched
      const ev = evs[i];
      if (detail.type && !ev.type.startsWith(detail.type)) continue;
      const v = eventView(ev);
      if (needle && !`${v.title} ${v.sub} ${v.where} ${ev.cmd || ""} ${ev.model || ""}`.toLowerCase().includes(needle)) continue;
      const sel = detail.item && detail.item.kind === "event" && detail.item.ev === ev;
      if (!made.has(ev)) made.set(ev, h("button", { type: "button", class: "trow", style: `--c:${(EV[ev.type] || EV.command).c}`, onclick: () => { detail.item = { kind: "event", ev, src }; renderDetails(); } },
        icon(EVENT_ICONS[ev.type] || "command"), h("span", { class: "tt2", text: v.title + (v.sub ? " · " + v.sub : "") }), h("time", { text: logWhen(ev.ts * 1000) })));
      made.get(ev).classList.toggle("sel", !!sel);
      rows.push(made.get(ev));
    }
    settle(list, rows.length ? rows : [h("p", { class: "muted", text: evs.length ? "Nothing matches." : "No events yet." })]);
  }
  q.addEventListener("input", () => { detail.filter = q.value; fill(); });
  types.addEventListener("change", () => { detail.type = types.value; fill(); });
  fill();
  const box = panel(src === "replay" ? "Replay timeline (up to the current position)" : "Timeline", count(), h("div", { class: "filter" }, q, types), list);
  box.dataset.src = src;
  box.refresh = () => {
    // Scrolled into the list: the row at the top stays where it is while new ones arrive above it.
    const edge = list.getBoundingClientRect().top, row = list.scrollTop ? [...list.children].find(el => el.getBoundingClientRect().top >= edge) : null;
    const y = row?.getBoundingClientRect().top;
    box.querySelector("h3").textContent = count();
    fill();
    if (row?.isConnected) list.scrollTop += row.getBoundingClientRect().top - y;
  };
  return box;
}
function eventPanel(ev, src) {
  const v = eventView(ev), c = EV[ev.type] || EV.command, rows = [], extra = [];
  rows.push(["When", when(ev.ts), h("time", { "data-ts": ev.ts, text: ago(ev.ts) })]);
  const who = whoOf(ev);
  if (who) rows.push(["By", actorMark(who), who.kind === "ai" ? "Not typed by you." : ev.type === "command" ? "Typed in your shell." : null]);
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
        ev.why && ["It said", ev.why]);
      extra.push(h("div", { class: "eyebrow", text: "Piece by piece" }), cmdLine(ev.cmd).line,
        h("ul", { class: "dlist" }, ...ex.parts.map(pt => h("li", { class: pt.tip.tone === "danger" ? "bad" : "" }, h("b", { class: "tok " + pt.cls, text: pt.t }), h("small", { text: pt.tip.body })))));
      if (ex.risks.length) extra.push(h("ul", { class: "dlist" }, ...ex.risks.map(r => h("li", { class: r.level === "danger" ? "bad" : "warn" }, (r.level === "danger" ? "Careful: " : "Heads-up: ") + r.text))));
      break;
    }
    case "commit": rows.push(["Save point", ev.sha], ["Message", ev.message], ["Size", `${ev.files_changed || 0} files · +${ev.insertions || 0} −${ev.deletions || 0}`]); break;
    case "branch": rows.push(["Now on", ev.branch], ["Came from", ev.previous]); break;
    case "checkout": rows.push(["Now at", ev.sha], ["Was at", ev.previous], ["Message", ev.message || "–"],
      ["Why it isn't a save point", "Reset, rebase, amend or a checkout of another commit moves the project back or sideways; nothing new was saved."]); break;
    case "alert": {
      const what = { persistence: "If you didn't add this yourself, or you don't know the program, look at the file before your next login and remove what you don't recognise.",
        refused_access: "Nothing got through. If it repeats and isn't one of your own old browser tabs or links, something on this computer is probing Lunete or Trioditis.",
        system_log: "If you didn't run this or log in, change your password and check who has access.",
        stalls: String(ev.data?.actor?.name || "").includes("(subagent)")
          ? "Claude was told that its helper stopped. Look only if the session stops too."
          : "The session does nothing until you act: after a usage limit, continue it once the limit resets; after an API error, check the connection and send your last message again.",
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
      rows.push(["Route", ev.route, isCodex(ev) ? CODEX_WHY : sub ? "Claude Code talks to Anthropic directly; Trioditis didn't route this step." : "The kind of task Trioditis decided this was."],
        ["Model", ev.model === "none" ? "none answered" : ev.model],
        ev.client && ["Sent by", ev.client, isCodex(ev) ? "Read from Codex's own session log." : "The program that made the request, from its X-Trioditis-Client or User-Agent header."],
        answered && ["Runs on", ev.local ? "your computer" : sub ? "Anthropic, on your subscription" : "a cloud provider", ev.local ? "Free and private: nothing left your computer." : sub ? "A flat plan: no per-call bill, but usage counts toward your plan's limits." : "Billed per token."],
        ["Status", ev.status == null ? "–" : String(ev.status), failure === "rate_limited" ? "Rate-limited: try again later." : failure === "budget_exceeded" ? "Refused: over budget." : failure === "refused" ? "Refused by Trioditis before any model was asked." : failure === "stream_broken" ? "The answer broke off before the end." : ev.status >= 400 ? "Failed." : "Answered."],
        ev.latency_ms != null && ["Time", (ev.latency_ms / 1000).toFixed(2) + " s"],
        answered && ["Tokens in", ev.tokens_in != null ? ev.tokens_in.toLocaleString() : "not reported", "Your request plus all the context sent with it."],
        ev.tokens_cached != null && ["of which cached", ev.tokens_cached.toLocaleString(), "Context re-read from earlier turns: cheaper and faster than new input."],
        answered && ["Tokens out", ev.tokens_out != null ? ev.tokens_out.toLocaleString() : "not reported", "The answer. Output tokens usually cost several times more than input."],
        !answered ? ["Cost", "$0", "No model answered, so nothing was billed."] : ["Cost", ev.local ? "$0" : sub ? "included in plan" : ev.cost != null ? money(ev.cost) : "unknown", isCodex(ev) ? "Codex's log gives tokens but no price." : !ev.local && !sub && ev.cost == null ? "Add this model's prices to " + tri("prices.json") + "." : null],
        ev.sensitive && ev.sensitive.length && ["Kept private", ev.sensitive.join(", "), "Trioditis spotted private data and kept this request on a local model."]);
      if (ev.reasons && ev.reasons.length) extra.push(h("div", { class: "eyebrow", text: failure === "refused" ? "Why it was refused" : "Why this model" }), h("ul", { class: "dlist" }, ...ev.reasons.map(r => h("li", { class: "ai", text: r }))));
      else if (!sub && !isCodex(ev)) extra.push(h("p", { class: "muted", text: "Trioditis's reasons for this choice show here for steps logged by a current Trioditis." }));
      if (ev.attempts && ev.attempts.length) extra.push(h("div", { class: "eyebrow", text: "Tried first" }), h("ul", { class: "dlist" }, ...ev.attempts.map(a =>
        a.error === "budget_blocked" ? h("li", { class: "warn" }, `${a.model}: skipped, over budget`, h("small", { text: (a.reason || "") + ". Caps: " + tri("budget.json") }))
        : a.status ? h("li", { class: "bad" }, `${a.model}: answered ${a.status}`, h("small", { text: a.status === 429 ? "Rate-limited: too many requests." + (a.retry_after != null ? ` Asked to wait ${a.retry_after} s.` : "") : a.status >= 500 ? "The provider had a problem." : "Not usable for this request." }))
        : h("li", { class: "bad" }, `${a.model}: couldn't connect`, h("small", { text: a.error || "" })))));
      if (failure === "budget_exceeded") extra.push(h("p", { class: "warn", text: "Refused rather than billed: the route has no local model to fall back to. Add one, or raise the cap." }));
      else if (failure === "refused") extra.push(h("p", { class: "warn", text: "The program that asked got the last reason above as its error message." }));
      else if (failure === "stream_broken") extra.push(h("p", { class: "warn", text: "The model started answering, then the stream ended early, so the program that asked got part of an answer. Trioditis counts this as a failed call." }));
      else if (failure === "rate_limited") { const w = retryWait(ev); extra.push(h("p", { class: "warn", text: "Every model tried said \"too many requests\", so Trioditis answered 429 with " + (w != null ? `Retry-After: ${w}. ` : "no wait time. ") + "A program that honours it waits and tries again; nothing was billed." })); }
      break;
    }
  }
  return h("section", { class: "panel dpanel", style: `--c:${c.c}` },
    h("header", {}, h("div", { class: "ico" }, icon(EVENT_ICONS[ev.type] || "command")), h("div", { style: "min-width:0" }, h("div", { class: "eyebrow", text: src === "replay" ? "Replay · event" : "Event" }), h("h2", { text: v.title }))),
    v.sub ? h("p", { class: "muted", style: "margin:0", text: v.sub }) : null,
    v.chips.length ? h("div", { class: "meta", style: "display:flex;flex-wrap:wrap;gap:6px" }, ...v.chips) : null,
    kv(rows), ...extra,
    kindWhy(ev, c) ? h("p", { class: "why", style: "margin:0;color:var(--ok)", text: kindWhy(ev, c) }) : null,
    h("details", {}, h("summary", {}, h("span", { text: "Raw event (exactly what Lunete recorded)" }), icon("chevron")), h("pre", { class: "raw", text: JSON.stringify(ev, null, 2) })));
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
    h("header", {}, h("div", { class: "ico" }, info.icon ? icon(info.icon) : info.glyph), h("div", { style: "min-width:0" }, h("div", { class: "eyebrow", text: KINDS[info.kind] }), h("h2", { text: base(path) }))),
    kv([["Path", path], ["Folder", dirOf(path) ? dirOf(path) + "/" : "project root", folderHint(dirOf(path))], ["What it is", info.title, info.what], lines != null && ["Lines", lines], [span(src).replace(/^./, c => c.toUpperCase()), `${own.length} change${own.length === 1 ? "" : "s"}`, own.length ? `+${add} −${rem} lines in total` : "Not touched yet."],
      info.kind === "secret" && ["Careful", "Secret file", "Its contents are never read or shown. Keep it out of Git, chats and screenshots."]]),
    h("div", { class: "eyebrow", text: "History" }), relatedList(own, src, `No changes ${span(src)}.`),
    cmds.length ? h("div", { class: "eyebrow", text: "Commands that mention it" }) : null, cmds.length ? relatedList(cmds, src) : null);
}
function modelPanel(model, src) {
  const evs = eventsOf(src).filter(e => e.type === "ai_call" && e.model === model);
  const m = aiSummary(evs).models[0];
  if (!m) return panel("Model", model, h("p", { class: "muted", text: "No calls in this view." }));
  return panel("Model", model,
    kv([["Runs on", billingOf(m)], ["Calls", m.calls, m.failed ? `${m.failed} failed` : null], ["Routes", [...m.routes].join(", ")],
      ["Tokens", `${fmt(m.tin)} in · ${fmt(m.tout)} out`, m.cached ? `${fmt(m.cached)} of the input was cached context` : null],
      ["Cost", m.local ? "$0" : m.sub ? "included in plan" : m.priced ? money(m.cost) : "unknown", !m.local && !m.sub && m.priced < m.calls ? "Some calls have no price in " + tri("prices.json") + "." : null],
      m.latN && ["Average time", (m.lat / m.latN / 1000).toFixed(2) + " s"]]),
    h("div", { class: "eyebrow", text: "Calls" }), relatedList(evs, src));
}
/* `live`: new events arrived under someone who may be typing, scrolled or reading, so only what changed is replaced. */
function renderDetails(live) {
  const it = detail.item, src = (it && it.src) || "live";
  $("#details-eyebrow").textContent = src === "replay" ? "Details · replay" : mode === "demo" ? "Details · example session" : "Details · live";
  const main = !it || it.kind === "overview" ? panel("Nothing picked yet", touchy() ? "Tap anything twice to see it here" : "Click anything to see it here",
      h("p", { class: "muted", style: "margin:0", text: touchy() ? "In Activity or Replay, tap an activity entry, a changed file, the model ribbon or the stats: once for what it is, again for every detail." : "In Activity or Replay, click an activity entry, a changed file, the model ribbon or the stats. On a touch screen, tap twice." }))
    : it.kind === "event" ? eventPanel(it.ev, src) : it.kind === "file" ? filePanel(it.path, src)
    : modelPanel(it.model, src);
  const box = $("#details-main"), side = $("#details-side"), line = box.children[1];
  if (live !== true || line?.dataset.src !== src || side.children.length < 3) {
    box.replaceChildren(main, timelinePanel(src));
    return side.replaceChildren(...overviewPanels(src), usagePanels());
  }
  // A picked event never changes; a file's and a model's history do.
  keepSwap(box, [it?.kind === "event" ? box.children[0] : main, line]);
  line.refresh();
  keepSwap(side, [...overviewPanels(src), side.children[2]]);
  usagePanels(side.children[2]);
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
  if (cap == null) return h("div", { class: "meter" },  // Infinity or NaN in budget.json: Trioditis never holds a call then
    h("div", { class: "meter-top" }, h("b", { text: label }), h("span", { text: money(value) })), h("small", { class: "muted", text: "No cap" }));
  const pct = cap > 0 ? value / cap : 0;
  const [tone, state] = !balance && cap <= 0 ? ["warn", "The cap is $0: cloud models are skipped and local ones answer"] : balance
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
    h("p", { class: "muted", style: "margin:0", text: `Trioditis keeps a call history and daily and monthly caps in ${TRI}. Start Trioditis (v0.2 or newer) to see them here.` }));
  const ct = b.calls_today || { total: 0, local: 0 };
  return panel("Spending caps", `${money(b.today)} today · ${money(b.month)} this month`,
    meter("Today", b.today, b.caps.daily_usd, "today"), meter("This month", b.month, b.caps.monthly_usd, "this month"),
    h("p", { class: "muted", style: "margin:0", text: `${ct.total} Trioditis call${ct.total === 1 ? "" : "s"} today, ${ct.local} on free local models.${b.caps_file ? "" : " Caps are the defaults ($1/day, $15/month)."}` }),
    b.unpriced_today ? h("ul", { class: "dlist" }, h("li", { class: "warn" }, `${b.unpriced_today} cloud call${b.unpriced_today === 1 ? "" : "s"} today had no price, so the caps can't count ${b.unpriced_today === 1 ? "it" : "them"}.`,
      h("small", { text: `Add ${b.unpriced_models.join(", ") || "those models"} to ${tri("prices.json")}.` }))) : null,
    h("div", { class: "cmd", text: tri("budget.json") + "  {\"daily_usd\": 1.0, \"monthly_usd\": 15.0}" }));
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
    h("p", { class: "muted", style: "margin:0", text: "Trioditis writes a hardware report to " + tri("hardware.json") + " when it starts. Or run: python -m trioditis hardware" }));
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
      s.yaml ? h("details", {}, h("summary", {}, h("span", { text: "config.yaml change" }), icon("chevron")), h("pre", { class: "raw", text: s.yaml })) : null,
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
      h("small", { text: "Start a new session (or /clear) when you switch tasks: the next turn then reads a few thousand tokens instead of the whole history. Threshold: in Settings, under Watching." }))) : null);
}
function usagePanels(slot = h("div", { class: "dcol" }, panel("Cost and usage", "Loading…"))) {
  loadUsage().then(d => keepSwap(slot, [budgetPanel(d.budget), toolsPanel(d.budget), providersPanel(d.budget, d.accounts), planPanel(d.claude), claudePanel(d.claude), hardwarePanel(d.hardware)]))
    .catch(() => keepSwap(slot, [panel("Cost and usage", "Couldn't load")]));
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
      rows.push(kv([["Spend", `${money(sp.month)} this month · ${money(sp.today)} today`, `${sp.calls_month} call${sp.calls_month === 1 ? "" : "s"} this month, counted by Trioditis. No cap of its own: add one in ${tri("budget.json")} under "providers".`]]));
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
const PAIR_HINT = "Pair it in Settings, under Pairing, with your password, or run: python3 -m lunete pair --open";
const OWNER = {  // `key` is a session token: it ends after security.session_minutes without a request
  key: store.get("session", null),
  paired: false, expires: 0, passwordSet: false, totp: false, fresh: false, system: "",
  forget() { this.key = null; this.paired = false; this.expires = 0; this.fresh = false; store.set("session", null); },
  /* The server refused `sent`. If another tab has paired since, its key is the one stored: take it, don't wipe it. */
  refused(sent) { const kept = store.get("session", null); if (kept && kept !== sent) this.key = kept; else this.forget(); },
  accept(r) { this.key = r.token; this.paired = true; this.passwordSet = !!r.password_set; this.expires = Date.now() + (r.expires_in || 0) * 1000; store.set("session", r.token); },
  async login(password, code) { this.accept(await this.post("/api/pair", code ? { password, code } : { password })); if (code) this.fresh = true; },
  async logout() { try { await this.post("/api/logout"); } catch {} this.forget(); },
  async post(path, body) {
    const sent = this.key;
    const r = await fetch(path, { method: "POST", cache: "no-store",
      headers: { "Content-Type": "application/json", ...(this.key ? { "X-Lunete-Key": this.key } : {}) },
      body: JSON.stringify(body || {}) });
    let data = {}; try { data = await r.json(); } catch {}
    if (r.status === 401) this.refused(sent);
    if (!r.ok) { const err = new Error(data.error || `HTTP ${r.status}`); err.stepUp = !!data.step_up; err.needsCode = !!data.needs_code; err.totp = !!data.totp; err.status = r.status; throw err; }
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

/* Second factor: a code from the authenticator app, asked for when the server says so. One dialog at a time: a slider
   saves several times while it is dragged, and every save waits for the same answer. */
let codeAsked = null;
function askCode(why) {
  return codeAsked || (codeAsked = new Promise(res => {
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
  }).finally(() => { codeAsked = null; }));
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
      h("p", { class: "muted", style: "margin:0", text: "It's off by default because a shell in a web page can do anything you can. Switch it on in Settings, under Watching, or start Lunete with --terminal (Linux and macOS; Windows experimental):" }),
      h("div", { class: "cmd", text: "python3 -m lunete watch ~/projects/my-app --terminal" }),
      h("ul", { class: "dlist" },
        h("li", { class: "ok" }, "Only this page can connect", h("small", { text: "Other websites and other users on this computer are refused: Lunete checks the page's origin and a secret key made fresh at every start." })),
        h("li", { class: "ok" }, "Only paired browsers", h("small", { text: "A browser is paired once with a one-time link (the one Lunete opens, or: python3 -m lunete pair). After the first use the link is worthless, even if someone copies it." })),
        h("li", { class: "warn" }, "It's a real shell", h("small", { text: "Commands run as you, in the project folder. Use the command decoder in Help when you're unsure what a command does." })))));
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
    const term = new Terminal({ fontFamily: '"Geist Mono", ui-monospace, monospace', fontSize: 13.5, cursorBlink: true, scrollback: 5000,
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
    else if (e.code === 1008 && e.reason === "session ended") {  // an open shell, ended with its session
      OWNER.refused(key);
      const why = "Your session ended, so this shell was closed.";
      term.write(`\r\n\x1b[2m[${why}]\x1b[0m\r\n`);
      termStatus(why + " " + (OWNER.key ? "Press New shell to start another." : PAIR_HINT));
    }
    else if (e.code === 1008) { OWNER.refused(key); termStatus("This browser isn't paired, or its session ended. " + PAIR_HINT); }
    else if (e.code === 1013) termStatus("Too many terminals open. Close another Lunete tab first.");
    else if (e.code === 1006) termStatus("Connection lost. If Lunete just restarted, press New shell.");
    else termStatus((e.reason ? `Disconnected: ${e.reason}. ` : "Disconnected. ") + "Press New shell to start another.");
  };
  term.focus();
}

/* =========================================================== settings: defaults, look */
// Same as settings.defaults() on the server; a test keeps the two identical.
const DEFAULT_PREFS = /*DEFAULTS*/{"setup_done":false,"profile":{"department":null},"look":{"mode":"system","brightness":50,"place":{"city":null,"lat":null,"lon":null},"contrast":false,"font_size":16,"density":"comfortable","animations":true},"layout":{"nav_position":"top","nav_labels":false,"single_keys":true,"views":["live","replay","details","terminal","alerts","nodes","log","dashboard"],"hidden":[],"default_view":"live"},"features":{"terminal":false,"terminal_root":false},"alerts":{"ai_commands":true,"stalls":true,"refused_access":true,"persistence":true,"system_log":true,"cost":true,"view":"grouped","toast_min":"high","notify":false,"sound":false},"sources":{"trioditis_log":null,"claude_code":true,"codex":true,"skip_dirs":[],"git_folder_only":false},"nodes":{"ninshubur_url":null},"runs":{"remote_repos":[]},"security":{"session_minutes":240},"approvals":{"wait_seconds":300,"other_gates":[]},"usage":{"fresh_threshold":150000,"week_anchor":null}}/*END*/;
const clone = o => JSON.parse(JSON.stringify(o));
function deepMerge(base, change) {
  const out = clone(base);
  for (const [k, v] of Object.entries(change || {})) out[k] = v && typeof v === "object" && !Array.isArray(v) && out[k] && typeof out[k] === "object" ? deepMerge(out[k], v) : clone(v);
  return out;
}
/* One pair of themes since 17 Dec 2026: Dawn, the light half, and Dusk, the dark half ([data-theme="dawn|dusk"] in
   index.html). look.mode keeps 0.8's names, so a synced copy still reads: "light" is Dawn, "dark" is Dusk, "system"
   matches the computer and "sun" follows the sun at look.place. The names people see live here and nowhere else. */
const LOOK_MODES = [["light", "Dawn"], ["dark", "Dusk"], ["system", "Match the computer"], ["sun", "Follow the sun"]];
const lookName = mode => (LOOK_MODES.find(([m]) => m === mode) || LOOK_MODES[0])[1];
const darkQuery = matchMedia("(prefers-color-scheme: dark)");
/* Follow the sun's half at this moment: Dawn from sunrise, Dusk from sunset at look.place (sun.js, worked out here).
   Until a place is set it matches the computer, and Settings says so. */
function sunState(look) { const p = look.place || {}; return LuneteSun.state(Date.now(), p.lat, p.lon); }
function isDark(look) {
  if (look.mode === "sun") { const st = sunState(look); return st ? st.half === "dusk" : darkQuery.matches; }
  return look.mode === "dark" || (look.mode === "system" && darkQuery.matches);
}
/* The switch at sunrise and sunset. The timer is set for the next one, but never more than an hour ahead, because a
   laptop that slept runs its timers late; coming back to the tab looks again at once. It never switches while a
   dialog is open (it tries again every 5 s), and it cross-fades in 800 ms unless Animations is off or the computer
   asks for less motion. */
const SUN = { timer: 0 };
function watchSun() {
  clearTimeout(SUN.timer);
  if (!PREFS || PREFS.look.mode !== "sun") return;
  const st = sunState(PREFS.look), hour = 3600000;
  SUN.timer = setTimeout(turnWithSun, st && st.next ? Math.max(1000, Math.min(st.next - Date.now() + 1000, hour)) : hour);
}
function turnWithSun() {
  if (!PREFS || PREFS.look.mode !== "sun") return;
  if (document.querySelector(".modal-back")) { clearTimeout(SUN.timer); SUN.timer = setTimeout(turnWithSun, 5000); return; }
  const root = document.documentElement;
  if (themeId(PREFS.look) !== root.dataset.theme && !stillMotion()) {
    root.classList.add("sun-fade");
    setTimeout(() => root.classList.remove("sun-fade"), 800);
  }
  applyLook(PREFS);  // wears the half and sets the next timer
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) { turnWithSun(); drawSky(); } });
function themeId(look) { return isDark(look) ? "dusk" : "dawn"; }
/* The header's label: the half the page wears and, when it wasn't picked by hand, how it was chosen. Follow the sun
   without a place matches the computer, and the label says that. A click opens Settings at the look. */
function paintLookNow(look, id) {
  const name = id === "dusk" ? "Dusk" : "Dawn", b = $("#look-now");
  const how = look.mode === "sun" && sunState(look) ? "by the sun" : look.mode === "sun" || look.mode === "system" ? "matches the computer" : "";
  b.replaceChildren(icon(id === "dusk" ? "moon" : "sun"), h("span", {}, name, how ? " " : null, how ? h("small", { text: how }) : null));
  b.setAttribute("aria-label", `${name}${how ? " " + how : ""}: open the look settings`);
  b.onclick = () => openSettings();
  b.setAttribute("data-tip", "");
  TIPS.set(b, { title: how ? `${name}, ${how}` : name, body: "The half the page wears now: Dawn is the light one, Dusk the dark one. Click to change it in Settings." });
}
/* The sky strip under the header: today's sun for the place in Settings > Look, on this computer's clock from
   midnight to midnight. The dashed arc runs from sunrise to sunset and the upright line is now, with the sun on the
   arc by day and a moon by night. It is drawn at the strip's own width, so its text keeps its size, and again each
   minute and when the width changes. Until a place is set there is only the colour band (index.html). */
const SKY = { look: null, timer: 0, width: 0 };
const svgEl = (tag, attrs = {}, ...kids) => {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
  el.append(...kids.filter(Boolean));
  return el;
};
const clockHm = at => new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const sunHm = e => clockHm(Math.round(e.at / 60000) * 60000);  // a sunrise or a sunset, to the nearest minute
function drawSky(look) {
  if (look) SKY.look = look;
  if (!SKY.look) return;
  const box = $("#sky .sky-in"), place = SKY.look.place || {}, now = Date.now(), st = LuneteSun.state(now, place.lat, place.lon);
  document.documentElement.classList.toggle("sky-on", !!st);
  clearTimeout(SKY.timer);
  if (!st) { box.replaceChildren(); return; }
  SKY.timer = setTimeout(() => drawSky(), 60000 - now % 60000 + 250);  // just after the minute turns
  if (document.hidden) return;
  const cs = getComputedStyle(box), W = Math.floor(box.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight));
  if (!(W >= 160)) return;
  const phone = matchMedia("(max-width: 600px)").matches, H = phone ? 66 : 82, hy = H - 20, peak = 13, pad = 12;
  const start = new Date(now); start.setHours(0, 0, 0, 0);
  const end = new Date(start); end.setDate(end.getDate() + 1);
  const x = t => pad + (t - start) / (end - start) * (W - 2 * pad), r1 = n => Math.round(n * 10) / 10;
  const today = LuneteSun.events(+start, +end, place.lat, place.lon);
  const rise = today.find(e => e.half === "dawn"), set = today.find(e => e.half === "dusk");
  const arc = rise && set && rise.at < set.at;  // a place far from this computer's clock can have its sunset first
  const up = arc ? now >= rise.at && now < set.at : st.half === "dawn", xn = x(now);
  const svg = svgEl("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img" },
    svgEl("line", { class: "horizon", x1: 0, y1: hy, x2: W, y2: hy }));
  let sunY = hy - 26;
  if (arc) {
    // A curve from sunrise to sunset whose top just reaches `peak`; the sun rides it by the share of the day gone.
    const xr = x(rise.at), xs = x(set.at), xm = (xr + xs) / 2, cy = 2 * peak - hy, t = (now - rise.at) / (set.at - rise.at);
    svg.append(svgEl("path", { class: "arc", d: `M${r1(xr)} ${hy}Q${r1(xm)} ${cy} ${r1(xs)} ${hy}` }));
    sunY = (1 - t) ** 2 * hy + 2 * (1 - t) * t * cy + t * t * hy;
  }
  svg.append(svgEl("line", { class: "now-line", x1: r1(xn), y1: peak, x2: r1(xn), y2: hy }),
    up ? svgEl("g", { class: "sun-mark" }, svgEl("circle", { class: "halo", cx: r1(xn), cy: r1(sunY), r: 11 }), svgEl("circle", { cx: r1(xn), cy: r1(sunY), r: 6.5 }))
       : svgEl("g", { class: "moon-mark", transform: `translate(${r1(xn - 9)} ${hy - 24})` }, svgEl("path", { d: "M11.5 2.2a7 7 0 1 0 4.3 11.6A6 6 0 0 1 11.5 2.2z" })));
  // The times under the horizon: sunrise, sunset and now, each under its place and moved apart where they would touch.
  const mark = (ic, e) => { for (const [k, v] of [["class", "sky-ic"], ["x", 0], ["y", -11], ["width", 13], ["height", 13]]) ic.setAttribute(k, v);  // not .ic: its CSS size would win
    return { at: x(e.at), g: svgEl("g", {}, ic, svgEl("text", { x: 16 }, sunHm(e))) }; };
  const labels = [rise && mark(icon("sunrise"), rise), set && mark(icon("sunset"), set), { at: xn, g: svgEl("g", {}, svgEl("text", { class: "now" }, clockHm(now))) }]
    .filter(Boolean).sort((a, b) => a.at - b.at);
  for (const l of labels) svg.append(l.g);
  const said = [...today.map(e => `${e.half === "dawn" ? "up" : "down"} ${sunHm(e)}`), ...(today.length ? [] : [st.half === "dusk" ? "it doesn't rise" : "it doesn't set"]), "now " + clockHm(now)];
  svg.setAttribute("aria-label", `Today's sun ${place.city ? "in " + place.city : `at ${place.lat}, ${place.lon}`}: ${said.join(", ")}.`);
  box.replaceChildren(svg);  // on the page before measuring: text has no width until then
  const gap = 8;
  let edge = 0;
  for (const l of labels) { l.w = l.g.getBBox().width; l.left = Math.max(edge, Math.min(l.at - l.w / 2, W - l.w)); edge = l.left + l.w + gap; }
  edge = W;
  for (const l of [...labels].reverse()) { l.left = Math.max(0, Math.min(l.left, edge - l.w)); edge = l.left - gap; }
  for (const l of labels) l.g.setAttribute("transform", `translate(${r1(l.left)} ${H - 5})`);
  if (!phone) for (let hr = 3; hr <= 21; hr += 3) {
    const at = x(new Date(start).setHours(hr));
    if (labels.every(l => at + 7 + gap < l.left || at - 7 - gap > l.left + l.w))
      svg.append(svgEl("text", { x: r1(at), y: H - 5, "text-anchor": "middle" }, String(hr).padStart(2, "0")));
  }
}
// Redrawn a frame later: changing the strip inside its own size notice makes the browser report a loop (WebKit).
new ResizeObserver(() => requestAnimationFrame(() => { const w = $("#sky").clientWidth; if (w !== SKY.width) { SKY.width = w; drawSky(); } })).observe($("#sky"));
/* Faces before theme: the page wears a theme only once its two faces (the --sans and --mono its theme block in
   index.html names) are loaded, so no text changes face on screen. On the first load html.wait (first-paint.js)
   hides the page meanwhile. */
function familyFaces(id) {
  const probe = document.body.appendChild(h("i", { hidden: true, "data-theme": id })), cs = getComputedStyle(probe);
  const faces = ["--sans", "--mono"].map(v => cs.getPropertyValue(v).split(",")[0].trim().replace(/^["']|["']$/g, ""));
  probe.remove();
  return faces;
}
function loadFaces(id) {
  const faces = familyFaces(id);
  if (faces.every(f => document.fonts.check(`1em "${f}"`))) return null;
  // A face that fails falls back; one that hangs is given 1500 ms (first-paint.js's cap), so the theme still goes on.
  return Promise.race([Promise.all(faces.map(f => document.fonts.load(`1em "${f}"`).catch(() => null))), new Promise(r => setTimeout(r, 1500))]);
}
function applyLook(prefs) {
  const look = prefs.look, root = document.documentElement, id = themeId(look), turn = applyLook.turn = (applyLook.turn || 0) + 1;
  root.style.setProperty("--fz", String(look.font_size / 16));
  for (const d of ["compact", "comfortable", "spacious"]) root.classList.toggle("density-" + d, look.density === d);
  root.classList.toggle("no-anim", !look.animations);
  applyLayout(prefs.layout);
  // What first-paint.js puts on <html> at the next load, before anything is drawn, so a reload never flashes another
  // theme. Only the settings in force are kept: a preview in the setup window (a draft) is not.
  if (prefs === PREFS) {
    store.set("look", { mode: look.mode, lat: (look.place || {}).lat, lon: (look.place || {}).lon, brightness: look.brightness,
      contrast: !!look.contrast, animations: !!look.animations, font_size: look.font_size, density: look.density });
    watchSun();
  }
  const wear = () => {
    if (turn !== applyLook.turn) return;  // a newer look came in while these faces loaded
    root.dataset.theme = id;
    if (look.contrast) root.dataset.contrast = "more"; else delete root.dataset.contrast;  // higher contrast: index.html, computed blocks
    wearBrightness(root, id, look.brightness);  // first-paint.js, from brightness.js's table
    paintLookNow(look, id);
    drawSky(look);
    root.classList.remove("wait");
  };
  const loading = loadFaces(id);
  if (loading) loading.then(wear); else wear();
}
darkQuery.addEventListener("change", () => PREFS && applyLook(PREFS));

/* =========================================================== views & navigation */
/* Each view's icon, from icons.js. The ids live and alerts are kept inside the page and in settings.json (a saved
   file keeps working); people see Activity and Review, and the address bar says #activity and #review (VIEW_HASH). */
const VIEW_ICONS = { live: "activity", replay: "replay", details: "details", terminal: "terminal", alerts: "review", nodes: "nodes", log: "log", dashboard: "dashboard" };
/* Each event type's icon; anything else is drawn as a command. */
const EVENT_ICONS = { file_created: "file-new", file_changed: "file-edit", file_deleted: "file-gone", command: "command", commit: "commit",
  branch: "branch", checkout: "checkout", ai_call: "ai", alert: "review" };
const VIEWS = {
  live: { label: "Activity", tip: "Your project right now: files, commands, Git and AI steps as they happen." },
  replay: { label: "Replay", tip: "Watch a saved session again, step by step." },
  details: { label: "Details", tip: "Everything about whatever you clicked, plus where your tokens and money go." },
  terminal: { label: "Terminal", tip: "A real shell in the project folder (off unless you switch it on)." },
};
let currentTab = "live", tabPicked = false;  // tabPicked: somebody opened a tab, so the start of the page leaves it open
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
  // The tab list holds the views only: Settings and Help are buttons beside it, not tabs.
  nav.replaceChildren(h("div", { role: "tablist", "aria-label": "Views" }, ...visibleViews().map(v => h("button", { role: "tab", type: "button", id: "tab-" + v, "aria-controls": "view-" + v,
      "aria-label": VIEWS[v].label, "aria-selected": String(v === currentTab), tabindex: v === currentTab ? "0" : "-1",
      tip: { title: VIEWS[v].label, body: VIEWS[v].tip }, onclick: () => showTab(v) },
      icon(VIEW_ICONS[v]), h("span", { class: "lbl", text: VIEWS[v].label }), v === "alerts" ? h("span", { class: "badge-n", id: "alerts-n", hidden: true }) : null))),
    h("span", { class: "sep" }),
    h("button", { type: "button", id: "open-settings", "aria-label": "Settings", tip: { title: "Settings", body: "Appearance, what Lunete watches, pairing, sync and this computer." }, onclick: () => openSettings() },
      icon("settings"), h("span", { class: "lbl", text: "Settings" })),
    ...(typeof helpButton === "function" ? [helpButton()] : []));  // tour.js
  nav.onkeydown = navKeys;
  if (!visibleViews().includes(currentTab)) showTab(visibleViews()[0], false);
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
/* `move` false: the page opens on this tab, or something else is already moving it in. */
/* `move` is true when somebody asked for the tab, by a click, a key, a link or an address; the page's own changes pass false. */
function showTab(name, move = true) {
  if (move) tabPicked = true;
  if (!VIEWS[name] || !visibleViews().includes(name)) name = visibleViews()[0];
  const from = currentTab, was = $("#tab-" + from)?.getBoundingClientRect();
  for (const v of Object.keys(VIEWS)) {
    const b = $("#tab-" + v); if (b) { b.setAttribute("aria-selected", String(v === name)); b.tabIndex = v === name ? 0 : -1; }
    const sec = $("#view-" + v); if (sec) sec.hidden = v !== name;
  }
  currentTab = name; store.set("tab", name); hideTip();
  if (name === "details") { renderDetails(); scrollTo({ top: 0 }); }
  if (name === "terminal") renderTerminal();
  if (VIEWS[name].onShow) VIEWS[name].onShow();
  if (move && name !== from) tabMove(from, name, was);
}

/* =========================================================== settings: load, save, apply */
let PREFS = clone(DEFAULT_PREFS);
function applyKeys() { document.documentElement.toggleAttribute("data-keys-off", !PREFS.layout.single_keys); }  // the letters on Allow and Deny
function applyPrefs() { applyLook(PREFS); applyKeys(); store.set("prefsCache", PREFS); }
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
   modifier key or with a dialog open, and not at all with layout.single_keys off. A and D act only on the
   card that has focus, and the same switch turns them off. */
/* Keys, then what they do. A key is its name, or the arrow drawn and named. */
const SHORTCUTS = () => { const on = PREFS.layout.single_keys; return [...(on ? [[["1 – 9"], "Open the views, in the order of the navigation bar"]] : []),
  [[icon("back", "Left arrow"), icon("arrow", "Right arrow"), "Home", "End"], "Move between views while the view bar has focus"],
  [["Enter", "Space"], "Open the details of a file, entry or chip"], ...(on ? [[["/"], "Search the alerts"],
  [["A"], "Allow the command in the focused card under Waiting on you (Review)"], [["D"], "Deny the command in the focused card under Waiting on you (Review)"],
  [["?"], "Show these shortcuts"]] : []), [["Esc"], "Close a dialog"]]; };
function showShortcuts() {
  openModal("Keyboard shortcuts", h("div", { class: "tablewrap" }, h("table", { class: "dt" },
    h("tbody", {}, ...SHORTCUTS().map(([keys, what]) => h("tr", {}, h("td", { class: "keys" }, ...keys.map(k => h("kbd", {}, k))), h("td", { text: what }))))),
    PREFS.layout.single_keys ? null : h("p", { class: "muted", text: "Single-key shortcuts (the number keys, the question mark, the slash, and A and D on a waiting command) are off. Settings, Appearance turns them on." })));
}
document.addEventListener("keydown", e => {
  if (e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
  const el = document.activeElement;
  if (el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable || el.closest(".xterm"))) return;
  if (document.querySelector(".modal-back, .help-menu, .setup:not([hidden])")) return;
  const card = el && el.closest && el.closest(".gate-card[data-id]");  // A and D answer the card that has focus, never another
  if (!PREFS.layout.single_keys) return;
  if (card && /^[ad]$/i.test(e.key) && !e.shiftKey) { e.preventDefault(); gateKey(card, e.key.toLowerCase() === "a" ? "allow" : "deny"); return; }
  if (/^[1-9]$/.test(e.key)) {
    const v = visibleViews()[Number(e.key) - 1];
    if (v) { e.preventDefault(); showTab(v); }
  } else if (e.key === "?") {
    e.preventDefault(); showShortcuts();
  } else if (e.key === "/" && visibleViews().includes("alerts")) {
    e.preventDefault(); showTab("alerts");
    // the field sits in the list of all alerts, which starts folded: unfold it, or it can't take the focus
    requestAnimationFrame(() => { const q = $('input[aria-label="Search alerts"]'); if (q) { q.closest("details").open = true; q.focus(); } });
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
  box.append(h("div", { class: "modal-head" }, h("h2", { text: title }), h("button", { class: "x", type: "button", "aria-label": "Close", onclick: close }, icon("close"))), body);
  back.addEventListener("mousedown", e => { if (e.target === back) close(); });
  back.close = close;  // so the first-visit window, opened from Settings, closes Settings the same way
  document.addEventListener("keydown", onKey);
  document.body.append(back);
  if (!stillMotion()) { const a = play(back, [{ backgroundColor: "transparent" }, { backgroundColor: getComputedStyle(back).backgroundColor }], msOf("--t-std")); a.finished.then(() => a.cancel(), () => {}); springOpen(box, prevFocus); }
  setTimeout(() => { const f = box.querySelector("button:not(.x), input, select"); if (f) f.focus(); }, 30);
  return { box, close };
}

/* =========================================================== controls (shared by setup and Settings) */
const get = (o, path) => path.split(".").reduce((a, k) => a && a[k], o);
const changeAt = (path, value) => path.split(".").reduceRight((acc, k) => ({ [k]: acc }), value);
let fieldIds = 0;  // each label gets its own id, for its control to be called by
// The one input or choice in `control` takes the label as its name. Several controls, or buttons, make a group of that
// name; the list of views stays a list.
function nameControl(control, id) {
  const own = "input, select, textarea, [role=radiogroup]";
  const inside = control.matches(own) ? [control] : [...control.querySelectorAll(own)];
  if (control.tagName !== "UL" && inside.length === 1) return inside[0].setAttribute("aria-labelledby", id);
  if (!inside.length && !control.querySelector("button")) return;
  if (control.tagName !== "UL") control.setAttribute("role", "group");
  control.setAttribute("aria-labelledby", id);
}
function field(label, hint, control) {
  const id = "field-" + (++fieldIds);
  if (control) nameControl(control, id);
  return h("div", { class: "field" }, h("div", { class: "field-l" }, h("b", { id, text: label }), hint ? h("small", {}, hint) : null), control);  // hint: text, or text and nodes
}
function segCtl(opts, value, onPick) {
  const wrap = h("div", { class: "seg", role: "radiogroup" });
  const paint = v => wrap.querySelectorAll("button").forEach(b => b.setAttribute("aria-checked", String(b.dataset.v === String(v))));
  for (const [v, label] of opts) wrap.append(h("button", { type: "button", "data-v": String(v), role: "radio", onclick: () => { paint(v); onPick(v); } }, label));
  paint(value);
  return wrap;
}
function toggleCtl(value, onPick, label, name) {  // name: for a box with no words and no field label of its own
  const box = h("input", { type: "checkbox", checked: value, "aria-label": name, onchange: e => onPick(e.target.checked) });
  return h("label", { class: "toggle" }, box, h("span", { text: label || "" }));
}
/* A field's title is not tied to its box, so a box whose words are only "On" needs its own name. */
function namedToggle(toggle, name) { toggle.querySelector("input").setAttribute("aria-label", name); return toggle; }
function rangeCtl(min, max, step, value, fmtV, onPick) {
  const out = h("output", { text: fmtV(value) });
  const inp = h("input", { type: "range", min, max, step, value, "aria-valuetext": fmtV(value), oninput: e => {
    const v = +e.target.value; out.textContent = fmtV(v); e.target.setAttribute("aria-valuetext", fmtV(v)); onPick(v); } });
  return h("div", { class: "range" }, inp, out);
}
function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
// Changes that alter which controls are shown re-render the form; sliders must not be replaced while you drag them.
const STRUCTURAL = new Set(["layout.nav_position", "layout.views", "layout.hidden", "layout.nav_labels", "layout", "profile.department"]);

/* One builder per section. `draft` is what the controls read; `set(path, value)` changes it. */
function lookSection(draft, set) {
  return [
    field("Light and dark", "Dawn is the light half, Dusk the dark half.", Object.assign(segCtl(LOOK_MODES, draft.look.mode, v => set("look.mode", v)), { className: "seg four" })),
    field("Place", "For Follow the sun. Worked out on this computer; nothing is looked up online.", placeCtl(draft, set)),
    field("Density", "How much room things get.", segCtl([["compact", "Compact"], ["comfortable", "Comfortable"], ["spacious", "Spacious"]], draft.look.density, v => set("look.density", v))),
    field("Text size", null, rangeCtl(12, 20, 1, draft.look.font_size, v => v + " px", v => set("look.font_size", v))),
    field("Animations", "Off stops the page's animations, including the cross-fade at sunrise and sunset. Your system's reduce-motion setting always wins.", toggleCtl(draft.look.animations, v => set("look.animations", v), "On")),
    field("Higher contrast", "Grey text and the edges of buttons and fields stand out more from the background.", toggleCtl(draft.look.contrast, v => set("look.contrast", v), "On")),
    field("Brightness", "Dims or lifts the background and panels. Text stays readable at every position.",
      rangeCtl(0, 100, 1, draft.look.brightness, v => v + "%", v => set("look.brightness", v))),
  ];
}
/* Follow the sun's city list, fetched from Lunete's own server the first time Settings > Look shows the Place row
   (static/places/cities.tsv: GeoNames data, CC BY 4.0, biggest city first). Each city: its label as shown and saved,
   the same folded for search (case and accents dropped, so "sao paulo" finds São Paulo), lat and lon. */
let CITIES = null;
// For searching: accents off, and the letters and marks Unicode has no plain form for turned into what a plain keyboard types.
const PLAIN = { "ł": "l", "đ": "d", "ð": "d", "ı": "i", "ø": "o", "æ": "ae", "œ": "oe", "ß": "ss", "þ": "th", "–": "-", "’": "", "‘": "", "'": "" };
const fold = t => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[łđðıøæœßþ–’‘']/g, c => PLAIN[c]);
function loadCities() {
  CITIES = CITIES || fetch("/static/places/cities.tsv").then(r => { if (!r.ok) throw new Error("HTTP " + r.status); return r.text(); }).then(text => {
    const lines = text.split("\n"), country = {};
    for (const l of lines) if (l[0] === "=") { const [cc, name] = l.slice(1).split("\t"); country[cc] = name; }
    return lines.filter(l => l && l[0] !== "#" && l[0] !== "=").map(l => {
      const [name, region, cc, lat, lon] = l.split("\t"), label = [name, region, country[cc] || cc].filter(Boolean).join(", ");
      return { label, key: fold(label), lat: +lat, lon: +lon };
    });
  }).catch(e => { CITIES = null; throw e; });
  return CITIES;
}
function findCities(list, typed, max = 8) {
  const q = fold(typed.trim());
  if (!q) return [];
  const starts = [], inside = [];
  for (const c of list) {
    if (c.key.startsWith(q)) { if (starts.push(c) >= max) break; }
    else if (inside.length < max && c.key.includes(q)) inside.push(c);
  }
  return [...starts, ...inside].slice(0, max);
}
/* Today's line under Place: when Dawn and Dusk begin on this computer's clock, or why they don't. */
function sunLine(place) {
  const p = place || {};
  if (LuneteSun.state(Date.now(), p.lat, p.lon) === null) return "Pick a city or type coordinates. Until then, Follow the sun matches the computer.";
  const start = new Date(); start.setHours(0, 0, 0, 0);
  const end = new Date(start); end.setDate(end.getDate() + 1);
  const today = LuneteSun.events(+start, +end, p.lat, p.lon), at = half => today.find(e => e.half === half);
  if (!today.length) return LuneteSun.state(Date.now(), p.lat, p.lon).half === "dusk"
    ? "Today the sun doesn't rise there, so it stays on Dusk." : "Today the sun doesn't set there, so it stays on Dawn.";
  return "Today: " + [at("dawn") ? `Dawn from ${sunHm(at("dawn"))} (sunrise)` : "", at("dusk") ? `Dusk from ${sunHm(at("dusk"))} (sunset)` : ""]
    .filter(Boolean).join(", ") + ".";
}
/* Settings > Look > Place: a city from the shipped list (a combobox: type, then arrows and Enter, or click), or
   latitude and longitude typed in. Saves look.place as {city, lat, lon}; typed coordinates leave city empty. */
let placeIds = 0;  // each Place field on the page gets its own ids for its list and options
function placeCtl(draft, set) {
  const place = draft.look.place || {}, uid = "place-" + (++placeIds);
  let saved = place, byHand = place.lat != null && !place.city, shown = [], active = -1;
  const line = h("div", { class: "sunline", "aria-live": "polite", text: sunLine(place) });
  const pick = p => { saved = p; set("look.place", p); line.textContent = sunLine(p); };
  const list = h("ul", { class: "place-list", id: uid + "-list", role: "listbox", "aria-label": "Cities", hidden: true });
  const city = h("input", { type: "text", value: place.city || "", placeholder: "Type a city", spellcheck: "false", autocomplete: "off",
    role: "combobox", "aria-label": "City", "aria-autocomplete": "list", "aria-expanded": "false", "aria-controls": uid + "-list" });
  const paint = () => {
    list.replaceChildren(...shown.map((c, i) => h("li", { role: "option", id: `${uid}-${i}`, "aria-selected": String(i === active),
      onmousedown: e => { e.preventDefault(); choose(i); } }, c.label)));
    list.hidden = !shown.length;
    city.setAttribute("aria-expanded", String(!!shown.length));
    if (active >= 0) city.setAttribute("aria-activedescendant", `${uid}-${active}`); else city.removeAttribute("aria-activedescendant");
  };
  const choose = i => {
    const c = shown[i]; if (!c) return;
    city.value = c.label; shown = []; active = -1; paint();
    pick({ city: c.label, lat: c.lat, lon: c.lon });
  };
  city.addEventListener("input", () => loadCities().then(all => { if (document.activeElement !== city) return;  // left before the list came
      shown = findCities(all, city.value); active = shown.length ? 0 : -1; paint(); },
    () => { line.textContent = "The city list didn't load. Type coordinates instead."; }));
  city.addEventListener("keydown", e => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!shown.length) return;
      e.preventDefault(); active = (active + (e.key === "ArrowDown" ? 1 : -1) + shown.length) % shown.length; paint();
    } else if (e.key === "Enter" && shown.length) { e.preventDefault(); choose(Math.max(0, active)); }
    else if (e.key === "Escape" && shown.length) { e.preventDefault(); e.stopPropagation(); shown = []; active = -1; paint(); }
  });
  city.addEventListener("blur", () => { shown = []; active = -1; paint(); city.value = saved.city || ""; });  // a name typed but not picked changes nothing
  const coord = (label, key, min, max) => h("label", { class: "place-coord" }, h("span", { text: label }),
    h("input", { type: "number", step: "0.01", min, max, value: place[key] ?? "", inputmode: "decimal", "data-k": key, onchange: () => {
      const [lat, lon] = [...hand.querySelectorAll("input")].map(x => x.value === "" ? NaN : +x.value);
      if (Math.abs(lat) <= 90 && Math.abs(lon) <= 180) pick({ city: null, lat, lon });
      else line.textContent = "Latitude runs from -90 to 90 and longitude from -180 to 180, north and east positive.";
    } }));
  const hand = h("div", { class: "place-hand" }, coord("Latitude", "lat", -90, 90), coord("Longitude", "lon", -180, 180));
  const find = h("div", { class: "place-find" }, city, list);
  const swap = h("button", { type: "button", class: "linkish" });
  const show = () => { find.hidden = byHand; hand.hidden = !byHand; swap.textContent = byHand ? "Pick a city" : "Use coordinates"; };
  swap.addEventListener("click", () => {
    byHand = !byHand; show();
    city.value = saved.city || "";  // both ways in show the place in force, whichever one set it
    for (const x of hand.querySelectorAll("input")) x.value = saved[x.dataset.k] ?? "";
    (byHand ? hand.querySelector("input") : city).focus();
  });
  show();
  const credit = h("small", { class: "place-credit" }, "City list from ",
    h("a", { href: "https://www.geonames.org/", target: "_blank", rel: "noopener noreferrer" }, "GeoNames"), ", ",
    h("a", { href: "https://creativecommons.org/licenses/by/4.0/", target: "_blank", rel: "noopener noreferrer" }, "CC BY 4.0"), ".");
  return h("div", { class: "place" }, h("div", { class: "place-row" }, find, hand, swap), line, credit);
}
/* A look's card face in the first visit, drawn in that look (its face carries data-theme): a small page, its name
   and a line on when it shows. Follow the sun's small page is half Dawn, half Dusk. */
const LOOK_CARDS = { light: "The light half", dark: "The dark half", sun: "Dawn by day, Dusk after sunset" };
function themeFace(mode) {
  const page = () => [h("i", { class: "tm-bar" }), h("i", { class: "tm-pill" }), h("i", { class: "tm-line" }), h("i", { class: "tm-line s" })];
  const mini = mode === "sun"
    ? h("span", { class: "theme-mini halves", "aria-hidden": "true" }, ...["dawn", "dusk"].map(t => h("span", { class: "tm-half", "data-theme": t }, ...page())))
    : h("span", { class: "theme-mini", "aria-hidden": "true" }, ...page());
  return h("span", { class: "theme-face", "data-theme": mode === "dark" ? "dusk" : "dawn" },
    mini, h("b", { class: "theme-name", text: lookName(mode) }), h("span", { class: "theme-mode", text: LOOK_CARDS[mode] }));
}
function layoutSection(draft, set) {
  const L = draft.layout;
  const pos = h("div", { class: "navpick" }, ...["top", "bottom", "left", "right"].map(p =>
    h("button", { type: "button", "aria-pressed": String(L.nav_position === p), "aria-label": "Navigation " + p, onclick: () => set("layout.nav_position", p) },
      h("span", { class: "mini mini-" + p }, h("i")), h("span", { text: p[0].toUpperCase() + p.slice(1) }))));
  const order = h("ul", { class: "order" }, ...L.views.filter(v => VIEWS[v]).map((v, i, arr) => h("li", {},
    toggleCtl(!L.hidden.includes(v), on => set("layout.hidden", on ? L.hidden.filter(x => x !== v) : [...L.hidden, v]), "", VIEWS[v].label),
    icon(VIEW_ICONS[v]), h("span", { text: VIEWS[v].label }),
    h("button", { type: "button", class: "btn small", "aria-label": `Move ${VIEWS[v].label} up`, disabled: i === 0, onclick: () => { const n = [...L.views]; const a = n.indexOf(v), b = n.indexOf(arr[i - 1]); [n[a], n[b]] = [n[b], n[a]]; set("layout.views", n); } }, icon("up")),
    h("button", { type: "button", class: "btn small", "aria-label": `Move ${VIEWS[v].label} down`, disabled: i === arr.length - 1, onclick: () => { const n = [...L.views]; const a = n.indexOf(v), b = n.indexOf(arr[i + 1]); [n[a], n[b]] = [n[b], n[a]]; set("layout.views", n); } }, icon("down")))));
  return [
    field("Navigation position", null, pos),
    field("Labels", "Icons only, or icons with their names.", segCtl([[false, "Icons only"], [true, "Icons + names"]], L.nav_labels, v => set("layout.nav_labels", v === true || v === "true"))),
    field("Single-key shortcuts", "The number keys, ? and / act from anywhere on the page, A and D allow or deny the waiting command that has the focus. Turn them off if typing or voice control sets them off by accident.", namedToggle(toggleCtl(L.single_keys, v => set("layout.single_keys", v), "On"), "On: single-key shortcuts")),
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
        : "Set a pairing password first (in Settings, under Pairing). Then the shell in the Terminal tab may use sudo.",
      toggleCtl(draft.features.terminal_root, v => set("features.terminal_root", v), "Allow")) : null,
    OWNER.system === "Darwin" ? field("Root in the terminal", "On macOS the shell in the Terminal tab can always use sudo, with your password; there is no way to forbid it there.", h("span", { class: "chip ok", text: "always possible" })) : null,
    field("Long-context warning", "Flag Claude Code sessions where one turn carries more context than this (in Details, under Claude Code usage).",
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
    field("Codex", "Show Codex's AI steps and commands for this folder (model, tokens and the command, never text). Applies after a restart.", toggleCtl(draft.sources.codex, v => set("sources.codex", v), "On")),
    field("Skip folders", "Folder names to leave out of watching, separated by commas (anywhere in the project, on top of the built-in list: .git, node_modules, .venv, build…). Up to 5,000 files are watched; skip data and log folders to stay under it. Applies after a restart.",
      h("input", { type: "text", value: (draft.sources.skip_dirs || []).join(", "), placeholder: "data, logs, assets", spellcheck: "false",
        onchange: e => set("sources.skip_dirs", e.target.value.split(",").map(x => x.trim()).filter(Boolean)) })),
    field("Git: this folder only", "When this folder sits inside a bigger Git repository, list only the commits that change it. Off: every commit in the repository. Applies after a restart.",
      toggleCtl(draft.sources.git_folder_only, v => set("sources.git_folder_only", v), "On")),
  ];
}

/* =========================================================== the first visit: department, then look */
/* The departments the first visit asks about (settings.py keeps the same ids in DEPARTMENTS; a test compares them).
   Seven have a start of their own: their tabs first, in their order, and the rest hidden, one switch away in Settings.
   The others get the general start, every tab on. No start switches a feature on or off. */
const DEPARTMENTS = [
  ["engineering", "Engineering", ["live", "details", "alerts", "replay", "nodes", "log", "dashboard"]],
  ["data", "Data and analytics", ["live", "details", "replay", "log", "alerts"]],
  ["security", "IT and security", ["alerts", "log", "nodes", "live", "details"]],
  ["operations", "Operations", ["nodes", "alerts", "log", "live", "details", "dashboard"]],
  ["finance", "Finance", ["details", "log", "alerts"]],
  ["legal", "Legal and compliance", ["log", "alerts", "details"]],
  ["learning", "Learning and development", ["replay", "live", "details"]],
  ["product", "Product"], ["design", "Design"], ["research", "Research"], ["sales", "Sales"], ["marketing", "Marketing"],
  ["support", "Customer support"], ["people", "People and HR"], ["leadership", "Leadership"], ["other", "Something else"],
].map(([id, name, views]) => ({ id, name, views: views || null, lead: views ? views[0] : null }));
const deptOf = id => DEPARTMENTS.find(d => d.id === id) || null;
const andList = a => a.length < 2 ? (a[0] || "") : a.slice(0, -1).join(", ") + " and " + a[a.length - 1];
const viewLabel = v => (VIEWS[v] && VIEWS[v].label) || v;
/* The tabs a department starts with; the general start is the default order with nothing hidden. */
function startLayout(id) {
  const d = deptOf(id), all = DEFAULT_PREFS.layout.views;
  if (!d || !d.views) return { views: [...all], hidden: [], default_view: all[0] };
  return { views: [...d.views, ...all.filter(v => !d.views.includes(v))], hidden: all.filter(v => !d.views.includes(v)), default_view: d.views[0] };
}
function startNote(id) {
  const d = deptOf(id);
  if (!d || d.id === "other") return "General start: every tab is on.";
  if (!d.views) return `No start is made for ${d.name} yet, so this is the general start with every tab on.`;
  const rest = DEFAULT_PREFS.layout.views.filter(v => !d.views.includes(v)), names = vs => andList(vs.map(viewLabel));
  return `Opened for ${d.name}: ${names(d.views)}.` + (rest.length ? ` ${names(rest)} ${rest.length > 1 ? "are" : "is"} one switch away in Settings.` : "");
}
/* What applying a start would switch, against the tabs as they are now; null when nothing would change. */
function startDiff(layout, id) {
  const next = startLayout(id), on = L => L.views.filter(v => VIEWS[v] && !L.hidden.includes(v));
  const now = on(layout), then = on(next), parts = [];
  const shows = then.filter(v => !now.includes(v)), hides = now.filter(v => !then.includes(v));
  if (shows.length) parts.push("shows " + andList(shows.map(viewLabel)));
  if (hides.length) parts.push("hides " + andList(hides.map(viewLabel)));
  if (layout.default_view !== next.default_view) parts.push(`opens on ${viewLabel(next.default_view)} (now ${viewLabel(layout.default_view)})`);
  if (!shows.length && !hides.length && now.join() !== then.join()) parts.push("puts the tabs in the order " + andList(then.map(viewLabel)));
  return parts.length ? parts : null;
}
const msOf = v => { const s = getComputedStyle(document.documentElement).getPropertyValue(v).trim(), n = parseFloat(s) || 0; return /[^m]s$/.test(s) ? n * 1000 : n; };
const stillMotion = () => document.documentElement.classList.contains("no-anim") || matchMedia("(prefers-reduced-motion: reduce)").matches;
const pause = t => new Promise(r => setTimeout(r, t));
/* The page under the window: everything but the window itself, the tooltip and the toasts. */
const pageParts = () => [...document.body.children].filter(el => !["setup", "tip", "toasts"].includes(el.id) && !/^(SCRIPT|TEMPLATE)$/.test(el.tagName));

const SETUP = { el: null, step: 0, busy: false, closing: false, opener: null, picks: { dept: null, look: null }, change: {} };
function buildSetup() {
  const head = (id, title, lede) => h("header", { class: "sh" }, h("h2", { id, tabindex: "-1", text: title }), h("p", { text: lede }));
  const depts = DEPARTMENTS.map(d => h("button", { type: "button", class: "opt dept", "data-kind": "dept", "data-v": d.id, "aria-pressed": "false", tabindex: "-1" },
    h("b", { text: d.name }), h("span", { class: "sub" }, ...(d.lead ? [icon(VIEW_ICONS[d.lead]), viewLabel(d.lead)] : ["Every tab"]))));
  const looks = ["light", "dark", "sun"].map(m => h("button", { type: "button", class: "opt theme-card", "data-kind": "look", "data-v": m, "aria-pressed": "false",
    tabindex: "-1", "aria-label": `${lookName(m)}: ${LOOK_CARDS[m].toLowerCase()}` }, themeFace(m)));
  const mark = $(".logo svg").cloneNode(true);
  mark.querySelector("mask").id = "logo-cut-done"; mark.querySelector("[mask]").setAttribute("mask", "url(#logo-cut-done)");
  const el = h("div", { class: "setup", id: "setup", hidden: true },
    h("div", { class: "scrim" }),
    h("section", { class: "win", id: "setup-win", role: "dialog", "aria-modal": "true", "aria-labelledby": "h-dept" },
      h("div", { class: "wtop" },
        h("button", { type: "button", class: "btn back gone", id: "setup-back", "data-act": "back", disabled: true }, icon("back"), "Back"),
        h("p", { class: "eyebrow", id: "setup-n", text: "Step 1 of 2" }),
        h("button", { type: "button", class: "x", "data-act": "close", "aria-label": "Close", title: "Close and keep what you picked" }, icon("close"))),
      h("div", { class: "stage", id: "setup-stage" },
        h("div", { class: "step", id: "s-dept" }, head("h-dept", "Which department do you work in?", "Each shows the tab it opens on. Nothing is locked: every tab stays one switch away in Settings."),
          h("div", { class: "opts depts", role: "group", "aria-labelledby": "h-dept" }, ...depts)),
        h("div", { class: "step", id: "s-look", hidden: true }, head("h-look", "Choose a look", "Dawn is the light half, Dusk the dark half. A click changes the whole page; brightness and the rest are in Settings, under Look."),
          h("div", { class: "opts looks", role: "group", "aria-labelledby": "h-look" }, ...looks)))),
    h("section", { class: "done", id: "setup-done", role: "dialog", "aria-modal": "true", "aria-labelledby": "done-h", hidden: true },
      h("span", { class: "dmark" }, mark),
      h("h2", { id: "done-h", tabindex: "-1", text: "You’re set, enjoy your work session!" }),
      h("p", { id: "done-sum" }),
      h("div", { class: "row" }, h("button", { type: "button", class: "btn back", "data-act": "back" }, icon("back"), "Back"),
        h("button", { type: "button", class: "btn primary", id: "setup-start", "data-act": "close" }, "Start working"))));
  document.body.append(el);
  for (const o of el.querySelectorAll(".opts")) o.addEventListener("scroll", () => setupEdges(o), { passive: true });
  el.addEventListener("click", setupClick);
  el.addEventListener("keydown", setupKeys);
  addEventListener("resize", fitSetup);
  return el;
}
const setupPart = id => SETUP.el.querySelector("#" + id);
const setupSteps = () => [...SETUP.el.querySelectorAll(".step")];
/* A curve from the motion tokens; a browser that can't read it (linear() is from 2023) gets the plain one. */
const curveOf = v => { const c = getComputedStyle(document.documentElement).getPropertyValue(v).trim(); return c && CSS.supports("transition-timing-function", c) ? c : "ease"; };
const play = (el, kf, d, { curve = "--ease", part, since = 0 } = {}) => el.animate(kf, { duration: Math.max(1, d), delay: -since, easing: curveOf(curve), fill: "both", ...(part ? { pseudoElement: part } : {}) });
const unplay = el => { for (const a of el.getAnimations()) a.cancel(); };
/* Something that is already in place springs into it from `from`. Only the picture moves: the element is there, and takes
   clicks, from the first frame, and nothing waits for the end. With motion off it is simply there. */
function spring(el, from, to, part) {
  if (stillMotion()) return;
  const a = play(el, [from, to], msOf("--t-win"), { curve: "--spring", part });
  a.finished.then(() => a.cancel(), () => {});  // done, or replaced by the next move
}
/* A panel opens out of the control that opened it (its middle, when nothing did), a little small at first. */
function springOpen(el, opener) {
  if (stillMotion()) return;
  const o = opener && opener !== document.body && opener.isConnected && opener.getBoundingClientRect(), r = el.getBoundingClientRect();
  el.style.transformOrigin = o && o.width ? `${o.left + o.width / 2 - r.left}px ${o.top + o.height / 2 - r.top}px` : "";
  spring(el, { transform: "scale(0.94)" }, { transform: "none" });
}
/* A tab change: the view comes in from the side its tab is on, 15 px (inside the page's 16 px gutter, so nothing scrolls
   sideways), and the light under the open tab glides over from the tab before. */
function tabMove(from, to, was) {
  if (stillMotion()) return;
  const order = visibleViews(), nav = document.documentElement.classList, b = $("#tab-" + to), view = $("#view-" + to);
  const way = (order.indexOf(to) < order.indexOf(from) ? -1 : 1) * msOf("--travel") * 2.5;
  unplay(view);
  spring(view, { opacity: 0, transform: `translate${nav.contains("nav-left") || nav.contains("nav-right") ? "Y" : "X"}(${way}px)` }, { opacity: 1, transform: "none" });
  const now = b && b.getBoundingClientRect();
  if (!was || !was.width || !now || !now.width) return;
  spring(b, { inset: `${was.top - now.top}px ${now.right - was.right}px ${now.bottom - was.bottom}px ${was.left - now.left}px` }, { inset: "0px" }, "::before");
}
function setupMark(kind, v) {
  const all = [...SETUP.el.querySelectorAll(`.opt[data-kind="${kind}"]`)], cur = all.find(o => o.dataset.v === v) || null;
  for (const o of all) { o.setAttribute("aria-pressed", String(o === cur)); o.tabIndex = o === (cur || all[0]) ? 0 : -1; }
}
/* A list that scrolls fades at each edge that has more, so a card cut by the edge reads as more to come. */
function setupEdges(o) {
  const t = o.scrollTop > 1, b = o.scrollTop + o.clientHeight < o.scrollHeight - 1;
  o.dataset.more = (t ? "top" : "") + (t && b ? " " : "") + (b ? "bottom" : "");
}
function setupStepUI(n) {
  const steps = setupSteps(), back = setupPart("setup-back");
  steps.forEach((s, i) => { s.hidden = i !== n; });
  back.classList.toggle("gone", n === 0); back.disabled = n === 0;
  setupPart("setup-n").textContent = `Step ${n + 1} of 2`;
  setupPart("setup-win").setAttribute("aria-labelledby", steps[n].querySelector("h2").id);
  SETUP.step = n;
  steps[n].querySelectorAll(".opts").forEach(setupEdges);
}
/* The window keeps one height, the taller step's, so Back, the step and Close never move. */
function fitSetup() {
  const win = SETUP.el && setupPart("setup-win");
  if (!win || SETUP.el.hidden || win.hidden) return;
  const steps = setupSteps();
  win.style.height = "";
  let tall = 0;
  for (const s of steps) { steps.forEach(x => { x.hidden = x !== s; }); tall = Math.max(tall, win.getBoundingClientRect().height); }
  steps.forEach((x, i) => { x.hidden = i !== SETUP.step; });
  win.style.height = Math.ceil(tall) + "px";
  steps[SETUP.step].querySelectorAll(".opts").forEach(setupEdges);
}
const focusHead = el => el.querySelector("h2").focus({ preventScroll: true });
/* One window: the old content fades out and the new fades in, in the same place. */
async function setupGo(n, dir) {
  const stage = setupPart("setup-stage"), tr = msOf("--travel");
  await play(stage, [{ opacity: 1, transform: "none" }, { opacity: 0, transform: `translateX(${-dir * tr}px)` }], msOf("--t-win-out")).finished;
  setupStepUI(n);
  const fadeIn = play(stage, [{ opacity: 0, transform: `translateX(${dir * tr}px)` }, { opacity: 1, transform: "none" }], msOf("--t-win"));
  focusHead(setupSteps()[n]);
  await fadeIn.finished;
  unplay(stage);
}
/* Picks change the page behind at once (not saved until the window closes). */
function setupPreview(change) {
  SETUP.change = deepMerge(SETUP.change, change);
  PREFS = deepMerge(PREFS, change);
}
/* A department dims the page a moment and brings it back with its start, in step with the window. */
function setupDept(id) {
  const out = msOf("--t-win-out"), all = out + msOf("--t-win"), parts = pageParts();
  const dims = parts.map(p => p.animate([{ opacity: 1 }, { opacity: 0.4, offset: Math.min(0.9, out / Math.max(1, all)) }, { opacity: 1 }], { duration: Math.max(1, all), easing: "ease" }));
  setTimeout(() => {
    setupPreview({ profile: { department: id }, layout: startLayout(id) });
    applyLayout(PREFS.layout); showTab(PREFS.layout.default_view, false); showStartNote(startNote(id));
  }, stillMotion() ? 0 : out);
  return Promise.all(dims.map(a => a.finished.catch(() => null)));
}
async function setupLook(mode) {
  await loadFaces(themeId({ mode }));
  const wear = () => { setupPreview({ look: { mode } }); applyLook(PREFS); };
  if (!stillMotion() && document.startViewTransition) {
    document.documentElement.style.setProperty("--vt", msOf("--t-win") + "ms");
    await document.startViewTransition(wear).finished.catch(() => null);
  } else wear();
}
async function setupShowDone() {
  const win = setupPart("setup-win"), done = setupPart("setup-done"), d = deptOf(SETUP.picks.dept);
  await play(win, [{ opacity: 1, transform: "none" }, { opacity: 0, transform: "scale(0.98)" }], msOf("--t-win-out")).finished;
  win.hidden = true; unplay(win);
  setupPart("done-sum").textContent = `${d && d.views ? d.name + " start" : "The general start"}, ${lookName(SETUP.picks.look)}. Change either in Settings, under Department and look.`;
  done.classList.remove("arrive"); done.hidden = false; void done.offsetWidth; done.classList.add("arrive");
  setupPart("setup-start").focus({ preventScroll: true });
  await play(done, [{ opacity: 0, transform: `translateY(${msOf("--travel")}px) scale(0.98)` }, { opacity: 1, transform: "none" }], msOf("--t-win")).finished;
  unplay(done);
}
async function setupBackFromDone() {
  const win = setupPart("setup-win"), done = setupPart("setup-done");
  await play(done, [{ opacity: 1 }, { opacity: 0, transform: "scale(0.98)" }], msOf("--t-win-out")).finished;
  done.hidden = true; unplay(done);
  setupStepUI(1); win.hidden = false; fitSetup();
  focusHead(setupSteps()[1]);
  await play(win, [{ opacity: 0, transform: "scale(0.98)" }, { opacity: 1, transform: "none" }], msOf("--t-win")).finished;
  unplay(win);
}
async function setupPick(o) {
  const kind = o.dataset.kind, v = o.dataset.v;
  setupMark(kind, v);
  await pause(msOf("--t-hold"));  // the pick shows before anything moves
  if (kind === "dept") { SETUP.picks.dept = v; await Promise.all([setupDept(v), setupGo(1, 1)]); }
  else { SETUP.picks.look = v; await setupLook(v); await setupShowDone(); }
}
/* Opens over the working page. On the first visit `from` is empty; Settings passes its button, which gets focus back. */
function openSetup(from) {
  const el = SETUP.el || (SETUP.el = buildSetup());
  if (!el.hidden) return;
  const open = document.querySelector(".modal-back"); if (open) open.close();
  hideTip();
  SETUP.opener = from || null; SETUP.closing = false; SETUP.change = {};
  SETUP.picks = { dept: PREFS.profile.department, look: PREFS.look.mode };
  el.hidden = false;
  for (const p of pageParts()) p.inert = true;
  setupPart("setup-done").hidden = true; setupPart("setup-done").classList.remove("arrive"); setupPart("setup-win").hidden = false;
  setupMark("dept", SETUP.picks.dept); setupMark("look", SETUP.picks.look); setupStepUI(0); fitSetup();
  void el.offsetWidth; el.classList.add("open");
  const win = setupPart("setup-win");
  play(win, [{ opacity: 0, transform: `translateY(${msOf("--travel")}px) scale(0.98)` }, { opacity: 1, transform: "none" }], msOf("--t-win")).finished.then(() => unplay(win));
  focusHead(setupSteps()[0]);
}
/* Close, Esc or Start working: the picks so far are kept and saved, and the page is yours. */
async function closeSetup() {
  const el = SETUP.el;
  if (!el || el.hidden || SETUP.closing) return;
  SETUP.closing = true;
  const done = setupPart("setup-done"), cur = done.hidden ? setupPart("setup-win") : done;
  el.classList.remove("open");
  await play(cur, [{ opacity: 1 }, { opacity: 0, transform: "scale(0.98)" }], msOf("--t-win-out")).finished;
  el.hidden = true; unplay(cur); SETUP.closing = false;
  for (const p of pageParts()) p.inert = false;
  (SETUP.opener && SETUP.opener.isConnected ? SETUP.opener : $('#nav [aria-selected="true"]'))?.focus({ preventScroll: true });
  const first = !PREFS.setup_done;
  try { await savePrefs({ ...SETUP.change, setup_done: true }); }
  catch (e) { PREFS.setup_done = true; toast("Your picks are on this page but not saved: " + e.message); }
  if (first && typeof startTourOnce === "function") startTourOnce();
}
/* One change at a time: a second click while the window moves is ignored, and aria-busy says so. */
async function setupRun(fn) {
  if (SETUP.busy) return;
  SETUP.busy = true; SETUP.el.setAttribute("aria-busy", "true");
  try { await fn(); } finally { SETUP.busy = false; SETUP.el.removeAttribute("aria-busy"); }
}
function setupClick(e) {
  const o = e.target.closest(".opt");
  if (o) return setupRun(() => setupPick(o));
  const a = e.target.closest("[data-act]");
  if (e.target.classList.contains("scrim") || (a && a.dataset.act === "close")) return setupRun(closeSetup);
  if (a && a.dataset.act === "back") return setupRun(() => setupPart("setup-done").hidden ? (SETUP.step > 0 ? setupGo(SETUP.step - 1, -1) : null) : setupBackFromDone());
}
/* Arrow keys move between the choices, Enter or a click picks; Tab stays inside the open pop-up; Esc closes. */
function setupMove(o, key) {
  const all = [...o.parentElement.querySelectorAll(".opt")], i = all.indexOf(o), box = x => x.getBoundingClientRect();
  let j = i;
  if (key === "Home") j = 0; else if (key === "End") j = all.length - 1;
  else if (key === "ArrowRight") j = Math.min(all.length - 1, i + 1); else if (key === "ArrowLeft") j = Math.max(0, i - 1);
  else {
    const r = box(o), cx = r.left + r.width / 2, down = key === "ArrowDown";
    const rows = all.filter(x => (down ? box(x).top > r.bottom - 2 : box(x).bottom < r.top + 2));
    if (!rows.length) return;
    const edge = down ? Math.min(...rows.map(x => box(x).top)) : Math.max(...rows.map(x => box(x).top));
    const row = rows.filter(x => Math.abs(box(x).top - edge) < 2), mid = x => box(x).left + box(x).width / 2;
    j = all.indexOf(row.reduce((a, b) => (Math.abs(mid(b) - cx) < Math.abs(mid(a) - cx) ? b : a)));
  }
  for (const x of all) x.tabIndex = x === all[j] ? 0 : -1;
  all[j].focus();
}
function setupKeys(e) {
  if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setupRun(closeSetup); return; }
  const o = e.target.closest && e.target.closest(".opt");
  if (o && ["ArrowRight", "ArrowLeft", "ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)) { e.preventDefault(); setupMove(o, e.key); return; }
  if (e.key !== "Tab") return;
  const pane = setupPart("setup-done").hidden ? setupPart("setup-win") : setupPart("setup-done");
  const f = [...pane.querySelectorAll("button")].filter(b => !b.disabled && b.tabIndex >= 0 && b.getClientRects().length && getComputedStyle(b).visibility !== "hidden");
  if (!f.length) return;
  const i = f.indexOf(document.activeElement);
  if (e.shiftKey && i <= 0) { f[f.length - 1].focus(); e.preventDefault(); }
  else if (!e.shiftKey && (i === f.length - 1 || i < 0)) { f[0].focus(); e.preventDefault(); }
}
/* What a start opened, said once under the bar; not saved, gone at the next load or on Dismiss. */
function showStartNote(text) {
  let note = $("#dept-note");
  if (!note) {
    note = h("p", { class: "dept-note", id: "dept-note", role: "status" }, h("span"),
      h("button", { type: "button", "aria-label": "Dismiss", onclick: () => { note.hidden = true; } }, icon("close")));
    $("main.wrap").prepend(note);
  }
  note.querySelector("span").textContent = text; note.hidden = false;
}
/* Settings > Appearance > Department and look: the department, what applying its start would switch, and the window. */
function deptSection(draft, set) {
  const cur = draft.profile.department, diff = startDiff(draft.layout, cur);
  const pick = h("select", { "aria-label": "Department", onchange: e => set("profile.department", e.target.value || null, true) },
    h("option", { value: "", text: "Not picked", selected: !cur }), ...DEPARTMENTS.map(d => h("option", { value: d.id, text: d.name, selected: d.id === cur })));
  const apply = h("button", { type: "button", class: "btn", disabled: !diff, onclick: () => {
    const L = startLayout(cur);
    set("layout", { ...draft.layout, ...L }, true); showTab(L.default_view); toast("Applied: " + startNote(cur));
  } }, "Apply this start");
  return [
    field("Department", "Only a label: changing it leaves your tabs as they are until you apply its start.", pick),
    field("Start", startNote(cur), h("div", {}, apply,
      h("p", { class: "start-diff", text: diff ? "Applying it " + diff.join("; ") + "." : "Your tabs already match this start." }))),
    field("First-visit window", "The department, then the look, as on the first visit, with your picks kept.",
      h("button", { type: "button", class: "btn", id: "reopen-setup", onclick: () => openSetup($("#open-settings")) }, "Open it again")),
  ];
}

/* =========================================================== Settings window */
let restartPending = false;
/* Five sections; the older, finer names still open the one that holds them. */
const SETTINGS_ALIASES = { look: "appearance", background: "appearance", layout: "appearance", features: "watching", sources: "watching", alerts: "watching", autostart: "computer", data: "computer" };
const setSub = (title, nodes) => [h("div", { class: "eyebrow set-sub", text: title }), ...nodes];
function openSettings(section = "appearance") {
  section = SETTINGS_ALIASES[section] || section;
  const sections = [
    ["appearance", "Appearance", (d, s) => [...setSub("Department and look", deptSection(d, s)), ...setSub("Look", lookSection(d, s)), ...setSub("Layout", layoutSection(d, s))]],
    ["watching", "Watching", (d, s) => [...setSub("Features", featuresSection(d, s)), ...setSub("Sources", sourcesSection(d, s)),
      ...(VIEWS.alerts && typeof alertsSection === "function" ? setSub("Review", alertsSection(d, s)) : []),
      ...(typeof approvalsSection === "function" ? setSub("Approvals", approvalsSection(d, s)) : [])]],
    ["pairing", "Pairing", null], ["sync", "Sync", null], ["team", "Team", null], ["computer", "This computer", null],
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
    list.replaceChildren(...sections.map(([k, label]) => h("button", { type: "button", "aria-current": String(k === section), onclick: () => { section = k; render(); list.querySelector('[aria-current="true"]')?.focus(); } }, label)));  // the pressed button was redrawn
    const s = sections.find(x => x[0] === section);
    const pairNote = mode !== "demo" && !OWNER.key && s[2] ? h("p", { class: "risk caution", text: "This browser isn't paired, so changes can't be saved. " + PAIR_HINT }) : null;
    fill(pane, pairNote, h("div", { class: "fields" }, ...(s[2] ? s[2](PREFS, set) : section === "pairing" ? pairingPane(set, render) : section === "sync" ? syncPane(render) : section === "team" ? teamPane(render)
      : [...(window.luneteApp ? setSub("Project", projectPane()) : []), ...setSub("Start at login", autostartPane()), ...setSub("Your settings", dataPane())])));
  }
  const body = h("div", { class: "settings" }, banner, h("div", { class: "set-grid" }, list, pane));
  openModal("Settings", body, { wide: true });
  paintBanner(); render();
}
async function restartNow() {
  try { await OWNER.post("/api/restart"); toast("Restarting…"); setTimeout(() => location.reload(), 3500); }
  catch (e) { toast("Couldn't restart: " + e.message); }
}
// A short command, broken only between its words: "--dry-run" never splits at a hyphen. Copies as the same text.
function cmdCode(text) { return h("code", {}, ...String(text || "").split(" ").flatMap((w, i) => i ? [" ", h("span", { class: "nobr", text: w })] : [h("span", { class: "nobr", text: w })])); }
// Only in the Linux app's own window, which puts window.luneteApp there: the window takes this link and asks for the folder.
function projectPane() {
  const now = document.getElementById("project").textContent;
  return [field("Project folder", `Lunete watches ${now}. Another folder starts Lunete again there; Replay keeps what it has recorded.`,
    h("button", { type: "button", class: "btn", onclick: () => { location.href = window.luneteApp.pick; } }, "Pick another folder"))];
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
        s.move ? h("div", { class: "svc-move", role: "note" },
          h("b", { text: s.old && s.old.name === s.name ? `Lunete 0.5's name: ${s.name}` : `Left over from Lunete 0.5: ${s.old ? s.old.name : ""}` }),
          h("p", { text: s.note }),
          kv([["Move it", cmdCode(s.move)], ["See each step first", cmdCode(s.move + " --dry-run")]])) : null,
        kv([["How", `${s.kind} ${s.name}`], s.exec && ["Runs", h("code", { text: s.exec })], s.since && ["Since", s.since], s.pid && ["Process", String(s.pid)], s.file && ["File", s.file]]),
        s.hardening && s.hardening.length ? h("details", {}, h("summary", {}, h("span", { text: `Safety settings (${s.hardening.length})` }), icon("chevron")),
          h("ul", { class: "dlist" }, ...s.hardening.map(x => h("li", {}, h("code", { text: x.rule }), x.means ? h("small", { text: x.means }) : null)))) : null,
        s.logs && s.logs.length ? h("details", {}, h("summary", {}, h("span", { text: `Recent log (${s.logs.length} lines)` }), icon("chevron")), h("pre", { class: "raw", text: s.logs.join("\n") })) : null,
        kv([["Stop now", cmdCode(s.stop)], ["Start at login", cmdCode(s.enable)], ["Remove", cmdCode(s.remove)]]))));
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
      h("details", { class: "recover" }, h("summary", {}, h("span", { text: "What to do" }), icon("chevron")),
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
  let m = openModal("Set up two-factor authentication", box);
  const closeFn = () => (m && m.close ? m.close() : document.querySelector(".modal-back")?.remove());
  const add = (tag, attrs) => new Promise((ok, fail) => { const el = h(tag, attrs); el.onload = ok; el.onerror = fail; document.head.append(el); });
  const alreadyOn = err => { if (err.totp) { OWNER.totp = true; closeFn(); render(); } return err.totp; };  // draws "Turn off", which the message names
  (async () => {
    const d = await OWNER.post("/api/2fa/begin");
    if (!window.qrcode) await add("script", { src: "/static/vendor/qrcode.js" });
    const qr = window.qrcode(0, "M"); qr.addData(d.uri); qr.make();
    const pic = h("div", { class: "qr" }); pic.innerHTML = qr.createSvgTag({ cellSize: 4, margin: 2, scalable: true });
    const code = h("input", { type: "text", inputmode: "numeric", autocomplete: "one-time-code", placeholder: "Code the app shows", "aria-label": "Code", class: "otp" });
    let busy = false;  // while a code is on its way: a second press would be refused, and the refusal closes the window with the codes
    const form = h("form", { class: "pwrow", onsubmit: async e => {
      e.preventDefault();
      if (busy) return;
      busy = true;
      try {
        const r = await OWNER.post("/api/2fa/confirm", { code: code.value.trim() });
        OWNER.totp = true; OWNER.fresh = true;
        const text = r.recovery.join("\n");
        if (!box.isConnected) m = openModal("Set up two-factor authentication", box);  // closed while the code was on its way: these show once
        // The window is smaller with the codes in it, so a double click's second press lands beside it: that must not close it.
        box.closest(".modal-back")?.addEventListener("mousedown", e => { if (e.target === e.currentTarget) e.stopImmediatePropagation(); }, true);
        fill(box, h("p", { text: "Two-factor authentication is on. These recovery codes each work once if the phone is lost. Save them now: they are not shown again." }),
          h("div", { class: "codes" }, ...r.recovery.map(c => h("span", { text: c }))),
          h("div", { class: "pwrow" },
            h("button", { type: "button", class: "btn", onclick: () => navigator.clipboard?.writeText(text).then(() => toast("Copied.")) }, "Copy"),
            h("a", { class: "btn", href: URL.createObjectURL(new Blob([text + "\n"], { type: "text/plain" })), download: "lunete-recovery-codes.txt" }, "Download"),
            h("button", { type: "button", class: "btn primary", onclick: () => { closeFn(); render(); } }, "Done")));
      } catch (err) { busy = false; toast("Not confirmed: " + err.message); if (alreadyOn(err)) return; code.value = ""; code.focus(); }
    } }, code, h("button", { type: "submit", class: "btn primary" }, "Confirm"));
    fill(box, h("p", { class: "muted", style: "margin:0", text: "1. Scan this with your authenticator app, or enter the key by hand." }), pic,
      h("div", { class: "cmd", text: d.secret }),
      h("p", { class: "muted", style: "margin:0", text: "2. Enter the six-digit code the app shows." }), form);
    code.focus();
  })().catch(err => { toast("Couldn't start: " + err.message); if (!alreadyOn(err)) closeFn(); });
}
function syncWhen(t) { return t ? new Date(t * 1000).toLocaleString() : "never"; }
function syncPane(render) {
  const box = h("div", { class: "fields" }, h("p", { class: "muted", text: "Loading…" }));
  if (mode === "demo") { fill(box, h("p", { class: "muted", text: "Example only." })); return [box]; }
  if (!OWNER.key) { fill(box, h("p", { class: "muted", text: "Pair this browser to set up sync." })); return [box]; }
  fetch("/api/sync", { cache: "no-store" }).then(r => r.json()).then(st => {
    const intro = h("p", { class: "muted", style: "margin:0", text: "Your settings on every computer you use, through a place you own: a folder that Dropbox, Drive, Nextcloud or Syncthing already carry, or a private GitHub Gist. Everything is encrypted here with a passphrase first, so the carrier can't read them; only this computer's name, the time and an id stay readable. Pairing, passwords, second-factor secrets, tokens and alerts never travel." });
    if (st.configured) {
      const others = Object.entries(st.devices || {});
      fill(box, intro,
        field("This computer", `Called '${st.device}'.`, h("span", { class: "chip " + (st.last_error ? "bad" : "ok"), text: st.last_error ? "not working" : "on" })),
        field("Where", null, h("div", { class: "cmd", text: st.where })),
        field("Last", null, h("span", { class: "muted", text: `pushed ${syncWhen(st.last_push)}, pulled ${syncWhen(st.last_pull)}` })),
        st.last_error ? field("Problem", null, h("p", { class: "risk caution", text: st.last_error })) : null,
        field("Other computers", others.length ? null : "None yet: set up sync there with the same passphrase.",
          others.length ? h("ul", { class: "dlist" }, ...others.map(([n, d]) => h("li", {}, h("b", { text: n }),
            h("small", { text: `last sent something ${syncWhen(d.updated)}` }))) ) : null),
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
      ? field("Folder", ["A folder another program keeps in sync for you. The copy is ", h("code", {}, "lunete-sync.json"),
        ", and the same copy as ", h("code", {}, "hlidskjalv-sync.json"), " for computers still on Lunete 0.5."], path)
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
function clockNote(names) {  // teammates whose file is dated ahead of this computer's clock: one of the two is wrong
  const one = names.length === 1;
  return `${names.length} ${one ? "teammate is" : "teammates are"} left out because a computer's clock is ahead: ${names.join(", ")}. Set the date and time to automatic on ${one ? "that computer" : "those computers"} and on this one.`;
}
function behindNote(names) {  // their files look old here but keep changing: the computers are on, so a clock is wrong
  const one = names.length === 1;
  return `${names.length} ${one ? "teammate's file looks" : "teammates' files look"} about half an hour old or older but ${one ? "keeps" : "keep"} changing, so a clock is wrong: ${names.join(", ")}. They are still listed, with wrong times. Set the date and time to automatic on this computer and on theirs.`;
}
function teamPane(render) {
  const box = h("div", { class: "fields" }, h("p", { class: "muted", text: "Loading…" }));
  if (mode === "demo") { fill(box, h("p", { class: "muted", text: "Example only." })); return [box]; }
  if (!OWNER.key) { fill(box, h("p", { class: "muted", text: "Pair this browser to set up the team view." })); return [box]; }
  fetch("/api/team", { cache: "no-store", headers: { "X-Lunete-Key": OWNER.key } }).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }).then(st => {
    const intro = h("p", { class: "muted", style: "margin:0", text: "See when a teammate's agent is stuck, and offer help. Each computer writes one sealed file into a folder your team already shares (Syncthing, Drive, Dropbox or Nextcloud), locked with a team passphrase; there is no server. A stop travels once it has lasted ten minutes: your name, the project folder's name (you can hide it), the kind of stop, since when and the reset time. Prompts, paths, commands, cost and activity never travel, and nobody can answer or restart anything on your computer." });
    if (st.configured) {
      fill(box, intro,
        field("You", `Your team sees you as '${st.name}'.`, h("span", { class: "chip " + (st.last_error ? "bad" : "ok"), text: st.last_error ? "not working" : "on" })),
        field("Folder", null, h("div", { class: "cmd", text: st.where })),
        field("Teammates", null, h("span", { class: "muted", text: st.teammates ? `${st.teammates} heard from in the last half hour.`
          : "None heard from in the last half hour. Each teammate joins from their own Lunete, with the same folder and passphrase." })),
        ...[[st.clock_ahead, clockNote], [st.clock_behind, behindNote]].map(([names, note]) =>
          names && names.length ? field("Clocks", null, h("p", { class: "risk caution", style: "margin:0", text: note(names) })) : null),
        field("Project names", "Off: your team sees “a project” instead of the folder's name.", toggleCtl(!st.hide_project, async v => {
          try { await OWNER.post("/api/team/hide", { on: !v }); toast(v ? "Project names are shared." : "Project names are hidden."); } catch (e) { toast("Not changed: " + e.message); }
          render(); }, "Share project folder names")),
        st.last_error ? field("Problem", null, h("p", { class: "risk caution", text: st.last_error })) : null,
        field("Leave", "Removes this computer's file from the team folder. Everyone else's stays.", h("div", { class: "pwrow" },
          h("button", { type: "button", class: "btn", onclick: async () => { if (!confirm("Leave the team view on this computer? Your file is removed from the team folder.")) return;
            try { await withStepUp(() => OWNER.post("/api/team/off")); toast("You left the team view."); render(); } catch (e) { toast("Not changed: " + e.message); } } }, "Leave the team"))));
      return;
    }
    let share = true;
    const path = h("input", { type: "text", placeholder: "/home/you/Sync/team", spellcheck: "false", "aria-label": "Team folder" });
    const pass = h("input", { type: "password", autocomplete: "new-password", placeholder: "Team passphrase (8+ characters, the same for everyone)", "aria-label": "Team passphrase" });
    const name = h("input", { type: "text", maxlength: "40", placeholder: "Your name, as your team will see it", "aria-label": "Your name" });
    const send = async newTeam => {
      try {
        const r = await withStepUp(() => OWNER.post("/api/team/setup", { path: path.value.trim(), passphrase: pass.value, name: name.value.trim(), hide_project: !share, new_team: newTeam }));
        if (r.needs === "new_team") return ask(r.unreadable);
        toast("The team view is on."); render();
        const here = $(".set-nav [aria-current='true']"); if (here) here.focus();  // the form is gone: don't drop the keyboard on the page
      } catch (e) {
        if (e.status !== 409) return toast("Not joined: " + e.message);
        // A name a teammate has: the words stay until the name is changed, with the cursor in it.
        fill(joinRow, h("p", { class: "risk caution", id: "team-name-note", role: "alert", style: "margin:0 0 8px", text: e.message }), join);
        name.setAttribute("aria-describedby", "team-name-note");
        name.focus(); name.select();
      }
    };
    const join = h("button", { type: "button", class: "btn primary", onclick: () => send(false) }, "Join");
    const joinRow = h("div", {}, join);
    // No team file in the folder, or none that can be read: nothing is joined until you say a new team is what you meant.
    const ask = unreadable => {
      const back = h("button", { type: "button", class: "btn", "aria-describedby": "team-new-note", onclick: () => { unask(); join.focus(); } }, "Go back");
      fill(joinRow, h("p", { class: "risk caution", id: "team-new-note", role: "alert", style: "margin:0 0 8px", text: unreadable
          ? `${unreadable} team ${unreadable === 1 ? "file" : "files"} in this folder can't be read and may still be arriving, so joining now starts a new team. Go back and wait for the folder to sync.`
          : "No teammate's file is in this folder, so joining starts a new team. If a teammate already started one, go back and wait for the folder to sync." }),
        h("div", { class: "pwrow" }, back, h("button", { type: "button", class: "btn", "aria-describedby": "team-new-note", onclick: () => send(true) }, "Start a new team")));
      back.focus();
    };
    const unask = () => { if (joinRow.firstChild !== join) fill(joinRow, join); name.removeAttribute("aria-describedby"); };  // an edited field is a new question
    for (const i of [path, pass, name]) i.addEventListener("input", unask);
    fill(box, intro,
      field("Folder", ["A folder your team already shares. Lunete writes one file there for this computer, ", h("code", {}, "lunete-team-<random id>.json"), "."], path),
      field("Team passphrase", "Joining needs the passphrase the team started with. Nobody can recover it.", pass),
      field("Your name", "What your team sees beside your stops.", name),
      field("Project names", "Off: your team sees “a project” instead of the folder's name.", toggleCtl(true, v => { share = v; }, "Share project folder names")),
      field("", null, joinRow));
  }).catch(() => fill(box, h("p", { class: "risk caution", text: "Couldn't read the team view's status." })));
  return [box];
}
function dataPane() {
  const file = h("input", { type: "file", accept: "application/json", hidden: true, onchange: async e => {
    const f = e.target.files[0]; if (!f) return;
    try { const data = JSON.parse(await f.text()); delete data.version; await savePrefs(data); toast("Settings imported."); }
    catch (err) { toast("Couldn't import: " + err.message); }
  } });
  return [
    field("Export", "Download your settings as a file.", h("button", { type: "button", class: "btn", onclick: () => {
      const a = h("a", { href: URL.createObjectURL(new Blob([JSON.stringify(PREFS, null, 2)], { type: "application/json" })), download: "lunete-settings.json" }); a.click(); } }, "Export")),
    field("Import", "Load a settings file; it's checked before anything changes.", h("div", {}, file, h("button", { type: "button", class: "btn", onclick: () => file.click() }, "Import…"))),
    field("Reset", "Back to the defaults (the first-visit window will show again).", h("button", { type: "button", class: "btn", onclick: async () => {
      if (!confirm("Reset every setting to its default?")) return;
      try {
        if (mode === "demo") { store.set("demoPrefs", {}); PREFS = clone(DEFAULT_PREFS); applyPrefs(); }
        else { const r = await withStepUp(() => OWNER.post("/api/settings", { reset: true })); PREFS = deepMerge(DEFAULT_PREFS, r.settings); applyPrefs(); }
        toast("Reset to defaults.");
      } catch (e) { toast("Couldn't reset: " + e.message); }
    } }, "Reset to defaults")),
  ];
}

/* =========================================================== alerts */
const SEV = { critical: { n: 3, label: "Critical", icon: "danger" }, high: { n: 2, label: "High", icon: "danger" },
  medium: { n: 1, label: "Medium", icon: "warn" }, info: { n: 0, label: "Info", icon: "info" } };
const ALERT_SOURCES = {
  ai_commands: { label: "Commands the AI ran", tip: "Risky shell commands an AI agent (Claude Code) ran in this project." },
  stalls: { label: "Stalled agents", tip: "An AI agent (Claude Code) stopped: a usage limit, an API error it gave up on, or a permission prompt nobody answered. A session waits for you; a stopped helper (subagent) reports to Claude, not to you." },
  refused_access: { label: "Refused access", tip: "Requests Lunete or Trioditis turned away: other websites, wrong keys, other host names." },
  persistence: { label: "Persistence changes", tip: "Something set itself up to run later: login items, scheduled jobs, shell startup files, SSH keys, Git hooks." },
  system_log: { label: "sudo and logins", tip: "Administrator commands and logins, from the system journal." },
  cost: { label: "Spend and limits", tip: "A spending cap 75% used or reached, or a provider rate limit used up." },
};
const AL = { list: new Map(), acks: new Set(), syslog: null, filter: { q: "", source: "", min: "info" } };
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
    expected: false, ev, data: { cwd: ev.cwd, why: ev.why, actor: { kind: "ai", name: ev.agent || "", model: ev.model } } };
}
function addAlert(a, live) {
  if (!a || AL.list.has(a.uid)) return;
  AL.list.set(a.uid, a);  // kept even when its source is off, so switching it back on shows it
  const waits = a.source === "stalls" && GATE.state === "ready";  // told as a wait, once, by waitTell()
  if (live && waits) loadGate();
  if (live && !waits && PREFS.alerts[a.source] !== false && !a.expected && SEV[a.severity].n >= SEV[PREFS.alerts.toast_min].n) notifyAlert(a);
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
  paintLook();
}
const bySeverity = (x, y) => SEV[y.severity].n - SEV[x.severity].n || y.ts - x.ts;
/* What an alert says at the top of a page: what happened, and what that means. A risky command's alert holds the
   command, then one bulleted line per rule. */
function lookText(a) {
  const lines = String(a.detail || "").split("\n");
  if (a.source !== "ai_commands") return { title: a.title, body: lines[0] };
  const at = lines.findIndex(l => l.startsWith("\u2022 "));
  const command = lines.slice(0, at < 0 ? lines.length : at).join("\n"), push = forcePush(command);
  if (!push) return { title: a.title, body: at < 0 ? "" : lines[at].slice(2), command };
  const who = agentName(whoOf(a)?.name);
  return { title: `${who} ran a force push${push.branch ? " to " + push.branch : ""}`, body: FORCE_PUSH };
}
function lookCard(a) {
  const t = lookText(a);
  const el = h("article", { class: `panel look sev-${a.severity}`, style: `--c: var(--sev-${a.severity})`, "data-uid": a.uid },
    h("div", { class: "grow" }, h("h3", { text: t.title }), t.body ? h("p", { text: t.body }) : null, t.command ? h("code", {}, ...inOrder(gateShort(t.command, 160))) : null),
    h("span", { class: "look-when" }, a.severity === "high" ? null : SEV[a.severity].label + " · ", h("time", { "data-ts": a.ts, text: ago(a.ts) })),
    h("button", { type: "button", class: "btn small", "aria-label": "Mark seen: " + t.title, onclick: e => { e.stopPropagation(); markSeen(a, e.currentTarget); } }, "Mark seen"));
  return pickable(el, () => ({ kind: "event", ev: a, src: "live" }));
}
/* Marking the row seen removes it: a keyboard user goes to the next one, or to what the page says below. */
function markSeen(a, button) {
  const had = document.activeElement === button, box = button.closest("#look-slot, #alerts-slot");
  ackAlerts([a.uid]);
  if (!had || !box) return;
  (box.querySelector(".look button") || (box.id === "look-slot" ? $("#world-slot .summary") : $("#gate-h"))).focus();
}
/* Activity: one row on top while something risky is unseen, and no row and no room for it otherwise. */
let lookShown = "";
function paintLook() {
  const slot = $("#look-slot"); if (!slot) return;
  const risky = unread().filter(a => SEV[a.severity].n >= SEV.high.n && a.source !== "stalls").sort(bySeverity);
  const key = risky.length ? `${risky[0].uid}|${risky.length}` : "";
  slot.hidden = !risky.length;
  if (key === lookShown) return;
  lookShown = key;
  fill(slot, risky.length ? [lookCard(risky[0]), risky.length > 1 ? h("button", { type: "button", class: "btn small look-more",
    onclick: () => showTab("alerts") }, `${many(risky.length - 1, "more risky thing")} in Review`) : null] : []);
}
async function ackAlerts(uids) {
  uids.forEach(u => AL.acks.add(u)); paintAlertBadge(); renderAlerts(); if (currentTab === "details") renderDetails();
  if (mode === "demo") return store.set("demoAcks", [...AL.acks]);
  try { await OWNER.post("/api/alerts/ack", { ids: uids }); store.set("seenAt", Date.now()); } catch (e) { toast("Not saved: " + e.message); }
}
/* What was marked seen elsewhere: another tab of this browser says so through storage, at once; another browser or
   computer is asked when you come back to this page. */
async function readAcks() {
  if (mode === "demo" || mode === "connecting") return;
  let acks; try { acks = (await (await fetch("/api/alerts", { cache: "no-store" })).json()).acks || []; } catch { return; }
  if (acks.every(u => AL.acks.has(u))) return;
  acks.forEach(u => AL.acks.add(u)); paintAlertBadge(); renderAlerts(); if (currentTab === "details") detailsChanged();
}
addEventListener("storage", e => { if (e.key === STORE + "seenAt") readAcks(); });
addEventListener("focus", () => readAcks());
/* A tab that is already open learns the single-key switch: a tab of this browser from the saved settings, another browser
   or the app's window when it gets the focus. Only the switch is copied, so nothing else changes under the person. */
const keysPref = s => { if (s && s.layout) { PREFS.layout.single_keys = s.layout.single_keys !== false; applyKeys(); } };
addEventListener("storage", e => { if (e.key === STORE + "prefsCache" && e.newValue) try { keysPref(JSON.parse(e.newValue)); } catch {} });
addEventListener("focus", async () => { if (mode !== "demo") try { keysPref((await (await fetch("/api/settings", { cache: "no-store" })).json()).settings); } catch {} });
document.addEventListener("visibilitychange", () => { if (!document.hidden) readAcks(); });
let audioCtx = null;
function notifyAlert(a) {
  toast(`${SEV[a.severity].label}: ${a.title}`);
  popUp(`Lunete · ${SEV[a.severity].label}`, a.title, a.uid, a.severity);
}
/* The computer's own notification and the short sound, each only when its switch in Settings is on. Tabs that show the same
   `tag` replace each other's, so there is one. */
function popUp(title, body, tag, severity) {
  let note = null;
  if (PREFS.alerts.notify && "Notification" in window && Notification.permission === "granted") {
    try { note = new Notification(title, { body, tag }); } catch {}
  }
  if (PREFS.alerts.sound) {
    try {
      audioCtx = audioCtx || new AudioContext();
      const o = audioCtx.createOscillator(), g = audioCtx.createGain();
      o.frequency.value = severity === "critical" ? 880 : severity === "high" ? 660 : 520;
      g.gain.setValueAtTime(0.08, audioCtx.currentTime); g.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.35);
      o.connect(g).connect(audioCtx.destination); o.start(); o.stop(audioCtx.currentTime + 0.36);
    } catch {}
  }
  return note;
}
function alertCard(a, compact) {
  const seen = AL.acks.has(a.uid);
  const first = String(a.detail || "").split("\n")[0];
  const el = h("article", { class: `alert sev-${a.severity}${seen ? " seen" : ""}${a.expected ? " expected" : ""}`, style: `--c: var(--sev-${a.severity})` },
    h("div", { class: "sev" }, icon(SEV[a.severity].icon), SEV[a.severity].label),
    h("div", { style: "min-width:0" },
      h("div", { class: "t", text: a.title }),
      compact ? null : h("div", { class: "s", text: first }),
      h("div", { class: "meta" },
        whoOf(a) ? actorMark(whoOf(a), a.data && a.data.why) : null,
        h("span", { class: "chip", tip: { title: ALERT_SOURCES[a.source]?.label || a.source, body: ALERT_SOURCES[a.source]?.tip || "" } }, ALERT_SOURCES[a.source]?.label || a.source),
        a.expected ? h("span", { class: "chip ok", tip: { title: "Expected", body: "Lunete made this change itself (for example its own login item)." } }, "expected") : null,
        seen ? h("span", { class: "chip no" }, "seen") : null,
        h("time", { "data-ts": a.ts, text: ago(a.ts) }))),
    seen ? null : h("button", { type: "button", class: "btn small", onclick: e => { e.stopPropagation(); ackAlerts([a.uid]); } }, "Mark seen"));
  return pickable(el, () => ({ kind: "event", ev: a, src: "live" }));
}
/* The filter bar is built once and only the lists around it are refilled, so a pause in typing or an arriving alert
   leaves the keyboard in the search box. */
function alertsShell(slot) {
  if (AL.shell && AL.shell.top.parentNode === slot) return AL.shell;
  const f = AL.filter, box = () => h("div", { style: "display:contents" });
  const q = h("input", { type: "search", placeholder: "Search alerts…", value: f.q, "aria-label": "Search alerts", oninput: debounce(e => { f.q = e.target.value; renderAlerts(); }, 200) });
  const src = h("select", { "aria-label": "Source", onchange: e => { f.source = e.target.value; renderAlerts(); } },
    h("option", { value: "", text: "All sources" }), ...Object.entries(ALERT_SOURCES).map(([k, s]) => h("option", { value: k, text: s.label, selected: f.source === k })));
  const min = h("select", { "aria-label": "Lowest severity", onchange: e => { f.min = e.target.value; renderAlerts(); } },
    ...Object.keys(SEV).reverse().map(k => h("option", { value: k, text: k === "info" ? "Every severity" : `${SEV[k].label} and up`, selected: f.min === k })));
  const s = AL.shell = { top: box(), title: h("summary"), sources: h("div", { class: "sources" }), views: box(), mark: box(), body: box() };
  fill(slot, s.top, h("details", { class: "all-alerts", open: AL.open, ontoggle: e => { AL.open = e.target.open; } }, s.title,
    h("p", { class: "muted", text: "New login items and scheduled jobs, changed shell startup files or SSH keys, requests Lunete or Trioditis refused, risky commands an AI agent ran, AI agents that stopped and wait for you, sudo and logins. Most severe first." }),
    s.sources, h("div", { class: "filter alerts-bar" }, q, src, min, s.views, s.mark), s.body));
  return s;
}
function renderAlerts() {
  const slot = $("#alerts-slot"); if (!slot) return;
  const P = PREFS.alerts, f = AL.filter;
  const all = [...AL.list.values()].filter(a => PREFS.alerts[a.source] !== false);
  const shown = all.filter(a => (!f.source || a.source === f.source) && SEV[a.severity].n >= SEV[f.min].n
    && (!f.q || `${a.title} ${a.detail}`.toLowerCase().includes(f.q.toLowerCase())))
    .sort((x, y) => (SEV[y.severity].n - SEV[x.severity].n) * (P.view === "timeline" ? 0 : 1) || y.ts - x.ts);
  const at = alertsShell(slot);
  if (at.views.dataset.on !== P.view) { at.views.dataset.on = P.view; keepSwap(at.views, [segCtl([["grouped", "Grouped"], ["timeline", "Timeline"], ["compact", "Compact"]], P.view, v => savePrefs({ alerts: { view: v } }).then(renderAlerts, e => toast(e.message)))]); }
  const unreadNow = shown.filter(a => !a.expected && !AL.acks.has(a.uid));
  fill(at.mark, unreadNow.length ? h("button", { type: "button", class: "btn", onclick: () => ackAlerts(unreadNow.map(a => a.uid)) }, `Mark ${unreadNow.length} seen`) : null);
  fill(at.sources, ...Object.entries(ALERT_SOURCES).map(([k, s]) => {
    const on = PREFS.alerts[k] !== false, sys = k === "system_log" && AL.syslog && !AL.syslog.available;
    return h("span", { class: "chip " + (on && !sys ? "ok" : "no"), tip: { title: s.label, body: s.tip, warn: sys ? "Unavailable here: " + AL.syslog.why : on ? null : "Off: switch it on in Settings, under Watching, then Alerts." } }, icon(on && !sys ? "ok" : "none"), s.label);
  }));
  let body;
  // A stopped session already has its own row above, with its name and the way back to it.
  const listed = GATE.state === "ready" && GATE.stalls.length > 0;
  const look = unread().filter(a => !(listed && a.source === "stalls")).sort(bySeverity);
  const rest = unread().length - look.length;
  if (!shown.length) body = h("div", { class: "panel empty" }, all.length ? "Nothing matches these filters." : !world ? "Nothing has been read yet." : "Nothing to review. When something you didn't do happens (a new login item, a refused request, a risky command an AI ran) it shows up here.");
  else if (P.view === "grouped") body = h("div", { class: "alert-groups" }, ...Object.keys(SEV).map(k => {
    const items = shown.filter(a => a.severity === k); if (!items.length) return null;
    return h("section", { class: "alert-group" }, h("div", { class: "eyebrow", style: `color: var(--sev-${k})`, text: `${SEV[k].label} · ${items.length}` }), ...items.map(a => alertCard(a)));
  }));
  else body = h("div", { class: "alert-list" + (P.view === "compact" ? " compact" : "") }, ...shown.map(a => alertCard(a, P.view === "compact")));
  const all10 = AL.every || look.length <= 10;
  const top = look.length ? [h("div", { class: "look-head" }, h("h3", { text: `${many(look.length, "thing")} to look at` }),
      look.length > 1 ? h("button", { type: "button", class: "btn small", onclick: () => { ackAlerts(look.map(a => a.uid)); $("#gate-h")?.focus(); } }, `Mark all ${look.length} seen`) : null),
    ...(all10 ? look : look.slice(0, 10)).map(lookCard),
    look.length > 10 ? h("button", { type: "button", class: "btn small", "aria-expanded": String(!!AL.every), onclick: () => { AL.every = !AL.every; renderAlerts(); } }, AL.every ? "Show fewer" : `Show all ${look.length}`) : null]
    : world ? h("p", { class: "muted", text: "Nothing to look at." }) : null;  // no all-clear before anything was read
  at.title.textContent = "All alerts and filters" + (rest ? ` (${rest} more unseen)` : "");
  fill(at.top, top);
  fill(at.body, body);
}
VIEWS.alerts = { label: "Review", tip: "What waits for a person: risky AI commands, refused requests, new login items, sudo and logins.", onShow: () => { renderAlerts(); gateHush(); loadGate(); } };

/* =========================================================== waiting on you */
/* A risky command (a rule at danger level: lunete/risks.py) is held by the Claude Code hook until a person answers here.
   The list comes from GET /api/gate when Review opens and is then kept by `gate` events; Allow and Deny go to
   POST /api/gate/decide. Each wait speaks once (gateTell), and then: no badge, no count in the tab title, no countdown, no
   reminder. The page says what happens if nobody answers. "Allow" only ever means "Lunete won't stop it": Claude Code's own checks still apply. */
const GATE = { items: [], state: "idle", wait: 300, notes: [], busy: new Set(), reasons: new Map(), noted: new Set(), gone: new Set(), error: "", shell: null, groups: new Map(), questions: [], stalls: [], permissions: [], team: null, held: false, spots: new Map(), timer: 0,
  told: new Map((() => { try { return JSON.parse(sessionStorage.getItem(STORE + "gateTold")) || []; } catch { return []; } })().map(id => [id, null])), line: null, again: false, waitLines: [], waitNotes: [] };
const GATE_ASK_MODES = ["default", "acceptEdits", "plan"];  // where Claude Code can ask a person itself (lunete/gate.py ASK_MODES)
const gateProject = cwd => String(cwd || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop() || "this folder";
const gatePlace = it => (it.project || gateProject(it.cwd)) + (it.worktree ? ` (worktree ${gateShort(it.worktree, 40)})` : "");
const gateShort = (s, n = 90) => { s = String(s || "").replace(/\s+/g, " ").trim(); return s.length > n ? s.slice(0, n - 1) + "…" : s; };
const sizeText = b => b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(b < 10240 ? 1 : 0)} KB` : b < 1073741824 ? `${(b / 1048576).toFixed(1)} MB` : `${(b / 1073741824).toFixed(1)} GB`;
const gateFallbackLine = mode => GATE_ASK_MODES.includes(mode)
  ? "If nobody answers, Claude Code takes over: it asks you in the terminal, or refuses where it can't ask."
  : "If nobody answers, the command is refused.";

/* How a command a person allowed ended (lunete/gate_result.py read it from the session's transcript). */
function gateResultText(r) {
  const code = r.code == null ? "" : ` with exit code ${r.code}`, said = r.line ? ` It said: “${r.line}”` : "";
  return { worked: "It ran, and Claude Code reported no error.", failed: `It ran and failed${code}.${said}`,
    refused: "It didn't run: Claude Code refused or skipped it after your Allow.", stopped: "It was stopped before it finished.",
    background: "It went on in the background, so Lunete doesn't see how it ends." }[r.state] || "How it ended isn't known.";
}
function gateEarlier(e) {
  const code = e.code == null ? "" : ` with exit code ${e.code}`;
  return `You allowed this same command ${e.times > 1 ? `${e.times} times` : "once"} in this session and it failed${e.times > 1 ? " each time, last" : ""}${code}.` + (e.line ? ` It said: “${e.line}”` : "");
}
/* The line about an allowed command gets its ending. One nobody saw here, or that was cleared, stays in the Log only. */
function gateResults(results) {
  for (const r of results) {
    const note = GATE.notes.find(x => x.id === r.id);
    if (note) { note.text = `You allowed “${gateShort(r.command, 70)}”. ${gateResultText(r)}`; note.bad = r.state === "failed"; }
  }
}
function gateNote(id, text) {
  if (GATE.noted.has(id)) return;
  GATE.noted.add(id); GATE.notes.unshift({ id, text, at: Date.now() }); GATE.notes.length = Math.min(GATE.notes.length, 5);
}
function gateEnded(item, action, message) {
  const what = `“${gateShort(item.command, 70)}”`;
  gateNote(item.id, {
    allowed: `You allowed ${what}. ${message || "Lunete won't stop this command. Claude Code's own checks still apply, so it may still be refused."}`,
    denied: `You denied ${what}. ${message || "Claude was told."}`,
    "no answer": `Nobody answered ${what} in time. ` + (GATE_ASK_MODES.includes(item.mode) ? "Claude Code took over: it asks you in the terminal, or refused where it can't ask." : "It was refused."),
    gone: `${what} is no longer waiting: Claude Code stopped asking before you answered.`,
    "no page": `No Lunete page was open to show ${what}. ` + (GATE_ASK_MODES.includes(item.mode) ? "Claude Code took over: it asks you in the terminal, or refused where it can't ask." : "It was refused; it can be run again now."),
  }[action] || `${what} is no longer waiting.`);
}
/* What starts to wait is told once: a line at the bottom of the page unless Review is already in front, and the computer's
   notification and the sound when they are switched on. One command is told with its project's name, several read together as
   one count, so that twenty don't cover the page. The tab remembers which it told (also after a reload), and the notification
   goes away with the wait. It never carries the command: it can show on a lock screen. */
function gateTell() {
  gateHush();
  const fresh = GATE.items.filter(it => !it.queued && !GATE.told.has(it.id));
  if (!fresh.length) return;
  for (const it of fresh) GATE.told.set(it.id, null);
  try { sessionStorage.setItem(STORE + "gateTold", JSON.stringify([...GATE.told.keys()].slice(-50))); } catch {}
  if (currentTab === "alerts") gateSay(fresh);  // no line at the bottom here, so a screen reader is told this way
  if (currentTab === "alerts" && !document.hidden && document.hasFocus()) return;
  if (currentTab !== "alerts") { GATE.line?.remove(); GATE.line = toast(gateLine()); }
  const it = fresh[0], one = fresh.length === 1;
  const note = popUp(one ? `Lunete · ${gatePlace(it)}` : "Lunete", one ? "A risky command waits for your Allow or Deny. " + ((it.rules[0] || {}).text || "")
    : `${fresh.length} risky commands wait for your Allow or Deny.`, "gate-" + it.id, "high");
  if (!note) return;
  for (const x of fresh) GATE.told.set(x.id, note);
  note.onclick = () => { focus(); showTab("alerts"); note.close(); $(`.gate-card[data-id="${(fresh.find(x => GATE.items.some(y => y.id === x.id)) || it).id}"]`)?.focus(); };
}
/* Read out by a screen reader, never shown: where the new request waits and how many sessions do. Never the command. A
   text equal to the last one would not be read again, so it gets an invisible difference. */
function gateSay(fresh) {
  const line = $("#gate-say"), what = fresh.length === 1 ? `Claude Code waits in ${gatePlace(fresh[0])}.` : `${fresh.length} risky commands wait for you.`;
  const text = `${what} ${$("#gate-h").textContent}.`;
  line.textContent = line.textContent === text ? text + "\u00a0" : text;
}
/* The page's line counts everything that waits now, also what was told before. */
function gateLine() {
  const waits = GATE.items.filter(it => !it.queued);
  return !waits.length ? "" : waits.length === 1 ? `${gatePlace(waits[0])}: a risky command waits for you in Review` : `${waits.length} risky commands wait for you in Review`;
}
/* Neither the line nor a notification outlasts what it tells of. */
function gateHush() {
  const open = new Set(GATE.items.map(it => GATE.told.get(it.id)));
  for (const note of new Set(GATE.told.values())) if (note && !open.has(note)) note.close();
  if (!GATE.items.length) $("#gate-say").textContent = "";
  if (!GATE.line) return;
  const text = currentTab === "alerts" ? "" : gateLine();
  if (!text) { GATE.line.remove(); GATE.line = null; } else if (GATE.line.textContent !== text) GATE.line.textContent = text;
}
function gateRemove(id) {
  const i = GATE.items.findIndex(x => x.id === id), old = i < 0 ? null : GATE.items.splice(i, 1)[0];
  gateHush();
  return old;
}
/* The hook's request arrived, moved to the front of its session, or ended. */
function gateEvent(ev) {
  const it = ev.item || {};
  if (currentTab === "log") setTimeout(refreshLog, 300);  // an answer, or a command that ran or failed: a row of the Log
  if (GATE.state === "loading") { GATE.again = true; return; }  // the list being fetched may be from before this
  if (GATE.state !== "ready") { if (OWNER.key) loadGate(); return; }
  if (ev.action === "request" || ev.action === "next" || ev.action === "result") {
    loadGate();  // the event says only which request: the stream is readable unpaired, so what it holds comes from GET /api/gate
    return;
  }
  GATE.gone.add(it.id);  // a list fetched before this answer must not bring the request back
  const old = gateRemove(it.id);
  if (old) gateEnded(old, ev.action);
  paintGate();
}
async function loadGate() {
  if (mode === "demo" || !OWNER.key) { GATE.state = mode === "demo" ? "off" : "unpaired"; return paintGate(); }
  GATE.state = GATE.state === "ready" ? "ready" : "loading";
  try {
    const r = await fetch("/api/gate", { cache: "no-store", headers: { "X-Lunete-Key": OWNER.key } });
    if (r.status === 404) GATE.state = "off";
    else if (r.status === 401) GATE.state = "unpaired";
    else if (!r.ok) throw new Error(`the server answered ${r.status}`);
    else { const j = await r.json(); GATE.items = (j.pending || []).filter(x => !GATE.gone.has(x.id)); GATE.wait = j.wait_seconds; GATE.questions = j.questions || []; GATE.stalls = j.stalls || []; GATE.permissions = j.permissions || []; GATE.team = j.team || null; GATE.state = "ready"; gateResults(j.results || []); }
  } catch (e) { GATE.state = "error"; GATE.error = e.message || String(e); }
  paintGate(); gateTell(); if (GATE.state === "ready") waitTell();
  if (GATE.again) { GATE.again = false; if (GATE.state === "ready") loadGate(); }
}
async function gateDecide(item, decision) {
  if (GATE.busy.has(item.id) || item.queued) return;
  GATE.busy.add(item.id); paintGate();
  const reason = decision === "deny" ? (GATE.reasons.get(item.id) || "").trim() : "";
  try {
    const r = await withStepUp(() => OWNER.post("/api/gate/decide", { id: item.id, decision, ...(reason ? { reason } : {}) }));
    gateRemove(item.id); gateEnded(item, r.outcome, r.message);
  } catch (e) {
    if (e.status === 404) { gateRemove(item.id); gateNote(item.id, `“${gateShort(item.command, 70)}” had already ended, so your answer wasn't needed.`); }
    else if (e.status === 409) { toast(e.message); loadGate(); }
    else if (!e.stepUp) toast("Not sent: " + e.message);
  }
  GATE.busy.delete(item.id); paintGate();
}
function gateKey(card, decision) {
  const it = GATE.items.find(x => x.id === card.dataset.id);
  if (it && !it.queued) gateDecide(it, decision);
}

/* What a delete would take away, as measured by the server (gate_preview.py), or that this can't be told. */
function gatePreview(it) {
  const p = it.preview;
  if (!p) return it.unmeasured ? h("div", { class: "gate-preview" }, h("b", { text: "Lunete can't tell what this would delete" }), ", if anything, without running it. Read the command before you allow it.") : null;
  return h("div", { class: "gate-preview" },
    p.names.length
      ? [h("b", { text: "It would delete" }), ` (measured at ${logWhen(it.created * 1000)}, when it was asked; nothing was run): `,
         h("span", { class: "gate-names" }, ...inOrder(p.names.join("   ")), p.more ? `   and ${p.more} more` : ""),
         h("div", { class: "muted", text: `${p.partial ? "At least " : ""}${p.items.toLocaleString()} item${p.items === 1 ? "" : "s"}, ${p.partial ? "at least " : ""}${sizeText(p.bytes)}${p.partial ? " (stopped counting early)" : ""}` })]
      : h("span", {}, h("b", { text: "Nothing there to delete" }), ": ", ...inOrder(p.missing.join(", ")), ` ${p.missing.length === 1 ? "doesn't exist" : "don't exist"} here.`),
    p.unseen ? h("div", {}, h("b", { text: "This command may delete more than is listed here" }), ": it has a part Lunete can't measure. Read it before you allow it.") : null);
}
function gateCard(it) {
  const ex = explainCommand(it.command), { line } = cmdLine(it.command, "$", it.truncated), id = it.id;
  const reason = h("input", { type: "text", class: "gate-reason", maxlength: "300", "data-role": "reason", placeholder: "Reason for Claude (optional)",
    "aria-label": "Why you are denying it (Claude reads this)", value: GATE.reasons.get(id) || "", oninput: e => GATE.reasons.set(id, e.target.value) });
  // No hint on these two: it would lie over the lines that say what this command does, or over the next card.
  const allow = h("button", { type: "button", class: "btn", "data-role": "allow", onclick: () => gateDecide(it, "allow") }, "Allow ", h("kbd", { text: "A" }));
  const deny = h("button", { type: "button", class: "btn", "data-role": "deny", onclick: () => gateDecide(it, "deny") }, "Deny ", h("kbd", { text: "D" }));
  line.id = `gate-cmd-${id}`;
  const cut = it.truncated ? h("p", { class: "gate-cut", id: `gate-cut-${id}`, text: "Only its beginning and its end are shown here. The line between them says how much is left out." }) : null;
  const unseen = it.hidden ? h("p", { class: "gate-cut", id: `gate-unseen-${id}`, text: "It has characters you can't see, shown here as ⟨U+…⟩. They can make a command look different from what runs." }) : null;
  const masked = it.masked ? h("p", { class: "gate-cut", id: `gate-masked-${id}`, text: "••• marks text Lunete hid because it looks like a password or a key. The command still has that text in it." }) : null;
  const unread = it.unread && it.unread.length ? h("p", { class: "gate-cut", id: `gate-unread-${id}`, text: `Part of this call isn't shown: Lunete can't read its ${it.unread.map(p => `“${p}”`).join(" and ")}. It can change what runs.` }) : null;
  // The name is short and holds no part of the command; the description is the warnings and then the whole command.
  return h("article", { class: "gate-card", "data-id": id, tabindex: "0", "aria-label": `Command from Claude Code in ${gatePlace(it)}, session ${(it.session || "?").slice(0, 8)}`,
    "aria-describedby": [cut, unread, masked, unseen, line].filter(Boolean).map(el => el.id).join(" ") },
    h("div", { class: "gate-top" }, actorMark({ kind: "ai", name: "Claude Code" }), h("b", { text: "wants to run this command" }),
      h("span", { class: "chip", tip: { title: "Project", body: it.cwd || "unknown folder" } }, it.project || gateProject(it.cwd)),
      it.worktree ? worktreeChip(it.worktree) : null,
      h("span", { class: "chip", tip: { title: "Session", body: `Claude Code session ${it.session || "(unnamed)"}` } }, "session " + (it.session || "?").slice(0, 8))),
    line,
    cut,
    unread,
    masked,
    unseen,
    it.earlier ? h("p", { class: "gate-earlier", text: gateEarlier(it.earlier) }) : null,
    h("p", { class: "gate-plain", text: cardSummary(ex, it.truncated) }),
    h("ul", { class: "gate-rules" }, ...it.rules.map(r => h("li", {}, h("span", { class: "chip " + (r.level === "danger" ? "bad" : "warn") }, r.level === "danger" ? "Careful" : "Heads-up"), " " + r.text))),
    gatePreview(it),
    h("p", { class: "gate-state" }, "This session is paused until you answer."),
    h("p", { class: "gate-state muted", text: gateFallbackLine(it.mode) }),
    h("div", { class: "gate-actions" }, allow, deny, reason),
    h("p", { class: "gate-fine muted", text: "Allow means Lunete won't stop it; Claude Code's own checks still apply. Deny tells Claude you refused, with your reason." }));
}
function gateGroup(items) {
  const head = items.find(x => !x.queued) || null, behind = items.filter(x => x !== head);
  return h("div", { class: "gate-group" }, head ? gateCard(head) : null, ...behind.map(q => h("div", { class: "gate-queued", "data-id": q.id },
    h("span", { class: "muted", text: "Next in this session, waiting behind the one above: " }), h("code", {}, ...inOrder(gateShort(q.command, 160))))));
}
function gateShell() {
  if (GATE.shell) return GATE.shell;
  const s = GATE.shell = { head: h("h3", { id: "gate-h", tabindex: "-1", text: "Waiting on you" }), lead: h("p", { class: "muted gate-lead" }),
    cards: h("div", { class: "gate-cards" }), notes: h("ul", { class: "gate-notes", "aria-live": "polite" }), questions: h("div", { class: "gate-questions" }),
    team: h("div", { class: "gate-questions gate-team" }) };
  fill($("#gate-slot"), h("div", { class: "gate-head" }, s.head), s.lead, s.cards, s.notes, s.questions, s.team);
  s.cards.addEventListener("pointerleave", () => setTimeout(() => {
    if (!GATE.held || gateHeld(s.cards)) return;
    paintGate();
    s.head.getBoundingClientRect();  // lays the shorter page out now: WebKit's sticky header else misses a press that follows at once
  }));
  return s;
}
/* A session that waits, by the name you know it by: the one you gave it or the title Claude Code wrote (sources.session_title).
   The command only opens it again; while its window is open the answer belongs there. */
function reopen(x, name) {
  if (!x.open) return null;
  return h("div", { class: "gate-reopen" }, h("button", { type: "button", class: "btn small", "aria-label": "Copy the command to reopen it: " + name,
    tip: { title: "Open this session again", body: "Copies the command that opens it, for any terminal and any folder. If the session is still open somewhere, go there instead: with two windows on one session, messages can go missing.", where: x.open },
    onclick: () => navigator.clipboard?.writeText(x.open).then(() => toast("Copied: " + x.open), () => toast("Couldn't copy. The command is: " + x.open)) }, "Copy the command to reopen it"));
}
/* One row per waiting session: its name (its id only when it has none), what it waits for, and the way back to it. The
   project is named only when it isn't the watched one. */
function sessionRow(x, kind, ...says) {
  const name = x.title || `Claude Code session ${String(x.session).slice(0, 8)}`;
  const project = x.worktree || !x.cwd ? null : gateProject(x.cwd);
  return h("li", { class: "gate-q " + kind },
    h("div", { class: "grow" }, h("p", { class: "gate-name", text: name }), says,
      project && project !== world?.snapshot.project ? h("span", { class: "chip", tip: { title: "Project", body: x.cwd } }, project) : null,
      x.worktree ? worktreeChip(x.worktree) : null,
      kind === "gate-stall" ? teamNote(x) : null),
    reopen(x, name));
}
/* The waiting rows are redrawn one by one, and only when what one says has changed, so an opened "What Claude Code
   wrote" and the keyboard's place outlast the look Review takes every 20 seconds. */
function paintWaiting(box, entries) {
  if (!entries.length) return fill(box);
  const at = document.activeElement, row = box.contains(at) && at.closest("li[data-key]");
  const was = row && { key: row.dataset.key, find: at.tagName === "SUMMARY" ? "summary" : at.dataset.teamKey ? `[data-team-key="${at.dataset.teamKey}"]` : "button" };
  const old = new Map([...box.querySelectorAll("li[data-key]")].map(el => [el.dataset.key, el])), count = {};
  const next = entries.map(([kind, x, build]) => {
    const n = count[kind + x.session] = (count[kind + x.session] || 0) + 1, key = `${kind}-${x.session}-${n}`, t = x.team;
    const sig = JSON.stringify([x, t && [t.from * 1000 <= Date.now(), GATE.busy.has(`know-${t.id}`)], world?.snapshot.project]);
    const have = old.get(key);
    if (have && have.sig === sig) return have;
    const el = build(); el.sig = sig; el.dataset.key = key;
    if (have?.querySelector("details")?.open) el.querySelector("details")?.setAttribute("open", "");
    return el;
  });
  let list = box.querySelector("ul");
  if (!list) fill(box, h("p", { class: "muted gate-where" }), list = h("ul", { class: "gate-qlist panel" }));
  box.querySelector(".gate-where").textContent = next.length === 1 ? "Answer it where the session runs, in VS Code or a terminal. Lunete can't answer or restart it."
    : "Answer each one where its session runs, in VS Code or a terminal. Lunete can't answer or restart them.";
  settle(list, next);
  if (was && !box.contains(document.activeElement)) next.find(el => el.dataset.key === was.key)?.querySelector(was.find)?.focus({ preventScroll: true });
}
/* A click must never answer another command than the one it was meant for. Two rules see to that:
   - While a mouse rests on the cards, none of them moves: an ended one leaves a blank of its height, new ones join at the
     bottom, and the list closes up when the pointer leaves.
   - A card that came or moved takes no click for GATE_REST ms, for a pointer still on its way and for a touch, which has no
     resting place. The keys A and D go to the card with the focus, so they need neither. */
const GATE_REST = 700;
const gateHeld = list => currentTab === "alerts" && matchMedia("(hover: hover)").matches && list.matches(":hover");
const gateBlank = el => h("div", { class: "gate-ended muted", style: `height: ${el.offsetHeight}px` }, "This one is no longer waiting.");
/* What the list shows while it is held: every group stays in its place, or leaves a blank there once its command ended. */
function gateInPlace(now, next) {
  const was = new Map([...GATE.groups].map(([sess, g]) => [g.el, [sess, g.headId]]));
  const kept = now.map(el => {
    const [sess, headId] = was.get(el) || [], g = next.get(sess);
    return el.matches(".gate-ended") ? el : g && g.headId === headId ? g.el : gateBlank(el);
  });
  return [...kept, ...[...next.values()].filter(g => g.headId && !kept.includes(g.el)).map(g => g.el)];
}
function gateButtons() {
  clearTimeout(GATE.timer);
  const t = performance.now(), spots = new Map();
  let wait = 0;
  for (const el of GATE.shell.cards.querySelectorAll(".gate-card[data-id]")) {
    const id = el.dataset.id, busy = GATE.busy.has(id), was = GATE.spots.get(id);
    const top = el.querySelector("[data-role=allow]").getBoundingClientRect().top + scrollY;
    const since = was && Math.abs(was.top - top) < 4 ? was.since : t;
    // a button that is switched off loses the focus, so the one a person is on stays on; the card or a word of it loses nothing
    const left = el.contains(document.activeElement) && document.activeElement.matches("button") ? 0 : since + GATE_REST - t;
    spots.set(id, { top, since });
    // a busy button is marked, not switched off: that would drop the focus, and gateDecide ignores a second press
    el.querySelectorAll("button").forEach(b => { b.disabled = !busy && left > 0; b.setAttribute("aria-disabled", String(busy)); });
    el.setAttribute("aria-busy", busy ? "true" : "false");
    wait = Math.max(wait, left);
  }
  GATE.spots = spots;
  if (wait > 0) GATE.timer = setTimeout(gateButtons, wait + 10);
}
function paintGate() {
  const slot = $("#gate-slot"); if (!slot) return;
  const s = gateShell(), held = GATE.held = gateHeld(s.cards);  // asked before anything changes
  slot.hidden = GATE.state === "off";
  const ready = GATE.state === "ready", n = GATE.items.length, others = ready ? GATE.questions.length + GATE.stalls.length + GATE.permissions.length : 0;
  const sessions = ready ? new Set([...GATE.items, ...GATE.questions, ...GATE.stalls, ...GATE.permissions].map(x => x.session)).size : 0;
  s.head.textContent = sessions ? `${many(sessions, "session")} ${sessions === 1 ? "waits" : "wait"} for you` : "Waiting on you";
  // While the list is held, a new line here keeps the old one's height, so nothing below it moves under the pointer.
  const kept = held && ready && !n ? s.lead.getBoundingClientRect().height : 0;
  s.lead.style.minHeight = kept ? `${kept}px` : "";
  if (kept) s.lead.textContent = "No command is waiting now.";
  else if (!held || n) s.lead.textContent = GATE.state === "unpaired" ? "Pair this browser to see and answer risky commands that wait here. " + PAIR_HINT
    : GATE.state === "error" ? `Couldn't read what is waiting: ${GATE.error}. Nothing was changed.`
    : GATE.state === "loading" ? "Reading what is waiting…"
    : ready && !n && others ? ""
    : ready && !n ? "Nothing is waiting for you. A risky command Claude Code is about to run stops here until you answer, once approvals are on (Settings, Approvals)."
    : ready ? "Claude Code stopped before these commands and is waiting for you." : "";
  s.lead.hidden = !s.lead.textContent;
  s.notes.hidden = !GATE.notes.length;
  // one group per session, oldest first; a group is redrawn only when its items change (while the list is held, and its
  // command is the same, only the group under the pointer: another one that grew would push that one away)
  const bySession = new Map();
  for (const it of [...GATE.items].sort((a, b) => a.created - b.created)) bySession.set(it.session, [...(bySession.get(it.session) || []), it]);
  const had = slot.contains(document.activeElement) ? document.activeElement : null;
  const hadRole = had && had.dataset.role, hadId = had && had.closest(".gate-card") ? had.closest(".gate-card").dataset.id : null;
  const hadSession = had && had.closest(".gate-group") ? [...GATE.groups].find(([, g]) => g.el.contains(had)) : null;
  const focusKey = had && had.dataset.teamKey;  // a team button is redrawn with its list: put focus back on it
  const next = new Map();
  for (const [sess, items] of bySession) {
    const sig = JSON.stringify(items.map(x => [x.id, x.queued, x.preview]));
    const old = GATE.groups.get(sess), headId = (items.find(x => !x.queued) || {}).id;
    const keep = old && (old.sig === sig || held && old.headId === headId && !old.el.matches(":hover"));
    next.set(sess, keep ? old : { sig, el: gateGroup(items), headId });
  }
  const now = [...s.cards.children], shown = held ? gateInPlace(now, next) : [...next.values()].map(g => g.el);
  if (held) shown.forEach((el, i) => { if (!now[i]) s.cards.append(el); else if (now[i] !== el) now[i].replaceWith(el); });
  else if (shown.length !== now.length || shown.some((el, i) => el !== now[i])) s.cards.replaceChildren(...shown);  // untouched groups keep their focus
  s.cards.hidden = !shown.length;
  GATE.groups = next;
  gateButtons();
  if (hadSession && !slot.contains(document.activeElement)) {
    // The card it was on was redrawn: keep the place. If the command was answered, go to the heading, never to the next card:
    // a second press of A would answer a command nobody has read.
    const same = next.get(hadSession[0]), keep = same && same.headId === hadId;
    // preventScroll: a mouse click focuses the button too, and the page must not jump under the pointer
    (keep && (same.el.querySelector(`[data-role="${hadRole}"]:enabled`) || same.el.querySelector(".gate-card")) || s.head).focus({ preventScroll: true });
  }
  paintWaiting(s.questions, !ready ? [] : [
    ...GATE.questions.map(q => ["ask", q, () => sessionRow(q, "gate-ask", h("p", { class: "gate-qtext", text: q.question }))]),
    ...GATE.permissions.map(x => ["perm", x, () => sessionRow(x, "gate-perm", h("p", { class: "gate-qtext", text: "Waiting on a permission answer: " + x.message }),
      h("p", { class: "muted gate-fine", tip: { title: "Permission", body: "It stays here until the session moves on, so a long command you allowed is listed until it finishes." } }, "Asked ", h("time", { "data-ts": x.at, text: ago(x.at) })))]),
    ...GATE.stalls.map(x => ["stall", x, () => sessionRow(x, "gate-stall", h("p", { class: "gate-qtext muted", text: "Stopped: " + x.reason + (x.resets ? ` · resets ${x.resets}` : "") }),
      h("details", { class: "gate-fine" }, h("summary", { text: "What Claude Code wrote" }), h("p", { class: "muted", text: x.detail })))])]);
  const stallsListed = ready && GATE.stalls.length > 0;
  if (stallsListed !== GATE.stallsListed) { GATE.stallsListed = stallsListed; renderAlerts(); }
  const tm = ready ? GATE.team : null;
  fill(s.team, tm ? [h("h4", { id: "team-h", tabindex: "-1", text: "Waiting on your team" }),
    tm.error ? h("p", { class: "risk caution", text: `Couldn't read the team folder: ${tm.error}. Your own list above is unaffected.` })
    : !tm.stops.length ? h("p", { class: "muted gate-lead", text: "Nobody on your team is stuck right now." })
    : h("p", { class: "muted gate-lead", text: "Your teammates' agents stopped and wait for them. Offering help shows on everyone's list, so people don't pile on. Lunete can't answer or restart anything on their computer." }),
    tm.stops.length ? h("ul", { class: "gate-qlist" }, ...tm.stops.map(teamStop)) : null] : null);
  if (focusKey && !slot.contains(document.activeElement)) (slot.querySelector(`[data-team-key="${focusKey}"]`) || $("#team-h") || s.head).focus();
  fill(s.notes, ...GATE.notes.map(x => h("li", { class: x.bad ? "bad" : null, text: x.text })),
    GATE.notes.length ? h("li", { class: "gate-clear" }, h("button", { type: "button", class: "btn small", onclick: () => { GATE.notes = []; paintGate(); } }, "Clear")) : null);
}

/* The team view (lunete/team.py): teammates' stopped agents, read from a folder the team shares, and a note on each of
   your own stops. Nothing here answers or restarts anything on anyone's computer: help is a promise everyone sees. */
const teamNames = list => list.length < 2 ? list.join("") : list.slice(0, -1).join(", ") + " and " + list[list.length - 1];
function teamFor(since) {
  const m = Math.max(1, Math.round((Date.now() / 1000 - since) / 60));
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`;
}
async function teamAct(path, body, key) {  // a busy toggle stays focusable (aria-disabled), so focus can come back to it
  if (GATE.busy.has(key)) return;
  GATE.busy.add(key); paintGate();
  try { await OWNER.post(path, body); } catch (e) { toast("Not changed: " + e.message); }
  GATE.busy.delete(key);
  await loadGate();
}
function teamStop(s) {
  const key = `help-${s.member}-${s.id}`, busy = GATE.busy.has(key);
  const line = s.known ? `${s.name} knows; no help needed.` : s.helping ? (s.helpers.length ? `You and ${teamNames(s.helpers)} are helping.` : "You're helping.")
    : s.helpers.length ? `${teamNames(s.helpers)} ${s.helpers.length > 1 ? "are" : "is"} helping.` : "";
  const button = s.known ? null : s.helping ? "Stop helping" : s.helpers.length ? null : "I'll help";
  return h("li", { class: "gate-q gate-teamstop", "data-kind": s.kind },
    h("div", { class: "gate-top" },
      h("span", { class: "chip mark by-person", tip: { title: "Teammate", body: `${s.name}, from your team folder.` } }, icon("human"), h("span", { text: s.name })),
      h("span", { class: "chip", tip: { title: "Project", body: s.project ? "The project folder's name." : `${s.name} keeps project names hidden.` } }, s.project || "a project")),
    h("p", { class: "gate-qtext", text: s.kind === "permission" ? "Waiting on a permission answer" : "Stopped: " + s.reason + (s.resets ? ` · resets ${s.resets}` : "") }),
    h("p", { class: "muted gate-fine", text: `For ${teamFor(s.since)}.` + (line ? " " + line : "") }),
    button ? h("div", { class: "gate-actions" }, h("button", { type: "button", class: "btn small" + (s.helping ? "" : " primary"), "data-team-key": key,
      "aria-pressed": String(s.helping), "aria-disabled": String(busy), onclick: () => teamAct("/api/team/help", { member: s.member, stop: s.id, on: !s.helping }, key) }, button)) : null);
}
function teamNote(x) {
  const t = x.team; if (!t) return null;
  const key = `know-${t.id}`, busy = GATE.busy.has(key);
  const when = new Date(t.from * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const seen = t.shared ? "Your team sees this." : t.from * 1000 <= Date.now() ? "Your team may not see this: the team view isn't working. Settings, under Team, says why." : `Your team sees this from ${when} if it still waits.`;
  const help = t.helpers.length ? ` ${teamNames(t.helpers)} offered to help.` : "";
  return h("div", { class: "gate-teamnote" },
    h("p", { class: "muted gate-fine", text: seen + (t.known ? " You told them: I know, no help needed." : "") + help }),
    h("div", { class: "gate-actions" }, h("button", { type: "button", class: "btn small", "data-team-key": key, "aria-pressed": String(t.known), "aria-disabled": String(busy),
      onclick: () => teamAct("/api/team/know", { stop: t.id, on: !t.known }, key) }, t.known ? "Take back “I know”" : "I know, no help needed")));
}

/* A question has no event to wait for, and a wait is told from every tab, also one that isn't in front, so the list is
   looked at again now and then. A server that didn't answer is tried again too, except under Review, which says so. */
setInterval(() => { if (GATE.state === "ready" || (GATE.state === "error" && currentTab !== "alerts")) loadGate(); }, 20000);

document.addEventListener("visibilitychange", () => { if (!document.hidden && GATE.state === "ready") loadGate(); });

/* The other things that wait for a person (a question, a permission prompt, a stopped session) are told once too: after
   the time it usually takes to answer anyway, by the session's name and a fixed reason, never the question or what Claude
   Code wrote. The browser remembers what was told, also in another tab and after a reload. A session that already has a
   told wait, or a held command, on the list isn't told a second time. A subagent's stop is never on the list. */
const WAIT_AFTER_S = { question: 60, permission: 0, stall: 120 };
const WAIT_SAYS = { question: () => "asked you a question", permission: () => "waits for your permission", stall: x => "stopped: " + x.reason };
const waitName = x => x.title || `Claude Code session ${String(x.session).slice(0, 8)}`;
function waitsNow() {  // one entry per session, with every wait the list has for it; a question names the reason first
  const stops = PREFS.alerts.stalls !== false, sessions = new Map();
  for (const [kind, list] of [["question", GATE.questions], ["permission", stops ? GATE.permissions : []], ["stall", stops ? GATE.stalls : []]])
    for (const x of list) {
      const s = sessions.get(x.session) || { kind, x, ids: [], due: false };
      sessions.set(x.session, s);
      s.ids.push(`${kind}:${x.session}:${x.at}`);
      s.due = s.due || Date.now() / 1000 - x.at >= WAIT_AFTER_S[kind];
    }
  return [...sessions.values()];
}
function waitTell() {
  const now = waitsNow(), listed = new Set(now.flatMap(s => s.ids));
  waitHush(listed);
  // a line in a tab nobody sees is gone before anyone looks: nothing is marked told until it can reach the person
  if (document.hidden && !(PREFS.alerts.notify && "Notification" in window && Notification.permission === "granted")) return;
  const told = new Set(store.get("waitsTold", [])), held = new Set(GATE.items.map(it => it.session)), fresh = [];
  for (const s of now) {
    if (held.has(s.x.session)) continue;  // told after the command is answered, if it still waits then
    const known = s.ids.some(id => told.has(id));
    if (!known && !s.due) continue;
    if (!known) fresh.push(s);
    s.ids.forEach(id => told.add(id));
  }
  store.set("waitsTold", [...told].slice(-200));
  if (!fresh.length || (currentTab === "alerts" && !document.hidden && document.hasFocus())) return;
  const { kind, x, ids } = fresh[0], one = fresh.length === 1, says = WAIT_SAYS[kind](x);
  const names = fresh.slice(0, 3).map(s => waitName(s.x)).join(", ") + (fresh.length > 3 ? ` and ${fresh.length - 3} more` : "");
  const all = fresh.flatMap(s => s.ids);
  if (currentTab !== "alerts")
    GATE.waitLines.push({ ids: all, el: toast(one ? `${waitName(x)}: ${says}` : `${fresh.length} sessions wait for you in Review`) });
  const note = popUp(one ? `Lunete · ${waitName(x)}` : "Lunete", one ? says[0].toUpperCase() + says.slice(1) + "." : `${fresh.length} sessions wait for you: ${names}.`,
    "wait-" + ids[0], "high");
  if (!note) return;
  GATE.waitNotes.push({ ids: all, el: note });
  note.onclick = () => { focus(); showTab("alerts"); note.close(); };
}
/* Answered, or moved on by itself: the line and the notification go. */
function waitHush(listed) {
  const open = w => w.ids.some(id => listed.has(id));
  GATE.waitNotes.filter(w => !open(w)).forEach(w => w.el.close());
  GATE.waitLines.filter(w => !open(w)).forEach(w => w.el.remove());
  GATE.waitNotes = GATE.waitNotes.filter(open); GATE.waitLines = GATE.waitLines.filter(open);
}

/* =========================================================== the change log */
/* Who changed what, when and why: the graph store's change log, read only (GET /api/log, lunete/changes.py). Newest
   first, a page at a time, filtered by who. A refused change shows who sent it and why it was refused, never what it
   would have changed. The demo shows a made-up log. */
/* Two lists meet here: the change log (`changes`, paged by `before`) and the approvals decided at the gate (`gate`, paged by
   `gate_before`; the server keeps them apart, see lunete/gate.py log_rows). LOG.rows is what is shown: both lists merged by
   time, down to the older of the two pages' last rows, so a page never shows a gap that the other list would have filled. */
const LOG = { who: "", rows: [], changes: [], gate: [], next: null, gnext: null, state: "idle", error: "", ask: 0, more: false, focusSeq: null };
const LOG_WHO = [["", "Everyone"], ["person", "People"], ["ai", "AI"], ["connector", "Connectors"]];
const LOG_EMPTY = {
  "": "Nothing has changed yet. When you, an AI or a connector changes an item, the change shows here: who made it, what changed and why.",
  person: "No changes by a person yet.",
  ai: "No changes by an AI. An AI can't change items yet; if one tries, the attempt shows here as refused, marked AI.",
  connector: "No changes by a connector yet.",
};
function demoLog() {
  const t = Date.now(), m = 60_000, me = { kind: "person", name: "You" }, ai = { kind: "ai", name: "Claude Code", model: "claude-sonnet-5-5" };
  return [
    { seq: 7, at: t - 4 * m, kind: "item.status", who: me, what: "moved task “Fix the cart total” from doing to done", reason: "Tests pass on main" },
    { seq: 6, at: t - 9 * m, kind: "refusal", refused: true, who: ai, what: "tried to change “Fix the cart total”", refused_because: "an AI can't change items on its own yet" },
    { seq: 5, at: t - 26 * m, kind: "link.add", who: { kind: "connector", name: "git" }, what: "linked commit “a1b2c3d” (on_line)" },
    { seq: 4, at: t - 52 * m, kind: "item.update", who: me, what: "changed due, title on “Fix the cart total”", reason: "Moved after the review" },
    { seq: 3, at: t - 3 * 60 * m, kind: "item.create", who: { kind: "connector", name: "git" }, what: "created commit “a1b2c3d”" },
    { seq: 2, at: t - 26 * 60 * m, kind: "item.create", who: me, what: "created task “Fix the cart total”", reason: "A customer saw the wrong price" },
    { seq: 1, at: t - 27 * 60 * m, kind: "item.create", who: me, what: "created line “acme-shop”" },
  ];
}
const logKey = r => r.kind === "gate" ? "g" + r.seq : String(r.seq);
function logMerged() {
  const all = [...LOG.changes, ...LOG.gate].sort((a, b) => (b.at ?? 0) - (a.at ?? 0) || (b.kind === "gate") - (a.kind === "gate") || b.seq - a.seq);
  const edges = [];
  if (LOG.next != null && LOG.changes.length) edges.push(LOG.changes[LOG.changes.length - 1].at ?? 0);
  if (LOG.gnext != null && LOG.gate.length) edges.push(LOG.gate[LOG.gate.length - 1].at ?? 0);
  const cutoff = edges.length ? Math.max(...edges) : -1;
  return all.filter(r => r.at == null || r.at >= cutoff);  // a row with no time can't be placed against the edge: show it
}
const demoGate = () => [{ seq: 1, at: Date.now() - 12 * 60_000, kind: "gate", who: { kind: "person", name: "You" }, what: "rm -rf build", outcome: "denied",
  why: "Deletes files and folders for good. There's no recycle bin.", reason: "this is the real build", session: "demo-session" }];
async function loadLog(more) {
  const ask = ++LOG.ask, who = LOG.who;
  LOG.state = "loading"; LOG.more = more; LOG.focusSeq = null; if (!more) { LOG.rows = []; LOG.changes = []; LOG.gate = []; LOG.next = null; LOG.gnext = null; }
  renderLog();
  try {
    let page;
    if (mode === "demo") page = { changes: demoLog().filter(c => !who || c.who.kind === who), next: null, gate: demoGate().filter(c => !who || c.who.kind === who), gate_next: null };
    else {
      const q = new URLSearchParams({ limit: "50" });
      if (who) q.set("who", who);
      if (more && LOG.next != null) q.set("before", String(LOG.next));
      if (more && LOG.gnext != null) q.set("gate_before", String(LOG.gnext));
      const r = await fetch("/api/log?" + q, { cache: "no-store", headers: OWNER.key ? { "X-Lunete-Key": OWNER.key } : {} }), body = await r.json();  // paired: the approvals' rows come with the key
      if (!r.ok) throw new Error(body.error || `the server answered ${r.status}`);
      page = body;
    }
    if (ask !== LOG.ask) return;  // the filter changed while this page was on its way
    const shownBefore = new Set(LOG.rows.map(logKey)), merge = (have, rows) => [...have, ...rows.filter(r => !have.some(x => x.seq === r.seq))];
    // a list that had no more pages is not asked again, so its cursor stays null (the server answers its newest page when none is given)
    const moreChanges = !more || LOG.next != null, moreGate = !more || LOG.gnext != null;
    if (moreChanges) { LOG.changes = more ? merge(LOG.changes, page.changes) : page.changes; LOG.next = page.next; }
    if (moreGate) { LOG.gate = more ? merge(LOG.gate, page.gate || []) : (page.gate || []); LOG.gnext = page.gate_next ?? null; }
    LOG.rows = logMerged(); LOG.state = "ready";
    if (more) { const first = LOG.rows.find(r => !shownBefore.has(logKey(r))); if (first) LOG.focusSeq = logKey(first); }  // the first older row takes the button's focus
  } catch (e) {
    if (ask !== LOG.ask) return;
    LOG.state = "error"; LOG.error = e.message || String(e); if (more) LOG.focusSeq = "retry";
  }
  renderLog();
}
const twoDigits = n => String(n).padStart(2, "0");
/* Today's changes show the time; older ones the day too. */
function logWhen(ms) {
  const d = new Date(ms), now = new Date(), hm = `${twoDigits(d.getHours())}:${twoDigits(d.getMinutes())}`;
  if (d.toDateString() === now.toDateString()) return hm;
  const day = d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: d.getFullYear() === now.getFullYear() ? undefined : "numeric" });
  return `${day}, ${hm}`;
}
const firstUp = s => s ? s[0].toUpperCase() + s.slice(1) : s;
/* An approval decided at the gate: who answered (or that nobody did), the command as masked at the time, the rule that held it
   and the reason typed on Deny, and the AI mark for the session that asked. */
const GATE_VERB = { allowed: "Allowed a command", denied: "Denied a command", "no answer": "A command went unanswered", gone: "A command was withdrawn",
  "no page": "A command came while no page was open", stopped: "No answer was saved for a command" };
function gateLogRow(c) {
  const rule = c.why || "", typed = c.reason || "";  // the reason is its own field: text inside it can't be mistaken for a separator
  return h("li", { class: "logrow gate-row", "data-gseq": c.seq },
    h("div", { class: "who-what" }, actorMark(c.who), h("span", { class: "t", text: GATE_VERB[c.outcome] || "A command was held" })),
    c.at != null ? h("time", { datetime: new Date(c.at).toISOString(), text: logWhen(c.at) }) : h("time", { text: "time unknown" }),
    h("div", { class: "s" }, h("code", { class: "gate-cmd" }, ...inOrder(c.what))),
    rule ? h("div", { class: "s" }, h("b", { text: "Held because: " }), rule) : null,
    typed ? h("div", { class: "s" }, h("b", { text: "Reason given: " }), typed) : null,
    c.result ? h("div", { class: "s gate-result" }, h("b", { text: "After your Allow: " }), gateResultText(c.result)) : null,
    c.outcome === "no answer" ? h("div", { class: "s", text: "Nobody answered in time, so Claude Code took over: it asked in the terminal, or refused where it can't ask." }) : null,
    c.outcome === "no page" ? h("div", { class: "s", text: "Nobody could see it, so it didn't wait: Claude Code asked in the terminal, or refused where it can't ask. With a page open it can be run again." }) : null,
    c.outcome === "stopped" ? h("div", { class: "s", text: "Lunete stopped before an answer, or couldn't write the Log (a full disk, say). So it can't tell whether you answered, or whether the command ran. The time is when the command was asked about." }) : null,
    c.session ? h("div", { class: "s asked" }, "Asked by ", actorMark({ kind: "ai", name: "Claude Code" })) : null);
}
/* What happened while the Log is open: the newest page is asked for again and its new rows are put in above, leaving
   the rows you have where they are. Times are written again too: a bare 14:05 gets its day after midnight. */
async function refreshLog() {
  if (currentTab !== "log" || LOG.state !== "ready" || mode === "demo" || mode === "connecting") return;
  const slot = $("#log-slot"), ask = LOG.ask;
  slot.querySelectorAll("time[datetime]").forEach(t => { t.textContent = logWhen(Date.parse(t.getAttribute("datetime"))); });
  let page;
  try {
    const r = await fetch("/api/log?" + new URLSearchParams({ limit: "50", ...(LOG.who ? { who: LOG.who } : {}) }), { cache: "no-store", headers: OWNER.key ? { "X-Lunete-Key": OWNER.key } : {} });
    if (!r.ok) return;
    page = await r.json();
  } catch { return; }
  if (ask !== LOG.ask || LOG.state !== "ready") return;
  // A row already read can have changed too: a command you allowed has now run or failed.
  const merged = (have, rows = []) => [...rows, ...have.filter(x => !rows.some(r => r.seq === x.seq))];
  const was = new Map(LOG.rows.map(r => [logKey(r), JSON.stringify(r)]));
  LOG.changes = merged(LOG.changes, page.changes); LOG.gate = merged(LOG.gate, page.gate); LOG.rows = logMerged();
  if (LOG.rows.length === was.size && LOG.rows.every(r => was.get(logKey(r)) === JSON.stringify(r))) return;
  const list = slot.querySelector(".log-list");
  if (!list) return renderLog();
  const key = el => el.dataset.gseq != null ? "g" + el.dataset.gseq : el.dataset.seq;
  const kept = new Map([...list.children].map(el => [key(el), el]));
  const top = list.getBoundingClientRect().top < 0 ? [...list.children].find(el => el.getBoundingClientRect().top >= 0) : null, y = top?.getBoundingClientRect().top;
  settle(list, LOG.rows.map(r => (was.get(logKey(r)) === JSON.stringify(r) && kept.get(logKey(r))) || logRow(r)));
  if (top?.isConnected) scrollBy(0, top.getBoundingClientRect().top - y);
}
addEventListener("focus", () => refreshLog());
document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshLog(); });
function logRow(c) {
  if (c.kind === "gate") return gateLogRow(c);
  return h("li", { class: "logrow" + (c.refused ? " refused" : ""), "data-seq": c.seq },
    h("div", { class: "who-what" }, actorMark(c.who), h("span", { class: "t", text: firstUp(c.what) })),
    c.at != null ? h("time", { datetime: new Date(c.at).toISOString(), text: logWhen(c.at) }) : h("time", { text: "time unknown" }),
    c.refused ? h("div", { class: "s" }, h("b", { text: "Refused: " }), c.refused_because || "no reason given") : null,
    c.reason ? h("div", { class: "s" }, h("b", { text: "Why: " }), c.reason) : null);
}
function renderLog() {
  const slot = $("#log-slot"); if (!slot) return;
  const seg = segCtl(LOG_WHO, LOG.who, v => { if (v !== LOG.who) { LOG.who = v; loadLog(false); } });
  seg.setAttribute("aria-labelledby", "log-who-label");
  const bar = h("div", { class: "filter log-bar" }, h("span", { class: "muted", id: "log-who-label", text: "Changes by" }), seg);
  let body;
  // An older page that failed keeps the rows already read, and its retry asks for that page again.
  const failed = LOG.state === "error" ? h("div", { class: "panel empty log-msg", role: "alert" },
    h("span", { text: `Couldn't read ${LOG.more ? "older changes" : "the log"}: ${LOG.error}. Nothing was changed.` }),
    h("button", { type: "button", class: "btn", onclick: () => loadLog(LOG.more) }, "Try again")) : null;
  if (failed && !(LOG.more && LOG.rows.length)) body = failed;
  else if (!LOG.rows.length && LOG.state !== "ready") body = h("div", { class: "panel empty", role: "status", text: "Reading the log…" });
  else if (!LOG.rows.length) body = h("div", { class: "panel empty", role: "status", text: LOG_EMPTY[LOG.who] });
  else body = [h("ol", { class: "log-list", "aria-label": "Changes, newest first" }, ...LOG.rows.map(logRow)),
    failed || (LOG.next != null || LOG.gnext != null ? h("div", { class: "log-more" }, h("button", { type: "button", class: "btn", disabled: LOG.state === "loading", onclick: () => loadLog(true) },
      LOG.state === "loading" ? "Reading…" : "Show older changes")) : null)];
  const active = document.activeElement, mine = !active || active === document.body || slot.contains(active);
  const had = slot.contains(active) ? active.dataset.v : undefined;  // keep focus on the filter it was on ("" is Everyone)
  fill(slot, bar, body);
  if (had !== undefined) { const b = slot.querySelector(`.seg button[data-v="${had}"]`); if (b) b.focus(); }
  else if (mine && LOG.focusSeq != null) {
    // "Show older changes" was redrawn away: the first older row (or the retry) takes the focus, so a keyboard or
    // screen-reader user goes on from where the new rows start, not from the top of the page.
    const f = String(LOG.focusSeq), row = f !== "retry" && slot.querySelector(f.startsWith("g") ? `.logrow[data-gseq="${f.slice(1)}"]` : `.logrow[data-seq="${f}"]`);
    const to = row || (failed && failed.querySelector("button"));
    if (row) row.tabIndex = -1;
    if (to) to.focus();
    LOG.focusSeq = null;
  }
}
VIEWS.log = { label: "Log", tip: "Who changed what, and why: every change to Lunete's items and every risky command you allowed or denied, newest first, with each AI change marked.", onShow: () => loadLog(false) };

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
    field("Sound", "A short tone for pop-up alerts.", toggleCtl(draft.alerts.sound, v => set("alerts.sound", v), "On")));
  return out;
}

/* Settings, Watching, Approvals. The page never writes Claude Code's settings: it reads where things stand (GET /api/gate/state,
   read only) and shows the commands the person runs themselves. The wait is Lunete's own setting; the hook's time limit in
   Claude Code's settings is fixed when it is installed, so a changed wait needs `gate remove` and then `gate install`. */
const GATE_COMMANDS = [
  ["Switch it on", "python3 -m lunete gate install", "Shows the exact change to Claude Code's settings first, keeps a backup, writes Lunete's hooks."],
  ["Take it out", "python3 -m lunete gate remove", "Takes out only Lunete's hooks; everything else in the file stays as you left it."],
  ["See where it stands", "python3 -m lunete gate status", "Is the hook in, does Lunete answer, is the key there."],
];
const waitText = v => v >= 120 ? `${+(v / 60).toFixed(1)} minutes` : `${v} seconds`;
function copyButton(text) { return h("button", { type: "button", class: "btn small", onclick: () => navigator.clipboard?.writeText(text).then(() => toast("Copied.")) }, "Copy"); }
const GATE_MARGIN = 30;  // seconds the hook's limit holds beyond Lunete's wait (gate_hook.CLIENT_MARGIN_S)
function approvalsSection(draft, set) {
  const box = h("div", { class: "approvals" }, h("p", { class: "muted", text: "Loading…" }));
  /* Beside the slider: a wait longer than the limit written into the installed hook needs gate remove, then gate install. */
  const overNote = h("p", { class: "risk caution", "data-over-limit": "", hidden: true });
  let hookState = null;
  const checkLimit = wait => {
    const limit = hookState && hookState.hook === "installed" ? hookState.limit : undefined;
    const over = limit === null || (typeof limit === "number" && wait + GATE_MARGIN > limit);
    overNote.hidden = !over;
    overNote.textContent = !over ? "" : limit === null
      ? "The installed hook has no time limit of its own, so a longer wait can outlive Claude Code's timeout. Run gate remove, then gate install."
      : `The installed hook gives up after ${limit} s. A wait of ${waitText(wait)} needs gate remove, then gate install, or Claude Code takes over before you can answer.`;
  };
  const paint = st => {
    const other = st.other_gate;
    hookState = st;
    checkLimit(draft.approvals.wait_seconds);
    fill(box,
      h("div", { class: "approvals-state" },
        h("span", { class: "chip " + (st.hook === "installed" && st.held === true ? "ok" : "no"), "data-hook": st.hook, "data-held": String(st.held) }, st.hook === "installed" ? "Hook installed, " + (st.held === true ? "commands held" : st.held === false ? "commands NOT held" : "can't tell if commands are held") : st.hook === "broken" ? "Hook broken" : st.hook === "unknown" ? "Hook: unknown" : "Hook not installed"),
        h("span", { class: "muted", text: ` ${st.hook === "unknown" ? "Couldn't read" : "in"} ${st.settings_file}` })),
      h("div", { "data-held-lines": "" }, ...(st.held_lines || []).map(line => h("p", { class: line.includes("NOT held") || line.includes("can't tell") ? "risk caution" : "muted", text: line.replaceAll("`", "") }))),
      st.hook === "broken" ? h("div", { "data-broken": "" },
        !st.missing ? h("p", { class: "risk danger" }, st.never_run + (st.never_run.includes("Git Bash") ? "" : " It holds nothing until then: Claude Code runs risky commands as if approvals were off.") + (st.repair ? " Repair it in a terminal:" : "")) :
        h("p", { class: "risk danger" }, "The program this hook starts is gone: ", h("code", { text: st.missing }), ". It holds nothing until it is repaired: Claude Code runs risky commands as if approvals were off. If the program is on a drive that isn't connected now, connecting it is enough. Otherwise repair it in a terminal:"),
        st.repair ? h("div", { class: "approvals-cmd" }, h("code", { text: st.repair }), copyButton(st.repair)) : null) : null,
      st.old ? h("p", { class: "risk caution", "data-old": "", text: st.old.replaceAll("`", "") }) : null,
      st.missed ? h("p", { class: "risk caution", "data-missed": "", text: st.missed.replaceAll("`", "") }) : null,
      kv([["Lunete waits", waitText(st.wait_seconds), "Then Claude Code takes over (it asks in the terminal, or refuses where it can't ask)."],
          ["Key", st.key ? "present" : "missing", st.key ? null : "Made by gate install, or the next time Lunete starts."]]),
      st.timeout_short ? h("p", { class: "risk caution", text: `The hook's own time limit (${st.timeout} s) is not longer than Lunete's wait. A hook that times out lets the command through. Run gate remove, then gate install.` }) : null,
      other ? h("p", { class: "risk caution", text: `Another tool also holds risky commands: the plugin ${other} is on in your Claude Code settings. Both will ask for the same command, one after the other. Pick one: turn it off with "claude plugin disable ${other}" (or the /plugin menu inside Claude Code), or take Lunete's hook out with gate remove.` }) : null,
      st.custom_home ? h("p", { class: "muted", text: "This Lunete uses its own data folder: run these commands with the same LUNETE_HOME it was started with." }) : null);
  };
  if (mode === "demo") fill(box, h("p", { class: "muted", text: "Shows where approvals stand on your computer. Not available in the example." }));
  else if (!OWNER.key) fill(box, h("p", { class: "muted", text: "Pair this browser to see where approvals stand." }));
  else fetch("/api/gate/state", { cache: "no-store", headers: { "X-Lunete-Key": OWNER.key } }).then(async r => {
    if (r.status === 404) return fill(box, h("p", { class: "muted", text: "Approvals are off in this Lunete." }));
    if (!r.ok) throw new Error(`the server answered ${r.status}`);
    paint(await r.json());
  }).catch(e => fill(box, h("p", { class: "muted", text: `Couldn't read where approvals stand: ${e.message || e}. Nothing was changed.` })));
  return [
    field("Risky commands", "Off until you switch it on. Then Claude Code stops before a command that deletes for good, runs as administrator, downloads and runs a script or overwrites history, and waits for you in Review. Everything else runs as before.", box),
    field("Commands", "Run these in a terminal. This page never changes Claude Code's settings.",
      h("div", { class: "approvals-cmds" }, ...GATE_COMMANDS.map(([what, cmd, note]) => h("div", { class: "approvals-cmd" },
        h("div", {}, h("b", { text: what + ": " }), cmdCode(cmd), h("small", { class: "muted", text: note })), copyButton(cmd))))),
    field("How long Lunete waits", "How long a command waits for you before Claude Code takes over. The hook's own time limit is fixed when it is installed, so after changing this, run gate remove and then gate install.",
      h("div", {}, rangeCtl(10, 1800, 10, draft.approvals.wait_seconds, waitText, v => { set("approvals.wait_seconds", v); checkLimit(v); }), overNote)),
  ];
}

/* =========================================================== boot */
$("#more-btn").addEventListener("click", () => {
  const box = $("#more-live"); box.hidden = !box.hidden; $("#more-btn").setAttribute("aria-expanded", String(!box.hidden));
});
applyPrefs();  // last-known settings first, so the page doesn't flash
/* The address of a view: its id, except Activity and Review, whose ids (live, alerts) predate their names. An old
   address (#live, #alerts) still opens its view and is rewritten to the new one. */
const VIEW_HASH = { live: "activity", alerts: "review" };
function startTabOf(hash) {
  const m = /^#([a-z]+)(\/[a-z]+)?$/.exec(hash || ""); if (!m) return null;
  const id = Object.keys(VIEW_HASH).find(v => VIEW_HASH[v] === m[1]) || m[1];
  return VIEW_ICONS[id] ? id : null;  // nodes.js adds its view after this file runs
}
const startTab = startTabOf(location.hash);
if (startTab && VIEW_HASH[startTab] && location.hash !== "#" + VIEW_HASH[startTab]) history.replaceState(null, "", "#" + VIEW_HASH[startTab]);
boot().then(async () => {
  await loadPrefs(); await loadAlerts(); loadGate();
  showTab(tabPicked ? currentTab : startTab || PREFS.layout.default_view, false);  // drawn again either way: the settings are in now
  if (!PREFS.setup_done) openSetup();
  else if (typeof startTourOnce === "function") startTourOnce();
});
