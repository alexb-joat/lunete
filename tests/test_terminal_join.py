# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A terminal whose shell output never ends still gives its slot back.

The thread that reads the shell can outlive the shell: a program the shell left in a session of its own keeps the
terminal open. Closing a tab then waits a moment for that thread and goes on.
"""
from __future__ import annotations

import threading
import unittest
from unittest import mock

from lunete import terminal
from lunete.terminal import OP_CLOSE, Terminal


class HeldShell:
    """A shell that is gone while something else still holds its terminal: read() doesn't return."""

    def __init__(self, *a, **kw):
        self.release, self.closed = threading.Event(), threading.Event()

    def read(self) -> bytes:
        self.release.wait(10)
        return b""

    def wait(self) -> int:
        return 0

    def stop(self) -> None:
        pass

    def close(self) -> None:
        self.closed.set()


class Tab:
    """The browser's end: it closes at once."""

    closed = False

    def send(self, *a, **kw) -> None:
        pass

    def close(self, *a, **kw) -> None:
        pass

    def recv(self):
        return OP_CLOSE, b""


class TerminalJoinTest(unittest.TestCase):
    def test_closing_a_tab_does_not_rest_on_a_timed_thread_join(self):
        """CPython 3.13 and early 3.14 can turn Thread.join(timeout) into an endless wait (python/cpython#161712)."""
        shell = HeldShell()
        returned = threading.Event()
        term = Terminal(".", owner=None)

        def bridge():
            term._bridge(Tab(), [80, 24], terminal.Plan(["sh"], None, "", False, None))
            returned.set()

        join = threading.Thread.join
        # Either shell class, whichever this system would start.
        with mock.patch.object(terminal, "pty", object()), mock.patch.object(terminal, "PosixShell", lambda *a, **kw: shell), \
                mock.patch.object(threading.Thread, "join", lambda thread, timeout=None: join(thread)):
            threading.Thread(target=bridge, daemon=True).start()
            try:
                self.assertTrue(returned.wait(5), "the terminal session waits for the reader for ever")
                self.assertTrue(shell.closed.is_set())
            finally:
                shell.release.set()
                returned.wait(5)


if __name__ == "__main__":
    unittest.main()
