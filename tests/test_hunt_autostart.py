# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Autostart, 22 Dec 2026 hunt: folder names systemd reads as code, a login item set up again, output that isn't UTF-8."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest import mock

from lunete import autostart as a
from tests.test_autostart_names import Scratch


class UnitTextTest(unittest.TestCase):
    def line(self, folder, key):
        text = a.render_unit(PurePosixPath(folder), 8790)
        return next(ln[len(key) + 1:] for ln in text.splitlines() if ln.startswith(key + "="))

    def test_a_percent_or_dollar_sign_in_the_folder_is_not_a_systemd_code(self):
        self.assertEqual(self.line("/w/100%done", "WorkingDirectory"), "/w/100%%done")
        self.assertIn(" /w/100%%done ", self.line("/w/100%done", "ExecStart").replace("'", ""))
        self.assertIn("100%%done", self.line("/w/100%done", "Description"))
        self.assertIn("$${HOME}", self.line("/w/${HOME}", "ExecStart"))
        self.assertEqual(self.line("/w/${HOME}", "WorkingDirectory"), "/w/${HOME}")  # no variables there

    def test_a_backslash_or_quote_in_the_folder_is_kept(self):
        self.assertIn(r"'/w/back\\slash'", self.line("/w/back\\slash", "ExecStart"))
        self.assertIn(r"'/w/it\'s here'", self.line("/w/it's here", "ExecStart"))

    def test_environment_values_are_escaped(self):
        with mock.patch.object(a, "_home_env", lambda: {"LUNETE_HOME": '/w/5%h "x"\\y'}):
            self.assertIn(r'Environment="LUNETE_HOME=/w/5%%h \"x\"\\y"', a.render_unit(PurePosixPath("/w/p"), 8790))

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("systemd-analyze"), "needs systemd")
    def test_systemd_itself_reads_the_program_path_back(self):
        # verify names the program it can't find: the path as systemd understood it. Nothing is installed.
        with tempfile.TemporaryDirectory() as d:
            unit = Path(d) / "probe.service"
            with mock.patch.object(a, "command", lambda folder, port: ["/nowhere/100%done $x/py", "watch"]):
                unit.write_text(a.render_unit(Path(d), 8790))
            r = subprocess.run(["systemd-analyze", "--user", "verify", str(unit)], capture_output=True, text=True)
            if "/nowhere" not in r.stdout + r.stderr:
                self.skipTest("systemd-analyze can't check user units here")
            self.assertIn("/nowhere/100%done $x/py", r.stdout + r.stderr)


class SetUpAgainTest(Scratch):
    def test_another_folder_or_port_takes_effect_at_once(self):
        sd = self.fake()
        a.enable(self.folder, 8788, self.home)
        before = sd.units[a.UNIT]["pid"]
        a.enable(self.folder, 8790, self.home)
        self.assertNotEqual(sd.units[a.UNIT]["pid"], before)  # restarted: it runs what the unit now says
        self.assertTrue(sd.units[a.UNIT]["active"])

    def test_the_same_again_restarts_nothing(self):
        sd = self.fake()
        a.enable(self.folder, 8788, self.home)
        a.enable(self.folder, 8788, self.home)
        self.assertNotIn("restart", [c[2] for c in sd.calls])

    def test_from_the_pages_own_terminal_it_says_how_instead_of_ending_the_terminal(self):
        sd = self.fake()
        a.enable(self.folder, 8788, self.home)
        with mock.patch.dict(os.environ, {"LUNETE_TERMINAL": "1"}):
            out = a.enable(self.folder, 8790, self.home)
        self.assertNotIn("restart", [c[2] for c in sd.calls])
        self.assertIn("systemctl --user restart lunete.service", out)


class RunTest(unittest.TestCase):
    def test_output_that_is_not_utf8_is_read_anyway(self):
        with mock.patch.object(a, "which", lambda name: sys.executable):
            code, out = a._run("python", "-c", "import sys; sys.stdout.buffer.write(b'State\\xff ok')")
        self.assertEqual(code, 0)
        self.assertIn("ok", out)


if __name__ == "__main__":
    unittest.main()
