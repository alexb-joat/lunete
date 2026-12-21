# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A test run leaves nothing in the temp folder (tests/__init__.py): each run used to leave about 480 folders, and on a
computer whose /tmp is a RAM disk they filled it."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_in(tmp: Path, code: str) -> None:
    env = {**os.environ, "TMPDIR": str(tmp), "TEMP": str(tmp), "TMP": str(tmp)}
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, check=True, timeout=60)


class TempFoldersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_folders_a_test_makes_are_gone_when_the_run_ends(self):
        # mkstemp's file is closed, as a test's would be: Windows can't delete a file that is still open.
        run_in(self.tmp, "import os, tests, tempfile, subprocess, sys\n"
                         "tempfile.mkdtemp(); os.close(tempfile.mkstemp()[0]); tempfile.mkdtemp(prefix='lunete-e2e-')\n"
                         "subprocess.run([sys.executable, '-c', 'import tempfile; tempfile.mkdtemp()'], check=True)")
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), [], "left behind in the temp folder")

    def test_a_run_folder_a_killed_run_left_goes_a_day_later(self):
        old, recent = self.tmp / "lunete-tests-old", self.tmp / "lunete-tests-recent"
        for folder in (old, recent):
            (folder / "inside").mkdir(parents=True)
        day_ago = time.time() - 86400 - 60
        os.utime(old, (day_ago, day_ago))
        run_in(self.tmp, "import tests")
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["lunete-tests-recent"],
                         "the old run's folder goes; one a run may still be using stays")


if __name__ == "__main__":
    unittest.main()
