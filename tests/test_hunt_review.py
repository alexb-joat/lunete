# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The Dashboard hunt's findings 3 (the Windows login item's settings), 7 (an older reading replacing a newer one)
and 8 (a page that answers in drips)."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import autostart as a
from lunete import nodes
from tests.test_nodes import ACTIVE, STOPPED, make, service

SHOW_WHAT_ARRIVED = """import json, os, sys
print(json.dumps([sys.argv[1:], os.environ.get("LUNETE_HOME"), os.environ.get("PYTHONPATH")]))
"""


class WindowsTaskTest(unittest.TestCase):
    """A scheduled task inherits nothing from the PowerShell that registers it: its own start line has to carry
    where the package is and which data folder to use."""

    def test_the_tasks_own_start_line_finds_lunete_and_its_data_folder(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            package = root / "it's here" / "lunete"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("")
            (package / "__main__.py").write_text(SHOW_WHAT_ARRIVED)
            (root / "project" / "lunete").mkdir(parents=True)  # a folder of the same name in the watched project
            (root / "project" / "lunete" / "__init__.py").write_text("raise SystemExit('the project folder ran')")
            home = str(root / 'data "x"')
            with mock.patch.object(a, "PKG_PARENT", str(package.parent)), mock.patch.object(a, "_home_env", lambda: {"LUNETE_HOME": home}):
                args = a._task_args(a.command(root / "project", 8790))
            clean = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "LUNETE_HOME")}
            r = subprocess.run([sys.executable, *args], cwd=root / "project", env=clean, capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            argv, got_home, got_path = json.loads(r.stdout)
            self.assertEqual(argv, ["watch", str(root / "project"), "--no-open", "--port", "8790"])
            self.assertEqual((got_home, got_path), (home, str(package.parent)))

    def test_the_task_script_registers_that_start_line(self):
        with mock.patch.object(a, "_home_env", lambda: {"LUNETE_HOME": "/data/elsewhere"}):
            script = a.render_task_script(Path("/w/p"), 8788)
        self.assertIn("LUNETE_HOME", script.split("-Argument ", 1)[1].split("-WorkingDirectory")[0])


class DrippingPageTest(unittest.TestCase):
    """Finding 8: a local page that sends a few bytes now and then has one time limit for its whole answer."""

    def test_an_answer_that_never_ends_is_given_up(self):
        for head in (b"HTTP/1.0 200 OK\r\n\r\n", b"HTTP/1.0 200 OK\r\nX-Slow: "):  # in the body, and in a header
            listener = socket.create_server(("127.0.0.1", 0))
            done = threading.Event()

            def drip(listener=listener, done=done, head=head):
                conn, _ = listener.accept()
                with conn:
                    try:
                        conn.recv(1000)
                        conn.sendall(head)
                        while not done.wait(0.1):
                            conn.sendall(b"x")
                    except OSError:
                        pass  # the reader hung up

            server = threading.Thread(target=drip)
            server.start()
            try:
                began = time.monotonic()
                got = nodes.real_http_get(f"http://127.0.0.1:{listener.getsockname()[1]}/", 0.5)
                self.assertIsNone(got)
                self.assertLess(time.monotonic() - began, 5)
            finally:
                done.set()
                server.join(10)
                listener.close()


class OlderReadingTest(unittest.TestCase):
    """A reading that began before a switch and ends after it must not bring the old state back."""

    def late_reading(self, start_it):
        n, sysctl, _ = make({"ninshubur.service": ACTIVE}, clock=lambda: clock[0])
        clock = [1000.0]
        n.state()
        reading, go = threading.Event(), threading.Event()
        real_read = n._read

        def slow_read():
            n._read = real_read  # only this one is slow
            got = real_read()  # sees the service running
            reading.set()
            go.wait(10)
            return got

        n._read = slow_read
        older = start_it(n, clock)
        self.assertTrue(reading.wait(10))
        sysctl.units["ninshubur.service"] = dict(STOPPED)
        n.state(force=True)
        go.set()
        older.join(10)
        return n

    def assert_stopped(self, n):
        self.assertEqual(service(n.state(), "ninshubur", "ninshubur-service")["state"], "stopped")

    def test_a_forced_reading_that_ends_late(self):
        def start(n, clock):
            t = threading.Thread(target=n.state, kwargs={"force": True})
            t.start()
            return t

        self.assert_stopped(self.late_reading(start))

    def test_a_background_reading_that_ends_late(self):
        def start(n, clock):
            clock[0] += 60  # stale: state() answers at once and reads again behind
            before = set(threading.enumerate())
            n.state()
            clock[0] -= 60
            new = set(threading.enumerate()) - before
            return mock.Mock(join=lambda timeout: [t.join(timeout) for t in new])

        self.assert_stopped(self.late_reading(start))


if __name__ == "__main__":
    unittest.main()
