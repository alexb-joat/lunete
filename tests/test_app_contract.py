# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""What the desktop app (app/) needs from `python -m lunete`: it stops when the app is gone, leaves the record the app reads,
says who it is in the Server header, and prints a pairing link. app/core/tests/stand_in.py imitates these."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

from lunete import __version__
from tests.test_lunete import free_port

ROOT = Path(__file__).resolve().parent.parent


class AppContractTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home, self.project = Path(tmp.name) / "home", Path(tmp.name) / "project"
        self.home.mkdir()
        self.project.mkdir()
        self.port = free_port()
        self.env = {**os.environ, "LUNETE_HOME": str(self.home), "HOME": str(self.home), "USERPROFILE": str(self.home),  # Windows reads this one
                    "PYTHONPATH": str(ROOT)}

    def start(self, *more):
        p = subprocess.Popen([sys.executable, "-m", "lunete", "watch", str(self.project), "--no-open", "--port", str(self.port), *more],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=self.env, cwd=self.home)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.addCleanup(p.stdin.close)
        end = time.monotonic() + 30
        while not self.server():
            self.assertIsNone(p.poll(), "it stopped while starting")
            self.assertLess(time.monotonic(), end, "no answer in 30 s")
            time.sleep(0.05)
        return p

    def server(self):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/sso", timeout=2) as r:
                return r.headers["Server"]
        except OSError:
            return None

    def test_it_ends_well_when_its_standard_input_closes(self):
        p = self.start("--until-stdin-closes")
        self.assertTrue(self.server().startswith("lunete"))
        p.stdin.close()
        self.assertEqual(p.wait(timeout=10), 0)
        self.assertIn(b"Saved this session for Replay.", p.stdout.read())

    def test_without_the_option_a_closed_input_changes_nothing(self):
        p = self.start()  # a login item has no input at all
        p.stdin.close()
        time.sleep(1)
        self.assertIsNone(p.poll())

    def test_the_record_and_the_pairing_link_name_the_port(self):
        self.start("--until-stdin-closes")
        record = json.loads((self.home / "server.json").read_text(encoding="utf-8"))
        self.assertEqual((record["port"], Path(record["folder"])), (self.port, self.project.resolve()))
        out = subprocess.run([sys.executable, "-m", "lunete", "pair"], env=self.env, cwd=self.home, capture_output=True, text=True, timeout=30)
        self.assertRegex(out.stdout, rf"(?m)^\s*http://127\.0\.0\.1:{self.port}/#pair=[\w-]{{20,100}}$")

    def test_lunete_refuses_the_folders_the_app_asks_again_about(self):
        for folder in (self.home, Path(self.home.anchor)):  # refused() in app/core/src/lib.rs has the same rule
            p = subprocess.run([sys.executable, "-m", "lunete", "watch", str(folder), "--no-open", "--port", str(self.port)],
                               env=self.env, cwd=self.home, capture_output=True, text=True, timeout=30)
            self.assertEqual(p.returncode, 1, folder)
            self.assertIn("Pick a project folder", p.stderr)

    def test_it_says_where_the_data_is_and_moves_a_folder_from_before_the_name_lunete(self):
        old = self.home / ".hlidskjalv"
        old.mkdir()
        (old / "settings.json").write_text("{}", encoding="utf-8")
        env = {k: v for k, v in self.env.items() if k not in ("LUNETE_HOME", "HLIDSKJALV_HOME", "ARCADE_HOME")}
        ask = "from lunete.__main__ import data_home; print(data_home())"  # data_folder() in app/core/src/lib.rs
        self.assertIn(ask, (ROOT / "app/core/src/lib.rs").read_text(encoding="utf-8"))
        r = subprocess.run([sys.executable, "-c", ask], env=env, cwd=self.home, capture_output=True, text=True, timeout=30)
        self.assertTrue((Path(r.stdout.strip()) / "settings.json").is_file(), r.stdout + r.stderr)


class StandInTest(unittest.TestCase):
    def test_the_app_and_lunete_have_one_version(self):
        self.assertIn(f'version = "{__version__}"\n', (ROOT / "app/Cargo.toml").read_text(encoding="utf-8"))

    def test_the_apps_stand_in_knows_the_same_options(self):
        rust = (ROOT / "app/core/src/own.rs").read_text(encoding="utf-8")
        cli = (ROOT / "lunete/__main__.py").read_text(encoding="utf-8")
        for option in re.findall(r'"(--[a-z-]+)"', rust):
            self.assertIn(f'"{option}"', cli)
