"""The numbers, names and commands the README, the guide, the pairing and security pages and the changelog state,
pinned to the code.

If a doc says "5,000 files" or "six steps" and the code changes, this fails with the claim's own words. Where a number
lives in JavaScript, one regex reads it from the source; if the pattern stops matching, the test says which claim it
was looking for. Standard library only."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from lunete import ENV_NAMES, auth, autostart, cost_alerts, personal, poller, server, settings, sources, sync, terminal, usage

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
GUIDE = (ROOT / "docs" / "guide.md").read_text(encoding="utf-8")
CHANGELOG = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
PAIRING = (ROOT / "docs" / "pairing-and-sync.md").read_text(encoding="utf-8")
SECURITY = (ROOT / "docs" / "security.md").read_text(encoding="utf-8")
POLICY = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
CONTRIBUTING = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
STATIC = ROOT / "lunete" / "static"
WORDS = {"a": 1, "one": 1, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10, "fourteen": 14}


def entry_050():
    """The 0.5.0 section of the changelog."""
    m = re.search(r"^## 0\.5\.0 .*?(?=^## )", CHANGELOG, re.M | re.S)
    assert m, "CHANGELOG.md has no 0.5.0 section"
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
        # CHANGELOG: "six steps" -- lunete/static/tour.js, the TOUR list
        said = WORDS[find(r"\b(four|five|six) steps", entry_050(), "changelog: a tour of N steps").group(1)]
        block = find(r"^const TOUR = \[\n(.*?)^\];", js("tour.js"), "the TOUR list in tour.js").group(1)
        self.assertEqual(len(re.findall(r"^  \{ ", block, re.M)), said)

    def test_settings_has_the_five_sections_the_changelog_names(self):
        # CHANGELOG: "five sections: Appearance, Watching, Pairing, Sync and This computer" -- app.js openSettings()
        said = find(r"Settings has (\w+) sections instead of \w+: ([^.]+)\.", entry_050(), "changelog: the Settings sections").groups()
        block = find(r"^  const sections = \[\n(.*?)^  \];", js("app.js"), "the sections list in openSettings()").group(1)
        names = re.findall(r'\["\w+", "([^"]+)"', block)
        self.assertEqual(len(names), WORDS[said[0]])
        self.assertEqual(names, [n.strip() for n in re.split(r",| and ", said[1]) if n.strip()])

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
        self.assertTrue(re.search(r'ThreadingHTTPServer\(\("127\.0\.0\.1", port\)', (ROOT / "lunete" / "server.py").read_text(encoding="utf-8")),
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
        for doc, text in (("guide", GUIDE), ("pairing", PAIRING), ("security", SECURITY), ("SECURITY.md", POLICY)):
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
        # "Machine-specific settings (the Trioditis log path, root in the terminal, the first-start flag) stay local" -- sync.py MACHINE_ONLY
        said = find(r"Machine-specific settings \(([^)]+)\) stay local", PAIRING, "sync: the settings that stay local").group(1).split(", ")
        self.assertEqual(len(said), len(sync.MACHINE_ONLY))
        self.assertEqual(set(sync.MACHINE_ONLY), {("sources", "trioditis_log"), ("features", "terminal_root"), ("setup_done",)})
        # "Pairing, passwords, second-factor secrets, sessions, alerts, activity and Study sessions ... never travel":
        # the copy holds the settings, when each computer last synced, and what an older version put there (carried unread),
        # nothing else -- sync.py Syncer
        src = (ROOT / "lunete" / "sync.py").read_text(encoding="utf-8")
        payload = find(r'return \{\*\*\(self\.cfg\.get\("carried"\) or \{\}\), "settings": _strip\(self\.settings\.data\), "devices": devices\}',
                       src, "sync: what the copy holds")
        self.assertTrue(find(r'devices\[self\.cfg\["device"\]\] = \{"updated": now\}', src, "sync: a computer's entry"))
        self.assertTrue(payload)

    def test_the_files_the_docs_name_are_the_files_the_code_uses(self):
        # every ~/.lunete/NAME in the guide, pairing, security pages and SECURITY.md is a name the code reads or writes
        code = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "lunete").glob("*.py"))
        named = set()
        for text in (GUIDE, PAIRING, SECURITY, POLICY):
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
        # "six fixed themes, three families each in light and dark" -- app.js THEME_FAMILIES, index.html's theme blocks
        themes, families = map(self.n, find(r"(\w+) fixed themes, (\w+) families each in light and dark", GUIDE, "guide: N themes").groups())
        fams = re.findall(r'(\w+): "', find(r"^const THEME_FAMILIES = \{([^}\n]*)\};", js("app.js"), "THEME_FAMILIES in app.js").group(1))
        self.assertEqual((len(fams), 2 * len(fams)), (families, themes))
        page = (ROOT / "lunete" / "static" / "index.html").read_text(encoding="utf-8")
        blocks = re.findall(r'^(?::root:not\(\[data-theme\]\), )?\[data-theme="([a-z]+-(?:light|dark))"\] \{', page, re.M)  # not the higher-contrast lines
        self.assertEqual(sorted(blocks), sorted(f"{f}-{m}" for f in fams for m in ("light", "dark")), "one CSS block per theme")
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
        find(r'ThreadingHTTPServer\(\("127\.0\.0\.1", port\)', src, "security: it binds 127.0.0.1 only")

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
        # "Git runs with hooks and fsmonitor switched off" -- sources.py GitWatcher SAFE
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


if __name__ == "__main__":
    unittest.main()
