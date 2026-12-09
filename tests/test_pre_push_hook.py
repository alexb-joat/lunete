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


@unittest.skipUnless(shutil.which("sh"), "needs a POSIX sh, as git uses to run the hook")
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
            result = subprocess.run(["sh", str(HOOK)], cwd=tmp, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(report.read_text(encoding="utf-8"), "")


if __name__ == "__main__":
    unittest.main()
