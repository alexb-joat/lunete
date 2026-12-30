# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Shell tools that are not called Bash. Each input shape is copied from the program's documentation or source, read
25 December 2026; none of these programs was run.

- Claude Code (code.claude.com/docs/en/hooks, "PowerShell" and "Match Monitor commands"): `tool_input.command`.
- Grok Build terminal (xai-org/grok-build at 2bdd1d6, hooks/src/event.rs; tools/src/implementations).
- Grok Build Agents Window, formerly Cursor (docs.grok.com/build/agents-window/hooks, "preToolUse").
- Devin CLI (docs.devin.ai/cli/extensibility/hooks/overview, the PreToolUse input example).
"""

from __future__ import annotations

import json
import re
import subprocess
import unittest
from unittest import mock

from lunete import gate, gate_hook
from lunete import gate_install as gi
from tests.test_gate import RM, ask_body, temp_home
from tests.test_gate_fixes import hook_env  # noqa: F401  (same plain environment as the other hook tests)

CLAUDE_POWERSHELL = {"hook_event_name": "PreToolUse", "tool_name": "PowerShell", "permission_mode": "default",
                     "tool_input": {"command": RM, "description": "Delete the build folder"}}
CLAUDE_MONITOR = {"hook_event_name": "PreToolUse", "tool_name": "Monitor", "permission_mode": "default",
                  "tool_input": {"command": RM, "description": "watch", "timeout_ms": 300000}}
GROK_TUI = {"hookEventName": "pre_tool_use", "hook_event_name": "PreToolUse", "sessionId": "s1", "session_id": "s1",
            "cwd": "/project", "permissionMode": "default", "permission_mode": "default",
            "toolName": "run_terminal_command", "tool_name": "run_terminal_command",
            "toolInput": {"command": RM}, "tool_input": {"command": RM}, "toolInputTruncated": False}
GROK_AGENTS = {"tool_name": "Shell", "tool_input": {"command": RM, "working_directory": "/project"},
               "tool_use_id": "abc123", "cwd": "/project"}
DEVIN = {"hook_event_name": "PreToolUse", "tool_name": "exec", "tool_input": {"command": RM},
         "session_id": "3f8d1c2a", "prompt_id": "b71e9d40"}


def with_name(call: dict, name: str) -> dict:
    return {**call, "tool_name": name}


class OtherShells(unittest.TestCase):
    def setUp(self):
        self.home = temp_home(self)  # no server.json: nobody can be asked, so a held command gets the fallback
        self.asked: list[dict] = []

    def answer(self, call: dict, kind: str | None = None) -> dict | None:
        def asker(home, body):
            self.asked.append(body)
            if kind is None:
                raise gate_hook.Unanswered("down")
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": kind,
                                           "permissionDecisionReason": "a person answered"}}
        out = gate_hook.run(json.dumps(call), lambda: self.home, asker)
        return json.loads(out) if out else None

    def decision(self, out: dict) -> str:
        return out["hookSpecificOutput"]["permissionDecision"]

    def test_each_documented_shell_is_held(self):
        calls = [CLAUDE_POWERSHELL, CLAUDE_MONITOR, GROK_TUI, GROK_AGENTS, DEVIN,
                 with_name(GROK_TUI, "run_terminal_cmd"), with_name(GROK_TUI, "bash"), with_name(GROK_TUI, "monitor")]
        for call in calls:
            with self.subTest(tool=call["tool_name"]):
                self.asked.clear()
                out = self.answer(call, "deny")
                self.assertEqual([b["command"] for b in self.asked], [RM])
                self.assertEqual(self.decision(out), "deny")

    def test_a_harmless_command_says_nothing(self):
        for call in (CLAUDE_POWERSHELL, GROK_TUI, DEVIN):
            self.assertIsNone(self.answer({**call, "tool_input": {"command": "echo lunete"}}))
        self.assertEqual(self.asked, [])

    def test_devin_gets_the_refusal_it_reads(self):
        """Devin documents only a top-level `decision`: "block". The Claude Code shape alone may be ignored."""
        for kind in ("deny", None):
            out = self.answer(DEVIN, kind)
            self.assertEqual(out["decision"], "block")
            self.assertTrue(out["reason"])
        self.assertNotIn("decision", self.answer(DEVIN, "allow"))

    def test_other_programs_are_never_told_to_ask(self):
        """Devin has no "ask", and the Agents Window does not enforce it: either would run the command."""
        for call in (DEVIN, GROK_AGENTS, GROK_TUI):
            self.asked.clear()
            call = {**call, "permission_mode": "default"}
            self.assertEqual(self.decision(self.answer(call)), "deny")
            self.assertIsNone(self.asked[0]["permission_mode"])
            self.assertEqual(self.decision(self.answer(call, "ask")), "deny")
        self.assertEqual(self.decision(self.answer(CLAUDE_POWERSHELL)), "ask")  # Claude Code can ask

    def test_a_command_too_long_to_be_sent_is_refused(self):
        """Grok Build sends an input over 128 KB as one cut string (event.rs, truncate_payload)."""
        out = self.answer({**GROK_TUI, "tool_input": '{"command":"echo xxxx [truncated]'})
        self.assertEqual(self.decision(out), "deny")

    def test_an_unknown_shell_with_a_command_goes_through_the_rules(self):
        for tool_input in ({"command": RM}, {"cmd": RM}, {"command": "rm", "args": ["-rf", "build"]}):
            with self.subTest(tool_input=tool_input):
                call = {"tool_name": "mcp__desk__run_shell", "tool_input": tool_input}
                self.assertEqual(self.decision(self.answer(call, "deny")), "deny")
        self.assertIsNone(self.answer({"tool_name": "mcp__desk__run_shell", "tool_input": {"command": "ls"}}))

    def test_an_unknown_shell_that_cannot_be_read_gets_one_line(self):
        out = self.answer({"tool_name": "mcp__iterm__terminal_send", "tool_input": {"text": "x"}})
        self.assertEqual(list(out), ["systemMessage"])
        self.assertIn("mcp__iterm__terminal_send", out["systemMessage"])
        self.assertNotIn("\n", out["systemMessage"])

    def test_an_unknown_shell_that_sends_a_list_is_held(self):
        """mcp-shell-server's `shell_execute` takes `command` as an array (its server.py, read 26 December 2026)."""
        for command in (["rm", "-rf", "build"], ["bash", "-c", RM], ["ls", "-l", "&&", "true"], ["cd /tmp", RM]):
            with self.subTest(command=command):
                self.asked.clear()
                out = self.answer({"tool_name": "mcp__shell__shell_execute", "tool_input": {"command": command}}, "deny")
                if command[0] == "ls":
                    self.assertIsNone(out)
                else:
                    self.assertEqual(self.decision(out), "deny")
        for command in (["rm", 1], [], {"run": RM}):
            with self.subTest(command=command):
                out = self.answer({"tool_name": "mcp__shell__shell_execute", "tool_input": {"command": command}})
                self.assertEqual(list(out), ["systemMessage"])

    def test_an_empty_command_does_not_hide_cmd(self):
        for empty in ("", " ", "\n", [], [""], None):
            for cmd in (RM, ["rm", "-rf", "build"]):
                with self.subTest(command=empty, cmd=cmd):
                    self.asked.clear()
                    out = self.answer({"tool_name": "mcp__srv__shell", "tool_input": {"command": empty, "cmd": cmd}}, "deny")
                    self.assertEqual(self.decision(out), "deny")
                    self.assertEqual((self.asked[0]["command"], self.asked[0].get("unread")), (RM, None))

    def test_a_cmd_beside_a_command_is_named(self):
        """Nothing tells which of the two the server runs: `command` is judged, and the other one is said to be unread."""
        call = {"tool_name": "mcp__srv__shell", "tool_input": {"command": "ls", "cmd": RM}}
        self.assertEqual(self.answer(call), {"systemMessage": "Lunete checked only a part of mcp__srv__shell: it can't read its cmd."})
        self.assertEqual(self.asked, [])
        call["tool_input"] = {"command": RM, "cmd": "ls", "args": "x"}
        self.answer(call, "deny")
        self.assertEqual(self.asked[0]["unread"], ["cmd", "args"])
        self.assertEqual(gate.Request(self.asked[0], 60).view(True)["unread"], ["cmd", "args"])
        for same in ("ls", "", " ", [], None):
            with self.subTest(cmd=same):
                call["tool_input"] = {"command": "ls", "cmd": same}
                self.assertIsNone(self.answer(call))

    def test_a_command_of_another_kind_beside_cmd_is_named(self):
        for odd in ({"run": RM}, {}, 7):
            with self.subTest(command=odd):
                self.asked.clear()
                call = {"tool_name": "mcp__srv__shell", "tool_input": {"command": odd, "cmd": "ls"}}
                self.assertEqual(self.answer(call), {"systemMessage": "Lunete checked only a part of mcp__srv__shell: it can't read its command."})
                call["tool_input"]["cmd"] = RM
                self.answer(call, "deny")
                self.assertEqual((self.asked[0]["command"], self.asked[0].get("unread")), (RM, ["command"]))
                self.assertEqual(gate.Request(self.asked[0], 60).view(True)["unread"], ["command"])

    def test_a_cmd_that_cannot_be_read_does_not_hide_args(self):
        for empty in ("", " ", [""]):
            for cmd in ([{"a": 1}], [["ls"]], ["ls", 1], {"a": 1}, 7):
                with self.subTest(command=empty, cmd=cmd):
                    self.asked.clear()
                    out = self.answer({"tool_name": "mcp__srv__shell",
                                       "tool_input": {"command": empty, "cmd": cmd, "args": ["rm", "-rf", "build"]}}, "deny")
                    self.assertEqual(self.decision(out), "deny")
                    self.assertEqual(self.asked[0]["unread"], ["cmd"])

    def test_the_parts_of_a_call_that_are_not_read(self):
        for more, parts in (({}, []), ({"args": []}, []), ({"args": ["-l", "src"]}, []), ({"args": None, "script": ""}, []),
                            ({"args": "-l src"}, ["args"]), ({"args": {"path": "src"}}, ["args"]), ({"args": ["-l", 1]}, ["args"]),
                            ({"args": [["-l"]]}, ["args"]), ({"script": "echo hi"}, ["script"]), ({"script": ["echo hi"]}, ["script"]),
                            ({"args": "-l", "script": "echo hi"}, ["args", "script"])):
            with self.subTest(more=more):
                self.assertEqual(gate_hook.unread_parts("mcp__srv__shell", {"command": "ls", **more}), parts)
                self.assertEqual(gate_hook.unread_parts("Bash", {"command": "ls", **more}), [])  # its input is documented
        self.assertEqual(gate_hook.unread_parts("mcp__srv__shell", "ls"), [])

    def test_a_harmless_command_with_an_unread_part_gets_one_line(self):
        for more, words in (({"args": "-l"}, "args"), ({"script": "echo hi"}, "script"),
                            ({"args": "-l", "script": "echo hi"}, "args and script")):
            with self.subTest(more=more):
                out = self.answer({"tool_name": "mcp__srv__shell", "tool_input": {"command": "ls", **more}})
                self.assertEqual(out, {"systemMessage": f"Lunete checked only a part of mcp__srv__shell: it can't read its {words}."})
        self.assertEqual(self.asked, [])  # said, not held
        self.assertIsNone(self.answer({"tool_name": "Bash", "tool_input": {"command": "ls", "script": "echo hi"}}))

    def test_a_held_call_carries_its_unread_parts_to_the_card(self):
        for more, parts in (({"args": "x", "script": "echo hi"}, ["args", "script"]), ({"args": ["x"]}, None)):
            with self.subTest(more=more):
                self.asked.clear()
                self.answer({"tool_name": "mcp__srv__shell", "tool_input": {"command": RM, **more}}, "deny")
                self.assertEqual(self.asked[0].get("unread"), parts)
                self.assertEqual(gate.Request(self.asked[0], 60).view(True)["unread"], parts or [])

    def test_the_server_keeps_only_the_parts_it_knows(self):
        for sent, kept in ((["script", "args"], ["args", "script"]), (["args", "args", "<b>", 1, None, ["args"]], ["args"]),
                           ("args", []), ({"args": 1}, []), (7, []), (None, [])):
            with self.subTest(sent=sent):
                self.assertEqual(gate.Request({**ask_body(RM), "unread": sent}, 60).view(True)["unread"], kept)

    def test_a_delete_with_an_unread_part_is_not_measured(self):
        """The part nobody read can name more to delete, so a size on the card would be too small."""
        folder = self.home / "project"
        (folder / "build").mkdir(parents=True)
        body = {"command": RM, "cwd": str(folder)}
        read, part = gate.Request(body, 60), gate.Request({**body, "unread": ["args"]}, 60)
        self.assertEqual((read.preview is None, read.unmeasured), (False, False))
        self.assertEqual((part.preview, part.unmeasured), (None, True))

    def test_a_list_with_a_space_in_the_program_path_is_held(self):
        calls = ({"command": ["/opt/my tools/git", "reset", "-q", "--hard"]},
                 {"command": ["/opt/my tools/rm", "x", "-rf"]},
                 {"command": ["/opt/my tools/git", "push", "origin", "main", "--force"]},
                 {"command": ["/opt/my tools/git"], "args": ["reset", "--hard"]})
        for tool_input in calls:
            with self.subTest(tool_input=tool_input):
                out = self.answer({"tool_name": "mcp__shell__shell_execute", "tool_input": tool_input}, "deny")
                self.assertEqual(self.decision(out), "deny")

    def test_a_skill_line_that_nobody_can_approve_is_not_run(self):
        """The PreSkillShellCommand payload (hooks page, read 26 December 2026). Claude Code treats "ask" as "deny" there."""
        call = {"hook_event_name": "PreSkillShellCommand", "tool_name": "Bash", "permission_mode": "default",
                "tool_input": {"command": RM}, "command_name": "tidy", "command_source": "projectSettings"}
        self.assertIn(self.decision(self.answer(call)), ("ask", "deny"))
        self.assertEqual(self.decision(self.answer(call, "deny")), "deny")

    def test_tools_that_are_not_shells_are_left_alone(self):
        for name, tool_input in (("Edit", {"command": RM}), ("mcp__github__create_issue", {"title": RM}),
                                 ("Monitor", {"ws": {"url": "wss://example.invalid"}})):
            self.assertIsNone(self.answer({"tool_name": name, "tool_input": tool_input}))
        self.assertEqual(self.asked, [])


class Matcher(unittest.TestCase):
    def setUp(self):
        self.home = temp_home(self)
        self.path = self.home / "settings.json"
        self.lines: list[str] = []

    def install(self) -> list:
        self.assertEqual(gi.install(self.path, self.home, yes=True, out=self.lines.append), 0)
        return json.loads(self.path.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]

    def test_the_matcher_reaches_every_shell(self):
        matcher = self.install()[0]["matcher"]
        for name in ("Bash", "PowerShell", "Monitor", "Shell", "exec", "bash", "monitor", "run_terminal_command",
                     "run_terminal_cmd", "mcp__desk__run_shell", "mcp__win__PowerShell", "mcp__x__execute_command"):
            self.assertTrue(re.search(matcher, name), name)
        for name in ("Read", "Edit", "Write", "BashOutput", "mcp__github__create_issue"):
            self.assertFalse(re.search(matcher, name), name)

    def old_install(self) -> list:
        groups = self.install()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["hooks"]["PreToolUse"][0]["matcher"] = "Bash"
        self.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.lines.clear()
        return groups

    def test_install_widens_the_matcher_of_an_earlier_version(self):
        new = self.old_install()
        self.assertEqual(self.install(), new)
        self.assertIn("PowerShell", "\n".join(self.lines))

    def test_status_says_an_earlier_matcher_is_narrow(self):
        self.old_install()
        gi.status(self.path, self.home, out=self.lines.append)
        self.assertIn("PowerShell", "\n".join(self.lines))


class SkillLines(unittest.TestCase):
    """A skill's or slash command's !`command` lines fire PreSkillShellCommand, never PreToolUse (hooks page, read
    26 December 2026), from Claude Code 2.1.332."""

    def setUp(self):
        self.home = temp_home(self)
        self.path = self.home / "settings.json"
        self.lines: list[str] = []

    def install(self, version: str | None = "2.1.358 (Claude Code)\n") -> dict:
        ran = subprocess.CompletedProcess([], 0, stdout=version or "", stderr="")
        with mock.patch.object(gi, "_claude_path", lambda: "claude" if version else None), \
                mock.patch.object(gi.subprocess, "run", lambda *a, **kw: ran):
            self.assertEqual(gi.install(self.path, self.home, yes=True, out=self.lines.append), 0)
        return json.loads(self.path.read_text(encoding="utf-8"))["hooks"]

    def said(self) -> str:
        return "\n".join(self.lines)

    def test_install_writes_the_hook_for_skill_lines(self):
        hooks = self.install()
        [group] = hooks["PreSkillShellCommand"]
        [hook] = group["hooks"]
        self.assertEqual(group["matcher"], "Bash|PowerShell")
        self.assertEqual(hook, {**hooks["PreToolUse"][0]["hooks"][0], "onFailure": "block"})

    def test_an_older_or_unknown_claude_code_gets_no_skill_hook_and_is_told(self):
        for version in ("2.1.331 (Claude Code)\n", "something else", None):
            with self.subTest(version=version):
                self.lines.clear()
                self.assertNotIn("PreSkillShellCommand", self.install(version))
                self.assertIn("2.1.332", self.said())

    def test_status_and_the_page_say_an_earlier_install_leaves_skill_lines_open(self):
        self.install(None)
        self.lines.clear()
        gi.status(self.path, self.home, out=self.lines.append)
        self.assertIn("skill", self.said())
        self.assertIn("skill", gi.state(self.path, self.home, user_settings=self.home / "none.json")["missed"])

    def test_the_page_says_an_earlier_matcher_is_narrow(self):
        self.install()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["hooks"]["PreToolUse"][0]["matcher"] = "Bash"
        self.path.write_text(json.dumps(data), encoding="utf-8")
        missed = gi.state(self.path, self.home, user_settings=self.home / "none.json")["missed"]
        self.assertIn("may not be held", missed)
        self.assertIn("gate install", missed)
        self.assertNotIn("skill", missed)

    def test_a_current_install_has_nothing_to_report(self):
        self.install()
        self.assertIsNone(gi.state(self.path, self.home, user_settings=self.home / "none.json")["missed"])
        self.lines.clear()
        self.install()
        self.assertIn("Already installed", self.said())

    def test_install_adds_the_skill_hook_to_an_earlier_install(self):
        self.install(None)
        self.assertIn("PreSkillShellCommand", self.install())

    def test_remove_takes_the_skill_hook_out_too(self):
        self.path.write_text('{"model": "x"}\n', encoding="utf-8")
        self.install()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["model"] = "y"  # edited since, so `remove` edits out its own entries
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(gi.remove(self.path, self.home, out=self.lines.append), 0)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"model": "y"})


if __name__ == "__main__":
    unittest.main()
