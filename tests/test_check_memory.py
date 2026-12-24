# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""scripts/check.py's heavy steps give way when memory runs out, so the kernel doesn't kill the editor instead."""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check  # noqa: E402

SCORE = "from pathlib import Path; print(Path('/proc/self/oom_score_adj').read_text().strip()); raise SystemExit(1)"
CAN_RAISE = sys.platform.startswith("linux") and check.shutil.which("choom") is not None


class GivesWay(unittest.TestCase):
    def wrap(self, programs, scope_works=True, platform="linux"):
        done = subprocess.CompletedProcess([], 0 if scope_works else 1)
        with mock.patch.object(check.sys, "platform", platform), \
             mock.patch.object(check.shutil, "which", lambda name, path=None: f"/usr/bin/{name}" if name in programs else None), \
             mock.patch.object(check.subprocess, "run", return_value=done):
            return check.gives_way(["cargo", "test"])

    def test_a_limit_of_its_own_and_the_highest_kill_score(self):
        argv = self.wrap({"systemd-run", "choom"})
        self.assertEqual(argv[0], "/usr/bin/systemd-run")
        for option in ("--scope", "--slice-inherit", "--property=MemoryMax=40%", "--property=MemorySwapMax=1G", "--property=OOMPolicy=continue"):
            self.assertIn(option, argv)
        self.assertEqual(argv[-5:], ["/usr/bin/choom", "--adjust=1000", "--", "cargo", "test"])

    def test_without_a_user_systemd_only_the_score_is_raised(self):
        raised = ["/usr/bin/choom", "--adjust=1000", "--", "cargo", "test"]
        self.assertEqual(self.wrap({"systemd-run", "choom"}, scope_works=False), raised)
        self.assertEqual(self.wrap({"choom"}), raised)

    def test_elsewhere_the_command_is_unchanged(self):
        self.assertEqual(self.wrap(set()), ["cargo", "test"])
        self.assertEqual(self.wrap({"systemd-run", "choom"}, platform="darwin"), ["cargo", "test"])

    @unittest.skipUnless(CAN_RAISE, "needs Linux with choom")
    def test_only_the_full_steps_give_way(self):
        heavy = check.Step("heavy", ["python", "-c", SCORE], ci="", when="full")
        self.assertEqual(check.run_step(heavy)[2], "1000")
        with open("/proc/self/oom_score_adj", encoding="ascii") as f:
            mine = f.read().strip()
        self.assertEqual(check.run_step(check.Step("light", ["python", "-c", SCORE], ci=""))[2], mine)

    @unittest.skipUnless(CAN_RAISE, "needs Linux with choom")
    def test_browser_tests_started_by_hand_raise_their_score_too(self):
        code = "import tests.e2e; print(open('/proc/self/oom_score_adj').read().strip())"
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "LUNETE_E2E": "1"}, capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "1000", out.stderr)


if __name__ == "__main__":
    unittest.main()
