# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The hook's command line on Windows. Claude Code starts it through Git Bash, or PowerShell when Git Bash isn't
installed (code.claude.com/docs/en/hooks, "Exec form and shell form", read 26 Dec 2026), so backslashes, quotes and
spaces must survive both. The tests that need no Windows run everywhere; the last class runs real shells on Windows."""

import ast
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate_install as gi

from .test_gate_fixes import hook_env, temp_home

RM = json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm -rf /"}, "permission_mode": "bypassPermissions",
                 "session_id": "s", "cwd": "."})
PY = r"C:\Users\ann\AppData\Local\Programs\Python\Python312\python.exe"


def find_bash() -> str | None:
    """Git Bash on Windows (never System32's bash.exe, which is WSL); the usual bash elsewhere."""
    if os.name != "nt":
        return shutil.which("bash")
    git = shutil.which("git")
    bash = Path(git).resolve().parent.parent / "bin" / "bash.exe" if git else None
    return str(bash) if bash and bash.is_file() else None


BASH = find_bash()


def bash_words(command: str) -> list[str]:
    """The words Git Bash hands the program, as bash itself splits the line."""
    p = subprocess.run([BASH, "-c", "printf '%s\\0' " + command], capture_output=True, check=True, timeout=30)
    return p.stdout.decode("utf-8").split("\0")[:-1]


@unittest.skipUnless(BASH, "needs bash")
class AsGitBashReadsItTest(unittest.TestCase):
    def test_a_windows_python_path_keeps_its_separators(self):
        line = gi.windows_line(PY, gi.launcher_code(r"C:\Python312\Lib\site-packages"), ["gate", "check", "--limit", "330"])
        words = bash_words(line)
        self.assertEqual(words[0], PY.replace("\\", "/"))
        self.assertEqual(words[1], "-Ic")
        self.assertEqual(words[3:], ["gate", "check", "--limit", "330"])

    def test_the_code_reaches_python_as_it_was_written_whatever_the_folder_is_called(self):
        folder = "C:\\Users\\Ann Lee\\it's $HOME `id` %PATH% !x! \"q\" \u00e9 \U0001f680\\new\\tab\\Users"
        code = gi.launcher_code(folder, windows=True)
        self.assertFalse(set(code) & set('"$`%!\\') - {"\\"}, code)
        self.assertNotIn("\\\\", code)  # bash would halve it
        self.assertTrue(code.isascii())
        self.assertEqual(bash_words(gi.windows_line(PY, code, []))[2], code)
        literal = code.split("] + [", 1)[1].split("]; import runpy", 1)[0]
        self.assertEqual(ast.literal_eval(literal), folder.replace("\\", "/"))

    def test_a_data_folder_with_a_space_stays_one_word(self):
        line = gi.windows_line(PY, "pass", ["gate", "check", "--home", r"C:\Users\Ann Lee\data (2)"])
        self.assertEqual(bash_words(line)[-1], "C:/Users/Ann Lee/data (2)")

    def test_a_data_folder_that_a_shell_would_rewrite_is_refused(self):
        for bad in (r"C:\a$b", r"C:\a`b", r"C:\100% x"):
            with self.assertRaises(gi.InstallError, msg=bad):
                gi.windows_line(PY, "pass", ["--home", bad])

    def test_the_written_line_holds_a_risky_command(self):
        home = temp_home(self)
        line = gi.windows_line(sys.executable, gi.launcher_code(windows=True),
                               ["gate", "check", "--home", str(home), "--limit", "1"])
        p = subprocess.run([BASH, "-c", line], input=RM, capture_output=True, text=True, timeout=60, cwd=home,
                           env=hook_env(home), check=False)
        self.assertEqual(json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"], "deny", p.stderr)


class SpacesInThePythonPathTest(unittest.TestCase):
    PROGRAM = r"C:\Program Files\Python312\python.exe"

    def test_the_short_name_is_used_when_windows_has_one(self):
        line = gi.windows_line(self.PROGRAM, "pass", [], short=lambda p: r"C:\PROGRA~1\Python312\python.exe")
        self.assertEqual(line, 'C:/PROGRA~1/Python312/python.exe -Ic "pass"')

    def test_without_one_the_line_is_powershells_and_the_entry_says_so(self):
        line = gi.windows_line(self.PROGRAM, "pass", [], short=lambda p: None)
        self.assertEqual(line, "& 'C:/Program Files/Python312/python.exe' -Ic \"pass\"")
        self.assertEqual(gi.entry(line, 9), {"type": "command", "command": line, "timeout": 9, "shell": "powershell"})
        self.assertNotIn("shell", gi.entry("/usr/bin/python3 -Ic pass", 9))

    def test_a_quote_in_the_path_is_doubled_for_powershell(self):
        line = gi.windows_line("C:\\O'Brien x\\python.exe", "pass", [], short=lambda p: None)
        self.assertTrue(line.startswith("& 'C:/O''Brien x/python.exe' "), line)


class RecognisedTest(unittest.TestCase):
    """What `gate status` and `gate install` make of the lines, with Windows chosen by the module's own switch."""

    def setUp(self):
        self.home = temp_home(self)
        patch = mock.patch.object(gi, "_windows", lambda: True)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_new_line_is_lunetes_own_and_its_parts_are_found(self):
        command = gi.hook_command(None, 330)
        self.assertTrue(gi.HOOK_RE.search(command), command)
        self.assertTrue(gi.NOTIFY_RE.search(gi.notify_command(None)))
        have = {"command": command}
        self.assertIsNone(gi.missing_part(have))
        self.assertIsNone(gi.unstartable(have))
        gone = {"command": command.replace("] + ['", "] + ['/no/such/place")}
        self.assertIn("no", gi.missing_part(gone))

    def test_a_hand_written_hook_whose_lunete_is_gone_is_told(self):
        have = {"command": f"{sys.executable} -m lunete gate check"}
        for found in (True, False):
            with self.subTest(found), mock.patch.object(gi, "_finds_lunete", return_value=found):
                self.assertEqual(gi.missing_part(have), None if found else f"the package lunete for {sys.executable}")

    def test_an_older_windows_line_is_called_unstartable_and_renewed(self):
        old = subprocess.list2cmdline([PY, "-Ic", gi.launcher_code(r"C:\x", windows=False), "gate", "check", "--home", str(self.home.resolve())])
        self.assertTrue(gi.unstartable({"command": old}))
        settings = self.home / "claude" / "settings.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": old, "timeout": 450}]}]}}))
        said = []
        with mock.patch.object(gi, "missing_part", lambda have: None):  # the Windows program isn't on this machine
            state = gi.state(settings, self.home, user_settings=self.home / "none.json")
            self.assertEqual(state["hook"], "broken")
            project = self.home / "project"
            (project / ".claude").mkdir(parents=True)
            held, lines = gi.holding(self.home, settings, folders=[project])
            self.assertIs(held, False, lines)
            self.assertIn("without Git Bash it blocks every shell call", lines[0])
            status = []
            gi.status(settings, self.home, out=status.append, user_settings=self.home / "none.json")
            self.assertNotIn("as if approvals were off", "\n".join(status))
            self.assertEqual(gi.install(settings, self.home, yes=True, out=said.append,
                                        user_settings=self.home / "none.json"), 0)
            self.assertEqual(gi.state(settings, self.home, user_settings=self.home / "none.json")["hook"], "installed")
        written = json.loads(settings.read_text())["hooks"]["PreToolUse"]
        commands = [h["command"] for g in written for h in g["hooks"]]
        self.assertEqual(len(commands), 1, commands)
        self.assertIsNone(gi.unstartable({"command": commands[0]}))
        self.assertIn("Git Bash", "\n".join(said))

    def test_the_skill_hook_gets_the_same_line_and_an_old_one_is_renewed(self):
        settings = self.home / "claude" / "settings.json"
        settings.parent.mkdir()
        with mock.patch.object(gi, "claude_version", lambda: gi.SKILL_SINCE), \
                mock.patch.object(gi, "missing_part", lambda have: None), \
                mock.patch.object(gi, "hook_command", lambda home, limit=None: "& 'C:\\Py 3\\python.exe' -Ic run_module('lunete') gate check"):
            self.assertEqual(gi.install(settings, self.home, yes=True, out=lambda _: None,
                                        user_settings=self.home / "none.json"), 0)
            skill = json.loads(settings.read_text())["hooks"][gi.SKILL_EVENT][0]["hooks"][0]
            self.assertEqual((skill.get("shell"), skill.get("onFailure")), ("powershell", "block"), skill)
        old = subprocess.list2cmdline([PY, "-Ic", gi.launcher_code(r"C:\x", windows=False), "gate", "check", "--home", str(self.home.resolve())])
        data = json.loads(settings.read_text())
        data["hooks"][gi.SKILL_EVENT][0]["hooks"][0] = {"type": "command", "command": old, "timeout": 450, "onFailure": "block"}
        settings.write_text(json.dumps(data))
        with mock.patch.object(gi, "missing_part", lambda have: None):
            missed = gi.state(settings, self.home, user_settings=self.home / "none.json")["missed"]
            self.assertIn("skill or slash command", missed or "")
            self.assertEqual(gi.install(settings, self.home, yes=True, out=lambda _: None,
                                        user_settings=self.home / "none.json"), 0)
        renewed = json.loads(settings.read_text())["hooks"][gi.SKILL_EVENT][0]["hooks"][0]
        self.assertIsNone(gi.unstartable(renewed), renewed)
        self.assertEqual(renewed.get("onFailure"), "block")


class ElsewhereTest(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "the Linux and macOS line")
    def test_the_linux_and_macos_line_is_what_it_was(self):
        import shlex
        self.assertEqual(gi.hook_command(None, 330),
                         shlex.join([sys.executable, "-Ic", gi.launcher(), "gate", "check", "--limit", "330"]))
        self.assertIn('("", ".")', gi.launcher())
        self.assertIsNone(gi.unstartable({"command": "python3 -m lunete gate check"}))


@unittest.skipUnless(os.name == "nt", "real Windows shells")
class OnWindowsTest(unittest.TestCase):
    """The installed line, started the two ways Claude Code starts a hook there."""

    def deny(self, argv: list[str], home: Path):
        # Windows' own variables stay, as in Claude Code: without PATHEXT, PowerShell likely opens a program in a window of
        # its own and hands back none of its output.
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")} | hook_env(home)
        p = subprocess.run(argv, input=RM, capture_output=True, text=True, timeout=120, cwd=home, env=env, check=False)
        self.assertIn('"deny"', p.stdout, f"exit {p.returncode}: {p.stderr}")

    def test_git_bash_and_powershell_both_start_it(self):
        home = temp_home(self)
        (home / "settings.json").write_text('{"approvals": {"wait_seconds": 1}}')
        with mock.patch.dict(os.environ, {"LUNETE_HOME": str(home)}):
            command = gi.hook_command(home, 1)
        if "shell" not in gi.entry(command, 1):
            self.assertTrue(BASH, "Git Bash not found")
            self.deny([BASH, "-c", command], home)
        self.deny(["powershell", "-NoProfile", "-NonInteractive", "-Command", command], home)


if __name__ == "__main__":
    unittest.main()
