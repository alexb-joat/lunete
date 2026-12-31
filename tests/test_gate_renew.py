# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""One `gate install` renews an old hook. What it must not do: move a hook to another data folder or drop what the person
added without a yes typed by them, or say "Repaired." while an old command stays."""

import http.client
import json
import os
import shlex
import signal
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate, gate_hook
from lunete import gate_install as gi
from lunete.auth import issue_pair_code
from tests.test_gate import RM, hook_input, kind_of, temp_home, until
from tests.test_lunete import free_port

ROOT = Path(gi.__file__).resolve().parent.parent
# The launcher as 0.8.4 wrote it (git show v0.8.4:lunete/gate_install.py)
OLD = ('import sys, runpy; sys.path[:] = [p for p in sys.path if p not in ("", ".")] + [' + json.dumps(str(ROOT)) + ']; '
       'runpy.run_module("lunete", run_name="__main__", alter_sys=True)')


@unittest.skipIf(os.name == "nt", "the test writes POSIX-quoted commands")
class RenewTest(unittest.TestCase):
    """Only ever on temporary files, in a home folder of its own."""

    def setUp(self):
        self.person = temp_home(self)
        self.usual = self.person / ".lunete"
        self.usual.mkdir()
        self.other_home = temp_home(self)
        self.path = self.person / ".claude" / "settings.json"
        self.path.parent.mkdir()
        env = mock.patch.dict(os.environ, {"HOME": str(self.person)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("LUNETE_HOME", None)
        patcher = mock.patch.object(gi, "user_settings_path", lambda: self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.said = []

    def text(self):
        return "\n".join(self.said)

    def install(self, home=None, **kw):
        kw.setdefault("yes", True)
        self.said.clear()
        return gi.install(self.path, home or self.usual, out=lambda *a: self.said.append(" ".join(map(str, a))), **kw)

    def command(self, word="check", home=None, limit=True, start=None):
        """A hook's command as 0.8.4 wrote it."""
        argv = [sys.executable, "-c", OLD, "gate", word] if start is None else [sys.executable, *start, "gate", word]
        if home is not None:
            argv += ["--home", str(home)]
        if limit and word == "check":
            argv += ["--limit", "330"]
        return shlex.join(argv)

    def write(self, check, notify=None, **more):
        def group(matcher, command, timeout):
            return {"matcher": matcher, "hooks": [{"type": "command", "command": command, "timeout": timeout}]}
        data = {"hooks": {"PreToolUse": [group("Bash", check, 420)]}, **more}
        if notify:
            data["hooks"]["Notification"] = [group("permission_prompt", notify, 10)]
        self.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return self.path.read_bytes()

    def commands(self):
        hooks = json.loads(self.path.read_text(encoding="utf-8"))["hooks"]
        return [h["command"] for groups in hooks.values() for g in groups for h in g["hooks"]]

    def assert_renewed(self):
        self.assertIn("Repaired.", self.text())
        self.assertFalse(any(gi.old_launcher({"command": c}) for c in self.commands()), self.commands())

    def assert_refused(self, before, *say):
        self.assertEqual(self.path.read_bytes(), before, self.text())
        self.assertNotIn("Repaired", self.text())
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["settings.json"])  # no backup of nothing
        for words in ("Nothing was written", "--yes", *say):
            self.assertIn(words, self.text())

    def test_yes_renews_the_hook_of_0_8_4_where_the_data_folder_stays(self):
        self.write(self.command(), self.command("notify"))
        self.assertEqual(self.install(), 0, self.text())
        self.assert_renewed()

    def test_yes_renews_a_hook_that_names_the_folder_in_use(self):
        os.environ["LUNETE_HOME"] = str(self.other_home)
        self.write(self.command(home=self.other_home), self.command("notify", home=self.other_home))
        self.assertEqual(self.install(self.other_home), 0, self.text())
        self.assert_renewed()

    def test_naming_the_usual_folder_is_no_change(self):
        os.environ["LUNETE_HOME"] = str(self.usual)
        self.write(self.command(), self.command("notify"))
        self.assertEqual(self.install(), 0, self.text())
        self.assert_renewed()

    def test_yes_refuses_to_leave_the_folder_the_hook_names(self):
        before = self.write(self.command(home=self.other_home), self.command("notify", home=self.other_home))
        self.assertEqual(self.install(), 1)
        self.assert_refused(before, str(self.other_home), "answer y", f"gate install --home {self.other_home}")

    def test_yes_refuses_to_move_a_hook_from_the_usual_folder(self):
        os.environ["LUNETE_HOME"] = str(self.other_home)
        before = self.write(self.command())
        self.assertEqual(self.install(self.other_home), 1)
        self.assert_refused(before, "names no data folder", str(self.other_home))
        self.assertNotIn("To keep the data folder", self.text())  # Claude Code may have this LUNETE_HOME too

    def test_the_folder_set_in_the_settings_file_is_the_one_a_hook_uses(self):
        os.environ["LUNETE_HOME"] = str(self.usual)
        before = self.write(self.command(), env={"LUNETE_HOME": str(self.other_home)})
        self.assertEqual(self.install(), 1)
        self.assert_refused(before, str(self.other_home))

    def test_every_way_of_naming_the_folder_is_read(self):
        word = shlex.quote(str(self.other_home))
        for command in (self.command(limit=False) + f" --home={word}",
                        f"LUNETE_HOME={word} " + self.command(start=["-m", "lunete"])):
            with self.subTest(command[:20]):
                before = self.write(command)
                self.assertEqual(self.install(), 1, self.text())
                self.assertEqual(self.path.read_bytes(), before)

    def test_yes_refuses_for_the_permission_prompt_hook_too(self):
        before = self.write(self.command(), self.command("notify", home=self.other_home))
        self.assertEqual(self.install(), 1)
        self.assert_refused(before, str(self.other_home))

    def test_yes_refuses_for_a_hook_that_cannot_start_too(self):
        before = self.write(self.command(home=self.other_home).replace(shlex.quote(sys.executable), "/nowhere/python3"))
        self.assertEqual(self.install(), 1)
        self.assert_refused(before, str(self.other_home))

    def test_a_yes_typed_by_the_person_moves_it(self):
        self.write(self.command(home=self.other_home))
        self.assertEqual(self.install(yes=False, confirm=lambda _: True), 0, self.text())
        self.assertIn(f"The old hook used Lunete's data in {self.other_home}; the new one uses the usual folder.", self.text())
        self.assert_renewed()

    def test_without_a_terminal_it_does_not_send_a_moving_hook_to_yes(self):
        before = self.write(self.command(home=self.other_home))
        self.assertEqual(self.install(yes=False), 1)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertNotIn("Run again with --yes", self.text())
        self.assertIn("answer y", self.text())

    def test_yes_keeps_what_the_person_added_to_the_command(self):
        for command in (self.command() + " 2>>~/hook.log", self.command() + "; notify-send held",
                        "cd /tmp && " + self.command(), "nice -n 5 " + self.command(),
                        self.command(start=["-X", "utf8", "-m", "lunete"])):
            with self.subTest(command[-30:]):
                before = self.write(command)
                self.assertEqual(self.install(), 1, self.text())
                self.assert_refused(before, "didn't write", command)
                self.assertEqual(self.install(yes=False, confirm=lambda _: True), 0, self.text())
                self.assertIn("didn't write", self.text())
                for backup in self.path.parent.glob("*.lunete-backup-*"):
                    backup.unlink()

    def test_the_line_typed_by_hand_is_lunetes_own_shape(self):
        self.write(f"{shlex.quote(sys.executable)} -m lunete gate check")
        with mock.patch.object(gi, "_finds_lunete", return_value=True):
            self.assertEqual(self.install(), 0, self.text())
        self.assert_renewed()

    def test_the_windows_line_of_0_8_4_is_lunetes_own_shape(self):
        line = ('"C:\\Program Files\\Python\\python.exe" -c "import sys, runpy; sys.path[:] = [p for p in sys.path if p not in '
                '(\\"\\", \\".\\")] + [\\"C:\\\\x\\"]; runpy.run_module(\\"lunete\\", run_name=\\"__main__\\", '
                'alter_sys=True)" gate check --home "C:\\Users\\a b\\data" --limit 330')
        self.assertTrue(gi.lunetes_own(line))
        self.assertFalse(gi.lunetes_own(line + " > log.txt"))

    def test_no_repaired_while_an_older_hook_of_lunetes_stays(self):
        self.install()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [
            {"type": "command", "command": self.command(), "timeout": 420}]})
        self.path.write_text(json.dumps(data), encoding="utf-8")
        for _ in range(2):  # the first run adds nothing to it, and a second one must not call it done either
            self.assertEqual(self.install(), 1, self.text())
            self.assertNotIn("Repaired", self.text())
            self.assertNotIn("Already installed", self.text())
            self.assertIn("older hook", self.text())
            self.assertIn(self.command(), self.text())

    def test_no_repaired_when_only_the_matcher_of_one_hook_was_widened(self):
        self.install()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["hooks"]["PreToolUse"][0]["matcher"] = "Bash"
        data["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [
            {"type": "command", "command": self.command(), "timeout": 420}]})
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.install(), 1, self.text())
        self.assertNotIn("Repaired", self.text())
        self.assertEqual(json.loads(self.path.read_text())["hooks"]["PreToolUse"][0]["matcher"], gate_hook.MATCHER)

    def test_it_says_when_another_copy_of_lunete_takes_the_hook_over(self):
        copy = temp_home(self)
        (copy / "lunete").mkdir()
        (copy / "lunete" / "__main__.py").write_text("", encoding="utf-8")
        self.write(self.command().replace(json.dumps(str(ROOT)), json.dumps(str(copy))))
        self.assertEqual(self.install(), 0, self.text())
        self.assertIn(f"The old hook ran the Lunete in {copy}; the new one runs the one in {ROOT}.", self.text())

    def entry(self, command):
        return {"matcher": "Bash", "hooks": [{"type": "command", "command": command, "timeout": 420}]}

    def test_no_repaired_while_an_older_hook_stands_inside_another_shell_line(self):
        old, typed = self.command(limit=False), f"{shlex.quote(sys.executable)} -m lunete gate check"
        for line in ("sh -c " + shlex.quote(old), "sh -c " + shlex.quote(typed), f"({old})", f"{old}; exit $?", f"{old}||exit 2",
                     f"{old}>>/dev/null", "/opt/x/bin/lunete gate check", 'bash -c "exec lunete gate check"'):
            with self.subTest(line[-40:]):
                self.write(line)
                for _ in range(2):  # the first run puts a working hook beside it, the second finds both
                    self.assertEqual(self.install(), 1, self.text())
                    self.assertNotIn("Repaired", self.text())
                    self.assertNotIn("Already installed", self.text())
                    self.assertIn(f"take it out of the file: {line}", self.text())
                self.assertIn(line, self.commands())  # it isn't Lunete's to change
                self.said.clear()
                self.assertEqual(gi.remove(self.path, self.usual, out=self.said.append), 0)
                self.assertIn(f"take it out of the file: {line}", self.text())

    def test_no_repaired_while_a_script_starts_the_older_hook(self):
        script = self.person / "my hook.sh"
        typed = f'subprocess.run(["{sys.executable}", "-m", "lunete", "gate", "check"])'
        for text, says in ((f"#!/bin/sh\nexec {self.command()}\n", 1), (typed, 1), ("#!/bin/sh\nexec my-guard check\n", 0)):
            script.write_text(text, encoding="utf-8")
            for line in (f"sh {shlex.quote(str(script))}", shlex.quote(str(script)), "sh '~/my hook.sh'"):
                with self.subTest(text[:30], line=line[:8]):
                    self.write(line, self.command("notify"))
                    self.assertEqual(self.install(), says, self.text())
                    self.assertEqual("Repaired" in self.text(), not says, self.text())
                    self.assertEqual(f"take it out of the file: {line}" in self.text(), bool(says))
        self.write(f"sh {self.person}; cat /dev/zero /nowhere/x.sh")  # a folder, a device, a file that isn't there
        self.assertEqual(self.install(), 0, self.text())

    def test_remove_never_brings_an_older_hook_back(self):
        for check in ("sh -c " + shlex.quote(self.command(limit=False)), "echo mine"):
            with self.subTest(check[:8]):
                self.write(check, self.command("notify"))  # the file as it was before `gate install` holds a hook of Lunete's
                self.install()
                self.said.clear()
                self.assertEqual(gi.remove(self.path, self.usual, out=self.said.append), 0)
                self.assertEqual(self.commands(), [check])
                self.assertNotIn("exactly as it was", self.text())
                self.assertNotIn("`gate install` looks after", self.text())

    def test_only_what_runs_lunetes_own_hook_is_reported(self):
        for line in ("python3 ~/lunete/scripts/my_gate check", "~/tools/gate check --project lunete", "mylunete gate check",
                     "lunete-extra gate check", "lunete gate check-all", "python3 -m lunete gate status", "cd ~/lunete && make gate"):
            with self.subTest(line):
                self.write(line)
                self.assertEqual(self.install(), 0, self.text())
                self.assertNotIn("take it out", self.text())

    def test_a_current_hook_inside_a_wrapper_is_not_called_old(self):
        self.install()
        [current] = [c for c in self.commands() if "gate check" in c][:1]
        self.write("sh -c " + shlex.quote(current.split(" --limit")[0]))
        self.assertEqual(self.install(), 0, self.text())
        self.assertNotIn("take it out", self.text())

    def test_an_option_of_the_wrapper_is_not_pythons_own(self):
        py = shlex.quote(sys.executable)
        for start in ("xargs -I {} ", "env -I "):
            for line in (start + self.command(), f"{start}{py} -m lunete gate check"):
                with self.subTest(line[:40]):
                    before = self.write(line)
                    self.assertTrue(gi.old_launcher({"command": line}))
                    self.assertEqual(self.install(), 1, self.text())
                    self.assert_refused(before, "didn't write", line)
        for options in ("-I", "-I -X utf8", "-X utf8 -I", "-sI -B", "-I -Wignore"):
            with self.subTest(options):
                self.assertFalse(gi.old_launcher({"command": f"{py} {options} -m lunete gate check"}))
        self.assertFalse(gi.old_launcher({"command": self.command().replace(" -c ", " -X utf8 -I -c ")}))

    def test_yes_refuses_when_it_cannot_tell_which_folder_the_hook_asks(self):
        a, usual = str(self.other_home), str(self.usual)
        inside = "/" + os.path.relpath(a, "/")
        os.environ["LUNETE_HOME"] = a
        for tail in (f" --home={a}", " --home A", " --home ./A", " --home ''", f" --home {usual} --home {a}", f" --home {a} --home {a}",
                     ' --home "$HOME/A"', " --home $HOME/A", " --home `pwd`/A", ' --home "$(pwd)"', " --home /*" + inside[2:], " --home '~+/A'"):
            for word in ("check", "notify"):
                with self.subTest(tail, word=word):
                    odd = self.command(word, limit=False) + tail
                    before = self.write(odd) if word == "check" else self.write(self.command(home=a), odd)
                    self.assertEqual(self.install(self.other_home), 1, self.text())
                    self.assert_refused(before, "can't tell which data folder", "answer y")
                    self.assertNotIn("To keep the data folder", self.text())
                    self.assertEqual(self.install(self.other_home, yes=False, confirm=lambda _: True), 0, self.text())
                    for backup in self.path.parent.glob("*.lunete-backup-*"):
                        backup.unlink()

    def test_the_odd_spellings_never_lead_to_a_suggested_folder(self):
        for tail in (f" --home={self.other_home}", " --home A", f" --home {self.other_home} --home /x", ' --home "$HOME/A"'):
            with self.subTest(tail):
                before = self.write(self.command() + tail)
                self.assertEqual(self.install(), 1, self.text())
                self.assert_refused(before, "can't tell which data folder")
                self.assertNotIn("To keep the data folder", self.text())

    def test_a_folder_in_the_settings_file_that_no_one_can_place(self):
        for value in ("~/A", "A", "$HOME/A"):  # Lunete takes LUNETE_HOME as it is, so ~ is a folder of that name in each project
            with self.subTest(value):
                before = self.write(self.command(home=self.usual), env={"LUNETE_HOME": value})
                self.assertEqual(self.install(), 1, self.text())
                self.assert_refused(before)
                self.write(self.command(), env={"LUNETE_HOME": value})
                self.assertEqual(self.install(), 0, self.text())  # neither names a folder: both ask the same one
                for backup in self.path.parent.glob("*.lunete-backup-*"):
                    backup.unlink()

    def test_a_folder_lunete_quoted_itself_is_certain(self):
        odd = self.other_home / "a $x [1] `b"
        odd.mkdir()
        self.write(self.command(home=odd), self.command("notify", home=odd))
        self.assertEqual(self.install(), 1)
        self.assertIn(f"--home {shlex.quote(str(odd))}`", self.text())
        os.environ["LUNETE_HOME"] = str(odd)
        self.assertEqual(self.install(odd), 0, self.text())
        self.assert_renewed()

    def test_no_folder_is_suggested_for_a_command_with_other_parts(self):
        for line in (f"export LUNETE_HOME={self.other_home}; " + self.command(), self.command(home=self.other_home) + " >>log",
                     "cd /tmp && " + self.command(home=self.other_home)):
            with self.subTest(line[:30]):
                before = self.write(line)
                self.assertEqual(self.install(), 1, self.text())
                self.assert_refused(before, "didn't write", "can't tell which data folder")
                self.assertNotIn("To keep the data folder", self.text())

    def test_it_says_when_a_time_limit_set_by_hand_is_replaced(self):
        self.write(self.command(limit=False) + " --limit 3000", self.command("notify"))
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"] = 3600
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.install(), 0, self.text())
        self.assertIn(f"The old hook's timeout was 3600 s; the new one has {gi.hook_timeout(self.usual)} s.", self.text())
        self.assertIn(f"The old hook's --limit was 3000 s; the new one has {gi.hook_limit(self.usual)} s.", self.text())
        self.write(self.command(limit=False), self.command("notify"))  # nothing set by hand: nothing to say
        self.assertEqual(self.install(), 0, self.text())
        self.assertNotIn("The old hook's", self.text())

    def test_it_says_when_the_file_is_read_only(self):
        self.write(self.command())
        self.path.chmod(0o444)
        self.assertEqual(self.install(), 0, self.text())
        self.assertIn("is read-only", self.text())
        self.said.clear()
        self.assertEqual(gi.remove(self.path, self.usual, out=self.said.append), 0)
        self.assertIn("is read-only", self.text())
        self.path.chmod(0o644)
        self.assertEqual(self.install(), 0, self.text())
        self.assertNotIn("is read-only", self.text())

    def test_yes_does_not_add_a_hook_that_asks_another_folder(self):
        os.environ["LUNETE_HOME"] = str(self.other_home)
        with mock.patch.object(gi, "claude_version", return_value=(2, 1, 300)):
            self.assertEqual(self.install(self.other_home), 0, self.text())
        before = self.path.read_bytes()
        del os.environ["LUNETE_HOME"]
        for backup in self.path.parent.glob("*.lunete-backup-*"):
            backup.unlink()
        with mock.patch.object(gi, "claude_version", return_value=(2, 1, 332)):
            self.assertEqual(self.install(), 1, self.text())
            self.assert_refused(before, "The approvals hook uses Lunete's data in", f"--home {self.other_home}`")
            os.environ["LUNETE_HOME"] = str(self.other_home)
            self.assertEqual(self.install(self.other_home), 0, self.text())
        self.assertEqual(sum(f"--home {self.other_home}" in c for c in self.commands()), 3, self.commands())

    def test_status_and_the_page_say_how_to_renew(self):
        self.write(self.command(), self.command("notify"))
        with mock.patch.object(gi.gate_hook, "answers", return_value=False):
            gi.status(self.path, self.usual, out=self.said.append, user_settings=self.path)
        self.assertIn("`gate install` replaces it", self.text())
        self.assertIn("`gate install` replaces it", gi.state(self.path, self.usual, user_settings=self.path)["old"])

    def project(self, name="project", file="settings.json"):
        """A project whose own settings file holds the hook of 0.8.4, as `gate install --settings` left it there."""
        path, usual = temp_home(self) / name / ".claude" / file, self.path
        path.parent.mkdir(parents=True)
        self.path = path
        self.write(self.command(), self.command("notify"))
        self.path = usual
        return path

    def test_status_names_an_old_hook_in_the_projects_file(self):
        for file in ("settings.json", "settings.local.json"):
            with self.subTest(file):
                path = self.project(file=file)
                self.said.clear()
                with mock.patch.object(Path, "cwd", return_value=path.parent.parent):
                    gi.status(self.path, self.usual, out=self.said.append, user_settings=self.path)
                [line] = [ln for ln in self.said if "from an earlier version" in ln]
                self.assertIn(f"A Lunete hook in {path} is from an earlier version", line)
                self.assertIn(gi.renew_command(path), line)
                self.assertEqual(gi.install(path, self.usual, yes=True, out=self.said.append), 0)
                self.said.clear()
                with mock.patch.object(Path, "cwd", return_value=path.parent.parent):
                    gi.status(self.path, self.usual, out=self.said.append, user_settings=self.path)
                self.assertNotIn("from an earlier version", self.text())

    def test_the_start_names_an_old_hook_in_the_projects_it_knows(self):
        watched, installed, unknown = self.project("watched"), self.project("installed"), self.project("unknown")
        gi._save_state(self.usual, {"installs": {str(installed): {}, str(self.path): {}, "/nowhere/.claude/settings.json": {}}})
        self.write(self.command())
        alerter = mock.Mock()
        gi.warn_old_hook(self.path, self.usual, alerter, out=self.said.append, folder=watched.parent.parent)
        self.assertEqual(len(self.said), 3, self.said)  # the usual file, the watched project and the one `gate install` wrote to
        for path, line in zip((self.path, watched, installed), self.said, strict=True):
            self.assertIn(f"A Lunete hook in {path} is", line)
            self.assertIn(gi.renew_command(path), line)
        self.assertNotIn(str(unknown), self.text())
        prints = [call.kwargs["fingerprint"] for call in alerter.raise_.call_args_list]
        self.assertEqual((prints[0], len(set(prints))), ("gate-old-hook", 3))

    def in_time(self, code, *args, **kw):
        """Runs this in a Python of its own, because a pattern that got stuck can't be stopped from inside. It takes well under a
        second; the limit is for a slow machine."""
        try:
            done = subprocess.run([sys.executable, "-c", "import sys, pathlib; from unittest import mock\n"
                                   "from lunete import gate_install as gi\n" + code, *map(str, args)],
                                  cwd=ROOT, capture_output=True, text=True, timeout=30, **kw)
        except subprocess.TimeoutExpired:
            self.fail("not done after 30 s")
        self.assertEqual(done.returncode, 0, done.stderr[-500:])
        return done.stdout

    LOOK = ("gi.warn_old_hook(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), mock.Mock(), folder=pathlib.Path(sys.argv[3]))\n"
            "gi.status(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]))\nprint('done')")

    def test_a_long_line_in_a_projects_file_does_not_hold_up_the_start(self):
        for name, command, matcher in (
                ("-X", "python3 -I " + "-X " * 60 + "x y -m lunete gate check", "Bash"),
                ("-I", "python3 " + "-I " * 40000 + "x -m lunete gate check", "Bash"),
                ("run_module", 'run_module("lunete" ' * 40000, "Bash"),
                ("matcher, repeats", "python3 -m lunete gate check", "Bash|" + ".?" * 60 + "~"),
                ("matcher, groups", "python3 -m lunete gate check", "(|)" * 40 + "~"),
                ("matcher, nested", "python3 -m lunete gate check", "((((((((.*)*)*)*)*)*)*)*)*~")):
            with self.subTest(name):
                path = self.project()
                path.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": matcher, "hooks": [
                    {"type": "command", "command": command}]}]}}), encoding="utf-8")
                self.assertIn("done", self.in_time(self.LOOK, self.path, self.usual, path.parent.parent))

    def test_an_odd_matcher_is_still_judged(self):
        for matcher in (gate_hook.MATCHER, "Bash.*", "^(Bash|Edit|Write|MultiEdit|NotebookEdit)$", "mcp__.*|Bash", "(B|b)ash", "B.*h|x.*"):
            self.assertTrue(gi.matches_bash(matcher), matcher)
        for matcher in ("^(Edit|Write)$", "mcp__.*", "(", "(.*)*" * 20 + "~"):
            self.assertFalse(gi.matches_bash(matcher), matcher)

    def test_the_hook_is_found_behind_a_second_launcher_on_the_line(self):
        for pattern, word in ((gi.HOOK_RE, "check"), (gi.NOTIFY_RE, "notify")):
            both = shlex.join(["a", "-c", OLD]) + " gate status; " + self.command(word)
            self.assertTrue(pattern.search(both))
            self.assertFalse(pattern.search(both.replace(f" gate {word}", " gate status")))
            self.assertFalse(pattern.search(both.replace(f" gate {word}", f"\n gate {word}")))

    def test_a_projects_file_that_never_ends_is_not_read(self):
        path = self.project()
        path.unlink()
        ends = os.pipe()  # nothing is ever written to it
        self.addCleanup(os.close, ends[0])
        self.addCleanup(os.close, ends[1])
        for name, make in (("pipe", lambda: os.mkfifo(path)), ("link", lambda: path.symlink_to("/dev/stdin"))):
            with self.subTest(name):
                make()
                self.assertIn("done", self.in_time(self.LOOK, self.path, self.usual, path.parent.parent, stdin=ends[0]))
                self.said.clear()
                with mock.patch.object(Path, "cwd", return_value=path.parent.parent):
                    gi.status(self.path, self.usual, out=self.said.append, user_settings=self.path)
                self.assertIn(f"{path} isn't a regular file", self.text())
                path.unlink()

    def test_a_projects_file_is_read_up_to_a_size_and_through_a_link(self):
        path = self.project()
        shared = path.with_name("shared.json")
        path.rename(shared)
        path.symlink_to("shared.json")
        text = shared.read_text(encoding="utf-8")
        for size, says in ((gi.LOOK_MOST, 1), (gi.LOOK_MOST + 1, 0)):
            with self.subTest(size):
                shared.write_text(text + " " * (size - len(text)), encoding="utf-8")
                self.said.clear()
                gi.warn_old_hook(self.path, self.usual, mock.Mock(), out=self.said.append, folder=path.parent.parent)
                self.assertEqual(len(self.said), says, self.said)
                self.said.clear()
                with mock.patch.object(Path, "cwd", return_value=path.parent.parent):
                    gi.status(self.path, self.usual, out=self.said.append, user_settings=self.path)
                self.assertEqual("is larger than 1 MB" in self.text(), not says, self.text())

    def test_the_page_approvals_and_the_stop_do_not_wait_for_the_check_of_the_projects_files(self):
        """The check is replaced by one that never ends and keeps the processor busy."""
        project, port = temp_home(self), free_port()
        env = {**os.environ, "LUNETE_HOME": str(self.usual), "PYTHONPATH": str(ROOT)}
        # A run started with & from a script ignores Ctrl+C, and so does all it starts; so the program asks for it again.
        code = ("import pathlib, signal, sys\nsignal.signal(signal.SIGINT, signal.default_int_handler)\nfrom lunete import __main__, gate_install\n"
                "def check(*a, **k):\n    pathlib.Path(sys.argv.pop()).touch()\n    while True:\n        pass\n"
                "gate_install.warn_old_hook = check\n__main__.main(sys.argv[1:-1])")
        began = self.person / "began"
        p = subprocess.Popen([sys.executable, "-c", code, "watch", str(project), "--no-open", "--port", str(port), str(began)],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, cwd=self.person)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)

        def ask(method, path, body=None, key=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            try:
                c.request(method, path, json.dumps(body or {}), {"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json",
                                                                 **({"X-Lunete-Key": key} if key else {})})
                r = c.getresponse()
                return r.status, r.read()
            except OSError:
                return 0, b""
            finally:
                c.close()
        until(self, began.exists, 30)
        until(self, lambda: ask("GET", "/")[0] == 200, 30)
        key = json.loads(ask("POST", "/api/pair", {"code": issue_pair_code(self.usual)})[1])["token"]
        out, call = {}, json.dumps(hook_input(RM))
        t = threading.Thread(target=lambda: out.update(gate_hook.check(call, lambda: self.usual) or {"passed": True}), daemon=True)
        t.start()
        self.addCleanup(t.join, 5)
        until(self, lambda: b'"id"' in ask("GET", "/api/gate", key=key)[1], 10)
        log = self.usual / gate.LOG_FILE  # the card shows a moment before its line is in the file
        until(self, lambda: log.exists() and log.read_text(encoding="utf-8").endswith("\n"), 10)
        rid = json.loads(log.read_text(encoding="utf-8").splitlines()[0])["id"]
        self.assertEqual(ask("POST", "/api/gate/decide", {"id": rid, "decision": "allow"}, key)[0], 200)
        until(self, lambda: out, 10)
        self.assertEqual(kind_of(out), "allow")
        p.send_signal(signal.SIGINT)
        self.assertEqual(p.wait(timeout=15), 0)

    def many(self, n, command=lambda i: f"{shlex.quote(sys.executable)} -m lunete gate check --limit {i}"):
        path = self.project()
        path.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": command(i)}]} for i in range(n)]}}), encoding="utf-8")
        return path

    def test_many_entries_are_looked_at_once_each_and_up_to_a_number(self):
        for name, path, python, each in (("same", self.many(500, lambda i: f"{shlex.quote(sys.executable)} -m lunete gate check"), 1, 1),
                                         ("different", self.many(500), 1, 500), ("too many", self.many(501), 0, 0)):
            for look in ("start", "status"):
                self.said.clear()
                with self.subTest(name, look=look), mock.patch.object(gi, "_finds_lunete", return_value=True) as finds, \
                        mock.patch.object(gi, "_argv", side_effect=gi._argv) as words, \
                        mock.patch.object(Path, "cwd", return_value=path.parent.parent):
                    if look == "start":
                        gi.warn_old_hook(self.path, self.usual, mock.Mock(), out=self.said.append, folder=path.parent.parent)
                    else:
                        gi.status(self.path, self.usual, out=self.said.append, user_settings=self.path)
                        self.assertEqual(f"{path} has more than 500 hook entries" in self.text(), not each, self.text())
                    self.assertEqual("from an earlier version" in self.text(), bool(each), self.text())
                    self.assertEqual((finds.call_count, words.call_count), (python, each))

    def test_thousands_of_entries_do_not_hold_up_the_look(self):
        path = self.many(5000)
        self.assertIn("done", self.in_time(self.LOOK, self.path, self.usual, path.parent.parent))

    def test_the_notice_never_leaves_a_moment_without_a_hook(self):
        for argv in ("/x/bin/lunete", "/x/lunete/__main__.py"):
            with self.subTest(argv), mock.patch.object(sys, "argv", [argv]):
                line = gi.renew_command(self.path)
                self.assertIn("gate install --settings", line)
                self.assertNotIn("gate remove", line)


if __name__ == "__main__":
    unittest.main()
