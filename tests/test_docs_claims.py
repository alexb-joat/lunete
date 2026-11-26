"""The numbers, names and commands the README, the guide and the changelog state, pinned to the code.

If a doc says "5,000 files" or "six steps" and the code changes, this fails with the claim's own words. Where a number
lives in JavaScript, one regex reads it from the source; if the pattern stops matching, the test says which claim it
was looking for. Standard library only."""
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from lunete import ENV_NAMES, autostart, personal, sources, study

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
GUIDE = (ROOT / "docs" / "guide.md").read_text(encoding="utf-8")
CHANGELOG = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
STATIC = ROOT / "lunete" / "static"
WORDS = {"four": 4, "five": 5, "six": 6}


def entry_050():
    """The 0.5.0 section of the changelog."""
    m = re.search(r"^## 0\.5\.0 .*?(?=^## )", CHANGELOG, re.M | re.S)
    assert m, "CHANGELOG.md has no 0.5.0 section"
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

    def test_games_and_their_levels(self):
        # CHANGELOG: "Approve or deny (6 levels), Save point rescue (8), Treasure hunt (6) and Token budget (5)" -- learn.js GAMES.*
        said = find(r"Approve or deny \((\d+) levels\), Save point rescue \((\d+)\), Treasure hunt \((\d+)\) and Token budget \((\d+)\)",
                    entry_050(), "changelog: the four games and their levels").groups()
        src = js("learn.js")
        counts = []
        for game in ("approve", "rescue", "hunt", "budget"):
            body = find(r"^GAMES\." + game + r" = \{ levels: \[\n(.*?)^\]", src, f"the levels of the {game} game in learn.js").group(1)
            counts.append(len(re.findall(r"^  \{ title: ", body, re.M)))
        self.assertEqual(counts, [int(n) for n in said])
        self.assertIn("Four games", entry_050())
        self.assertIn("Four short games", README)

    def test_a_cleared_level_pays_25_xp(self):
        # README/guide/changelog: "25 XP" -- learn.js GAME_XP
        xp = int(find(r"^const GAME_XP = (\d+);", js("learn.js"), "GAME_XP in learn.js").group(1))
        for name, text in (("guide", GUIDE), ("changelog", entry_050())):
            self.assertIn(f"{xp} XP", text, f"the {name} should say a cleared level is worth {xp} XP")

    def test_settings_has_the_five_sections_the_changelog_names(self):
        # CHANGELOG: "five sections: Appearance, Watching, Pairing, Sync and This computer" -- app.js openSettings()
        said = find(r"Settings has (\w+) sections instead of \w+: ([^.]+)\.", entry_050(), "changelog: the Settings sections").groups()
        block = find(r"^  const sections = \[\n(.*?)^  \];", js("app.js"), "the sections list in openSettings()").group(1)
        names = re.findall(r'\["\w+", "([^"]+)"', block)
        self.assertEqual(len(names), WORDS[said[0]])
        self.assertEqual(names, [n.strip() for n in re.split(r",| and ", said[1]) if n.strip()])

    def test_study_shows_eight_weeks(self):
        # GUIDE: "the last eight weeks as small bars" -- lunete/study.py WEEKS_SHOWN
        find(r"the last eight weeks", GUIDE, "guide: the last eight weeks")
        self.assertEqual(study.WEEKS_SHOWN, 8)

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

    def test_autostart_keeps_the_0_4_names(self):
        # CHANGELOG: hlidskjalv.service, io.github.hlidskjalv.watch, the Hlidskjalv scheduled task -- lunete/autostart.py
        line = find(r"the login item Autostart installed \(([^)]+)\)", entry_050(), "changelog: the names the login item keeps").group(1)
        self.assertEqual(re.findall(r"`([^`]+)`", line), [autostart.UNIT, autostart.LABEL, autostart.TASK])

    def test_the_study_store_is_where_the_docs_say(self):
        # README/guide/changelog: ~/.lunete/graph/personal.db -- lunete/personal.py FILE
        path = "~/.lunete/" + personal.FILE.as_posix()
        for name, text in (("guide", GUIDE), ("changelog", entry_050())):
            self.assertIn(path, text, name)

    def test_worktree_sessions_are_read_where_the_docs_say(self):
        # README Known limits, guide and the Unreleased changelog entry: the folder's worktrees under `.claude/worktrees/`
        root = Path(tempfile.mkdtemp()).resolve()
        claimed = "`" + sources.ClaudeCodeWatcher(root).worktrees_dir.relative_to(root).as_posix() + "/`"
        unreleased = find(r"^## Unreleased\n.*?(?=^## )", CHANGELOG, "the Unreleased changelog entry").group(0)
        for name, text in (("README", README), ("guide", GUIDE), ("changelog", unreleased)):
            self.assertIn(claimed, text, name)
        self.assertIn("worktree kit-picker", GUIDE)  # the label the guide quotes is the one the page draws
        find(r'"worktree " \+ short', js("app.js"), "steps are labeled 'worktree <name>'")

    def test_csv_columns(self):
        # GUIDE: "its day, line, minutes, score, piece, note and link" -- lunete/study.py csv_text
        said = find(r"every session with its ([^.]+)\.", GUIDE, "guide: what the CSV holds").group(1)
        with tempfile.TemporaryDirectory() as tmp:
            store = personal.open_store(Path(tmp))
            try:
                header = study.csv_text(store).splitlines()[0].split(",")
            finally:
                store.close()
        self.assertEqual(header, [w for w in re.split(r", | and ", said) if w])

    def test_only_the_sync_and_sign_in_code_reach_out(self):
        # README Privacy: "makes no outbound connection unless you set one up" -- the only network calls in lunete/ are sync.py and sso.py
        # (opt-in), one loopback probe in __main__.py (`lunete pair` asks the running Lunete, on 127.0.0.1) and the Nodes page's
        # reads of local services in nodes.py (127.0.0.1 and localhost only: real_http_get refuses any other address).
        reach = re.compile(r"\burlopen\(|http\.client\.HTTPS?Connection|create_connection\(|\bsocket\.connect\(")
        callers = {p.name for p in (ROOT / "lunete").glob("*.py") if reach.search(p.read_text(encoding="utf-8"))}
        self.assertEqual(callers, {"__main__.py", "nodes.py", "sso.py", "sync.py"}, "a new module makes network calls: check the README's privacy claim")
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
        # CHANGELOG/guide: study add-line|log|list|target, graph check|rebuild, pair
        for sub, names in (("study", ("add-line", "log", "list", "target")), ("graph", ("check", "rebuild")), ("pair", ())):
            out = self.lunete(sub, "--help")
            self.assertEqual(out.returncode, 0, out.stderr)
            for name in names:
                self.assertIn(name, out.stdout, f"`lunete {sub} --help` does not list {name}")
        top = self.lunete("--help").stdout
        for name in ("pair", "graph", "study", "autostart"):
            self.assertIn(name, top)
        self.assertIn("--dry-run", self.lunete("study", "add-line", "--help").stdout)

    def test_the_guides_command_line_examples_run_as_written(self):
        block = find(r"From the command line:\n\n```bash\n(.*?)```", GUIDE, "guide: the command-line examples").group(1)
        commands = [shlex.split(line) for line in block.splitlines() if line.strip()]
        self.assertGreaterEqual(len(commands), 5)
        for argv in commands:
            self.assertEqual(argv[:3], ["python3", "-m", "lunete"], argv)
            out = self.lunete(*argv[3:])
            self.assertEqual(out.returncode, 0, f"{' '.join(argv)}\n{out.stdout}{out.stderr}")
        listing = self.lunete("study", "list").stdout
        self.assertIn("Spanish: 25 of 360 min", listing)  # logged 25m, then the target changed to 6h
        self.assertIn("Statistics course", listing)


if __name__ == "__main__":
    unittest.main()
