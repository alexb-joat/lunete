# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""The pre-push hook must not hand git's repository variables to the checks it runs."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".githooks" / "pre-push"
REPO_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR")


@unittest.skipUnless(shutil.which("sh") and os.name != "nt", "needs a POSIX system: the hook is a sh script with Unix file modes")
class PrePushHookTest(unittest.TestCase):
    def test_checks_run_without_the_repository_variables_git_sets_for_a_worktree_push(self):
        # A push from a linked worktree runs the hook with GIT_DIR set to the
        # worktree's git folder. The tests' own `git init` and `git commit` in
        # temp folders then wrote into the real repo (found 9 Dec 2026).
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp, "scripts")
            scripts.mkdir()
            report = Path(tmp, "seen.txt")
            scripts.joinpath("check.py").write_text(
                "import os, pathlib, sys\n"
                f"names = {REPO_VARS!r}\n"
                "pathlib.Path(sys.argv[0]).parent.parent.joinpath('seen.txt').write_text("
                "' '.join(n for n in names if n in os.environ))\n",
                encoding="utf-8",
            )
            env = dict(os.environ, **{name: str(Path(tmp, "decoy")) for name in REPO_VARS})
            result = subprocess.run(["sh", str(HOOK)], cwd=tmp, env=env, input="", capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(report.read_text(encoding="utf-8"), "")


    def _clone_with_own_hook(self, tmp, own_exit):
        """A git folder whose .git/hooks/pre-push records what it got and exits with own_exit."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "init", "-q", tmp], env=env, check=True, capture_output=True)
        Path(tmp, "scripts").mkdir()
        Path(tmp, "scripts", "check.py").write_text(
            "import pathlib, sys\npathlib.Path(sys.argv[0]).parent.parent.joinpath('checked.txt').write_text('yes')\n",
            encoding="utf-8")
        own = Path(tmp, ".git", "hooks", "pre-push")
        own.write_text(f'#!/bin/sh\n{{ echo "args: $*"; cat; }} > "{Path(tmp, "own.txt").as_posix()}"\nexit {own_exit}\n',
                       encoding="utf-8")
        own.chmod(0o755)
        return env

    def test_the_clones_own_pre_push_runs_first_with_the_same_refs_and_arguments(self):
        # core.hooksPath makes git skip .git/hooks, so a clone's own guard there
        # (one that refuses a local-only branch) stopped running (found 9 Dec 2026).
        refs = "refs/heads/a 1111 refs/heads/a 2222\nrefs/heads/b 3333 refs/heads/b 4444\n"
        with tempfile.TemporaryDirectory() as tmp:
            env = self._clone_with_own_hook(tmp, 0)
            result = subprocess.run(["sh", str(HOOK), "origin", "git@example.com:x.git"], cwd=tmp, env=env,
                                    input=refs, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(Path(tmp, "own.txt").read_text(encoding="utf-8"),
                             "args: origin git@example.com:x.git\n" + refs)
            self.assertTrue(Path(tmp, "checked.txt").exists())

    def test_a_refusal_from_the_clones_own_pre_push_stops_the_push_before_the_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = self._clone_with_own_hook(tmp, 1)
            result = subprocess.run(["sh", str(HOOK), "origin", "url"], cwd=tmp, env=env,
                                    input="refs/heads/workspace 1111 refs/heads/workspace 2222\n",
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(Path(tmp, "checked.txt").exists())


if __name__ == "__main__":
    unittest.main()
