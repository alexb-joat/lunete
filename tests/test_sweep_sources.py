# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Sources that change under the reader: copied sessions, trimmed and replaced files, odd lines, folders out of reach."""

import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from lunete import alerts, board, codex, server, sources, usage
from lunete import permission_prompts as pp
from lunete import team as team_view

DEEP = '{"a":' * 100_000 + "1" + "}" * 100_000  # nested past what the parser can hold


def turn(i: int, at: float) -> str:
    when = datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")
    return json.dumps({"type": "assistant", "uuid": f"u{i}", "timestamp": when, "message": {
        "id": f"m{i}", "model": "claude-x", "usage": {"input_tokens": 5, "output_tokens": 7},
        "content": [{"type": "tool_use", "name": "Bash", "id": f"t{i}", "input": {"command": "ls"}}]}}) + "\n"


class Alerts:
    def __init__(self):
        self.got = []

    def raise_(self, *a, **kw):
        self.got.append(kw.get("fingerprint"))


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = self.tmp / "project"
        self.root.mkdir()
        self.dir = sources.claude_code_project_dir(self.root, self.tmp / "claude")
        self.dir.mkdir(parents=True)

    def watcher(self):
        return sources.ClaudeCodeWatcher(self.root, self.tmp / "claude")


class CopiedSessions(Base):
    def test_a_fork_of_an_old_session_brings_only_its_new_turns(self):
        now = time.time()
        old = "".join(turn(i, now - 86400 + i) for i in range(50))
        (self.dir / "a.jsonl").write_text(old)
        w = self.watcher()
        (self.dir / "b.jsonl").write_text(old + turn(99, time.time() + 1))
        kinds = [e["type"] for e in w.poll()]
        self.assertEqual((kinds.count("ai_call"), kinds.count("command")), (1, 1))

    def test_a_time_without_a_zone_hides_no_new_turn(self):
        # read as local time, a UTC stamp looks hours old east of Greenwich
        w = self.watcher()
        line = json.loads(turn(1, time.time()))
        line["timestamp"] = datetime.fromtimestamp(time.time() - 5 * 3600).isoformat()
        (self.dir / "b.jsonl").write_text(json.dumps(line) + "\n")
        self.assertEqual([e["type"] for e in w.poll()], ["ai_call", "command"])

    def test_a_rewritten_transcript_brings_only_its_new_turns(self):
        old = [turn(i, time.time() - 86400 + i) for i in range(50)]
        first = json.dumps({"type": "summary", "summary": "s" * 400}) + "\n"
        for name, text in (("shorter", "".join(old[:-1])), ("another first line", first + "".join(old))):
            with self.subTest(name):
                p = self.dir / "a.jsonl"
                p.write_text("".join(old))
                w = self.watcher()
                p.write_text(text)
                self.assertEqual(w.poll(), [])
                with p.open("a") as f:
                    f.write(turn(98, time.time()))
                self.assertEqual([e["type"] for e in w.poll()], ["ai_call", "command"])  # added after the rewrite
                p.write_text("".join(old[:3]) + turn(98, time.time()) + turn(99, time.time()))
                self.assertEqual([e["type"] for e in w.poll()], ["ai_call", "command"])  # added by the rewrite, 98 said once
                p.write_text(first + turn(97, time.time()))
                self.assertEqual([e["type"] for e in w.poll()], ["ai_call", "command"])

    def test_a_clock_set_back_does_not_hide_new_sessions(self):
        w = self.watcher()
        back = time.time() - 3600
        (self.dir / "b.jsonl").write_text(turn(1, back))
        with mock.patch.object(sources.time, "time", return_value=back):
            self.assertEqual([e["type"] for e in w.poll()], ["ai_call", "command"])


class TrimmedPrompts(Base):
    def test_prompts_from_before_the_watch_raise_no_alert_when_the_file_is_trimmed(self):
        now = time.time()

        def prompt(i, at):
            pp.record(self.tmp, json.dumps({"notification_type": "permission_prompt", "session_id": f"s{i}", "message": "m" * 280,
                                            "transcript_path": str(self.dir / f"s{i}.jsonl"), "cwd": str(self.root)}), at)
        f, n = self.tmp / pp.FILE, 0
        while n == 0 or f.stat().st_size < pp.MAX_BYTES - 300:
            prompt(n, now - 7200 + n)
            n += 1
        w = self.watcher()
        w.alerter, w.prompts_file = Alerts(), f
        w.poll()
        before = f.stat().st_size
        for i in range(n, n + 3):
            prompt(i, time.time() + 1)
        self.assertLess(f.stat().st_size, before)  # it was trimmed
        w.poll()
        self.assertEqual(len(w.alerter.got), 3)


class OddLines(Base):
    def test_a_line_nested_too_deep_costs_only_itself(self):
        log = self.tmp / "d.jsonl"
        log.write_text("")
        w = sources.TrioditisWatcher(log, {})
        log.write_text(DEEP + '\n{"model":"m"}\n')
        self.assertEqual(len(w.poll()), 1)
        c = self.watcher()
        (self.dir / "a.jsonl").write_text('{"type":"assistant","x":' + DEEP + "}\n" + turn(1, time.time() + 1))
        self.assertEqual(len(c.poll()), 2)

    def test_the_waiting_lists_survive_a_line_nested_too_deep(self):
        p = self.dir / "a.jsonl"
        p.write_text('{"type":"user","x":' + '{"a":' * 100_000 + "1" + "}" * 100_001 + "\n" + turn(1, 1000.0))
        self.assertEqual(self.watcher().waiting_stalls(), [])
        self.assertTrue(sources.moved_on_since(p, 0))
        p.write_text('{"type":"ai-title","x":' + '{"a":' * 100_000 + "1" + "}" * 100_001 + "\n")
        self.assertIsNone(sources.session_title(p))

    def test_the_other_readers_lose_only_the_line_nested_too_deep(self):
        with self.subTest("codex"):
            day = self.tmp / "codex/sessions/2026/12/25"
            day.mkdir(parents=True)
            p = day / "rollout-a.jsonl"
            p.write_text(json.dumps({"type": "session_meta", "payload": {"cwd": str(self.root)}}) + "\n")
            w = codex.CodexWatcher(self.root, self.tmp / "codex")
            with p.open("a") as f:
                f.write('{"type":"event_msg","k":"CommandExecution","payload":' + DEEP + "}\n")
                f.write(json.dumps({"type": "event_msg", "payload": {"type": "item_completed", "item": {
                    "type": "CommandExecution", "id": "c1", "command": "ls", "cwd": str(self.root), "status": "completed"}}}) + "\n")
            self.assertEqual([e["type"] for e in w.poll()], ["command"])
        with self.subTest("refused requests"):
            log = self.tmp / "security.jsonl"
            log.write_text("")
            got = Alerts()
            r = alerts.TrioditisSecurityWatcher(log, got)
            log.write_text(DEEP + '\n{"client":"192.0.2.7","reason":"bad key"}\n')
            r.poll()
            self.assertEqual(len(got.got), 1)
        p = self.dir / "a.jsonl"
        p.write_text('{"type":"assistant","k":"tool_use","message":' + DEEP + "}\n" + turn(1, time.time()))
        with self.subTest("tools on the Dashboard"):
            board.AgentTools(lambda: [p])._read(time.time())
        with self.subTest("token use"):
            self.assertEqual(usage.ClaudeUsage(self.dir)._parse(p)["turns"], 1)

    def test_numbers_that_are_not_json_never_reach_the_page(self):
        log = self.tmp / "d.jsonl"
        log.write_text("")
        w = sources.TrioditisWatcher(log, {})
        log.write_text('{"model":"m","status":Infinity,"latency_ms":NaN,"local":NaN}\n{"model":"m","status":200,"latency_ms":12.5,"local":true}\n')
        odd, good = w.poll()
        json.dumps(odd, allow_nan=False)
        self.assertEqual((good["status"], good["latency_ms"], good["local"]), (200, 12.5, True))

    def test_only_a_call_marked_local_costs_nothing(self):
        prices = {"m": {"input": 1.0, "output": 1.0}}
        costs = [sources.TrioditisWatcher(self.tmp / "d.jsonl", prices)._event(
            {"model": "m", "local": local, "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0}})["cost"] for local in (True, "false")]
        self.assertEqual(costs[0], 0.0)
        self.assertNotEqual(costs[1], 0.0)


class ReplacedFiles(Base):
    def test_a_log_replaced_by_a_longer_one_is_read_from_its_start(self):
        log = self.tmp / "log"
        log.write_text("old1\nold2\n")
        t = sources.Tail(log)
        (self.tmp / "new").write_text("new1\nnew2\nnew3\n")
        os.replace(self.tmp / "new", log)
        self.assertEqual(t.lines(), ["new1", "new2", "new3"])


class FoldersOutOfReach(Base):
    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, "needs folder permissions that hold")
    def test_a_folder_that_cannot_be_read_for_a_moment_is_not_a_deletion(self):
        sub = self.root / "sub" / "deep"
        sub.mkdir(parents=True)
        (sub / "a.txt").write_text("a\n")
        (self.root / "b.txt").write_text("b\n")
        w = sources.FileWatcher(self.root)
        w.snapshot()
        (self.root / "sub").chmod(0)
        try:
            (self.root / "b.txt").unlink()
            self.assertEqual([(e["type"], e["path"]) for e in w.poll()], [("file_deleted", "b.txt")])
        finally:
            (self.root / "sub").chmod(0o755)
        self.assertEqual(w.poll(), [])

    def test_many_folders_out_of_reach_do_not_slow_the_look(self):
        w = sources.FileWatcher(self.root)
        old = {f"shut/d{i}/f.txt": (1, 1) for i in range(3000)}
        w.state = {**old, "shutter/f.txt": (1, 1), "gone.txt": (1, 1)}
        w.unread = [f"shut/d{i}" for i in range(3000)]
        now = {}
        start = time.process_time()
        w._keep_unread(now)
        self.assertLess(time.process_time() - start, 0.2)  # comparing each file with each folder took 0.4 s, this 0.01
        self.assertEqual(now, old)
        for unread, kept in ((["shut"], old), (["gone.txt"], {"gone.txt": (1, 1)}), (["."], w.state), ([], {})):
            now, w.unread = {}, unread
            w._keep_unread(now)
            self.assertEqual(now, kept)


class SavedSessions(Base):
    def write(self, n: int) -> Path:
        f = self.tmp / "sessions"
        f.mkdir()
        now = time.time()
        p = f / "20261225-010101-p.jsonl"
        p.write_text("".join(json.dumps({"id": i + 1, "ts": now - n + i, "type": "command"}) + "\n" for i in range(n)))
        return p

    def test_a_restart_after_a_long_session_shows_its_newest_events(self):
        n = server.MAX_EVENTS + 5000
        h = server.load_history(self.write(n).parent)
        self.assertEqual((len(h), h[-1]["id"]), (server.HISTORY_EVENTS, n))

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, "needs file permissions that hold")
    def test_a_saved_session_that_cannot_be_read_does_not_stop_the_start(self):
        p = self.write(3)
        p.chmod(0)
        self.assertEqual(server.load_history(p.parent), [])

    def test_a_number_that_is_not_json_in_a_saved_session_becomes_empty(self):
        p = self.write(1)
        p.write_text(json.dumps({"ts": time.time(), "type": "ai_call", "cost": float("nan")}) + "\n")
        self.assertEqual([e["cost"] for e in server.load_history(p.parent)], [None])


class TeammateClocks(Base):
    def looks(self, behind_s: float) -> list[tuple[int, list[str]]]:
        """What this computer says every 30 s for two hours about a teammate whose clock is `behind_s` behind and who has
        a permission prompt waiting: how many teammates it lists, whose clock it names, and in `self.listed` how many
        stops it shows."""
        now, shared = 1_800_000_000.0, self.tmp / "shared"
        shared.mkdir()
        teams = []
        for name, at in (("Ana", now), ("Bo", now - behind_s)):
            (self.tmp / name).mkdir()
            waiting = [{"session": "abcd1234", "agent": "Claude Code", "at": at - 1200, "message": "x"}] if name == "Bo" else []
            teams.append(team_view.Team(self.tmp / name, permissions=lambda waiting=waiting, **_: waiting))
            teams[-1].setup(str(shared), "long passphrase", name, now=at, new_team=True)
        out, self.listed = [], []
        for i in range(240):
            teams[1].tick(now=now + i * 30 - behind_s)
            s = teams[0].status(now=now + i * 30)
            out.append((s["teammates"], s["clock_behind"]))
            self.listed.append(len(teams[0].view(now=now + i * 30)["stops"]))
        return out

    def test_a_clock_nearly_half_an_hour_behind_is_said_and_does_not_come_and_go(self):
        looks = self.looks(28 * 60)
        self.assertEqual({(n, *b) for n, b in looks[-120:]}, {(1, "Bo")})

    def test_a_prompt_waiting_at_a_teammate_whose_clock_runs_behind_stays_listed(self):
        for minutes in (26, 28, 33):
            with self.subTest(minutes=minutes):
                self.setUp()
                self.looks(minutes * 60)
                self.assertEqual(set(self.listed[-120:]), {1})

    def test_a_clock_twenty_minutes_behind_is_still_shown_all_the_time(self):
        self.assertEqual({(n, *b) for n, b in self.looks(20 * 60)}, {(1,)})


if __name__ == "__main__":
    unittest.main()
