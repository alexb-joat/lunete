# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Midday sweep, 25 Dec 2026: the hook as Claude Code starts it, and what `gate install` and `gate remove` do to a
person's settings file. Every file is a temporary one, and the hook only ever sees the harmless command `ls`."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate_install as gi
from tests.test_gate import temp_home
from tests.test_hunt_gate_install import Base

ROOT = Path(gi.__file__).resolve().parent.parent
CALL = json.dumps({"tool_name": "Bash", "permission_mode": "default", "tool_input": {"command": "ls"}}).encode()


@unittest.skipIf(os.name == "nt", "the hook's command is split as a POSIX shell does")
class HookStartsTest(unittest.TestCase):
    """A hook that ends in an error lets every command through, so it has to start in any project folder."""

    def setUp(self):
        self.project = temp_home(self)
        self.home = temp_home(self)

    def start(self, command: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONSAFEPATH")}
        return subprocess.run(gi._argv(command), cwd=self.project, input=CALL, capture_output=True, timeout=30,
                              env={**env, "LUNETE_HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1"})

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


OLD = ('import sys, runpy; sys.path[:] = [p for p in sys.path if p not in ("", ".")] + [' + json.dumps(str(ROOT)) + ']; '
       'runpy.run_module("lunete", run_name="__main__", alter_sys=True)')


class OldLauncherTest(Base):
    """A hook written before the fix still has the fault, so `status` and `install` say how to renew it."""

    def setUp(self):
        super().setUp()
        self.install()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        for event in data["hooks"].values():
            h = event[0]["hooks"][0]
            h["command"] = h["command"].replace(gi.launcher(), OLD)
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.lines.clear()

    @unittest.skipIf(os.name == "nt", "the test swaps the launcher inside a POSIX-quoted command")
    def test_install_and_status_say_so(self):
        with mock.patch.object(gi.gate_hook, "answers", return_value=False):
            gi.status(self.path, self.home, out=self.lines.append, user_settings=self.other)
        self.assertIn("a file in your project", "\n".join(self.lines))
        self.lines.clear()
        self.assertEqual(self.install(), 0)
        self.assertIn("a file in your project", "\n".join(self.lines))

    def test_a_new_hook_gets_no_such_line(self):
        self.remove()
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
