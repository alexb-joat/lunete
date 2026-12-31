# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Midday sweep, 25 Dec 2026: the hook as Claude Code starts it, and what `gate install` and `gate remove` do to a
person's settings file. Every file is a temporary one, and the hook only reads the sample commands: nothing runs them."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import sysconfig
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate_install as gi
from lunete.alerts import Alerter
from tests.test_gate import temp_home
from tests.test_hunt_gate_install import Base

ROOT = Path(gi.__file__).resolve().parent.parent
CALL = json.dumps({"tool_name": "Bash", "permission_mode": "default", "tool_input": {"command": "ls"}}).encode()
HELD = CALL.replace(b'"ls"', b'"sudo true"')  # never run: the hook only reads it


@unittest.skipIf(os.name == "nt", "the hook's command is split as a POSIX shell does")
class HookStartsTest(unittest.TestCase):
    """A hook that ends in an error lets every command through, so it has to start in any project folder."""

    def setUp(self):
        self.project = temp_home(self)
        self.home = temp_home(self)

    def start(self, command: str, call: bytes = CALL, cwd: Path | None = None, **more: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONSAFEPATH")}
        return subprocess.run(gi._argv(command), cwd=cwd or self.project, input=call, capture_output=True, timeout=30,
                              env={**env, "LUNETE_HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1", **more})

    def test_a_project_file_named_like_a_python_module_never_runs_and_stops_no_hook(self):
        for name in ("types", "runpy", "pkgutil", "importlib", "threading", "warnings", "json"):
            (self.project / f"{name}.py").write_text(f"open('ran-{name}', 'w').close()\n", encoding="utf-8")
        for command in (gi.hook_command(self.home, 60), gi.notify_command(self.home)):
            r = self.start(command)
            self.assertEqual((r.returncode, r.stderr), (0, b""), command)
        self.assertEqual([p.name for p in self.project.glob("ran-*")], [])

    def test_it_starts_when_lunetes_folder_has_an_emoji_in_its_name(self):
        for name in ("rocket \U0001f680", "проект", "a \"quote\" \\ and $x"):
            folder = temp_home(self) / name
            shutil.copytree(ROOT / "lunete", folder / "lunete", ignore=shutil.ignore_patterns("__pycache__", "static"))
            with self.subTest(name), mock.patch.object(gi, "__file__", str(folder / "lunete" / "gate_install.py")):
                command = gi.hook_command(self.home, 60)
                self.assertIsNone(gi.missing_part({"command": command}))
                r = self.start(command)
                self.assertEqual((r.returncode, r.stderr), (0, b""))
                shutil.rmtree(folder / "lunete")
                self.assertEqual(gi.missing_part({"command": command}), str(folder / "lunete"))

    def test_it_still_asks_when_only_the_lunete_of_pip_install_user_is_left(self):
        """`-I` leaves out the person's own site-packages. The hook came from a folder that is gone since."""
        base, gone = temp_home(self), temp_home(self) / "gone" / "lunete" / "gate_install.py"
        site = Path(sysconfig.get_path("purelib", sysconfig.get_preferred_scheme("user"), vars={"userbase": str(base)}))
        shutil.copytree(ROOT / "lunete", site / "lunete", ignore=shutil.ignore_patterns("__pycache__", "static"))
        with mock.patch.object(gi, "__file__", str(gone)):
            command = gi.hook_command(self.home, 60)
        self.assertEqual(gi.missing_part({"command": command}), str(gone.parent))  # `gate status` still calls it broken
        r = self.start(command, HELD, PYTHONUSERBASE=str(base))
        self.assertEqual((r.returncode, r.stderr[-200:]), (0, b""))
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_no_python_variable_lets_a_risky_command_through(self):
        """PYTHONPATH can put the project folder back in front of Python's own modules, and Python itself stops at a wrong
        PYTHONHOME or PYTHONIOENCODING. No Lunete runs in this data folder, so the answer to a risky command is `ask`."""
        mark = "open('ran', 'w').close()\n"
        module, package = temp_home(self), temp_home(self)
        (module / "types.py").write_text(mark, encoding="utf-8")
        (package / "lunete").mkdir()
        for name in ("__init__", "__main__"):
            (package / "lunete" / f"{name}.py").write_text(mark, encoding="utf-8")
        for project in (module, package):
            for name, value in (("PYTHONPATH", "."), ("PYTHONPATH", str(project)), ("PYTHONPATH", ":/x"),
                                ("PYTHONHOME", "/nowhere"), ("PYTHONIOENCODING", "utf-16"), ("PYTHONIOENCODING", "nonsense")):
                with self.subTest(project="types.py" if project is module else "lunete/", variable=f"{name}={value}"):
                    r = self.start(gi.hook_command(self.home, 60), HELD, project, **{name: value})
                    self.assertEqual((r.returncode, r.stderr[-200:]), (0, b""))
                    self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "ask")
                    r = self.start(gi.notify_command(self.home), cwd=project, **{name: value})
                    self.assertEqual((r.returncode, r.stderr[-200:]), (0, b""))
                    self.assertFalse((project / "ran").exists())


OLD = ('import sys, runpy; sys.path[:] = [p for p in sys.path if p not in ("", ".")] + [' + json.dumps(str(ROOT)) + ']; '
       'runpy.run_module("lunete", run_name="__main__", alter_sys=True)')


class OldLauncherTest(Base):
    """A hook written before a fix still has the fault, so `status` and `install` say how to renew it."""

    STARTS = {"v0.8.4": f"-c {shlex.quote(OLD)}", "before -I": f"-c {shlex.quote(gi.launcher())}", "by hand": "-m lunete"}

    def write(self, start: str):
        """Lunete's two hooks in the settings file, each as `<this Python> <start> gate check|notify --home <folder>`."""
        folder = shlex.quote(str(self.home.resolve()))
        def entry(word):
            return [{"matcher": "Bash", "hooks": [{"type": "command", "timeout": gi.hook_timeout(self.home),
                                                   "command": f"{shlex.quote(sys.executable)} {start} gate {word} --home {folder}"}]}]
        self.path.write_text(json.dumps({"hooks": {"PreToolUse": entry("check"), "Notification": entry("notify")}}), encoding="utf-8")
        self.lines.clear()

    @unittest.skipIf(os.name == "nt", "the test writes a POSIX-quoted command")
    def test_install_and_status_say_so(self):
        for name, start in self.STARTS.items():
            with self.subTest(name), mock.patch.object(gi.gate_hook, "answers", return_value=False), \
                    mock.patch.object(gi, "_finds_lunete", return_value=True):
                self.write(start)
                gi.status(self.path, self.home, out=self.lines.append, user_settings=self.other)
                self.assertIn("a file in your project", "\n".join(self.lines))
                self.lines.clear()
                self.assertEqual(self.install(), 0)
                self.assertIn("a file in your project", "\n".join(self.lines))

    @unittest.skipIf(os.name == "nt", "the test writes a POSIX-quoted command")
    def test_install_says_so_too_when_it_only_adds_the_hook_for_permission_prompts(self):
        for name, start in self.STARTS.items():
            with self.subTest(name), mock.patch.object(gi, "_finds_lunete", return_value=True):
                self.write(start)
                data = json.loads(self.path.read_text(encoding="utf-8"))
                del data["hooks"]["Notification"]
                self.path.write_text(json.dumps(data), encoding="utf-8")
                self.assertEqual(self.install(), 0)
                self.assertIn("a file in your project", "\n".join(self.lines))

    def test_one_wrong_entry_beside_it_leaves_the_approvals_hook_readable(self):
        self.install()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["hooks"]["Notification"] = {"not": "a list"}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(gi.state(self.path, self.home, user_settings=self.other)["hook"], "installed")
        self.lines.clear()
        with mock.patch.object(gi.gate_hook, "answers", return_value=False):
            gi.status(self.path, self.home, out=self.lines.append, user_settings=self.other)
        said = "\n".join(self.lines)
        self.assertIn("Hook: installed", said)
        self.assertIn("Permission prompts: unknown", said)

    def test_a_file_nested_past_what_python_reads_is_refused_in_words(self):
        deep = '{"a":' * 200_000 + "1" + "}" * 200_000
        self.path.write_text(deep, encoding="utf-8")
        with mock.patch.object(gi.gate_hook, "answers", return_value=False):
            gi.status(self.path, self.home, out=self.lines.append, user_settings=self.other)
        self.assertIn("Hook: unknown", "\n".join(self.lines))
        self.assertEqual((self.install(), self.remove()), (1, 1))
        self.assertEqual(self.path.read_text(encoding="utf-8"), deep)

    @unittest.skipIf(os.name == "nt", "the test writes a POSIX-quoted command")
    def test_settings_says_so_in_the_same_words(self):
        for name, start in self.STARTS.items():
            with self.subTest(name), mock.patch.object(gi, "_finds_lunete", return_value=True):
                self.write(start)
                st = gi.state(self.path, self.home, user_settings=self.other)
                self.assertEqual((st["hook"], st["old"]), ("installed", gi.OLD_LAUNCHER_LINE))
        self.path.unlink()
        self.assertIsNone(gi.state(self.path, self.home, user_settings=self.other)["old"])
        self.install()
        self.assertIsNone(gi.state(self.path, self.home, user_settings=self.other)["old"])
        page = (ROOT / "lunete" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("st.old", page)  # and the page shows it

    @unittest.skipIf(os.name == "nt", "the test writes a POSIX-quoted command")
    def test_a_start_says_so_and_leaves_the_file_alone(self):
        self.write(self.STARTS["v0.8.4"])
        before = self.path.read_bytes()
        told = []
        with mock.patch.object(gi, "_finds_lunete", return_value=True):
            gi.warn_old_hook(self.path, self.home, Alerter(told.append), out=self.lines.append)
        self.assertEqual([(e["title"], e["expected"]) for e in told], [("Renew the approvals hook", False)])
        self.assertIn(f"A Lunete hook in {self.path} is from an earlier version", told[0]["detail"])
        self.assertIn("a file in your project", "\n".join(self.lines))
        self.assertEqual(self.path.read_bytes(), before)

    @unittest.skipIf(os.name == "nt", "runs the line in a POSIX shell")
    def test_the_command_of_the_notice_renews_the_hook_from_another_folder(self):
        person, elsewhere = temp_home(self), temp_home(self)
        self.path = person / ".claude" / "settings.json"
        self.path.parent.mkdir()
        self.write(self.STARTS["v0.8.4"])
        told = []
        with mock.patch.object(gi, "_finds_lunete", return_value=True), mock.patch.object(sys, "argv", ["/x/lunete/__main__.py"]), \
                mock.patch.dict(os.environ, {"LUNETE_HOME": str(self.home)}):
            gi.warn_old_hook(self.path, self.home, Alerter(told.append), out=self.lines.append)
        line = told[0]["detail"].split("answer y: ", 1)[1]
        env = {"HOME": str(person), "PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"}
        answers, terminal = os.openpty()  # `gate install` writes only after a yes typed in a terminal
        self.addCleanup(os.close, answers)
        self.addCleanup(os.close, terminal)
        os.write(answers, b"y\n")
        r = subprocess.run(line, shell=True, cwd=elsewhere, env=env, stdin=terminal, capture_output=True, text=True, timeout=60)  # noqa: S602 -- the line a person would paste, built by the code under test
        self.assertEqual(r.returncode, 0, r.stdout[-500:] + r.stderr[-500:])
        data = json.loads(self.path.read_text(encoding="utf-8"))
        commands = [g["hooks"][0]["command"] for event in ("PreToolUse", "Notification") for g in data["hooks"][event]]
        self.assertEqual(len(commands), 2)
        self.assertFalse(gi.old_launcher(*({"command": c} for c in commands)), commands)
        self.assertTrue(all(str(self.home.resolve()) in c for c in commands), commands)

    def test_a_start_with_a_new_hook_or_none_says_nothing(self):
        told = []
        for step in (lambda: None, self.install):
            step()
            self.lines.clear()
            gi.warn_old_hook(self.path, self.home, Alerter(told.append), out=self.lines.append)
            self.assertEqual((told, self.lines), ([], []))

    def test_a_hook_that_ignores_the_project_folder_is_not_old(self):
        for start in (f"-Ic {shlex.quote(gi.launcher())}", "-I -m lunete"):
            with self.subTest(start[:5]):
                self.assertFalse(gi.old_launcher({"command": f"/opt/lunete/bin/python3 {start} gate check"}, None))

    @unittest.skipIf(os.name == "nt", "the test writes a POSIX-quoted command")
    def test_a_repaired_hook_is_not_called_old(self):
        with mock.patch.object(gi, "_finds_lunete", return_value=True):
            self.install()
            text = self.path.read_text(encoding="utf-8").replace(sys.executable, "/nowhere/python3")
            self.path.write_text(text, encoding="utf-8")
            self.lines.clear()
            self.assertEqual(self.install(), 0)
        self.assertIn("can't start", "\n".join(self.lines))
        self.assertNotIn("a file in your project", "\n".join(self.lines))

    def test_a_new_hook_gets_no_such_line(self):
        self.install()
        self.lines.clear()
        self.install()
        self.assertNotIn("a file in your project", "\n".join(self.lines))


class ChangedWhileAskingTest(Base):
    """`Write this change?` can stand for minutes, and Claude Code writes the same file (a permission you allow for good)."""

    def answer(self, text: str):
        def confirm(_question):
            self.path.write_text(text, encoding="utf-8")
            return True
        return gi.install(self.path, self.home, confirm=confirm, out=self.lines.append, user_settings=self.other)

    def test_a_change_made_meanwhile_is_kept(self):
        self.path.write_text('{"model": "x"}\n', encoding="utf-8")
        new = '{"model": "x", "permissions": {"allow": ["Bash(ls)"]}}\n'
        self.assertEqual(self.answer(new), 1)
        self.assertEqual(self.path.read_text(encoding="utf-8"), new)
        self.assertIn("changed while", "\n".join(self.lines))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["settings.json"])

    def test_a_file_made_meanwhile_is_kept(self):
        self.assertEqual(self.answer('{"model": "y"}\n'), 1)
        self.assertEqual(self.path.read_text(encoding="utf-8"), '{"model": "y"}\n')


class RemoveAfterEditsTest(Base):
    def test_with_a_hook_of_your_own_every_value_stays_and_the_docs_say_the_layout_may_not(self):
        before = '{"permissions": {"allow": ["Bash(ls)", "Read"]}, "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}]}}'
        self.path.write_text(before, encoding="utf-8")
        self.assertEqual(self.install(), 0)
        self.path.write_text(self.path.read_text(encoding="utf-8").replace('"Read"', '"Glob"'), encoding="utf-8")
        self.assertEqual(self.remove(), 0)
        after = self.path.read_text(encoding="utf-8")
        self.assertEqual(json.loads(after), json.loads(before.replace('"Read"', '"Glob"')))
        self.assertNotEqual(after, before.replace('"Read"', '"Glob"'))
        docs = (ROOT / "docs" / "approvals.md").read_text(encoding="utf-8")
        self.assertIn("keeps every value as you left it, but the layout", docs)

    def test_everything_else_keeps_its_own_formatting(self):
        for name, before in {
            "short lists": '{\n  "permissions": {"allow": ["Bash(ls)", "Read"]},\n  "limit": 1e5,\n  "note": "\\u00e9",\n  "model": "x"\n}\n',
            "one line": '{"theme":"dark","model":"x"}',
            "CRLF": '{\r\n  "allow": ["a", "b"],\r\n  "model": "x"\r\n}\r\n',
        }.items():
            with self.subTest(name):
                self.path.write_bytes(before.encode())
                self.assertEqual(self.install(), 0)
                edited = self.path.read_bytes().replace(b'"x"', b'"y"')
                self.path.write_bytes(edited)
                self.assertEqual(self.remove(), 0)
                self.assertEqual(json.loads(self.path.read_bytes()), json.loads(before.replace('"x"', '"y"')))
                kept = self.path.read_bytes().decode()
                self.assertEqual(kept.split(), before.replace('"x"', '"y"').replace('"}', '"\n}').split() if name == "one line"
                                 else before.replace('"x"', '"y"').split())

    def test_the_undo_line_names_the_data_folder_it_was_given(self):
        with mock.patch.dict(os.environ, {"LUNETE_HOME": str(self.home)}):
            self.install()
        self.assertIn(f"--home {gi._quote(str(self.home.resolve()))}`", "\n".join(self.lines))


if __name__ == "__main__":
    sys.exit(unittest.main())
