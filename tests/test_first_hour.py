# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""What someone meets in their first hour with Lunete: a wrong folder, a taken port, no browser, an install through pipx.

Each case runs the command as they would, in an empty home folder. An error names the cause and the next step, never
a traceback, and leaves nothing behind."""
import contextlib
import errno
import http.server
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import lunete
from lunete import __main__ as cli
from lunete import gate_install
from lunete.settings import Settings

ROOT = Path(__file__).resolve().parent.parent


class FirstHour(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.project = self.home / "my-app"
        self.project.mkdir()

    def lunete(self, *args, cwd=None, **env):
        base = {k: v for k, v in os.environ.items() if not k.startswith(("LUNETE_", "HLIDSKJALV_", "ARCADE_"))}
        base.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8",
                    CLAUDE_CONFIG_DIR=str(self.home / ".claude"), **env)
        r = subprocess.run([sys.executable, "-m", "lunete", *map(str, args)], cwd=cwd or self.home, env=base, text=True,
                           encoding="utf-8", capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        self.assertNotIn("Traceback", r.stderr)
        return r

    def listening(self) -> int:
        s = socket.socket()
        self.addCleanup(s.close)
        s.bind(("127.0.0.1", 0))
        s.listen()
        return s.getsockname()[1]


class WrongFolder(FirstHour):
    def test_a_folder_that_does_not_exist_is_said_to_be_missing(self):
        r = self.lunete("watch", self.home / "nope")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"There is no folder {self.home / 'nope'}", r.stderr)
        self.assertNotIn("home folder", r.stderr)

    def test_a_file_is_said_to_be_a_file(self):
        (self.project / "app.py").write_text("x = 1\n", encoding="utf-8")
        r = self.lunete("watch", self.project / "app.py")
        self.assertEqual(r.returncode, 1)
        self.assertIn("is a file", r.stderr)
        self.assertIn(str(self.project), r.stderr)

    def test_the_home_folder_is_still_refused(self):
        r = self.lunete("watch", self.home)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not your whole home folder", r.stderr)


class TakenPort(FirstHour):
    def test_a_taken_port_names_a_free_one_and_leaves_no_session(self):
        port = self.listening()
        r = self.lunete("watch", self.project, "--no-open", "--port", port)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"Port {port} is already in use", r.stderr)
        other = int(re.search(r"--port (\d+)", r.stderr).group(1))
        self.assertNotEqual(other, port)
        with socket.socket() as s:
            s.bind(("127.0.0.1", other))  # it really is free
        self.assertEqual(list(self.home.glob(".lunete/sessions/*")), [])

    def test_a_port_that_needs_administrator_rights(self):
        with mock.patch.object(cli.socket.socket, "bind", side_effect=PermissionError(13, "Permission denied")), \
                self.assertRaises(SystemExit) as e:
            cli.check_port(80, self.project)
        self.assertIn("Port 80", str(e.exception))
        self.assertNotIn("Start on another port", str(e.exception))  # none can be had here, so none is named
        with mock.patch.object(cli, "_try_port", side_effect=lambda p: (_ for _ in ()).throw(
                PermissionError(13, "") if p == 80 else OSError(errno.EADDRINUSE, "")) if p in (80, 8788) else None), \
                self.assertRaises(SystemExit) as e:
            cli.check_port(80, self.project)
        self.assertIn("--port 8789", str(e.exception))  # 8788 is taken: the port it names is free

    def test_a_number_that_is_no_port(self):
        for bad in ("0", "99999", "-1", "abc"):
            r = self.lunete("watch", self.project, "--no-open", f"--port={bad}")
            self.assertEqual(r.returncode, 2, bad)
            self.assertIn("from 1 to 65535", r.stderr)

    def test_a_bad_lunete_port_is_named(self):
        for args in (("watch", self.project, "--no-open"), ("pair",), ("autostart", "enable", "--dry-run", self.project)):
            r = self.lunete(*args, LUNETE_PORT="abc")
            self.assertNotEqual(r.returncode, 0, args)
            self.assertIn("LUNETE_PORT", r.stderr)
        self.assertEqual(self.lunete("sessions", LUNETE_PORT="abc").returncode, 0)  # it doesn't use the port


class PairNeedsThisLunete(FirstHour):
    """`lunete pair` prints a link only for the Lunete it belongs to: any other program on that port can't use it."""

    def other_program(self) -> int:
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), type("Other", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}))
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv.server_address[1]

    def test_another_program_on_the_port_is_not_lunete(self):
        port = self.other_program()
        (self.home / ".lunete").mkdir()
        (self.home / ".lunete" / "server.json").write_text(json.dumps({"port": port, "folder": str(self.project)}), encoding="utf-8")
        r = self.lunete("pair")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("isn't running", r.stderr)
        self.assertNotIn("#pair=", r.stdout)

    def test_a_lunete_never_started_here_is_not_running(self):
        with mock.patch.object(cli, "_answers", return_value=True), mock.patch.object(cli, "data_home", return_value=self.home), \
                self.assertRaises(SystemExit) as e:  # another person's Lunete may answer on the default port
            cli.main(["pair"])
        self.assertIn("isn't running", str(e.exception))


class NoBrowser(unittest.TestCase):
    def test_a_computer_with_no_browser_is_told_how_to_pair_one(self):
        for opened, hint in ((True, False), (False, True)):
            out = io.StringIO()
            with mock.patch.object(cli.webbrowser, "open", return_value=opened), contextlib.redirect_stdout(out):
                cli.open_page("http://127.0.0.1:8788/#pair=secret")
            self.assertEqual("lunete pair" in out.getvalue(), hint)
            self.assertNotIn("secret", out.getvalue())


class CommandSpelling(FirstHour):
    """The commands Lunete prints work for the person who reads them: pipx puts `lunete` on the PATH, but no module in python3."""

    def test_as_it_was_started(self):
        for argv0, name, want in (("/home/me/.local/bin/lunete", "posix", "lunete"), (r"C:\py\Scripts\lunete.exe", "nt", "lunete"),
                                  ("/x/lunete/__main__.py", "posix", "python3 -m lunete"),
                                  (r"C:\x\lunete\__main__.py", "nt", "py -3 -m lunete")):
            with mock.patch.object(sys, "argv", [argv0]):
                self.assertEqual(lunete.me(name), want)

    def test_pair_says_it_the_same_way(self):
        for argv0, want in (("/home/me/.local/bin/lunete", "`lunete watch"), ("/x/lunete/__main__.py", "-m lunete watch")):
            with mock.patch.object(sys, "argv", [argv0]), mock.patch.object(cli, "_answers", return_value=False), \
                    mock.patch.object(cli, "data_home", return_value=self.home), self.assertRaises(SystemExit) as e:
                cli.main(["pair"])
            self.assertIn(want, str(e.exception))


class Help(FirstHour):
    def test_no_command_shows_the_one_to_start_with(self):
        r = self.lunete()
        self.assertEqual(r.returncode, 2)
        self.assertIn("lunete watch ~/projects/my-app", r.stderr)

    def test_watch_help_explains_the_folder_and_states_the_defaults(self):
        text = " ".join(self.lunete("watch", "--help").stdout.split())
        self.assertIn("one project folder", text)
        for default in ("default: 8788", "default: 1", "default: 50"):
            self.assertIn(default, text)

    def test_the_tip_about_terminal_commands_opens_for_an_installed_lunete(self):
        # docs/ is not in the wheel, so the tip names the guide's address, and its heading exists
        said = (ROOT / "lunete" / "__main__.py").read_text(encoding="utf-8")
        self.assertNotIn("see docs/guide.md", said)
        self.assertIn("how to: {GUIDE}#your-terminal-commands", said)
        self.assertRegex(cli.GUIDE, r"^https://github\.com/.+/docs/guide\.md$")
        self.assertIn("\n## Your terminal commands\n", (ROOT / "docs" / "guide.md").read_text(encoding="utf-8"))


class GateStatus(FirstHour):
    def test_without_the_hook_it_does_not_say_commands_fall_back(self):
        r = self.lunete("gate", "status")
        self.assertIn("Lunete: not answering", r.stdout)
        self.assertNotIn("fall back", r.stdout)
        self.assertIn("No Lunete hook in the settings files checked", r.stdout)

    def hook_in(self, file: Path) -> Path:
        file.parent.mkdir(parents=True, exist_ok=True)
        hook = {"type": "command", "command": gate_install.hook_command(), "timeout": 600}
        file.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [hook]}]}}), encoding="utf-8")
        return file

    def held_by(self, file: Path, r) -> None:
        self.assertIn(f"Also installed in {file}", r.stdout)
        self.assertIn("still held", r.stdout)
        self.assertNotIn("Nothing is held", r.stdout)
        self.assertNotIn("No Lunete hook", r.stdout)

    def test_a_hook_in_this_folders_project_file_is_named(self):
        for name in ("settings.json", "settings.local.json"):
            with self.subTest(name):
                file = self.hook_in(self.project / ".claude" / name)
                self.held_by(file, self.lunete("gate", "status", cwd=self.project))
                file.unlink()

    def test_the_local_file_at_the_repository_root_counts_from_a_subfolder(self):
        (self.project / ".git").mkdir()
        sub = self.project / "src"
        sub.mkdir()
        file = self.hook_in(self.project / ".claude" / "settings.local.json")
        self.held_by(file, self.lunete("gate", "status", cwd=sub))

    def test_the_users_file_counts_when_another_file_is_asked_about(self):
        file = self.hook_in(self.home / ".claude" / "settings.json")
        self.held_by(file, self.lunete("gate", "status", "--settings", self.home / "other.json"))

    def test_a_project_gate_install_wrote_to_counts_from_any_folder(self):
        file = self.hook_in(self.project / ".claude" / "settings.json")
        data = self.home / ".lunete"
        data.mkdir()
        (data / "gate-install.json").write_text(json.dumps({"installs": {str(file): {}}}), encoding="utf-8")
        self.held_by(file, self.lunete("gate", "status"))

    def test_a_file_that_cannot_be_read_is_not_counted_as_without_the_hook(self):
        file = self.project / ".claude" / "settings.json"
        file.parent.mkdir()
        file.write_text("{", encoding="utf-8")
        r = self.lunete("gate", "status", cwd=self.project)
        self.assertIn("Hook: unknown in another file.", r.stdout)
        self.assertIn(str(file), r.stdout)
        self.assertNotIn("No Lunete hook", r.stdout)


class Docs(unittest.TestCase):
    """The first steps in the README and the guide hold for someone who has only the installed package."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    guide = (ROOT / "docs" / "guide.md").read_text(encoding="utf-8")

    def test_the_readme_says_what_to_type_for_each_way_to_install(self):
        start = self.readme.split("## Start in 2 minutes")[1].split("\n## ")[0]
        for said in ("type `lunete` wherever", "Type `py -3` wherever", "from that folder too", "`--port 8789`", "#your-terminal-commands"):
            self.assertIn(said, start)

    def test_the_guide_links_a_file_the_package_does_not_have(self):
        self.assertIn("/blob/main/prices.example.json)", self.guide)
        self.assertTrue((ROOT / "prices.example.json").is_file())

    def test_no_sample_price_is_zero(self):
        # A cloud model at $0 counts nothing, so its calls pass every cap; people copy the sample as it is.
        sample = json.loads((ROOT / "prices.example.json").read_text(encoding="utf-8"))
        models = {name: price for name, price in sample.items() if not name.startswith("_")}
        self.assertTrue(models)
        for name, price in models.items():
            for side in ("input", "output"):
                self.assertGreater(price[side], 0, f"{name}: {side}")

    def test_the_guides_settings_example_is_a_whole_file(self):
        block = re.search(r"```json\n(\{\"runs\".*?)\n```", self.guide, re.S)
        self.assertIsNotNone(block, "guide: the runs example")
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "settings.json"
            f.write_text(block.group(1), encoding="utf-8")
            self.assertEqual(Settings(f).data["runs"]["remote_repos"], ["~/code/my-project"])


if __name__ == "__main__":
    unittest.main()
