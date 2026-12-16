# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A Claude Code session that waits on a permission prompt: the Notification hook writes it down
(lunete/permission_prompts.py), and the watcher lists it and raises one "stalls" alert (lunete/sources.py)."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

from lunete import permission_prompts as pp
from lunete.alerts import Alerter
from lunete.sources import ClaudeCodeWatcher, claude_code_project_dir

REPO = Path(__file__).resolve().parent.parent


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def event(transcript: Path, *, kind: str = "permission_prompt", message: str = "Claude needs your permission to use Bash",
          session: str = "s1", cwd: str = "/work/shop") -> str:
    """The Notification hook's input, in the shape the hooks docs give (code.claude.com/docs/en/hooks, 15 Dec 2026)."""
    return json.dumps({"session_id": session, "transcript_path": str(transcript), "cwd": cwd,
                       "hook_event_name": "Notification", "message": message, "notification_type": kind})


def turn(kind: str, at: float) -> str:
    return json.dumps({"type": kind, "timestamp": iso(at), "message": {"role": kind, "content": "x"}}) + "\n"


class Record(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.file = self.home / pp.FILE

    def test_a_permission_prompt_is_one_private_line_with_the_message_masked(self):
        secret = "sk-ant-" + "a" * 40
        self.assertTrue(pp.record(self.home, event(Path("/t/s1.jsonl"), message=f"needs permission {secret}"), now=100.0))
        [line] = self.file.read_text().splitlines()
        r = json.loads(line)
        # the transcript path as Claude Code wrote it: with backslashes on Windows
        self.assertEqual((r["at"], r["session"], r["transcript"], r["cwd"]), (100.0, "s1", str(Path("/t/s1.jsonl")), "/work/shop"))
        self.assertNotIn(secret, r["message"])
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)

    def test_other_notifications_and_bad_input_write_nothing(self):
        for raw in (event(Path("/t/s1.jsonl"), kind="idle_prompt"), "", "{not json", "[1]",
                    json.dumps({"notification_type": "permission_prompt"})):  # no transcript: nothing to match it to
            self.assertFalse(pp.record(self.home, raw), raw)
        self.assertFalse(self.file.exists())

    def test_the_file_stays_under_its_cap_and_keeps_the_newest_lines(self):
        for i in range(400):
            pp.record(self.home, event(Path(f"/t/{i:04d}" + "x" * 900 + ".jsonl")), now=float(i))
        self.assertLessEqual(self.file.stat().st_size, pp.MAX_BYTES)
        rows = pp.read(self.file)
        self.assertEqual(rows[-1]["at"], 399.0)
        self.assertGreater(len(rows), 10)

    def test_the_cli_writes_the_line_and_always_exits_0(self):
        for raw, lines in ((event(Path("/t/s1.jsonl")), 1), ("{broken", 1)):
            p = subprocess.run([sys.executable, "-m", "lunete", "gate", "notify", "--home", str(self.home)], input=raw,
                               capture_output=True, text=True, cwd=REPO, timeout=60)
            self.assertEqual((p.returncode, p.stdout), (0, ""), p.stderr)
            self.assertEqual(len(self.file.read_text().splitlines()), lines)


class Waiting(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.claude_home = Path(tempfile.mkdtemp())
        self.dir = claude_code_project_dir(self.root, self.claude_home)
        self.dir.mkdir(parents=True)
        self.home = Path(tempfile.mkdtemp())
        self.got = []
        self.w = ClaudeCodeWatcher(self.root, self.claude_home)
        self.w.prompts_file = self.home / pp.FILE
        self.w.alerter = Alerter(self.got.append, None, None)
        self.now = time.time()

    def transcript(self, name: str, *lines: str, folder: Path | None = None) -> Path:
        p = (folder or self.dir) / f"{name}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("".join(lines))
        return p

    def asked(self, transcript: Path, at: float, **kw) -> None:
        pp.record(self.home, event(transcript, **kw), now=at)

    def alerts(self):
        self.w.poll()
        return [e for e in self.got if e.get("type") == "alert"]

    def test_a_session_waiting_on_a_prompt_is_listed_until_its_transcript_moves_on(self):
        t = self.transcript("s1", turn("user", self.now - 60), turn("assistant", self.now - 30))
        self.asked(t, self.now - 24)
        [row] = self.w.waiting_permissions(now=self.now)
        self.assertEqual((row["session"], row["worktree"], row["cwd"], row["at"]), ("s1", None, "/work/shop", self.now - 24))
        self.assertIn("permission", row["message"])
        with t.open("a") as f:
            f.write(turn("user", self.now - 5))  # the answer: a tool result (or a refusal) after the prompt
        self.assertEqual(self.w.waiting_permissions(now=self.now), [])

    def test_other_projects_old_prompts_and_missing_transcripts_are_not_listed(self):
        elsewhere = self.transcript("o1", turn("assistant", self.now - 30), folder=self.claude_home / "projects" / "-other")
        self.asked(elsewhere, self.now - 24, session="o1")
        old = self.transcript("s2", turn("assistant", self.now - 3 * 86400))
        self.asked(old, self.now - 2 * 86400, session="s2")
        self.asked(self.dir / "gone.jsonl", self.now - 24, session="gone")
        self.assertEqual(self.w.waiting_permissions(now=self.now), [])
        self.w.prompts_file = None  # no hook folder known: nothing, and no error
        self.assertEqual(self.w.waiting_permissions(now=self.now), [])

    def test_a_worktree_session_is_named_and_the_newest_prompt_of_a_session_counts(self):
        wt = self.root / ".claude" / "worktrees" / "fix-cart"
        wt.mkdir(parents=True)
        t = self.transcript("w1", turn("assistant", self.now - 100), folder=claude_code_project_dir(wt, self.claude_home))
        self.asked(t, self.now - 90, session="w1", message="first")
        self.asked(t, self.now - 20, session="w1", message="second")
        [row] = self.w.waiting_permissions(now=self.now)
        self.assertEqual((row["worktree"], row["message"]), ("fix-cart", "second"))

    def test_each_prompt_of_this_project_raises_one_stalls_alert(self):
        t = self.transcript("s1", turn("assistant", self.now - 30))
        elsewhere = self.transcript("o1", folder=self.claude_home / "projects" / "-other")
        self.assertEqual(self.alerts(), [])
        self.asked(t, self.now - 24)
        self.asked(elsewhere, self.now - 24, session="o1")
        alerts = self.alerts()
        self.assertEqual(len(self.alerts()), 1)  # polling again never repeats it
        self.assertEqual([(a["severity"], a["source"]) for a in alerts], [("medium", "stalls")])
        self.assertEqual(alerts[0]["title"], "Claude Code waits for a permission answer")
        self.assertEqual(alerts[0]["data"]["session"], "s1")


if __name__ == "__main__":
    unittest.main()
