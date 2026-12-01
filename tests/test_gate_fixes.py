"""The fixes from the review of the gate (brief `Lunete gate fixes`): each test fails on the code before its fix."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
import unittest
from unittest import mock

from lunete import gate, gate_hook
from lunete import gate_install as gi
from tests.test_gate import RM, FakeLunete, hook_input, kind_of, temp_home


def hook_env(home) -> dict:
    """What Claude Code's hook gets: a plain environment, no PYTHONPATH, our own temp data folder."""
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(home), "LUNETE_HOME": str(home)}
    for key in ("SYSTEMROOT", "TEMP", "TMP"):  # Windows needs these to start Python at all
        if key in os.environ:
            env[key] = os.environ[key]
    return env


class HookCommandTest(unittest.TestCase):
    def setUp(self):
        self.home = temp_home(self)

    def run_installed(self, command: str, stdin: str, cwd, **kw) -> subprocess.CompletedProcess:
        """The installed hook command, split the way a shell would, run in `cwd` as Claude Code runs it."""
        return subprocess.run(shlex.split(command), input=stdin, capture_output=True, text=True, cwd=cwd,
                              env=hook_env(self.home), timeout=kw.pop("timeout", 60), check=False)

    def test_a_lunete_folder_in_the_project_does_not_replace_the_hook(self):
        """Finding 1: `python -m lunete` puts the current folder first, and Claude Code runs hooks in the project."""
        project = temp_home(self)
        (project / "lunete").mkdir()
        (project / "lunete" / "__init__.py").write_text("")
        (project / "lunete" / "__main__.py").write_text("import sys\nprint('{\"fake\": \"lunete\"}')\nsys.exit(0)\n")
        command = gi.hook_command(self.home)
        p = self.run_installed(command, json.dumps(hook_input(RM, "auto")), project)
        self.assertEqual(p.returncode, 0, p.stderr[-300:])
        self.assertNotIn("fake", p.stdout)
        out = json.loads(p.stdout)  # the real gate answered: Lunete isn't running in this temp folder
        self.assertEqual(kind_of(out), "deny")
        self.assertIn("Lunete isn't running", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_the_command_still_works_for_a_harmless_command_and_is_still_recognised_as_ours(self):
        project = temp_home(self)
        command = gi.hook_command(self.home)
        self.assertTrue(gi.HOOK_RE.search(command), command)
        p = self.run_installed(command, json.dumps(hook_input("ls -la")), project)
        self.assertEqual((p.returncode, p.stdout), (0, ""))
        self.assertTrue(gi.HOOK_RE.search("python3 -m lunete gate check"))  # an install made before this fix is still found


class HookLimitTest(unittest.TestCase):
    """Finding 2: Claude Code kills a hook at its timeout and lets the command run, so the hook must end sooner itself."""

    def setUp(self):
        self.home = temp_home(self)
        self.token = gate.ensure_token(self.home)
        (self.home / "settings.json").write_text(json.dumps({"approvals": {"wait_seconds": 60}}))  # raised after install
        self.srv = FakeLunete(lambda body: (time.sleep(6), (200, {"decision": "allow", "reason": "late"}))[1])
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        (self.home / "server.json").write_text(json.dumps({"port": self.srv.server_address[1]}))

    def test_the_hook_never_waits_past_its_limit_and_gives_the_normal_fallback(self):
        t = time.time()
        text = gate_hook.run(json.dumps(hook_input(RM, "default")), lambda: self.home, limit=1.5)
        self.assertLess(time.time() - t, 4)
        out = json.loads(text)
        self.assertEqual(kind_of(out), "ask")
        self.assertEqual(out, gate.fallback("default", "timeout"))
        text = gate_hook.run(json.dumps(hook_input(RM, "auto")), lambda: self.home, limit=1.5)
        self.assertEqual(json.loads(text), gate.fallback("auto", "timeout"))  # deny where nobody sits at the terminal

    def test_the_limit_on_the_command_line_is_honoured(self):
        command = gi.hook_command(self.home) + " --limit 2"
        t = time.time()
        p = subprocess.run(shlex.split(command), input=json.dumps(hook_input(RM, "auto")), capture_output=True, text=True,
                           env=hook_env(self.home), timeout=60, check=False)
        self.assertLess(time.time() - t, 5.5)
        self.assertEqual((p.returncode, json.loads(p.stdout)), (0, gate.fallback("auto", "timeout")))

    def test_a_bad_limit_is_ignored_not_a_crash(self):
        for given in ("", "x", "-5", "0", "nan", "inf"):
            self.assertIsNone(gate_hook.parse_limit(["--limit", given]), given)
        self.assertEqual(gate_hook.parse_limit(["--limit", "330"]), 330.0)
        self.assertIsNone(gate_hook.parse_limit([]))
        self.assertIsNone(gate_hook.parse_limit(["--limit"]))

    def test_install_writes_the_limit_and_settings_says_when_the_wait_is_over_it(self):
        settings = self.home / "claude-settings.json"
        (self.home / "settings.json").write_text(json.dumps({"approvals": {"wait_seconds": 300}}))
        said = []
        self.assertEqual(gi.install(settings, self.home, yes=True, out=said.append, user_settings=self.home / "none.json"), 0)
        hook = json.loads(settings.read_text())["hooks"]["PreToolUse"][0]["hooks"][0]
        self.assertIn("--limit 330", hook["command"])  # Lunete's wait plus the hook's margin
        self.assertGreater(hook["timeout"], 330)  # Claude Code's own timeout is longer than the hook's limit
        now = gi.state(settings, self.home)
        self.assertEqual((now["limit"], now["wait_over_limit"]), (330, False))
        (self.home / "settings.json").write_text(json.dumps({"approvals": {"wait_seconds": 1800}}))
        later = gi.state(settings, self.home)
        self.assertEqual((later["limit"], later["wait_over_limit"]), (330, True))
        said.clear()
        gi.status(settings, self.home, out=said.append, user_settings=self.home / "none.json")
        self.assertIn("gate remove", "\n".join(said))
        self.assertIn("limit", "\n".join(said))
        with mock.patch.dict(os.environ, {"LUNETE_HOME": str(self.home)}):  # --home and --limit sit side by side
            command = gi.hook_command(self.home, limit=330)
        self.assertIn("--home", command)
        self.assertIn("--limit 330", command)


if __name__ == "__main__":
    unittest.main()
