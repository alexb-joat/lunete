# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Autostart, 22 Dec 2026 hunt: folder names systemd reads as code, a login item set up again, output that isn't UTF-8."""
import contextlib
import io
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


class RefusedTest(Scratch):
    """The system says no: the answer says so, and exits non-zero. Every system command here is a fake."""

    def run_as(self, system, answer):
        """`answer(args)` gives (code, text) for each system command, on this system."""
        self.calls = []

        def fake(*args, timeout=15):
            self.calls.append(args)
            return answer(args)
        user_home = self.dir / "user-home"
        for p in (mock.patch.object(a, "_run", fake), mock.patch.object(a, "system", lambda: system),
                  mock.patch.object(Path, "home", lambda: user_home), mock.patch("lunete.alerts.windows_tasks", dict)):
            p.start()
            self.addCleanup(p.stop)

    def cli(self, *argv):
        from lunete import __main__ as M
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                M.main(["autostart", *argv])
            except SystemExit as e:
                return e.code, out.getvalue()
        return 0, out.getvalue()

    def test_enable_without_systemctl_fails_and_leaves_nothing(self):
        self.run_as("linux", lambda args: (127, f"{args[0]} not found"))
        code, out = self.cli("enable", str(self.folder))
        self.assertIn("systemctl not found", str(code))  # a text exits 1 and goes to stderr
        self.assertIn("Nothing was installed", str(code))
        self.assertNotIn("Pair a browser", out)
        self.assertFalse(a.unit_path().exists())

    def test_enable_that_fails_over_an_earlier_login_item_keeps_it_and_says_so(self):
        self.install_new()
        self.run_as("linux", lambda args: (1, "Failed to connect to bus") if "enable" in args else (0, ""))
        code, _ = self.cli("enable", str(self.folder))
        self.assertIn("Failed to connect to bus", str(code))
        self.assertIn("still installed", str(code))
        self.assertIn("autostart disable", str(code))
        self.assertTrue(a.unit_path().exists())
        self.assertFalse(any("disable" in c for c in self.calls))

    def test_enable_on_a_mac_that_refuses_says_the_agent_is_still_there(self):
        self.run_as("darwin", lambda args: (5, "Bootstrap failed: 5: Input/output error"))
        code, out = self.cli("enable", str(self.folder))
        self.assertIn("Bootstrap failed", str(code))
        self.assertIn("still installed", str(code))  # macOS reads LaunchAgents at the next login
        self.assertTrue(a.plist_path().exists())
        self.assertNotIn("Pair a browser", out)

    def test_enable_on_windows_that_refuses(self):
        self.run_as("windows", lambda args: (0, "not installed\r\n") if args[-1].startswith("foreach") else
                    (0, "") if "$t.Actions" in args[-1] else (1, "Access is denied."))
        code, out = self.cli("enable", str(self.folder))
        self.assertIn("Access is denied.", str(code))
        self.assertIn("Nothing was installed", str(code))
        self.assertNotIn("Pair a browser", out)

    def test_the_windows_script_stops_at_the_first_refusal(self):
        # else a refused registration is forgotten when the start after it works, on an earlier task
        self.assertTrue(a.render_task_script(self.folder, 8788).startswith("$ErrorActionPreference = 'Stop'; "))

    def test_enable_on_a_system_without_autostart_fails(self):
        self.run_as("freebsd", lambda args: (127, "not found"))
        code, out = self.cli("enable", str(self.folder))
        self.assertIn("isn't supported on freebsd", str(code))
        self.assertNotIn("Pair a browser", out)

    def test_disable_that_windows_refuses_does_not_say_off(self):
        self.run_as("windows", lambda args: (1, "Access is denied.") if "'Lunete'" in args[-1] else (0, ""))
        code, out = self.cli("disable")
        self.assertIn("Lunete still starts at login", str(code))
        self.assertIn("Access is denied.", str(code))
        self.assertNotIn("off:", out)
        self.assertTrue(any("Unregister-ScheduledTask -TaskName 'Hlidskjalv'" in c[-1] for c in self.calls))  # still tried

    def test_disable_with_nothing_installed_is_off(self):
        # the real systemctl answers 1 for a unit that doesn't exist
        self.run_as("linux", lambda args: (1, "Unit file does not exist.") if "disable" in args else (0, ""))
        self.assertEqual(self.cli("disable"), (0, "off: nothing starts at login any more\n"))

    def test_disable_that_could_not_stop_the_service_says_so(self):
        self.install_new()
        self.run_as("linux", lambda args: (1, "Failed to connect to bus"))
        code, out = self.cli("disable")
        self.assertEqual(code, 0)
        self.assertFalse(a.unit_path().exists())
        self.assertIn("off: nothing starts at login any more", out)
        self.assertIn("couldn't stop lunete.service (Failed to connect to bus)", out)

    def test_disable_on_a_mac_with_nothing_loaded_is_off(self):
        self.run_as("darwin", lambda args: (3, "Boot-out failed: 3: No such process"))
        self.assertEqual(self.cli("disable"), (0, "off: nothing starts at login any more\n"))


if __name__ == "__main__":
    unittest.main()
