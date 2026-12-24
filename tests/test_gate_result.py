# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""What happened after Allow: the result of an allowed command, read from the session's transcript."""

import json
import threading
import time
import unittest

from lunete import gate, gate_result
from tests.test_gate import ask_body, temp_home

SESSION = "0b7e1f7c-made-up"
MASK_ME = "sk-ant-api03-" + "MADEUP" * 6  # shaped like a key so that it gets masked; it opens nothing


def result_line(tool_id, text="", error=False, **more) -> str:
    """A Bash tool result as Claude Code 2.1 writes it: the block in the message, the details beside it."""
    return json.dumps({"type": "user", "sessionId": SESSION, "timestamp": "2026-12-24T08:00:00Z",
                       "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool_id,
                                                                "content": text, "is_error": error}]},
                       "toolUseResult": text if error else {"stdout": text, "stderr": "", "interrupted": False, **more}})


class ResultTest(unittest.TestCase):
    def setUp(self):
        self.home = temp_home(self)
        self.projects = temp_home(self) / "projects"
        self.file = self.projects / "-work-shop" / f"{SESSION}.jsonl"
        self.file.parent.mkdir(parents=True)
        self.file.write_text("", encoding="utf-8")
        self.events = []
        self.gate = self.new_gate()

    def new_gate(self):
        g = gate.Gate(self.home, wait=lambda: 30, publish=self.events.append, transcripts=self.projects)
        g.follow_s = 0.02
        self.addCleanup(g.close)
        return g

    def allow(self, tool_id="toolu_1", command="rm -rf build", decision="allow"):
        req = self.gate.submit({**ask_body(command, session=SESSION), "tool_use_id": tool_id})
        self.gate.decide(req.id, decision)
        return req

    def write(self, *lines, path=None):
        with (path or self.file).open("a", encoding="utf-8") as f:
            f.write("".join(x + "\n" for x in lines))

    def until(self, check, seconds=5):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if got := check():
                return got
            time.sleep(0.01)
        self.fail("it never happened")

    def result(self, n=1):
        return self.until(lambda: len(self.gate.results()) >= n and self.gate.results())[0]

    def test_a_command_that_ran_says_so_in_the_list_the_log_and_the_stream(self):
        req = self.allow()
        self.assertEqual(self.gate.results(), [])
        self.write(result_line("toolu_other", "not mine"), result_line("toolu_1", "removed"))
        r = self.result()
        self.assertEqual((r["id"], r["session"], r["state"], r["code"], r["line"]), (req.id, SESSION, "worked", None, ""))
        self.assertEqual(r["command"], "rm -rf build")
        # the Log row is written just after the list has the result
        row = self.until(lambda: next((x for x in self.gate.log_rows()["rows"][:1] if x["result"]), None))
        self.assertEqual((row["outcome"], row["result"]), ("allowed", {"state": "worked", "code": None, "line": ""}))
        event = self.until(lambda: [e for e in self.events if e["action"] == "result"])[0]
        self.assertEqual(event["item"], {"id": req.id, "session": SESSION})  # readable unpaired: which request, never what

    def test_a_failure_carries_its_exit_code_and_last_line_masked(self):
        self.allow()
        self.write(result_line("toolu_1", f"Exit code 128\nTo example.org\nfatal: refused for {MASK_ME}\n\n", error=True))
        r = self.result()
        self.assertEqual((r["state"], r["code"]), ("failed", 128))
        self.assertTrue(r["line"].startswith("fatal: refused for "))
        self.assertNotIn(MASK_ME, json.dumps(r) + (self.home / "gate.jsonl").read_text(encoding="utf-8"))

    def test_a_long_error_line_is_cut(self):
        self.allow()
        self.write(result_line("toolu_1", "Exit code 1\n" + "x" * 5000, error=True))
        self.assertLessEqual(len(self.result()["line"]), 220)

    def test_refused_stopped_background_and_unnumbered_errors_are_told_apart(self):
        cases = [("refused", result_line("t0", "The user doesn't want to proceed with this tool use. It was rejected.", error=True)),
                 ("refused", result_line("t1", "Permission to use Bash with command rm -rf build has been denied.", error=True)),
                 ("refused", result_line("t2", "<tool_use_error>InputValidationError: no command</tool_use_error>", error=True)),
                 ("failed", result_line("t3", "Command timed out after 2m 0s", error=True)),
                 ("stopped", result_line("t4", "", interrupted=True)),
                 ("background", result_line("t5", "", backgroundTaskId="b1"))]
        for i, (state, line) in enumerate(cases):
            with self.subTest(state=state, i=i):
                self.allow(f"t{i}")
                self.write(line)
                self.assertEqual(self.result(i + 1)["state"], state)

    def state_of(self, text, **more):
        """The outcome of one error result with this text, and none of the gate around it."""
        rec = json.loads(result_line("t", text, error=True))
        return gate_result.outcome_of({**rec, **more}, "t")

    def test_a_command_stopped_while_running_never_says_it_did_not_run(self):
        # wording of Claude Code 2.1.358
        rejected = "The user doesn't want to proceed with this tool use. The tool use was rejected (eg. if it was a file edit, the " \
                   "new_string was NOT written to the file). STOP what you are doing and wait for the user to tell you how to proceed."
        for text in (rejected + " Correction to the text above: this call was stopped while running, not refused before it ran. It may have "
                     "run in part or in full, and its changes may have been written.",
                     "Interrupted: the response that made this tool call was stopped by a safety classifier while the call was running; "
                     "it may have partially or fully completed.",
                     "Exit code 137\n[Request interrupted by user for tool use]\npartial output"):
            with self.subTest(text[:40]):
                self.assertEqual(self.state_of(text), {"state": "stopped", "code": None, "line": ""})
        self.assertEqual(self.state_of(rejected)["state"], "refused")

    def test_a_call_that_never_started_never_says_it_ran(self):
        for text in ("PreToolUse:Bash hook error: [guard.sh]: use the bin instead",
                     "Claude requested permissions to use Bash, but you haven't granted it yet.",
                     "Permission for this action was not settled: auto mode flagged it, and a new message ended the turn. The action did not "
                     "run, and the user did not decline it.",
                     "[Tool call skipped: the turn ended to deliver the message that follows before this call ran. Nothing refused it; "
                     "re-run it if still needed.]",
                     "Not started: this same command, in this directory, was moved to the background",
                     "Permission to use Bash with command " + "x" * 3000 + " has been denied."):
            with self.subTest(text[:40]):
                self.assertEqual(self.state_of(text)["state"], "refused")

    def test_an_error_lunete_cannot_read_is_not_called_a_failed_run(self):
        for text in ("Use the bin instead of rm.", "<tool_use_error>Cancelled: Claude ended the conversation</tool_use_error>",
                     "[Tool result missing due to internal error]", ""):
            with self.subTest(text):
                self.assertEqual(self.state_of(text)["state"], "unknown")

    def test_only_a_failed_commands_words_are_kept(self):
        for text in ("The user doesn't want to proceed with this tool use. To tell you how to proceed, the user said:\nask Ana first",
                     "Another hook's reason"):
            with self.subTest(text):
                self.assertEqual(self.state_of(text)["line"], "")

    def test_words_a_timed_out_command_printed_do_not_make_it_refused(self):
        self.assertEqual(self.state_of("Command timed out after 2m 0s\nftp: access was denied, retrying")["state"], "failed")
        self.assertEqual(self.state_of("ftp: access was denied, retrying\nCommand timed out after 2m 0s")["state"], "failed")

    def line_of(self, printed):
        return self.state_of("Exit code 1\n" + printed)["line"]

    def test_a_secret_in_colour_or_with_invisible_characters_is_masked(self):
        for printed, secret in (("\x1b[31mAKIA" + "MADEUPMADEUP1234\x1b[0m denied", "MADEUP"), ("password\x1b[0m: made-up-word", "made-up-word"),
                                ("bad key \x1b[1;31msk-" + "MADEUPmadeup12345678\x1b[0m", "MADEUP"), ("to\u200bken=made-up-word", "made-up-word"),
                                ("https://bob:\x1b[0mmade-up-word@example.org", "made-up-word")):
            with self.subTest(printed):
                self.assertNotIn(secret, self.line_of(printed))
                self.assertIn("•••", self.line_of(printed))

    def test_a_secret_split_over_lines_is_masked(self):
        for printed in ("password:\nmade-up-word", MASK_ME + "\nmade-up-word", "--token\nmade-up-word",
                        "-----BEGIN PRIVATE KEY-----\n" + "A" * 64 + "\nmade-up-word=="):
            with self.subTest(printed):
                self.assertNotIn("made-up-word", self.line_of(printed))
        self.assertEqual(self.line_of("checking " + "a" * 40 + "\nrm: cannot remove 'x'"), "rm: cannot remove 'x'")

    def test_colour_markup_and_direction_marks_leave_plain_words(self):
        self.assertEqual(self.line_of("\x1b[31merror:\x1b[0m \u202e<b>no</b>\u202c\x07 \x1b]8;;https://example.org\x1b\\here\x1b]8;;\x1b\\"),
                         "error: <b>no</b> here")

    def test_the_line_is_the_commands_own_not_what_claude_code_adds(self):
        self.assertEqual(self.line_of("rm: no\nShell cwd was reset to /work/shop"), "rm: no")
        self.assertEqual(self.line_of("rm: no\n<sandbox_violations>\ndeny file-write\n</sandbox_violations>"), "rm: no")

    def test_hostile_output_is_read_in_a_blink(self):
        for printed in ("KEY" * 10_000, "a." * 15_000, "\x1b]" * 15_000, "-----BEGIN PRIVATE KEY-----" * 1000, "<sandbox_violations>" * 1500):
            with self.subTest(printed[:20]):
                start = time.monotonic()
                self.line_of(printed)
                self.assertLess(time.monotonic() - start, 1)

    def test_a_subagents_command_is_found_in_its_own_transcript(self):
        self.allow()
        sub = self.file.with_suffix("") / "subagents" / "agent-a1.jsonl"
        sub.parent.mkdir(parents=True)
        self.write(result_line("toolu_1", "ok"), path=sub)
        self.assertEqual(self.result()["state"], "worked")

    def test_a_background_or_stopped_command_is_told_by_its_text_when_there_are_no_details(self):
        """A subagent's transcript can lack `toolUseResult`; the texts are Claude Code 2.1.358's."""
        for state, text in (("background", "Command running in background with ID: b1. Output is being written to: /tmp/x"),
                            ("background", "Command was manually backgrounded by user with ID: b1"),
                            ("background", "Command did not complete within its 120s timeout and was moved to the background (ID: b1)"),
                            ("stopped", "one\n<error>Command was aborted before completion</error>"),
                            ("worked", "one\ntwo")):
            with self.subTest(text):
                rec = json.loads(result_line("t", text))
                self.assertEqual(gate_result.outcome_of({k: v for k, v in rec.items() if k != "toolUseResult"}, "t")["state"], state)
        self.assertEqual(gate_result.outcome_of(json.loads(result_line("t", "Command running in background with ID: said by echo")), "t")["state"],
                         "worked")

    def test_a_transcript_written_anew_and_shorter_is_read_from_its_start(self):
        self.write(result_line("toolu_0", "x" * 5000))
        self.allow()
        self.file.write_text(result_line("toolu_1", "ok") + "\n", encoding="utf-8")
        self.assertEqual(self.result()["state"], "worked")

    def test_half_written_and_broken_lines_wait_or_are_skipped(self):
        self.allow()
        line = result_line("toolu_1", "ok")
        with self.file.open("a", encoding="utf-8") as f:
            f.write('{"toolu_1": broken\n["toolu_1"]\n' + line[:60])
            f.flush()
            time.sleep(0.1)
            self.assertEqual(self.gate.results(), [])
            f.write(line[60:] + "\n")
        self.assertEqual(self.result()["state"], "worked")

    def test_a_denied_command_is_not_followed(self):
        self.allow(decision="deny")
        self.write(result_line("toolu_1", "denied", error=True))
        time.sleep(0.1)
        self.assertEqual(self.gate.results(), [])
        self.assertIsNone(self.gate.log_rows()["rows"][0]["result"])

    def test_a_restart_picks_up_what_was_still_running(self):
        self.allow()
        self.gate.close()
        self.write(result_line("toolu_1", "ok"))
        self.gate = self.new_gate()
        self.assertEqual(self.result()["state"], "worked")
        self.gate.close()
        self.gate = self.new_gate()  # known now: not followed or written again
        time.sleep(0.1)
        self.assertEqual((self.home / "gate.jsonl").read_text(encoding="utf-8").count('"result"'), 1)

    def test_the_same_command_asked_again_says_the_allowed_one_failed(self):
        self.allow("t0")
        self.write(result_line("t0", "Exit code 1\nrm: cannot remove 'build'", error=True))
        self.result()
        again = self.gate.submit({**ask_body("rm -rf build", session=SESSION), "tool_use_id": "t1"})
        self.assertEqual(again.view(True)["earlier"], {"times": 1, "state": "failed", "code": 1, "line": "rm: cannot remove 'build'"})
        self.gate.decide(again.id, "deny")
        for command, session in (("rm -rf dist", SESSION), ("rm -rf build", "another-session")):
            other = self.gate.submit({**ask_body(command, session=session), "tool_use_id": "t2"})
            self.assertIsNone(other.view(True)["earlier"])
            self.gate.decide(other.id, "deny")
        self.allow("t3")
        self.write(result_line("t3", "ok"))
        self.result(2)
        self.assertIsNone(self.allow("t4").view(True)["earlier"])  # it worked since: nothing to warn about

    def test_a_session_id_that_is_a_pattern_or_a_path_reads_nothing(self):
        for bad in ("*", "../x", "a/b", ""):
            with self.subTest(bad):
                req = self.gate.submit({**ask_body("rm -rf build", session=bad), "tool_use_id": "toolu_1"})
                self.gate.decide(req.id, "allow")
                self.assertEqual(self.gate.following(), 0)

    def test_without_a_transcripts_folder_nothing_is_followed_and_no_thread_starts(self):
        g = gate.Gate(temp_home(self), wait=lambda: 30)
        before = threading.active_count()
        req = g.submit(ask_body("rm -rf build"))
        self.assertEqual(g.decide(req.id, "allow")["outcome"], "allowed")
        self.assertEqual((threading.active_count(), g.results()), (before, []))


if __name__ == "__main__":
    unittest.main()
