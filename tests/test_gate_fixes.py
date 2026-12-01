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


if __name__ == "__main__":
    unittest.main()
