# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, permission prompts: what `gate notify` does with any stdin, a prompts file that is full, unwritable or
written by many at once. Plan: the "Round plan" of the 16 Dec 2026 hunt."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from lunete import permission_prompts as pp
from lunete.sources import ClaudeCodeWatcher

REPO = Path(__file__).resolve().parent.parent
GOOD = {"notification_type": "permission_prompt", "transcript_path": "/t/s1.jsonl", "session_id": "s1", "cwd": "/w", "message": "m"}


def hook(home: Path, data: bytes | None, **kw) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ("LUNETE_HOME",)}
    env["PYTHONPATH"] = str(REPO)
    return subprocess.run([sys.executable, "-m", "lunete", "gate", "notify", "--home", str(home)], input=data, capture_output=True,
                          env=env, timeout=60, **kw)


class Record(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.file = self.home / pp.FILE

    def test_fields_of_the_wrong_type_are_written_as_empty_text(self):
        raw = json.dumps({**GOOD, "session_id": 5, "cwd": ["x"], "message": {"a": 1}})
        self.assertTrue(pp.record(self.home, raw, now=1.0))
        [r] = pp.read(self.file)
        self.assertEqual((r["session"], r["cwd"], r["message"]), ("", "", "Claude needs your permission"))

    def test_a_lone_surrogate_and_non_ascii_text_are_written_and_read_back(self):
        raw = json.dumps({**GOOD, "message": "caf\u00e9 \u4e2d\u6587 \ud800", "cwd": "/w/\u00fc"})
        self.assertTrue(pp.record(self.home, raw, now=1.0))
        [r] = pp.read(self.file)
        self.assertIn("caf", r["message"])

    def test_the_widest_possible_line_is_one_line_and_reads_back(self):
        wide = "\u4e2d" * 5000  # each escapes to six bytes in the file
        raw = json.dumps({**GOOD, "transcript_path": "/t/" + wide, "cwd": wide, "session_id": wide, "message": wide})
        self.assertTrue(pp.record(self.home, raw, now=1.0))
        self.assertEqual(len(self.file.read_bytes().splitlines()), 1)
        self.assertEqual(len(pp.read(self.file)), 1)

    def test_the_same_prompt_twice_is_two_lines(self):
        for _ in range(2):
            self.assertTrue(pp.record(self.home, json.dumps(GOOD), now=5.0))
        self.assertEqual(len(pp.read(self.file)), 2)

    def test_a_home_that_is_a_file_or_a_directory_in_the_way_returns_false(self):
        f = Path(tempfile.mkdtemp()) / "afile"
        f.write_text("x")
        self.assertFalse(pp.record(f, json.dumps(GOOD)))
        (self.home / pp.FILE).mkdir()
        self.assertFalse(pp.record(self.home, json.dumps(GOOD)))

    def test_a_read_only_folder_returns_false(self):
        os.chmod(self.home, 0o500)
        try:
            if os.access(self.home, os.W_OK):
                self.skipTest("this account can write into a read-only folder")
            self.assertFalse(pp.record(self.home, json.dumps(GOOD)))
        finally:
            os.chmod(self.home, 0o700)

    def test_the_file_never_grows_past_the_cap_by_more_than_a_line_and_keeps_the_newest(self):
        big = "x" * 250
        for i in range(2500):
            pp.record(self.home, json.dumps({**GOOD, "message": f"{i} {big}"}), now=float(i))
            self.assertLess(self.file.stat().st_size, pp.MAX_BYTES + 2000)
        rows = pp.read(self.file)
        self.assertEqual(rows[-1]["at"], 2499.0)
        self.assertEqual([r["at"] for r in rows], sorted(r["at"] for r in rows))
        self.assertEqual(len({r["at"] for r in rows}), len(rows))

    def test_many_writers_at_once_lose_no_line_and_tear_none(self):
        wide = "\u4e2d" * 1500  # about 9.5 KB a line: wider than the writer's buffer, so a naive append can interleave
        errors = []

        def writer(n):
            for i in range(5):
                try:
                    pp.record(self.home, json.dumps({**GOOD, "session_id": f"w{n}", "message": wide}), now=float(n * 1000 + i))
                except Exception as e:  # noqa: BLE001
                    errors.append(e)
        threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(errors, [])
        lines = self.file.read_bytes().splitlines()
        self.assertEqual(len(lines), 20)
        for ln in lines:
            json.loads(ln)

    def test_reading_survives_a_torn_last_line_a_cut_first_line_and_odd_values(self):
        good = json.dumps({"at": 5.0, "transcript": "/t/a.jsonl", "session": "s"})
        rows = [good, '{"at": true, "transcript": "/t/a.jsonl"}', '{"at": "5", "transcript": "/t"}', '{"at": 1e999, "transcript": "/t"}',
                '{"at": NaN, "transcript": "/t"}', "[]", "null", '{"at": 1, "transcript": ""}']
        self.file.write_text("tail of a cut line}\n" + "\n".join(rows) + '\n{"at": 9.0, "trans')
        got = pp.read(self.file)
        self.assertEqual(got[0]["at"], 5.0)
        w = ClaudeCodeWatcher(Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()))
        w.prompts_file = self.file
        self.assertEqual(w.waiting_permissions(now=6.0), [])  # a time that is no time lists nothing, and raises nothing


class Cli(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())

    def test_a_home_that_cannot_be_written_exits_0_silently(self):
        f = self.home / "afile"
        f.write_text("x")
        r = hook(f, json.dumps(GOOD).encode())
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))


if __name__ == "__main__":
    unittest.main()
