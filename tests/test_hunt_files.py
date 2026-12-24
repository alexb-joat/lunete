# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt on the sources area: the project folder watcher on odd names, odd files and races.

Temporary folders only, no network. Each test says what a user would see if it failed.
"""

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from lunete.sources import (
    FileWatcher,
)


class FileWatcherEdgesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name).resolve()

    def test_a_file_name_that_is_not_utf8_gives_an_event_the_page_can_encode(self):
        try:
            bad = os.fsdecode(b"caf\xe9.txt")  # a Latin-1 name on a UTF-8 system; Windows can't decode it
            (self.root / bad).write_text("hi\n")
        except (OSError, UnicodeDecodeError):
            self.skipTest("this system refuses non-UTF-8 names")
        w = FileWatcher(self.root)
        [f] = w.snapshot()
        json.dumps(f, ensure_ascii=False).encode("utf-8")
        self.assertEqual(f["lines"], 1)  # the file is still read under its real name
        (self.root / bad).write_text("hi\nthere\n")
        os.utime(self.root / bad, ns=(1, 1))
        [ev] = w.poll()
        json.dumps(ev, ensure_ascii=False).encode("utf-8")  # lone surrogates make this raise
        self.assertEqual((ev["type"], ev["added"]), ("file_changed", 1))
        (self.root / bad).unlink()
        [ev] = w.poll()
        self.assertEqual(ev["type"], "file_deleted")
        json.dumps(ev, ensure_ascii=False).encode("utf-8")

    def test_a_file_that_turns_binary_then_back_reports_each_change(self):
        f = self.root / "a.dat"
        f.write_text("one\ntwo\n")
        w = FileWatcher(self.root)
        w.snapshot()
        f.write_bytes(b"\0\1\2" * 10)
        os.utime(f, ns=(2, 2))
        [ev] = w.poll()
        self.assertEqual(ev["type"], "file_changed")
        self.assertNotIn("added", ev)
        f.write_text("one\ntwo\nthree\n")
        os.utime(f, ns=(3, 3))
        [ev] = w.poll()
        self.assertEqual((ev["added"], ev["removed"]), (3, 0))  # nothing held for the binary version: all lines are new

    def test_a_file_that_grows_past_the_text_limit_stops_counting_lines(self):
        f = self.root / "big.txt"
        f.write_text("x\n")
        w = FileWatcher(self.root)
        w.snapshot()
        f.write_text("x\n" * 150_000)
        os.utime(f, ns=(5, 5))
        [ev] = w.poll()
        self.assertEqual(ev["type"], "file_changed")
        self.assertNotIn("lines", ev)
        f.write_text("x\n")
        os.utime(f, ns=(6, 6))
        [ev] = w.poll()
        self.assertEqual(ev["lines"], 1)

    def test_a_sensitive_file_is_never_read(self):
        (self.root / ".env").write_text("TOKEN=abc\nB=2\n")
        w = FileWatcher(self.root)
        with mock.patch("lunete.sources._read_text", side_effect=AssertionError("read a sensitive file")):
            [f] = w.snapshot()
            self.assertTrue(f["sensitive"])
            self.assertIsNone(f["lines"])
            (self.root / ".env").write_text("TOKEN=abcd\n")
            os.utime(self.root / ".env", ns=(7, 7))
            [ev] = w.poll()
        self.assertNotIn("added", ev)

    def test_a_file_replaced_by_a_folder_and_back_is_a_delete_and_a_create(self):
        p = self.root / "x"
        p.write_text("a\n")
        w = FileWatcher(self.root)
        w.snapshot()
        p.unlink()
        p.mkdir()
        (p / "inner.txt").write_text("1\n")
        evs = {(e["type"], e["path"]) for e in w.poll()}
        self.assertEqual(evs, {("file_deleted", "x"), ("file_created", "x/inner.txt")})
        (p / "inner.txt").unlink()
        p.rmdir()
        p.write_text("b\n")
        evs = {(e["type"], e["path"]) for e in w.poll()}
        self.assertEqual(evs, {("file_deleted", "x/inner.txt"), ("file_created", "x")})

    def test_deleted_and_recreated_between_polls_with_the_same_contents_is_quiet_or_a_change_never_a_crash(self):
        p = self.root / "a.txt"
        p.write_text("a\nb\n")
        w = FileWatcher(self.root)
        w.snapshot()
        p.unlink()
        p.write_text("a\nb\n")
        os.utime(p, ns=(9, 9))
        self.assertEqual(w.poll(), [])  # same contents: no event

    def test_a_file_that_vanishes_between_the_listing_and_the_stat_is_skipped(self):
        for n in ("a.txt", "b.txt"):
            (self.root / n).write_text("x\n")
        w = FileWatcher(self.root)
        real = os.stat

        def vanish(path, *a, **k):
            if str(path).endswith("a.txt"):
                raise FileNotFoundError(2, "gone")
            return real(path, *a, **k)

        with mock.patch("lunete.sources.os.stat", vanish):
            self.assertEqual([f["path"] for f in w.snapshot()], ["b.txt"])

    def test_a_file_that_vanishes_between_the_stat_and_the_read_is_not_an_error(self):
        (self.root / "a.txt").write_text("x\n")
        w = FileWatcher(self.root)
        w.snapshot()
        with mock.patch.object(Path, "read_bytes", side_effect=FileNotFoundError(2, "gone")):
            (self.root / "a.txt").write_text("x\ny\n")
            os.utime(self.root / "a.txt", ns=(11, 11))
            [ev] = w.poll()
        self.assertEqual(ev["type"], "file_changed")

    def test_names_with_newlines_and_unicode_round_trip(self):
        names = ["日本語.txt", "emoji 😀.md", "a b.py"]
        if os.name != "nt":  # Windows refuses a newline in a file name
            names.append("line\nbreak.txt")
        for n in names:
            (self.root / n).write_text("x\n")
        w = FileWatcher(self.root)
        self.assertEqual({f["path"] for f in w.snapshot()}, set(names))
        self.assertEqual(w.poll(), [])

    def test_a_new_file_sorting_first_in_a_full_tree_is_not_a_deletion_of_the_last(self):
        with mock.patch("lunete.sources.MAX_FILES", 3):
            for n in ("b", "c", "d"):
                (self.root / n).write_text("x\n")
            w = FileWatcher(self.root)
            w.snapshot()
            (self.root / "a").write_text("x\n")
            evs = w.poll()
            self.assertEqual([(e["type"], e["path"]) for e in evs], [("file_created", "a")])
            self.assertEqual(w.poll(), [])

    def test_the_root_vanishing_reports_deletes_not_a_traceback(self):
        (self.root / "a.txt").write_text("x\n")
        w = FileWatcher(self.root)
        w.snapshot()
        (self.root / "a.txt").unlink()
        self.root.rmdir()
        self.assertEqual([e["type"] for e in w.poll()], ["file_deleted"])
        self.dir._finalizer.detach()  # the folder is already gone


@unittest.skipUnless(hasattr(os, "mkfifo"), "needs named pipes")
class NamedPipeTest(unittest.TestCase):
    """Opening a pipe that nobody writes to waits for ever: with one in the project, Lunete never started."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name).resolve()
        (self.root / "a.txt").write_text("x\n")
        self.pipe = self.root / "pipe"

    def soon(self, look):
        """What look() returns. A look that hangs fails the test, and its reader is let go."""
        got = []
        t = threading.Thread(target=lambda: got.append(look()), daemon=True)
        t.start()
        t.join(5)
        if t.is_alive():
            os.close(os.open(self.pipe, os.O_WRONLY | os.O_NONBLOCK))  # the waiting reader sees the end of the file
            t.join(5)
            self.fail("the watcher waits for someone to write to the pipe")
        return got[0]

    def test_a_pipe_that_is_there_at_the_start_is_listed_and_not_opened(self):
        os.mkfifo(self.pipe)
        files = self.soon(FileWatcher(self.root).snapshot)
        self.assertEqual([(f["path"], f["lines"]) for f in files], [("a.txt", 1), ("pipe", None)])

    def test_a_pipe_that_comes_later_does_not_stop_the_watching(self):
        w = FileWatcher(self.root)
        w.snapshot()
        os.mkfifo(self.pipe)
        self.assertEqual([(e["type"], e["path"]) for e in self.soon(w.poll)], [("file_created", "pipe")])
        (self.root / "a.txt").write_text("x\ny\n")
        self.assertEqual([(e["type"], e["path"], e["added"]) for e in self.soon(w.poll)], [("file_changed", "a.txt", 1)])

    def test_a_file_that_becomes_a_pipe_does_not_stop_the_watching(self):
        self.pipe.write_text("x\n")
        w = FileWatcher(self.root)
        w.snapshot()
        self.pipe.unlink()
        os.mkfifo(self.pipe)
        self.assertEqual([(e["type"], e["path"]) for e in self.soon(w.poll)], [("file_changed", "pipe")])


if __name__ == "__main__":
    unittest.main()
