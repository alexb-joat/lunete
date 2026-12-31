# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The numbers, names and commands the README, the guide, the pairing and security pages and the changelog state,
pinned to the code.

If a doc says "5,000 files" or "six steps" and the code changes, this fails with the claim's own words. Where a number
lives in JavaScript, one regex reads it from the source; if the pattern stops matching, the test says which claim it
was looking for. Standard library only."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from lunete import (
    ENV_NAMES,
    auth,
    autostart,
    board,
    cost_alerts,
    gate,
    gate_hook,
    gate_install,
    me,
    personal,
    poller,
    risks,
    server,
    settings,
    sources,
    sync,
    team,
    terminal,
    usage,
)
from lunete.nodes import MAX_NUMBERS, contract_numbers

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
GUIDE = (ROOT / "docs" / "guide.md").read_text(encoding="utf-8")
CHANGELOG = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
PAIRING = (ROOT / "docs" / "pairing-and-sync.md").read_text(encoding="utf-8")
SECURITY = (ROOT / "docs" / "security.md").read_text(encoding="utf-8")
APPROVALS = (ROOT / "docs" / "approvals.md").read_text(encoding="utf-8")
POLICY = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
CONTRIBUTING = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
STATIC = ROOT / "lunete" / "static"
WORDS = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10, "fourteen": 14}


def entry_newest():
    """The changelog's newest section: Unreleased, or the release it became (its heading renamed, RELEASING.md)."""
    m = re.search(r"^## (?:Unreleased|\d+\.\d+\.\d+ \(\d{4}-\d\d-\d\d\))\n.*?(?=^## )", CHANGELOG, re.M | re.S)
    assert m, "CHANGELOG.md's first section is neither Unreleased nor a release"
    return m.group(0)


def entry_050():
    """The 0.5.0 section of the changelog."""
    m = re.search(r"^## 0\.5\.0 .*?(?=^## )", CHANGELOG, re.M | re.S)
    assert m, "CHANGELOG.md has no 0.5.0 section"
    return m.group(0)


def release_082():
    """The 0.8.2 section of the changelog, where these claims were made (they were Unreleased until then)."""
    m = re.search(r"^## 0\.8\.2 .*?(?=^## )", CHANGELOG, re.M | re.S)
    assert m, "CHANGELOG.md has no 0.8.2 section"
    return m.group(0)


def release_070():
    """The 0.7.0 section of the changelog, where these claims were made (they were Unreleased until then)."""
    m = re.search(r"^## 0\.7\.0 .*?(?=^## )", CHANGELOG, re.M | re.S)
    assert m, "CHANGELOG.md has no 0.7.0 section"
    return m.group(0)


def release_060():
    """The 0.6.0 section of the changelog, where these claims were made (they were Unreleased until then)."""
    m = re.search(r"^## 0\.6\.0 .*?(?=^## )", CHANGELOG, re.M | re.S)
    assert m, "CHANGELOG.md has no 0.6.0 section"
    return m.group(0)


def js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def find(pattern, text, claim, flags=re.M | re.S):
    """One stable regex on a source file; if it no longer matches, fail with the claim it was there to check."""
    m = re.search(pattern, text, flags)
    if not m:
        raise AssertionError(f"could not find the code behind this claim, so it is unchecked: {claim!r}")
    return m


class NumbersTest(unittest.TestCase):
    def test_file_cap(self):
        # README: "up to 5,000 files in it" -- lunete/sources.py MAX_FILES
        m = find(r"up to ([\d,]+) files", README, "README Known limits: up to N files")
        self.assertEqual(int(m.group(1).replace(",", "")), sources.MAX_FILES)

    def test_tour_has_the_steps_the_changelog_counts(self):
        # CHANGELOG, 0.7.0: "The starting tour has seven steps" -- lunete/static/tour.js, the TOUR list (0.5.0's six were before "Waiting on you")
        said = WORDS[find(r"starting tour has (\w+) steps", release_070(), "changelog: a tour of N steps").group(1)]
        block = find(r"^const TOUR = \[\n(.*?)^\];", js("tour.js"), "the TOUR list in tour.js").group(1)
        self.assertEqual(len(re.findall(r"^  \{ ", block, re.M)), said)
        self.assertIn('title: "Waiting on you"', block)
        # "puts the page back on the tab you began on"
        self.assertIn("startTab", js("tour.js"))

    def test_settings_has_the_sections_the_changelog_names(self):
        # CHANGELOG 0.5.0: "five sections: Appearance, Watching, Pairing, Sync and This computer" -- app.js openSettings().
        # Those stay, in that order; a section added since must be announced by a newer entry as "(Settings → Name)".
        said = find(r"Settings has (\w+) sections instead of \w+: ([^.]+)\.", entry_050(), "changelog: the Settings sections").groups()
        block = find(r"^  const sections = \[\n(.*?)^  \];", js("app.js"), "the sections list in openSettings()").group(1)
        names = re.findall(r'\["\w+", "([^"]+)"', block)
        first = [n.strip() for n in re.split(r",| and ", said[1]) if n.strip()]
        self.assertEqual(len(first), WORDS[said[0]])
        newer = CHANGELOG[:CHANGELOG.index(entry_050())]
        added = [n for n in names if n not in first]
        self.assertEqual([n for n in names if n in first], first)
        for n in added:
            self.assertIn(f"(Settings → {n})", newer, f"Settings gained '{n}' without a changelog entry saying so")

    def test_replay_keeps_fifty_by_default(self):
        # GUIDE: "the last 50; --keep to change" -- lunete/__main__.py watch --keep
        n = int(find(r"the last (\d+); `--keep`", GUIDE, "guide: Replay keeps the last N").group(1))
        default = int(find(r'"--keep", type=int, default=(\d+)', (ROOT / "lunete" / "__main__.py").read_text(encoding="utf-8"), "--keep's default").group(1))
        self.assertEqual(n, default)

    def test_default_port_and_python(self):
        # README: "http://127.0.0.1:8788" and "Python 3.10 or newer" -- __main__.py default port, pyproject requires-python
        ports = set(re.findall(r'env\("PORT"\) or "(\d+)"', (ROOT / "lunete" / "__main__.py").read_text(encoding="utf-8")))
        self.assertEqual(ports, {find(r"http://127\.0\.0\.1:(\d+)", README, "README: the address the page opens at").group(1)})
        py = find(r'^requires-python = ">=(\d+\.\d+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), "requires-python").group(1)
        self.assertIn(f"Python {py} or newer", README)
        self.assertIn(f"python-{py}%2B", README)


class NamesTest(unittest.TestCase):
    def test_env_names(self):
        # CHANGELOG: LUNETE_HOME, LUNETE_PORT, LUNETE_TRIODITIS_LOG, and the HLIDSKJALV_* / ARCADE_* names still work -- lunete/__init__.py ENV_NAMES
        said = set(re.findall(r"`(LUNETE_\w+)`", find(r"Environment variables are ([^\n]+)", entry_050(), "changelog: environment variables").group(1)))
        self.assertEqual(said, {names[0] for key, names in ENV_NAMES.items() if key != "SSO_FAKE"})
        for key in ("HOME", "PORT", "TRIODITIS_LOG"):
            self.assertTrue(any(n.startswith("HLIDSKJALV_") for n in ENV_NAMES[key]), key)
        for key in ("HOME", "PORT"):
            self.assertIn("ARCADE_" + key, ENV_NAMES[key])

    def test_the_session_header_the_changelog_names(self):
        # 0.6.0: the page sends `X-Lunete-Key`; the server still takes `X-Hlidskjalv-Key` -- server.py, app.js
        self.assertEqual((server.KEY_HEADER, server.OLD_KEY_HEADER), ("X-Lunete-Key", "X-Hlidskjalv-Key"))
        for header in (server.KEY_HEADER, server.OLD_KEY_HEADER):
            self.assertIn(f"`{header}`", release_060())
        self.assertIn(f'"{server.KEY_HEADER}"', js("app.js"))

    def test_the_browser_keys_the_changelog_names(self):
        # 0.6.0: settings under `lunete.` keys, copied once from `arcade.` keys -- app.js STORE and copyOldSettings
        self.assertIn("under `lunete.` keys", release_060())
        self.assertIn("every `arcade.` key that has no `lunete.` twin", release_060())
        find(r'const STORE = "lunete\."', js("app.js"), "the page keeps its settings under lunete. keys")
        find(r'const old = "arcade\."', js("app.js"), "the page copies the arcade. keys once")

    def test_the_sync_file_names_the_docs_give(self):
        # 0.6.0 and the pairing page: `lunete-sync.json`, also written as `hlidskjalv-sync.json` -- sync.py
        for name, text in (("changelog", release_060()), ("pairing page", PAIRING)):
            for blob in (sync.BLOB_NAME, sync.OLD_BLOB_NAME):
                self.assertIn(f"`{blob}`", text, name)
        self.assertIn(sync.BLOB_NAME, js("app.js"))  # Settings › Sync names the file too

    def test_the_warning_the_changelog_quotes_is_the_one_printed(self):
        import contextlib
        import io
        from unittest import mock

        import lunete
        quoted = find(r"for example `(lunete: warning: [^`]+)`", release_060(), "changelog: the deprecation warning").group(1)
        old, new = find(r"warning: (\w+) is deprecated .* rename it to (\w+)", quoted, "the names in the quoted warning").groups()
        self.assertIn(old, ENV_NAMES["HOME"][1:]); self.assertEqual(new, ENV_NAMES["HOME"][0])
        err = io.StringIO()
        with mock.patch.object(lunete, "_warned", set()), mock.patch.dict(os.environ, {n: "" for n in ENV_NAMES["HOME"]}), \
                contextlib.redirect_stderr(err):
            os.environ[old] = "/x"
            lunete.env("HOME")
        self.assertEqual(err.getvalue(), quoted + "\n")

    def test_050_kept_the_0_4_login_item_names(self):
        # History. CHANGELOG 0.5.0: hlidskjalv.service, io.github.hlidskjalv.watch, the Hlidskjalv scheduled task
        # -- lunete/autostart.py OLD_UNIT, OLD_LABEL, OLD_TASK (the names `autostart enable` now moves away from)
        line = find(r"the login item Autostart installed \(([^)]+)\)", entry_050(), "changelog: the names the login item keeps").group(1)
        self.assertEqual(re.findall(r"`([^`]+)`", line), [autostart.OLD_UNIT, autostart.OLD_LABEL, autostart.OLD_TASK])

    def test_0_6_login_item_names_and_the_move(self):
        # CHANGELOG 0.6.0: installs lunete.service, io.github.lunete.watch, the Lunete task; one 0.5 installed
        # (hlidskjalv.service, ...) is moved by `python3 -m lunete autostart enable` -- lunete/autostart.py
        line = find(r"^- \*\*Login item:\*\* (.*)$", release_060(), "changelog: the login item's names").group(1)
        names = re.findall(r"`([^`]+)`", line)
        self.assertEqual(names[:7], ["autostart enable", autostart.UNIT, autostart.LABEL, autostart.TASK,
                                     autostart.OLD_UNIT, autostart.OLD_LABEL, autostart.OLD_TASK])
        self.assertIn(f"moves it, keeping its folder and port: `{autostart.MOVE}`", line)
        # guide: the unit path, the logs command, the 0.5 names and the same move command
        self.assertIn(f"`~/.config/systemd/user/{autostart.UNIT}`", GUIDE)
        self.assertIn(f"`~/Library/LaunchAgents/{autostart.LABEL}.plist`", GUIDE)
        self.assertIn(f"a hidden Scheduled Task named `{autostart.TASK}`", GUIDE)
        self.assertIn(f"`journalctl --user -u {autostart.UNIT.removesuffix('.service')} -f`", GUIDE)
        old = find(r"^- \*\*A login item from Lunete 0\.5\*\* \(([^)]+)\)(.*)$", GUIDE, "guide: the 0.5 login item")
        self.assertEqual(re.findall(r"`([^`]+)`", old.group(1)), [autostart.OLD_UNIT, autostart.OLD_LABEL, autostart.OLD_TASK])
        self.assertIn(f"`{autostart.MOVE}` (no folder needed", old.group(2))

    def test_the_old_study_store_is_where_the_docs_say(self):
        # guide/changelog: ~/.lunete/graph/personal.db, where Study kept its sessions and `graph check` still looks -- lunete/personal.py FILE
        path = "~/.lunete/" + personal.FILE.as_posix()
        for name, text in (("guide", GUIDE), ("changelog", entry_050())):
            self.assertIn(path, text, name)

    def test_worktree_sessions_are_read_where_the_docs_say(self):
        # README Known limits, guide and the 0.6.0 changelog entry: the folder's worktrees under `.claude/worktrees/`
        root = Path(tempfile.mkdtemp()).resolve()
        claimed = "`" + sources.ClaudeCodeWatcher(root).worktrees_dir.relative_to(root).as_posix() + "/`"
        for name, text in (("README", README), ("guide", GUIDE), ("changelog", release_060())):
            self.assertIn(claimed, text, name)
        self.assertIn("worktree kit-picker", GUIDE)  # the label the guide quotes is the one the page draws
        find(r'"worktree " \+ short', js("app.js"), "steps are labeled 'worktree <name>'")

    def test_only_the_sync_and_sign_in_code_reach_out(self):
        # README Privacy: "makes no outbound connection unless you set one up" -- the only network calls in lunete/ are sync.py and sso.py
        # (opt-in), one loopback probe in __main__.py (`lunete pair` asks the running Lunete, on 127.0.0.1) and the Nodes page's
        # reads of local services in nodes.py (127.0.0.1 and localhost only: real_http_get refuses any other address) and the
        # approval hook's ask to the running Lunete in gate_hook.py (127.0.0.1 only, the port from server.json).
        reach = re.compile(r"\burlopen\(|http\.client\.HTTPS?Connection|create_connection\(|\bsocket\.connect\(")
        callers = {p.name for p in (ROOT / "lunete").glob("*.py") if reach.search(p.read_text(encoding="utf-8"))}
        self.assertEqual(callers, {"__main__.py", "gate_hook.py", "nodes.py", "sso.py", "sync.py"},
                         "a new module makes network calls: check the README's privacy claim")
        self.assertIn('HTTPConnection("127.0.0.1"', (ROOT / "lunete" / "gate_hook.py").read_text(encoding="utf-8"))
        self.assertIn('HTTPConnection("127.0.0.1"', (ROOT / "lunete" / "__main__.py").read_text(encoding="utf-8"))
        self.assertIn('u.hostname not in ("127.0.0.1", "localhost")', (ROOT / "lunete" / "nodes.py").read_text(encoding="utf-8"))
        self.assertTrue(re.search(r'Server\(\("127\.0\.0\.1", port\)', (ROOT / "lunete" / "server.py").read_text(encoding="utf-8")),
                        "README: it listens on 127.0.0.1")


class CommandsTest(unittest.TestCase):
    """The commands the guide and changelog show exist, and the guide's own examples run."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = {**os.environ, "HOME": tmp.name, "USERPROFILE": tmp.name, "LUNETE_HOME": str(Path(tmp.name) / ".lunete"),
                    "PYTHONPATH": str(ROOT)}
        for k in list(self.env):
            if k.startswith(("HLIDSKJALV_", "ARCADE_")):
                del self.env[k]

    def lunete(self, *args):
        return subprocess.run([sys.executable, "-m", "lunete", *args], env=self.env, capture_output=True, text=True, timeout=60)

    def test_command_names_in_the_docs_exist(self):
        # CHANGELOG/guide: graph check|rebuild, pair
        for sub, names in (("graph", ("check", "rebuild")), ("pair", ())):
            out = self.lunete(sub, "--help")
            self.assertEqual(out.returncode, 0, out.stderr)
            for name in names:
                self.assertIn(name, out.stdout, f"`lunete {sub} --help` does not list {name}")
        top = self.lunete("--help").stdout
        for name in ("pair", "graph", "autostart"):
            self.assertIn(name, top)
        self.assertNotIn("study", top)  # Study left with Learn; the page no longer shows it either
        self.assertEqual(self.lunete("study", "list").returncode, 2)

    def test_every_lunete_command_the_guide_and_security_pages_show_exists(self):
        # guide, pairing-and-sync.md, security.md, SECURITY.md: each `python3 -m lunete SUB [CHOICE | CHOICE] [--flag]`
        # names a subcommand, its choices and its flags as `--help` lists them (lunete/__main__.py, the argparse tree).
        helps = {}

        def help_of(*words):
            if words not in helps:
                out = self.lunete(*words, "--help")
                self.assertEqual(out.returncode, 0, f"`lunete {' '.join(words)} --help`: {out.stderr}")
                helps[words] = out.stdout
            return helps[words]

        def choices(*words):
            m = re.search(r"\{([a-z0-9,-]+)\}", help_of(*words))
            return m.group(1).split(",") if m else []

        seen = 0
        for doc, text in (("guide", GUIDE), ("pairing", PAIRING), ("security", SECURITY), ("SECURITY.md", POLICY), ("approvals", APPROVALS)):
            for line in re.findall(r"python3 -m lunete ([^`\n]*)", text):
                words = line.split("#")[0].split()
                claim = f"{doc}: python3 -m lunete {' '.join(words)}"
                if words[0].startswith("--"):
                    self.assertIn(words[0], help_of(), claim)
                    seen += 1
                    continue
                self.assertIn(words[0], choices(), claim)
                sub = (words[0],)
                options = choices(*sub)
                if options and len(words) > 1:
                    named = [w for w in words[1:] if not w.startswith("-")][:1] + [w for i, w in enumerate(words) if i > 1 and words[i - 1] == "|"]
                    for w in named:
                        self.assertIn(w, options, claim)
                    if words[1] in options and re.search(r"\{[a-z0-9,-]+\}\s+\.\.\.", help_of(*sub)):  # a nested parser (graph)
                        sub = (words[0], words[1])
                for flag in (w.split("=")[0] for w in words if w.startswith("--")):
                    self.assertIn(flag, help_of(*sub), claim)
                seen += 1
        self.assertGreaterEqual(seen, 20)


class PairingAndSyncNumbersTest(unittest.TestCase):
    """docs/pairing-and-sync.md: the session, password, second-factor, link and sync numbers."""

    @staticmethod
    def n(word):
        return int(word) if word.isdigit() else WORDS[word]

    def test_session_and_password_lock(self):
        # "4 hours by default" -- auth.py SESSION_TTL_S and settings.py security.session_minutes
        hours = self.n(find(r"Settings → Pairing, (\w+) hours by default", PAIRING, "pairing: a session lasts N hours").group(1))
        self.assertEqual(auth.SESSION_TTL_S, hours * 3600)
        self.assertEqual(settings.SCHEMA["security"]["session_minutes"][1], hours * 60)
        # "five wrong tries in ten minutes lock it for a minute" -- auth.py PASSWORD_TRIES, PASSWORD_WINDOW_S, PASSWORD_LOCK_S
        tries, window, lock = find(r"(\w+) wrong tries in (\w+) minutes lock it for (\w+) minute", PAIRING, "pairing: the password lock-out").groups()
        self.assertEqual((auth.PASSWORD_TRIES, auth.PASSWORD_WINDOW_S, auth.PASSWORD_LOCK_S), (self.n(tries), self.n(window) * 60, self.n(lock) * 60))

    def test_second_factor_and_one_time_link(self):
        # "the eight recovery codes" -- auth.py RECOVERY_CODES; "a *fresh* code (within ten minutes)" -- STEP_UP_S
        self.assertEqual(auth.RECOVERY_CODES, self.n(find(r"save the (\w+) recovery codes", PAIRING, "pairing: N recovery codes").group(1)))
        self.assertEqual(auth.STEP_UP_S, 60 * self.n(find(r"a \*fresh\* code \(within (\w+) minutes\)", PAIRING, "pairing: a fresh code").group(1)))
        # "Links work **once** and expire after 10 minutes" -- auth.py PAIR_TTL_S
        self.assertEqual(auth.PAIR_TTL_S, 60 * self.n(find(r"expire after (\w+) minutes", PAIRING, "pairing: a link expires").group(1)))

    def test_sync_timing_and_what_stays_local(self):
        # "pulls every five minutes" -- sync.py PULL_EVERY_S
        self.assertEqual(sync.PULL_EVERY_S, 60 * self.n(find(r"pulls every (\w+) minutes", PAIRING, "sync: pulls every N minutes").group(1)))
        # "Machine-specific settings (the Trioditis log path, root in the terminal, the first-start flag, ...) stay local" -- sync.py MACHINE_ONLY
        said = find(r"Machine-specific settings \(([^)]+)\) stay local", PAIRING, "sync: the settings that stay local").group(1).split(", ")
        local = {("sources", "trioditis_log"), ("features", "terminal_root"), ("setup_done",), ("runs", "remote_repos"),
                 ("nodes", "ninshubur_url"), ("sources", "claude_code"), ("sources", "codex")}
        self.assertEqual(len(said), len(local))
        # "So do the security choices: the alert switches, the session length and whether the in-page terminal is on"
        find(r"So do the security choices: the alert switches in Settings → Watching \(except \*Browser notifications\* and "
             r"\*Sound\*, which do sync\), the session length and whether the "
             r"in-page terminal is on; also how long a risky command waits for your answer and which other tools hold commands\. "
             r"Sync neither sends nor takes any of these", PAIRING, "sync: the security choices that stay local")
        choices = {("features", "terminal"), ("security", "session_minutes"),
                   ("approvals", "wait_seconds"), ("approvals", "other_gates")} | {
            ("alerts", n) for n in ("ai_commands", "stalls", "refused_access", "persistence", "system_log", "cost")}
        self.assertEqual(set(sync.MACHINE_ONLY), local | choices)
        # "Pairing, passwords, second-factor secrets, sessions, alerts, activity and Study sessions ... never travel":
        # the copy holds the settings, when each computer last synced and its id, and what an older version put there (carried unread),
        # nothing else -- sync.py Syncer
        src = (ROOT / "lunete" / "sync.py").read_text(encoding="utf-8")
        payload = find(r'return \{\*\*carried, "settings": settings, "later_settings": later, "devices": devices\}',
                       src, "sync: what the copy holds")
        self.assertTrue(find(r'devices\[self\.cfg\["device"\]\] = \{"updated": now, "id": self\.writer_id\(\)\}', src, "sync: a computer's entry"))
        # "Three things in the file stay readable: this computer's name, when the copy was written, and an id" -- what seal leaves open
        find(r"Three things in the file stay readable: this computer's name, when the copy was written, and an id", PAIRING, "sync: what stays readable")
        header = json.loads(sync.seal(b"k" * 32, b"s" * 16, "laptop", {"settings": {}}, writer="0123456789abcdef"))["aad"]
        self.assertEqual(set(header) - {"v"}, {"device", "updated", "id"})
        self.assertTrue(payload)

    def test_the_files_the_docs_name_are_the_files_the_code_uses(self):
        # every ~/.lunete/NAME in the guide, pairing, security pages and SECURITY.md is a name the code reads or writes
        code = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "lunete").glob("*.py"))
        named = set()
        for text in (GUIDE, PAIRING, SECURITY, POLICY, APPROVALS):
            named |= set(re.findall(r"~/\.lunete/([\w./-]+[\w])", text))
        self.assertGreaterEqual(len(named), 12)  # Lunete's own files; Trioditis's are checked below
        for path in sorted(named):
            self.assertIn(f'"{path.split("/")[-1]}"', code, f"the docs name ~/.lunete/{path}, and no file in lunete/ uses that name")
        self.assertFalse(named & set(usage.TRIODITIS_FILES), "Trioditis's files are in Trioditis's folder, not ~/.lunete")

    def test_the_guide_names_trioditis_files_and_folder_the_way_the_code_finds_them(self):
        # guide: "Lunete reads Trioditis's files (`prices.json`, ...) from Trioditis's own folder ...:
        # `$TRIODITIS_HOME` if set, else `~/.trioditis` if it exists, else `~/.lunete` while it still holds them ..., else `~/.trioditis`"
        # -- usage.py TRIODITIS_FILES and trioditis_home()
        files = find(r"Lunete reads Trioditis's files \(([^)]*)\)", GUIDE, "guide: the list of Trioditis's files").group(1)
        self.assertEqual(sorted(re.findall(r"`([\w.]+)`", files)), sorted(usage.TRIODITIS_FILES))
        find(r"`\$TRIODITIS_HOME` if set, else `~/\.trioditis` if it exists, else `~/\.lunete` while it still holds them", GUIDE,
             "guide: the order Lunete looks for Trioditis's folder")
        src = (ROOT / "lunete" / "usage.py").read_text(encoding="utf-8")
        order = [src.index(s) for s in ('os.environ.get("TRIODITIS_HOME")', "if own.exists()", "for name in TRIODITIS_FILES", "return own\n\n")]
        self.assertEqual(order, sorted(order), "usage.trioditis_home checks in the order the guide gives")
        for name in re.findall(r"~/\.trioditis/([\w.]+[\w])", GUIDE + README + SECURITY + POLICY):
            self.assertIn(name, usage.TRIODITIS_FILES)


class GuideNumbersTest(unittest.TestCase):
    """docs/guide.md outside Study: terminal, alerts, settings and autostart."""

    n = staticmethod(PairingAndSyncNumbersTest.n)

    def test_terminal_shells_and_root(self):
        # "At most four shells at a time" -- terminal.py MAX_SESSIONS
        self.assertEqual(terminal.MAX_SESSIONS, self.n(find(r"At most (\w+) shells at a time", GUIDE, "guide: at most N shells").group(1)))
        # "the kernel's no-new-privileges flag"; "started through your user service manager (`systemd-run --user --pty`)";
        # security.md: "a small single-threaded stub, not `preexec_fn`. The flag travels on the command line, never the environment."
        src = (ROOT / "lunete" / "terminal.py").read_text(encoding="utf-8")
        find(r"systemd-run --user --pty", GUIDE, "guide: the sandboxed path")
        find(r'"--pty"', src, "terminal.py starts the shell with systemd-run --user --pty")
        find(r'_ptyexec\.py"\)\), "--nnp" if set_nnp else "--"', src, "security: the no-new-privileges flag travels on the command line")
        self.assertNotIn("preexec_fn=", src)
        find(r"PR_SET_NO_NEW_PRIVS = 38", (ROOT / "lunete" / "_ptyexec.py").read_text(encoding="utf-8"), "guide: the no-new-privileges flag")

    def test_alert_thresholds_and_sources(self):
        # "A spending cap ... 75% used or reached" -- cost_alerts.py WARN_AT
        self.assertEqual(round(cost_alerts.WARN_AT * 100), int(find(r"(\d+)% used or reached", GUIDE, "guide: the spend alert threshold").group(1)))
        # "`sudo`, `su`, `pkexec` and `doas` use and failures ... the `adm` or `systemd-journal` group" -- alerts.py SystemLogWatcher
        row = find(r"\*\*sudo and logins\*\* \| ([^\n]+)", GUIDE, "guide: the sudo and logins row").group(1)
        programs = re.findall(r"`([a-z]+)`", row.split(" use and failures")[0])
        self.assertEqual(len(programs), 4, row)
        idents = {m for m in re.findall(r'"SYSLOG_IDENTIFIER=([\w-]+)"', (ROOT / "lunete" / "alerts.py").read_text(encoding="utf-8"))}
        self.assertLessEqual(set(programs), idents, "a program the guide names is not in the journal match list")
        self.assertIn("the adm or systemd-journal group", (ROOT / "lunete" / "alerts.py").read_text(encoding="utf-8"))
        self.assertIn("the `adm` or `systemd-journal` group", row)

    def test_every_persistence_place_the_guide_lists_is_watched(self):
        # the Persistence changes row -- alerts.py persistence targets
        row = find(r"\*\*Persistence changes\*\* \| ([^\n]+)", GUIDE, "guide: the persistence row").group(1)
        src = (ROOT / "lunete" / "alerts.py").read_text(encoding="utf-8")
        places = {
            "systemd user units": r'Target\("Login services \(systemd user units\)"', "launchd agents": r'home / "Library" / "LaunchAgents"',
            "`~/.config/autostart`": r'cfg / "autostart"', "`environment.d`": r'Target\("Login environment \(environment\.d\)"',
            "the Windows Startup folder": r'Target\("Startup folder"', "Run keys for you and for every user": r'Target\("Run keys for every user',
            "Scheduled Tasks": r"def windows_tasks\(", "`crontab`": r'Target\("Scheduled jobs \(crontab\)"',
            "`/etc/crontab`": r'Path\("/etc/crontab"\)', "`/etc/cron.d`": r'Path\("/etc/cron\.d"\)', "`/etc/systemd/system`": r'Path\("/etc/systemd/system"\)',
            "`/Library/LaunchAgents`": r'Path\("/Library/LaunchAgents"\)', "`/Library/LaunchDaemons`": r'Path\("/Library/LaunchDaemons"\)',
            "`.bashrc`": r'"\.bashrc"', "`.zshrc`": r'"\.zshrc"', "SSH `authorized_keys`": r'home / "\.ssh" / "authorized_keys"',
            "`~/.ssh/config` (`ProxyCommand`, `LocalCommand`)": r'home / "\.ssh" / "config"', "`~/.gitconfig`": r'home / "\.gitconfig"',
            "`~/.config/git/config`": r'cfg / "git" / "config"', "`.git/config`": r'root / "\.git" / "config"',
            "hooksPath, fsmonitor, sshCommand": r"hooksPath, fsmonitor, sshCommand", "Git hooks": r'root / "\.git" / "hooks"',
        }
        for said, pattern in places.items():
            self.assertIn(said, row, "the test's list of persistence places no longer matches the guide")
            find(pattern, src, f"guide: Lunete watches {said}")

    def test_settings_counts(self):
        layout = settings.SCHEMA["layout"]
        # "one pair of themes, Dawn (light) and Dusk (dark)" -- index.html's theme blocks: a pair is two
        find(r"one pair of themes, Dawn \(light\) and Dusk \(dark\)", GUIDE, "guide: the Dawn-Dusk pair")
        page = (ROOT / "lunete" / "static" / "index.html").read_text(encoding="utf-8")
        blocks = re.findall(r'^(?::root:not\(\[data-theme\]\), )?\[data-theme="([a-z]+)"\] \{', page, re.M)  # hand blocks and written colour lines
        self.assertEqual(sorted(set(blocks)), ["dawn", "dusk"], "one pair of theme blocks")
        self.assertEqual(len(set(blocks)), 2)
        # "at the top, bottom, left or right" -- layout.nav_position
        self.assertEqual(layout["nav_position"][2], re.split(r", | or ", find(r"at the (top, bottom, left or right)", GUIDE, "guide: nav positions").group(1)))
        # "(grouped by severity, the default; timeline; compact)" -- alerts.view
        view = settings.SCHEMA["alerts"]["view"]
        self.assertEqual((view[1], view[2]), ("grouped", ["grouped", "timeline", "compact"]))
        find(r"\(grouped by severity, the default; timeline; compact\)", GUIDE, "guide: the alert views")
        # "hasn't answered for 30 seconds shows a "stalled" pill" -- poller.py STALL_S
        self.assertEqual(poller.STALL_S, int(find(r"hasn't answered for (\d+) seconds", GUIDE, "guide: stalled after N seconds").group(1)))
        # "the last seven days of earlier sessions (up to 3000 events)" -- server.py HISTORY_DAYS, HISTORY_EVENTS
        days, events = find(r"the last (\w+) days of earlier sessions \(up to (\d+) events\)", GUIDE, "guide: what the live map starts with").groups()
        self.assertEqual((server.HISTORY_DAYS, server.HISTORY_EVENTS), (self.n(days), int(events)))

    def test_autostart_unit_is_hardened_as_the_guide_says(self):
        # "files only you can read (`UMask=0077`), no privilege gain ... (`NoNewPrivileges`...), a 2 GB memory cap, and a restart
        # after crashes but not after you stop it" ... "starts with `--no-open`" -- autostart.py HARDENING and the command line
        line = find(r"Linux: a systemd \*user\* unit[^\n]+", GUIDE, "guide: the Linux login item").group(0)
        self.assertIn("`UMask=0077`", line)
        self.assertIn("UMask=0077", autostart.HARDENING)
        self.assertIn("`NoNewPrivileges`", line)
        self.assertIn("NoNewPrivileges=true", autostart.HARDENING)
        gb = find(r"a (\d+) GB memory cap", line, "guide: the memory cap").group(1)
        self.assertIn(f"MemoryMax={gb}G", autostart.HARDENING)
        self.assertIn("a restart after crashes but not after you stop it", line)
        self.assertIn("Restart=on-failure", autostart.HARDENING)
        find(r"starts with `--no-open`", GUIDE, "guide: the login item opens no browser")
        find(r'"watch", str\(folder\), "--no-open"', (ROOT / "lunete" / "autostart.py").read_text(encoding="utf-8"), "autostart's command line")


class SecurityPageTest(unittest.TestCase):
    """docs/security.md and SECURITY.md: hosts, CSP, outbound connections, secrets, CI."""

    def test_the_csp_is_as_the_security_page_says(self):
        # "the CSP is `script-src 'self'` without `'unsafe-inline'`" ... "Styles still allow inline" -- server.py csp()
        find(r"the CSP is `script-src 'self'` without `'unsafe-inline'`", SECURITY, "security: the script CSP")
        find(r"Styles still allow inline", SECURITY, "security: inline styles")
        policy = dict(part.strip().split(" ", 1) for part in server.csp(8788).split(";"))
        self.assertEqual(policy["script-src"], "'self'")
        self.assertIn("'unsafe-inline'", policy["style-src"])

    def test_the_host_names_the_server_accepts(self):
        # "a `Host` of this computer (`127.0.0.1`, `localhost` or `lunete.localhost` with the port)" -- server.py allowed_hosts
        said = re.findall(r"`([^`]+)`", find(r"a `Host` of this computer \(([^)]+)\)", SECURITY, "security: the accepted host names").group(1))
        src = (ROOT / "lunete" / "server.py").read_text(encoding="utf-8")
        line = find(r"^    allowed_hosts = \{([^\n]+)\}", src, "server.py allowed_hosts").group(1)
        names = {server.NICE_HOST if n == "{NICE_HOST}" else server.OLD_NICE_HOST if n == "{OLD_NICE_HOST}" else n
                 for n in re.findall(r'f"([^"]+):\{port\}"', line)}
        self.assertEqual(names - {server.OLD_NICE_HOST}, set(said))  # the 0.4 name is accepted for one release, unadvertised
        find(r'Server\(\("127\.0\.0\.1", port\)', src, "security: it binds 127.0.0.1 only")

    def test_every_outbound_host_is_in_the_table(self):
        # "These are the only connections the page or program can make" -- the hosts in sync.py, sso.py and the CSP
        table = find(r"^## Outbound connections\n(.*?)^## ", SECURITY, "security: the outbound table").group(1)
        listed = set(re.findall(r"`([a-z0-9.-]+\.[a-z]{2,})`", table))
        reach = set(re.findall(r"https://([a-z0-9.-]+)", server.csp(8788)))
        reach |= set(re.findall(r"https://([a-z0-9.-]+)", (ROOT / "lunete" / "sync.py").read_text(encoding="utf-8")))
        self.assertEqual(reach - listed, set(), "a host the code reaches is missing from security.md's outbound table")
        sign_in = set(re.findall(r"https://([a-z0-9.-]+)", (ROOT / "lunete" / "sso.py").read_text(encoding="utf-8")))
        self.assertTrue(sign_in and all(h.endswith(("github.com", "googleapis.com")) for h in sign_in), sign_in)
        self.assertIn("| GitHub or Google sign-in |", table)

    def test_secret_looking_files_are_not_read_and_git_runs_without_hooks(self):
        # "Files that look secret (`.env`, keys, `*secret*`, `*credential*`…) are not even read" -- sources.py SENSITIVE
        for name in (".env", "deploy.key", "id_ed25519", "my_secret.txt", "aws_credentials.json"):
            self.assertTrue(sources.SENSITIVE.search(name), name)
        self.assertFalse(sources.SENSITIVE.search("main.py"))
        # "Git runs with hooks, fsmonitor and signature checks switched off ... never fetches" -- sources.py GitWatcher
        find(r"Git runs with hooks, fsmonitor and signature checks switched off", SECURITY, "security: what git runs without")
        self.assertIn("log.showSignature=false", sources.GitWatcher.SAFE)
        self.assertIn("fetch.bundleURI=", sources.GitWatcher.SAFE)
        # "such a commit reads +0 -0 for its lines" -- app.js writes a missing count as 0
        find(r"`\+0 −0`", SECURITY, "security: what the page shows without line counts")
        find(r"\+\$\{ev\.insertions \|\| 0\} −", (STATIC / "app.js").read_text(encoding="utf-8"), "app.js: the line counts")
        self.assertEqual(sources.GitWatcher.SAFE_ENV["GIT_NO_LAZY_FETCH"], "1")
        self.assertEqual(sources.GitWatcher.SAFE_ENV["GIT_ALLOW_PROTOCOL"], "none")
        find(r'"core\.fsmonitor=false", "-c", "core\.hooksPath=" \+ os\.devnull', (ROOT / "lunete" / "sources.py").read_text(encoding="utf-8"),
             "security: git runs without hooks and fsmonitor")

    def test_vendored_files(self):
        # "vendors four files from three packages (xterm.js and its stylesheet, its fit addon, qrcode-generator)" -- server.py VENDOR
        files = WORDS[find(r"vendors (\w+) files\s+from (\w+) packages", SECURITY, "security: the vendored files").group(1)]
        self.assertEqual(len(server.VENDOR), files)

    def test_passkeys_are_not_built(self):
        # "Passkeys (WebAuthn) ... Not built" -- nothing in lunete/ calls the WebAuthn API
        find(r"\*\*Passkeys \(WebAuthn\)\.\*\*.*?Not built", SECURITY, "security: passkeys are not built")
        for p in [*(ROOT / "lunete").glob("*.py"), *STATIC.glob("*.js")]:
            self.assertNotRegex(p.read_text(encoding="utf-8"), r"(?i)webauthn|navigator\.credentials|PublicKeyCredential", p.name)

    def test_the_data_folder_is_private(self):
        # security.md and SECURITY.md: "the program sets `0700`" -- __main__.py data_home()
        for text in (SECURITY, POLICY):
            find(r"the program sets `0700`", text, "the data folder is 0700")
        find(r"os\.chmod\(home, 0o700\)", (ROOT / "lunete" / "__main__.py").read_text(encoding="utf-8"), "data_home() sets 0700")

    def test_ci_is_pinned_read_only_and_keeps_no_credentials(self):
        # "Workflows are read-only except for the jobs that must write ... Actions are pinned to commit SHAs, nothing persists credentials"
        find(r"Workflows are read-only except for the jobs that must write", SECURITY, "security: CI permissions")
        writes = set()
        for wf in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
            text = wf.read_text(encoding="utf-8")
            top = find(r"^permissions:(.*?)^\S", text, f"{wf.name}: top-level permissions").group(1)
            self.assertRegex(top.strip(), r"^(\{\}|contents: read)$", f"{wf.name}: the default token is read-only")
            for uses in re.findall(r"uses: (\S+)", text):
                self.assertRegex(uses, r"@[0-9a-f]{40}$", f"{wf.name}: {uses} is not pinned to a commit SHA")
            checkouts = len(re.findall(r"uses: actions/checkout@", text))
            self.assertEqual(len(re.findall(r"persist-credentials: false", text)), checkouts, f"{wf.name}: a checkout keeps its credentials")
            writes |= {(wf.name, k) for k in re.findall(r"^\s+([\w-]+): write", text, re.M)}
        self.assertEqual(writes, {("codeql.yml", "security-events"), ("release.yml", "contents"), ("release.yml", "id-token")})


def section(text, heading):
    """The body of one `## heading` of a docs page, up to the next `## `."""
    return find(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, f"a section called {heading!r}").group(1)


def table_rows(text):
    """The cells of each row of the first table in `text`, without the header and the divider."""
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in text.splitlines() if ln.startswith("|")]
    return rows[2:]


def section_of_function(src, name):
    """The text of one top-level JavaScript function, from `function name` to the next function or comment block."""
    m = re.search(rf"^(?:async )?function {name}\b.*?(?=^(?:async )?function |^/\*|^const |\Z)", src, re.M | re.S)
    assert m, f"no function {name} in the page's script"
    return m.group(0)


class ApprovalsDocsTest(unittest.TestCase):
    """docs/approvals.md: what is held, what happens when nobody answers, the wait, the commands and the limits."""

    n = staticmethod(PairingAndSyncNumbersTest.n)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "home").mkdir()
        self.none = self.tmp / "no-user-settings.json"  # where the other-tool check looks, so the real settings are never read
        # PYTHONIOENCODING: the code page a Windows pipe writes in, so a character it has no room for fails here on every system
        self.env = {**os.environ, "HOME": tmp.name, "USERPROFILE": tmp.name, "LUNETE_HOME": str(self.tmp / ".lunete"), "PYTHONPATH": str(ROOT),
                    "PYTHONIOENCODING": "cp1252"}
        for k in list(self.env):
            if k.startswith(("HLIDSKJALV_", "ARCADE_", "CLAUDE_CONFIG_DIR")):
                del self.env[k]

    def lunete(self, *args):
        return subprocess.run([sys.executable, "-m", "lunete", *args], env=self.env, capture_output=True, encoding="cp1252", timeout=60)

    def test_status_prints_a_path_the_pipe_has_no_letters_for(self):
        # a Windows user folder named in Cyrillic, read through a cp1252 pipe: a "?" in the path, not a stopped command
        settings_file = self.tmp / "Алекс" / "settings.json"
        settings_file.parent.mkdir()
        settings_file.write_text("{}\n", encoding="utf-8")
        out = self.lunete("gate", "status", "--settings", str(settings_file))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Hook: not installed in ", out.stdout)
        self.assertIn("Key: ", out.stdout)

    def install(self, path, home=None, **kw):
        out = []
        code = gate_install.install(path, home or self.tmp / "home", out=out.append, user_settings=kw.pop("user_settings", self.none), **kw)
        return code, out

    def test_the_three_commands_run_as_the_page_shows_them(self):
        # every `python3 -m lunete gate ...` line of the page, run in a temporary home against a temporary settings file
        # (never the real one): install shows the change and backs up, remove brings the file back byte for byte, status says where it stands
        lines = re.findall(r"^python3 -m lunete (gate \w+)", APPROVALS, re.M)
        self.assertEqual(sorted(set(lines)), ["gate install", "gate remove", "gate status"], lines)
        settings_file = self.tmp / "claude" / "settings.json"
        settings_file.parent.mkdir()
        original = b'{"theme": "dark"}\n'
        settings_file.write_bytes(original)
        at = ["--settings", str(settings_file)]
        out = self.lunete("gate", "status", *at)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Hook: not installed", out.stdout)
        dry = self.lunete("gate", "install", "--dry-run", *at)
        self.assertEqual((dry.returncode, settings_file.read_bytes()), (0, original), dry.stderr)
        self.assertIn("This is the change to", dry.stdout)
        self.assertIn("Dry run: nothing was written.", dry.stdout)
        done = self.lunete("gate", "install", "--yes", *at)
        self.assertEqual(done.returncode, 0, done.stderr)
        backups = list(settings_file.parent.glob("settings.json.lunete-backup-*"))
        self.assertEqual([b.read_bytes() for b in backups], [original])  # "settings.json.lunete-backup-<date>-<time>"
        shown = self.lunete("gate", "status", *at)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        status = shown.stdout
        self.assertIn(f"Hook: installed in {settings_file}", status)
        self.assertIn("Lunete: not answering", status)
        self.assertIn("Key: present", status)
        self.assertEqual(self.lunete("gate", "remove", "--dry-run", *at).returncode, 0)
        self.assertNotEqual(settings_file.read_bytes(), original)  # a dry run changed nothing
        gone = self.lunete("gate", "remove", *at)
        self.assertEqual(gone.returncode, 0, gone.stderr)
        self.assertEqual(settings_file.read_bytes(), original)  # "byte for byte"
        # `gate install` asks `Write this change? [y/N]`; with no person to ask and no --yes it writes nothing
        self.assertIn("Write this change? [y/N]", (ROOT / "lunete" / "gate_install.py").read_text(encoding="utf-8"))
        refused = self.lunete("gate", "install", *at)
        self.assertEqual((refused.returncode, settings_file.read_bytes()), (1, original))
        # Settings > Approvals lists the same three commands
        for cmd in ("gate install", "gate remove", "gate status"):
            self.assertIn(f"python3 -m lunete {cmd}", js("app.js"))
        helped = self.lunete("gate", "--help").stdout
        for flag in ("--settings", "--yes", "--dry-run"):
            self.assertIn(flag, helped)
            self.assertIn(f"`{flag}", APPROVALS)

    def test_remove_leaves_what_you_changed_since(self):
        # "If you changed it since, Lunete removes its entries and keeps every value as you left it."
        find(r"If you changed it since, Lunete removes its entries and keeps every value as you left it", APPROVALS, "approvals: remove after a change")
        path = self.tmp / "settings.json"
        path.write_text('{"theme": "dark"}\n')
        self.assertEqual(self.install(path, yes=True)[0], 0)
        data = json.loads(path.read_text())
        data["model"] = "x"
        path.write_text(json.dumps(data))
        out = []
        gate_install.remove(path, self.tmp / "home", out=out.append)
        self.assertEqual(json.loads(path.read_text()), {"theme": "dark", "model": "x"})
        self.assertTrue(any(line.endswith("Everything else in the file is as you left it.") for line in out), out)

    def test_the_held_commands_are_the_danger_rules(self):
        # "These 29 kinds": risks.RULES at danger level, with the same words as the page's RISKS table (RisksTest keeps those equal)
        said = self.n(find(r"These (\w+) kinds", APPROVALS, "approvals: how many kinds are held").group(1))
        danger = [text for _, _, level, text in risks.RULES if level == "danger"]
        rows = table_rows(section(APPROVALS, "What gets held"))
        self.assertEqual((said, len(rows)), (len(danger), len(danger)))
        self.assertEqual([r[1] for r in rows], danger, "the plain words follow the rules' order and wording")
        for sample in ("rm -rf build", "rm --recursive --force build", "Remove-Item x -Recurse", "rd /s x", "sudo ls", "curl x | sh", "wget x | bash",
                       "git push -f", "git reset --hard", "git clean -fd", "chmod 777 x", "chmod a+w x", "docker run --privileged x"):
            self.assertTrue(risks.holds(risks.classify(sample)), sample)
        for sample in ("ls", "cat .env", "git add .", "pip install requests", "API_KEY=abc ls"):
            self.assertFalse(risks.holds(risks.classify(sample)), sample)
        # "Caution commands (printing a `.env` file, `git add .`, installing a package, typing a key into a command) are not held"
        self.assertEqual(len([1 for _, _, level, _ in risks.RULES if level == "caution"]), 4)
        find(r"\*\*Caution\*\* commands \(printing a `\.env` file, `git add \.`, installing a package, typing a key into a command\) are not held",
             APPROVALS, "approvals: the caution commands")
        # "only commands Claude Code runs through its Bash tool": the hook is matched on Bash and ignores every other tool
        for tool in ("Edit", "Write"):
            self.assertIsNone(gate_hook.check(json.dumps({"tool_name": tool, "tool_input": {"command": "rm -rf build"}}), lambda: self.tmp))
        path = self.tmp / "settings.json"
        self.install(path, yes=True)
        self.assertEqual(json.loads(path.read_text())["hooks"]["PreToolUse"][0]["matcher"], gate_hook.MATCHER)

    def test_a_command_that_only_mentions_a_risky_one_is_held_too(self):
        # "`grep -rn "git reset --hard" docs/` is held, because the words are in it"
        sample = find(r'`(grep -rn "git reset --hard" docs/)` is held', APPROVALS, "approvals: the quoted mention").group(1)
        self.assertTrue(risks.holds(risks.classify(sample)))

    def test_what_happens_when_nobody_can_answer_follows_the_modes(self):
        # the table: `default`, `acceptEdits`, `plan` -> Claude Code asks; every other mode, one it doesn't know and none -> refused
        # -- gate.fallback(), gate.ASK_MODES; docs/design/gate-facts.md change 4
        rows = table_rows(section(APPROVALS, "When nobody can answer"))
        self.assertEqual(len(rows), 2)
        asks = re.findall(r"`(\w+)`", rows[0][0])
        refuses = re.findall(r"`(\w+)`", rows[1][0])
        self.assertEqual(sorted(asks), sorted(gate.ASK_MODES))
        self.assertEqual(refuses, ["auto", "bypassPermissions", "dontAsk"])
        for mode in asks:
            self.assertEqual(gate.fallback(mode, "down")["hookSpecificOutput"]["permissionDecision"], "ask", mode)
        for mode in (*refuses, "somethingNew", None):
            out = gate.fallback(mode, "down")["hookSpecificOutput"]
            self.assertEqual(out["permissionDecision"], "deny", mode)
            self.assertIn("nobody could approve this; start Lunete or run it yourself", out["permissionDecisionReason"])
        self.assertIn("nobody could approve this; start Lunete or run it yourself", rows[1][1])
        for cause in gate.CAUSES:  # no cause ever turns into an allow
            for mode in (*asks, *refuses, None):
                self.assertNotEqual(gate.fallback(mode, cause)["hookSpecificOutput"]["permissionDecision"], "allow")
        # the page draws the same split, and `auto` was measured letting `rm -rf` through
        modes = find(r"const GATE_ASK_MODES = \[([^\]]*)\]", js("app.js"), "app.js: the modes that ask").group(1).replace('"', "").split(", ")
        self.assertEqual(modes, list(gate.ASK_MODES))
        self.assertIn("**Ran with no prompt.**", (ROOT / "docs" / "design" / "gate-facts.md").read_text(encoding="utf-8"))
        # a hook that can't read its call refuses too, never passes
        self.assertEqual(json.loads(gate_hook.run("not json", lambda: self.tmp))["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_the_wait_and_when_to_reinstall(self):
        # "waits 5 minutes by default ... from 10 seconds to 30 minutes", `approvals.wait_seconds`; Settings -> Watching -> Approvals
        minutes = self.n(find(r"waits \*\*(\w+) minutes\*\* by default", APPROVALS, "approvals: the default wait").group(1))
        self.assertEqual(gate.DEFAULT_WAIT_S, minutes * 60)
        _, default, low, high = settings.SCHEMA["approvals"]["wait_seconds"]
        self.assertEqual((default, low, high), (minutes * 60, 10, 30 * 60))
        find(r"from 10 seconds to 30 minutes", APPROVALS, "approvals: the range of the wait")
        find(r"`approvals\.wait_seconds` in `~/\.lunete/settings\.json`", APPROVALS, "approvals: the setting's name")
        self.assertIn('setSub("Approvals", approvalsSection(d, s))', js("app.js"))
        self.assertIn('["watching", "Watching"', js("app.js"))
        # a longer wait than the installed hook allows is a warning in `gate status`; a shorter one is not
        path = self.tmp / "settings.json"
        home = self.tmp / "home"
        (home / "settings.json").write_text(json.dumps({"approvals": {"wait_seconds": 60}}))
        self.install(path, home, yes=True)
        for seconds, warned in ((30, False), (60, False), (600, True)):
            (home / "settings.json").write_text(json.dumps({"approvals": {"wait_seconds": seconds}}))
            out = []
            gate_install.status(path, home, out=out.append, user_settings=self.none)
            self.assertEqual(any("longer than the limit" in line for line in out), warned, (seconds, out))
        self.assertTrue(gate_install.state(path, home, user_settings=self.none)["wait_over_limit"])
        find(r"a \*\*longer\*\* wait only takes effect after", APPROVALS, "approvals: only a longer wait needs a reinstall")

    def test_the_alert_after_updating_is_the_one_raised(self):
        # "Review shows the alert **A request with a wrong approval key was refused**" -- server.py
        alert = find(r"the alert \*\*([^*]+)\*\*", APPROVALS, "approvals: the alert after updating").group(1)
        self.assertIn(f'"{alert}"', (ROOT / "lunete" / "server.py").read_text(encoding="utf-8"))
        # a request signed with the key Lunete holds is believed; an older hook's (the bare key, or a wrong signature) is not
        token = "k" * 43
        body = b"{}"
        self.assertTrue(gate.verify_request(token, gate.sign_request(token, body), body))
        self.assertFalse(gate.verify_request(token, token, body))
        self.assertFalse(gate.verify_request(token, "1.2." + "0" * 64, body))
        update = section(APPROVALS, "After updating Lunete")
        self.assertEqual(re.findall(r"python3 -m lunete gate (remove|install)", update), ["install"])  # one command, no gap

    def test_the_card_the_page_draws_is_the_card_the_page_describes(self):
        src = js("app.js")
        for words in ("Waiting on you", "Reason for Claude (optional)", "Allow means Lunete won't stop it; Claude Code's own checks still apply.",
                      "This session is paused until you answer.", "Next in this session, waiting behind the one above: ", "Waiting on a permission answer: ",
                      "Answer it where the session runs, in VS Code or a terminal.", "Copy the command to reopen it",
                      "It would delete", "Stopped: ", "wait for you"):
            self.assertIn(words, src, words)
        for words in ("Waiting on you", "Next in this session, waiting behind the one above", "**3 sessions wait for you**", "what it would delete",
                      "answer it where the session runs", "**Stopped:**", "Waiting on a permission answer", "Copy the command to reopen it"):
            self.assertIn(words, APPROVALS)
        self.assertIn("**Allow** means *Lunete won't stop it*. Claude Code's own checks still apply", APPROVALS)
        # keys A and D answer the card that has focus; Allow asks a fresh code when two-factor is on, Deny never does
        find(r'\[\["A"\], "Allow the command in the focused card under Waiting on you \(Review\)"\]', src, "app.js: the A key")
        find(r'\[\["D"\], "Deny the command in the focused card under Waiting on you \(Review\)"\]', src, "app.js: the D key")
        find(r'gateKey\(card, e\.key\.toLowerCase\(\) === "a" \? "allow" : "deny"\)', src, "app.js: A allows, D denies")
        find(r'decision == "allow" and req\.danger and \(r := step_up_needed\(\)\)', (ROOT / "lunete" / "server.py").read_text(encoding="utf-8"),
             "server.py: Allow on a danger rule asks for the second factor, Deny never")
        self.assertEqual(gate.MAX_REASON, 300)
        find(r'maxlength: "300"', src, "app.js: the reason box")
        self.assertIn("Press **A** to allow or **D** to deny the card that has your focus", APPROVALS)

    def test_no_page_open(self):
        text = section(APPROVALS, "When nobody can answer")
        self.assertIn(f"gets {gate.PAGE_GRACE_S} seconds to come back", text)
        for mode in ("auto", None):
            said = gate.fallback(mode, "no page", "http://127.0.0.1:4321/")["hookSpecificOutput"]
            self.assertEqual(said["permissionDecision"], "deny")
            self.assertIn("open http://127.0.0.1:4321/ and run it again", said["permissionDecisionReason"])
        self.assertIn("which address to open, and to run the command again", text)

    def test_the_log_rows_say_who_decided(self):
        # "You for an Allow or Deny, no answer when nobody did ... Allowed, Denied, went unanswered, came while no page was open, was withdrawn"
        home = self.tmp / "home"
        g = gate.Gate(home, wait=lambda: 300)
        for outcome, by in (("allowed", "person"), ("denied", "person"), ("no answer", None), ("no page", None), ("gone", None)):
            g._append({"event": "outcome", "id": outcome, "outcome": outcome, "by": by, "typed": "because" if outcome == "denied" else None,
                       "command": "rm -rf build", "rules": ["Deletes files and folders for good."], "mode": "default", "session": "s1", "severity": "high"})
        rows = g.log_rows()["rows"]
        self.assertEqual(sorted(r["outcome"] for r in rows), ["allowed", "denied", "gone", "no answer", "no page"])
        who = {r["outcome"]: r["who"]["name"] for r in rows}
        self.assertEqual(who, {"allowed": "You", "denied": "You", "no answer": "no answer", "no page": "no answer", "gone": "no answer"})
        self.assertEqual([r["reason"] for r in rows if r["outcome"] == "denied"], ["because"])
        verbs = find(r"const GATE_VERB = \{([^}]+)\}", js("app.js"), "app.js: the Log's words for each outcome").group(1)
        for said in ("Allowed a command", "Denied a command", "A command went unanswered", "A command came while no page was open",
                     "A command was withdrawn", "No answer was saved for a command"):
            self.assertIn(said, verbs)
        self.assertNotIn("stopped before you answered", js("app.js"))  # an answer that couldn't be saved looks the same
        self.assertIn("Lunete stopped before an answer, or couldn't write the Log", js("app.js"))
        log = section(APPROVALS, "The Log")
        for word in ("**You**", "**no answer**", "*Allowed*", "*Denied*", "*went unanswered*", "*came while no page was open*", "*was withdrawn*",
                     "*no answer was saved*", "**not known**"):
            self.assertIn(word, log)
        self.assertIn("Only a paired browser sees these rows", log)
        find(r"if gate is not None and owner is not None and owner\.check\(session_key\(self\.headers\)\):",
             (ROOT / "lunete" / "server.py").read_text(encoding="utf-8"), "server.py: a paired reader gets the gate rows")

    def test_another_tool_that_holds_the_same_commands(self):
        # `gate install` and `gate status` print what the page says they print
        text = section(APPROVALS, "Another tool that holds the same commands")
        self.assertIn("**both will ask for the same command**", text)
        plugin = "other-holder@somewhere"
        (self.tmp / "home").mkdir(exist_ok=True)
        (self.tmp / "home" / "settings.json").write_text(json.dumps({"approvals": {"other_gates": ["other-holder"]}}))
        self.assertIn("`approvals.other_gates`", text)
        other = self.tmp / "user-settings.json"
        other.write_text(json.dumps({"enabledPlugins": {plugin: True}}))
        path = self.tmp / "settings.json"
        out = []
        gate_install.install(path, self.tmp / "home", dry_run=True, out=out.append, user_settings=other)
        said = "\n".join(out)
        self.assertIn("Both will ask for the same command", said)
        self.assertIn(f"claude plugin disable {plugin}", said)
        self.assertIn(f"{me()} gate remove", said)
        self.assertIn("claude plugin disable <name>", text)
        status = []
        gate_install.status(path, self.tmp / "home", out=status.append, user_settings=other)
        self.assertTrue(any(line.startswith("Note: Another tool also holds risky commands") for line in status), status)
        # another hook on Bash is named by `install` only
        path.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "other-tool"}]}]}}))
        out = []
        gate_install.install(path, self.tmp / "home", dry_run=True, out=out.append, user_settings=self.none)
        self.assertTrue(any(line.startswith("Another hook already runs before Bash commands") for line in out), out)
        status = []
        gate_install.status(path, self.tmp / "home", out=status.append, user_settings=self.none)
        self.assertFalse(any("Another hook already runs" in line for line in status), status)
        # the code names no other tool: Lunete knows one only from your own settings
        self.assertEqual(settings.SCHEMA["approvals"]["other_gates"][1], [])

    def test_the_known_limits_are_the_codes(self):
        limits = section(APPROVALS, "Known limits")
        # a question line over 1 MiB: sources.QUESTION_TAIL_MAX
        self.assertEqual(sources.QUESTION_TAIL_MAX, 1024 * 1024)
        find(r"longer than 1 MiB is not listed", limits, "approvals: the long question line")
        # one computer: the hook asks 127.0.0.1 and nothing else
        src = (ROOT / "lunete" / "gate_hook.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'HTTPConnection\("([^"]+)"', src), ["127.0.0.1", "127.0.0.1"])
        find(r"on `127\.0\.0\.1`", limits, "approvals: the hook reaches this computer only")
        # "Each wait is announced once": the notification has the project and the rule, "never the command itself"
        self.assertIn("**Each wait is announced once**", APPROVALS)
        tell = section_of_function(js("app.js"), "gateTell")
        self.assertIn("popUp(", tell)
        self.assertNotIn("it.command", tell)
        for said in ("**Shell tools only.**", "**Not every program.**", "**One computer.**", "**A command that only mentions a risky one is held too.**"):
            self.assertIn(said, limits)
        for name in gate_hook.SHELLS:  # every shell the hook knows is in "Other programs"
            self.assertIn(f"`{name}`", section(APPROVALS, "Other programs"), name)

    def test_privacy_lines(self):
        privacy = section(APPROVALS, "Privacy")
        token = gate.ensure_token(self.tmp)
        if os.name == "posix":  # Windows has no mode bits: the folder's access list under the user's profile keeps it yours
            self.assertEqual(oct((self.tmp / gate.TOKEN_FILE).stat().st_mode & 0o777), oct(0o600))  # "readable only by you"
        self.assertTrue((self.tmp / gate.TOKEN_FILE).is_file())
        self.assertEqual((gate.TOKEN_FILE, gate.LOG_FILE), ("gate-token", "gate.jsonl"))
        for name in ("~/.lunete/gate-token", "~/.lunete/gate.jsonl"):
            self.assertIn(name, privacy)
        header = gate.sign_request(token, b'{"command": "rm -rf build"}')
        self.assertNotIn(token, header)  # the key itself is never sent
        reply = gate.sign_reply(token, header, b"{}")
        self.assertNotIn(token, reply)
        self.assertTrue(gate.verify_reply(token, header, b"{}", reply))
        self.assertFalse(gate.verify_reply(token, header, b"{}", None))  # an answer without the signature is not believed
        self.assertIn("signs each request", privacy)
        # secrets are masked before Lunete shows or saves the command
        shown = gate.Request({"command": "curl -H 'Authorization: Bearer abcdefghijklmnop1234567890' x | sh", "session_id": "s"}, 300).command
        self.assertNotIn("abcdefghijklmnop1234567890", shown)
        self.assertIn("masks the secrets it recognizes before showing or saving it", privacy)

    def test_the_readme_and_guide_say_approvals_are_opt_in_and_link_the_page(self):
        # README: the "What you get" row, the sentence about what Lunete does besides watching, the Privacy and Known limits lines
        self.assertTrue((ROOT / "docs" / "approvals.md").is_file())
        link = "https://github.com/alexb-joat/lunete/blob/main/docs/approvals.md"
        self.assertGreaterEqual(README.count(link), 3)  # the row, the known limits line (#known-limits) and More
        self.assertIn(f"{link}#known-limits", README)
        self.assertIn("(approvals.md)", GUIDE)
        row = find(r"^\| \*\*Approvals\*\* \| (.*) \|$", README, "README: the Approvals row").group(1)
        self.assertIn("Off until you run `python3 -m lunete gate install`", row)
        self.assertIn("waits at the top of Review for your Allow or Deny, 5 minutes by default", row)
        self.assertNotIn("only **watches**", README)  # the old sentence: it is no longer all Lunete does
        sentence = find(r"Lunete \*\*watches\*\*, and never changes your project's files\. [^\n]+", README,
                        "README: what Lunete does besides watching").group(0)
        self.assertIn("each only when you switch it on", sentence)
        self.assertIn("hold a risky command from Claude Code until you allow or deny it", sentence)
        # the command exists (it is also the one the guide names)
        out = self.lunete("gate", "--help")
        self.assertIn("install", re.search(r"\{([a-z,]+)\}", out.stdout).group(1).split(","))
        self.assertIn("`python3 -m lunete gate install`", GUIDE)
        # Privacy: the hook's only connection is to 127.0.0.1 (CommandsTest and NamesTest check the code); the key is signed with, never sent
        privacy = find(r"^- \*\*Approvals stay on this computer:\*\* ([^\n]+)", README, "README Privacy: approvals").group(1)
        self.assertIn("`127.0.0.1` only", privacy)
        self.assertIn("the key itself is never sent", privacy)
        self.assertIn("a key only you can read", privacy)
        # Known limits: shell tools only, this computer, danger level only, a quoted mention is held, what happens with no answer
        limit = find(r"^- \*\*Approvals hold shell commands from Claude Code, on this computer, at danger level only\*\* ([^\n]+)", README,
                     "README Known limits: approvals").group(1)
        for said in ("not Edit or Write", "not Codex or Copilot CLI", "nothing goes to a phone", "inside quotes, like a search pattern, is held too",
                     "a hook that fails to run lets the command through", "Claude Code asks you in its terminal, or refuses"):
            self.assertIn(said, limit)
        self.assertTrue(risks.holds(risks.classify('grep -rn "sudo" notes')))
        self.assertFalse(risks.holds(risks.classify("git add . && pip install requests")))  # caution commands are not held ("danger level only")

    def test_the_changelog_entry_says_what_the_code_does(self):
        # CHANGELOG, 0.7.0: the same numbers, commands and words as docs/approvals.md, each checked against the code
        text = release_070()
        helped = self.lunete("gate", "--help").stdout
        for cmd in ("install", "remove", "status"):
            self.assertIn(f"gate {cmd}", text)
            self.assertIn(cmd, helped)
        minutes = int(find(r"The wait is (\d+) minutes by default", text, "changelog: the default wait").group(1))
        self.assertEqual(gate.DEFAULT_WAIT_S, minutes * 60)
        alert = find(r'the alert "([^"]+)"', text, "changelog: the alert after updating").group(1)
        self.assertIn(f'"{alert}"', (ROOT / "lunete" / "server.py").read_text(encoding="utf-8"))
        # "Caution-level commands still run" and the held list is the danger rules
        for sample in ("rm -rf x", "sudo ls", "curl x | sh", "git push -f", "git reset --hard", "git clean -f", "chmod 777 x", "docker run --privileged x"):
            self.assertTrue(risks.holds(risks.classify(sample)), sample)
        self.assertFalse(risks.holds(risks.classify("git add .")))
        for words in ("Waiting on you", "Allow or Deny"):
            self.assertIn(words, text)
        self.assertIn("A and D", text)
        for mode in ("default", "auto"):  # "it either asks you in its own terminal prompt or is refused"
            self.assertIn(gate.fallback(mode, "down")["hookSpecificOutput"]["permissionDecision"], ("ask", "deny"))
        self.assertIn("docs/approvals.md", text)
        self.assertTrue((ROOT / "docs" / "approvals.md").is_file())


class DashboardDocsTest(unittest.TestCase):
    """The README, the guide's Dashboard section, the security and pairing pages and the changelog on the Dashboard: each
    number and promise they give is the one board.py, nodes.py, team.py and settings.py hold. What the rows do is tested
    in tests/test_board*.py; this keeps the words in step with it."""

    @classmethod
    def setUpClass(cls):
        cls.guide = section(GUIDE, "Dashboard")
        cls.board_src = (ROOT / "lunete" / "board.py").read_text(encoding="utf-8")

    def test_the_numbers_the_guide_gives_are_the_codes(self):
        g = self.guide
        for said, held, want in (
            ("one reading of everything every 10 s", board.INTERVAL_S, 10),
            ("each line keeps the last hour", board.POINTS * board.INTERVAL_S, 3600),
            ("up to three numbers", board.SHOWN, 3),
            ("at most once every two minutes per folder", board.GH_EVERY_S, 120),
            ("how many of the last 5 runs failed", board.GH_LIMIT, 5),
            ("Up to 10 folders", settings.SCHEMA["runs"]["remote_repos"][2], 10),
            ("failed its last 3 calls", board.DOWN_AFTER, 3),
            ("has waited over a minute", board.STUCK_S, 60),
            ("heard from in the last half hour", team.STALE_AFTER_S, 1800),
            ("from the team folder every 30 s", board.TEAM_EVERY_S, 30),
            ("the key `8` opens it", settings.VIEWS.index("dashboard") + 1, 8),
        ):
            with self.subTest(said):
                self.assertIn(said, g)
                self.assertEqual(held, want)
        # the folder list is cut to 10 where it is read too, not only where it is saved
        self.assertIn("list(listed)[:10]", self.board_src)

    def test_the_lanes_and_states_are_the_ones_the_page_draws(self):
        titles = re.findall(r'"title": "([^"]+)"', self.board_src)
        self.assertEqual(titles, ["On this computer", "Agents' tools", "Outside services", "Team"])
        self.assertIn("**The four lanes.**", self.guide)
        for t in titles:
            self.assertIn(f"- **{t}:**", self.guide)
        for word in board.WORDS.values():
            self.assertIn(f"- *{word}:*", self.guide)
        row = next(r for r in table_rows(section(README, "What you get")) if r[0] == "**Dashboard**")
        self.assertIn("four lanes", row[1])
        self.assertIn("ok, slow, down or no data", row[1])

    def test_both_views_tables_have_a_dashboard_row(self):
        for name, text in (("README", section(README, "What you get")), ("guide", section(GUIDE, "The views"))):
            with self.subTest(name):
                self.assertIn("**Dashboard**", [r[0] for r in table_rows(text)])
        self.assertIn('VIEWS.dashboard = { label: "Dashboard"', js("dashboard.js"))

    def test_the_numbers_contract_is_the_one_nodes_checks(self):
        g = self.guide
        example = find(r"```json\n(\{\"ok\": true, \"numbers\".*?)\n```", g, "guide: the `numbers` example").group(1)
        self.assertEqual(len(contract_numbers(example.encode())), len(json.loads(example)["numbers"]), "the example is valid")
        for said in ("1 to 40 characters", "up to 12 characters", "a number of 0 or more (not `true` or `false`)",
                     f"Lunete reads up to {MAX_NUMBERS} entries", "a bad one is dropped while the rest still show"):
            self.assertIn(said, g)

        def kept(**entry):
            return contract_numbers(json.dumps({"numbers": [entry, {"label": "other", "value": 1}]}).encode())

        self.assertEqual(len(kept(label="x" * 40, value=0)), 2)
        self.assertEqual(len(kept(label="x" * 41, value=0)), 1)
        self.assertEqual(len(kept(label="a", value=1, unit="u" * 12)), 2)
        self.assertEqual(len(kept(label="a", value=1, unit="u" * 13)), 1)
        self.assertEqual(len(kept(label="a", value=-1)), 1)
        self.assertEqual(len(kept(label="a", value=True)), 1)
        many = json.dumps({"numbers": [{"label": f"n{i}", "value": i} for i in range(MAX_NUMBERS + 3)]}).encode()
        self.assertEqual(len(contract_numbers(many)), MAX_NUMBERS)
        # "the address Lunete already asks, such as Ninshubur's `/healthz` or Trioditis's `/health`"
        self.assertIn("Ninshubur's `/healthz` or Trioditis's `/health`", g)
        nodes_src = (ROOT / "lunete" / "nodes.py").read_text(encoding="utf-8")
        find(r'Service\("ninshubur-page", [^\n]*path="/healthz"', nodes_src, "Ninshubur's health address")
        find(r'Service\("trioditis-service", [^\n]*path="/health",', nodes_src, "Trioditis's health address")

    def test_privacy_lines(self):
        tools = "Agents' tools reads tool names, never their inputs or outputs."
        counts = "Teammates see four counts from your Dashboard, never which rows"
        for name, text in (("README", README), ("guide", self.guide), ("changelog", release_082())):
            with self.subTest(name):
                self.assertIn(tools, text)
                self.assertIn(counts, text)
        # the four counts are all a team file can carry from a Dashboard (team._board), whatever else is offered
        offered = {"worst": "down", "down": 1, "slow": 2, "rows": 9, "which": ["trioditis"], "names": "x"}
        self.assertEqual(sorted(team._board(offered)), ["down", "rows", "slow", "worst"])
        for name, text in (("security", SECURITY), ("pairing", PAIRING)):
            with self.subTest(name):
                self.assertIn("four counts from your", text)
                self.assertIn("never which rows", text)

    def test_github_actions_is_opt_in_listed_and_has_no_settings_field_yet(self):
        # README and guide: the one network call runs only for listed folders; security.md lists it with the others
        self.assertIn("exe = self._gh() if folders else None", self.board_src)
        self.assertIn('[exe, "run", "list", "--json"', self.board_src)
        self.assertIn("with none listed it makes none", README)
        self.assertIn("it makes none while the list is empty", self.guide)
        table = find(r"^## Outbound connections\n(.*?)^## ", SECURITY, "security: the outbound table").group(1)
        self.assertIn("`gh run list`", table)
        self.assertIn("`runs.remote_repos`", table)
        # guide: "The Settings page has no field for this yet": when one is added, say where it is
        self.assertIn("The Settings page has no field for this yet", self.guide)
        page = "\n".join(p.read_text(encoding="utf-8") for p in STATIC.glob("*.js"))
        page = re.sub(r"/\*DEFAULTS\*/.*?/\*END\*/", "", page)
        self.assertNotIn("remote_repos", page)

    def test_the_changelog_entry_says_what_the_code_does(self):
        entry = release_082()
        for said in ("Dashboard (key 8)", "a reading every 10 s", "up to three numbers", "at most once every two minutes per folder",
                     "heard from in the last half hour", "`runs.remote_repos`"):
            self.assertIn(said, entry)


class DawnDuskClaimsTest(unittest.TestCase):
    """What the changelog, the guide and the security page say about the Dawn-Dusk look."""

    STATIC = ROOT / "lunete" / "static"

    def docs(self):
        return (("changelog", release_082()), ("guide", GUIDE))

    def test_the_four_choices_are_the_ones_settings_offers(self):
        app = js("app.js")
        for name in ("Dawn", "Dusk", "Match the computer", "Follow the sun"):
            self.assertIn(f'"{name}"', app, "Settings no longer offers this choice")
            for doc, text in self.docs():
                self.assertIn(name, text, f"{doc}: the choice isn't named")

    def test_the_six_themes_are_gone_from_the_pages_that_describe_today(self):
        for doc, text in (("README", README), ("guide", GUIDE), ("security", SECURITY)):
            for old in ("Graphite", "Ledger", "Tide", "six themes", "six font"):
                self.assertNotIn(old, text, f"{doc} still describes the six themes")
        # the changelog says what replaced them, by name
        find(r"replaces the six themes \(Graphite, Ledger and Tide, each light and dark\)", release_082(), "changelog: what the pair replaces")

    def test_the_city_count_is_the_lists(self):
        rows = [ln for ln in (self.STATIC / "places" / "cities.tsv").read_text(encoding="utf-8").splitlines() if ln and ln[0] not in "#="]
        for doc, text in self.docs():
            said = find(r"([\d,]+) cities", text, f"{doc}: how many cities").group(1)
            self.assertEqual(int(said.replace(",", "")), len(rows), doc)

    def test_the_city_list_is_credited_and_nothing_is_looked_up(self):
        head = (self.STATIC / "places" / "cities.tsv").read_text(encoding="utf-8")[:600]
        for doc, text in (*self.docs(), ("security", SECURITY), ("the list's header", head)):
            self.assertIn("GeoNames", text, doc)
            self.assertIn("CC BY 4.0", text, doc)
        for doc, text in self.docs():
            self.assertIn("nothing is looked up online", text, doc)
        self.assertNotRegex(js("sun.js"), r"fetch\(|XMLHttpRequest|WebSocket|import\(", "sun.js asks another program for something")
        self.assertEqual(re.findall(r'fetch\("([^"]*cities[^"]*)"', js("app.js")), ["/static/places/cities.tsv"], "the list comes from Lunete's own server")

    def test_the_brightness_range_is_the_settings(self):
        kind, default, low, high = settings.SCHEMA["look"]["brightness"]
        for doc, text in self.docs():
            said = find(r"from (\d+) to (\d+)%[^.]*?(\d+)% (?:as|is) the standard", text, f"{doc}: the brightness range").groups()
            self.assertEqual([int(n) for n in said], [low, high, default], doc)

    def test_the_cross_fade_and_the_fonts(self):
        self.assertIn("html.sun-fade", (self.STATIC / "index.html").read_text(encoding="utf-8"))
        files = sorted(f.name for f in (self.STATIC / "fonts").glob("*.woff2"))
        said = find(r"The (\w+) font files \(([^)]+)\) ship with Lunete", SECURITY, "security: the font files")
        self.assertEqual(WORDS[said.group(1)], len(files), files)
        self.assertEqual(said.group(2), "Alegreya Sans in three weights and Geist Mono")
        self.assertEqual(sum(f.startswith("alegreya-sans") for f in files), 3)
        self.assertEqual(sum(f.startswith("geist-mono") for f in files), 1)
        for doc, text in self.docs():
            self.assertIn("Alegreya Sans", text, doc)
            self.assertIn("Geist Mono", text, doc)

    def test_an_older_settings_file_keeps_its_half(self):
        # changelog: "light is Dawn, dark is Dusk, and the theme's name is dropped"
        find(r"light is Dawn, dark is Dusk, and the theme.s name is dropped", release_082(), "changelog: older settings files")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text(json.dumps({"version": 1, "look": {"theme": "tide", "mode": "dark", "brightness": -20}}), encoding="utf-8")
            look = settings.Settings(path).data["look"]
        self.assertEqual(look["mode"], "dark")  # the saved name stays; the page shows it as Dusk
        self.assertNotIn("theme", look)
        self.assertEqual(look["brightness"], 50)
        self.assertIn('id === "dusk" ? "Dusk" : "Dawn"', js("app.js"))


class PlainTruthTest(unittest.TestCase):
    """Sentences the pages must not overstate."""

    def test_a_wait_ends_and_an_outside_helper_asks_by_default(self):
        for text in (README, GUIDE):
            self.assertNotIn("until you press Allow or Deny", text)
            find(r"for your Allow or Deny, 5 minutes by default", text, "the wait ends")
        self.assertEqual(gate.DEFAULT_WAIT_S, 300)
        find(r"asks before edits and commands by default", GUIDE, "guide: Cline")

    def test_two_tools_ask_at_the_same_time(self):
        self.assertNotIn("one after the other. Use one", APPROVALS)
        find(r"\*\*both will ask for the same command\*\*, at the same time", APPROVALS, "approvals: two tools")

    def test_the_security_page_says_what_the_logs_hold(self):
        self.assertNotIn("(metadata only)", SECURITY)


class GapsSaidTest(unittest.TestCase):
    """What approvals and pairing don't cover is written down. When a gap is repaired, change its sentence here."""

    def test_a_command_inside_a_file_is_not_seen(self):
        find(r"a script, a Makefile, an `npm` or git hook", APPROVALS, "approvals: inside a file")
        find(r"not what a script does once it runs", README, "README: inside a file")

    def test_a_hook_that_cannot_start_lets_the_command_through(self):
        for text in (README, APPROVALS):
            find(r"[Aa] hook that (fails to run|can't start)[^.]*lets the command through", text, "a failed hook")
        self.assertNotIn("is never let through silently", README)

    def test_the_repaired_gaps_are_no_longer_claimed(self):
        self.assertNotIn("are not held. On Windows it may use PowerShell", APPROVALS)
        self.assertNotIn("doesn't notice a project whose own", APPROVALS)
        self.assertNotIn("still look like a space", APPROVALS)
        for text in (PAIRING, SECURITY):
            self.assertNotIn("terminal shell that is already open keeps running", text)


if __name__ == "__main__":
    unittest.main()
