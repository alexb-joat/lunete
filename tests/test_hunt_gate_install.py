# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, gate round 1 (16 Dec 2026): `gate install` and `gate remove` on settings files of every odd shape.

Every file here is a temporary one; nothing touches a real Claude Code settings file.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate_hook
from lunete import gate_install as gi
from tests.test_gate import temp_home


class Base(unittest.TestCase):
    def setUp(self):
        self.home = temp_home(self)
        self.dir = temp_home(self)
        self.path = self.dir / "settings.json"
        self.other = self.dir / "user-settings.json"  # the courtesy line reads this one, never the person's real file
        self.lines: list[str] = []

    def install(self, **kw) -> int:
        return gi.install(self.path, self.home, yes=True, out=self.lines.append, user_settings=self.other, **kw)

    def remove(self, **kw) -> int:
        return gi.remove(self.path, self.home, out=self.lines.append, **kw)

    def hook(self, command: str) -> dict:
        return {"type": "command", "command": command}

    def leftovers(self) -> list[str]:
        """Files beside the settings file that are neither it nor a backup: temporary files of a write that didn't finish."""
        return sorted(p.name for p in self.dir.iterdir() if p.name not in ("settings.json", "user-settings.json")
                      and ".lunete-backup-" not in p.name)


SHAPES = {
    "empty object": b"{}",
    "empty object, newline": b"{}\n",
    "spread object": b"{\n}\n",
    "padded": b"  {}  \n\n",
    "two spaces": b'{\n  "theme": "dark",\n  "model": "x"\n}\n',
    "four spaces": b'{\n    "theme": "dark",\n    "model": "x"\n}\n',
    "tabs": b'{\n\t"theme": "dark"\n}\n',
    "no final newline": b'{\n  "theme": "dark"\n}',
    "CRLF": b'{\r\n  "theme": "dark",\r\n  "model": "x"\r\n}\r\n',
    "unicode": '{\n  "note": "caf\u00e9 \u2603 \U0001f600",\n  "esc": "\\u00e9\\n"\n}\n'.encode(),
    "key order": b'{\n  "z": 1,\n  "a": 2,\n  "m": {"b": 1, "a": 2}\n}\n',
    "numbers": b'{\n  "big": 123456789012345678901234567890,\n  "f": 1.0,\n  "e": 1e5,\n  "neg": -0.0\n}\n',
    "duplicate keys": b'{\n  "a": 1,\n  "a": 2\n}\n',
    "one line": b'{"theme":"dark","model":"x"}',
    "hooks null": b'{\n  "hooks": null\n}\n',
    "empty hooks": b'{\n  "hooks": {}\n}\n',
    "empty list": b'{\n  "hooks": {\n    "PreToolUse": []\n  }\n}\n',
    "other tools' hooks": (b'{\n  "hooks": {\n    "PreToolUse": [\n      {"matcher": "Bash", "hooks": [{"type": "command", "command": "guard.sh"}]}\n'
                           b'    ],\n    "PostToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "fmt.sh"}]}]\n  }\n}\n'),
    "a hook with no command": b'{"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "prompt"}, 5, null]}]}}\n',
    "trailing spaces": b'{\n  "theme": "dark"   \n}  \n',
    "empty file": b"",
    "blank file": b" \n\n",
}


class HookOfARemovedLuneteTest(Base):
    """Moving from pip to the Linux app: the pip Lunete is uninstalled, its hook stays. The shell then ends with 127, which
    Claude Code takes as "no objection", so nothing is held."""

    def setUp(self):
        super().setUp()
        self.gone = (self.dir / "old-lunete" / "bin" / "python3").as_posix()  # as the hook's line spells it
        with mock.patch.object(gi.sys, "executable", self.gone):
            self.assertEqual(self.install(), 0, "\n".join(self.lines))
        self.lines.clear()

    def test_status_says_that_the_hooks_program_is_gone(self):
        gi.status(self.path, self.home, out=self.lines.append, user_settings=self.other)
        self.assertIn(self.gone, "\n".join(self.lines))

    def test_install_puts_a_hook_that_runs_in_its_place(self):
        self.install()
        self.assertNotIn(self.gone, self.path.read_text(encoding="utf-8"), "\n".join(self.lines))

    def test_status_says_nothing_is_held_and_names_one_command(self):
        gi.status(self.path, self.home, out=self.lines.append, user_settings=self.other)
        text = "\n".join(self.lines)
        self.assertIn("holds nothing until it is repaired", text)
        self.assertIn("gate install --settings " + gi._quote(str(self.path)), text)
        self.assertNotIn("Hook: installed", text)

    def test_the_repaired_file_goes_back_to_the_original_on_remove(self):
        self.install()
        self.assertIn("Repaired.", "\n".join(self.lines))
        self.assertEqual(self.path.read_text(encoding="utf-8").count("gate check"), 1)
        self.assertEqual(self.path.read_text(encoding="utf-8").count("gate notify"), 1)
        self.remove()
        self.assertFalse(self.path.exists())  # there was no file before the first install

    def test_a_dry_run_and_a_no_write_nothing(self):
        before = self.path.read_bytes()
        self.install(dry_run=True)
        gi.install(self.path, self.home, confirm=lambda q: False, out=self.lines.append, user_settings=self.other)
        gi.status(self.path, self.home, out=self.lines.append, user_settings=self.other)
        gi.state(self.path, self.home, user_settings=self.other)
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_page_gets_the_same_state(self):
        st = gi.state(self.path, self.home, user_settings=self.other)
        self.assertEqual((st["hook"], st["missing"]), ("broken", self.gone))
        self.assertIn("gate install", st["repair"])

    def test_another_settings_file_with_a_working_hook_is_told_apart(self):
        self.assertEqual(gi.install(self.other, self.home, yes=True, out=lambda s: None, user_settings=self.other), 0)
        gi.status(self.path, self.home, out=self.lines.append, user_settings=self.other)
        text = "\n".join(self.lines)
        self.assertIn(f"Hook: broken in {self.path}", text)
        self.assertIn(f"Also installed in {self.other}", text)
        self.lines.clear()
        gi.status(self.other, self.home, out=self.lines.append, user_settings=self.other)
        text = "\n".join(self.lines)
        self.assertIn(f"Hook: installed in {self.other}", text)
        self.assertIn(f"Also broken in {self.path}", text)


class HookThatNeverRunsTest(Base):
    """A hook that is in the settings file and can start, and that Claude Code still never runs before a Bash command."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.install(), 0, "\n".join(self.lines))
        self.lines.clear()

    def change(self, **top) -> dict:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if matcher := top.pop("matcher", None):
            data["hooks"]["PreToolUse"][0]["matcher"] = matcher
        data.update(top)
        self.path.write_text(json.dumps(data), encoding="utf-8")
        return data

    def told(self) -> tuple[dict, str]:
        self.lines.clear()
        gi.status(self.path, self.home, out=self.lines.append, user_settings=self.other)
        return gi.state(self.path, self.home, user_settings=self.other), "\n".join(self.lines)

    def test_a_matcher_without_bash(self):
        self.change(matcher="Write")
        st, text = self.told()
        self.assertEqual((st["hook"], st["missing"]), ("broken", None))
        self.assertIn('"Write"', st["never_run"])
        self.assertIn("gate install", st["repair"])
        self.assertIn(f"Hook: broken in {self.path}", text)
        self.assertNotIn("Hook: installed", text)

    def test_install_gives_it_back_its_matcher_and_leaves_the_persons_own_hook_alone(self):
        data = self.change(matcher="Write")
        self.install()
        self.assertIn("Repaired.", "\n".join(self.lines))
        self.assertEqual(self.told()[0]["hook"], "installed")
        own = self.hook("format-it")
        data["hooks"]["PreToolUse"][0]["hooks"].insert(0, own)
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.install()
        groups = json.loads(self.path.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        self.assertEqual([(g["matcher"], len(g["hooks"])) for g in groups], [("Write", 1), (gate_hook.MATCHER, 1)])
        self.assertEqual(groups[0]["hooks"], [own])
        self.assertEqual(self.told()[0]["hook"], "installed")

    def test_all_hooks_switched_off(self):
        self.change(disableAllHooks=True)
        st, text = self.told()
        self.assertEqual((st["hook"], st["repair"]), ("broken", None))  # `gate install` can't mend this one
        self.assertIn("disableAllHooks", st["never_run"])
        self.assertIn("disableAllHooks", text)
        self.lines.clear()
        self.install()
        self.assertIn("nothing is held until", "\n".join(self.lines))
        self.change(disableAllHooks=False)
        self.assertEqual(self.told()[0]["hook"], "installed")

    def test_another_settings_file_is_named_too(self):
        self.change(matcher="Write")
        gi.status(self.other, self.home, out=self.lines.append, user_settings=self.other)
        self.assertIn(f"Also broken in {self.path}: Its matcher", "\n".join(self.lines))

    def test_a_hand_written_hook_that_cannot_find_lunete(self):
        command = gi.hook_command(self.home).split(" -Ic ")[0] + " -m lunete gate check"
        for found, want in ((False, "broken"), (True, "installed")):
            self.path.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [self.hook(command)]}]}}))
            with self.subTest(found), mock.patch.object(gi, "_finds_lunete", return_value=found):
                self.assertEqual(self.told()[0]["hook"], want)
        with mock.patch.dict(os.environ, {"PYTHONPATH": str(Path(gi.__file__).parents[1])}):
            with mock.patch.object(gi.subprocess, "run", wraps=gi.subprocess.run) as run:
                gi._finds_lunete()
        self.assertNotIn("PYTHONPATH", run.call_args.kwargs["env"])  # Claude Code's hooks don't get this terminal's

    def test_the_repair_names_a_data_folder_of_its_own(self):
        with mock.patch.dict(os.environ, {"LUNETE_HOME": str(self.home)}):
            self.assertIn(f" --home {gi._quote(str(self.home.resolve()))}", gi.repair_command(self.path))
        with mock.patch.dict(os.environ):
            os.environ.pop("LUNETE_HOME", None)
            self.assertNotIn("--home", gi.repair_command(self.path))

    def test_install_takes_that_folder(self):
        env = {k: v for k, v in os.environ.items() if k != "LUNETE_HOME"}
        fresh = self.dir / "fresh.json"
        out = subprocess.run([sys.executable, "-m", "lunete", "gate", "install", "--yes", "--settings", str(fresh), "--home", str(self.home)],
                             cwd=Path(gi.__file__).parents[1], env={**env, "HOME": str(self.dir)}, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        hook = json.loads(fresh.read_text(encoding="utf-8"))["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        self.assertEqual(gi._home_of(hook), self.home.resolve().as_posix())


class WhatAHookNeedsTest(Base):
    """`missing_part`: which hooks count as broken. A wrong yes would tell a person that a working hook is dead."""

    def python_at(self, *parts: str) -> str:
        program = self.dir.joinpath(*parts)
        program.parent.mkdir(parents=True)
        program.symlink_to(gi.sys.executable)
        return str(program)

    def test_pip_uninstall_leaves_python_and_takes_the_package(self):
        site = self.dir / "site-packages"
        (site / "lunete").mkdir(parents=True)
        (site / "lunete" / "__main__.py").write_text("")
        with mock.patch.object(gi, "__file__", str(site / "lunete" / "gate_install.py")):
            command = gi.hook_command(self.home, 330)
        self.assertIsNone(gi.missing_part(self.hook(command)))
        (site / "lunete" / "__main__.py").rename(site / "elsewhere.py")
        self.assertEqual(Path(gi.missing_part(self.hook(command))), site / "lunete")

    @unittest.skipIf(os.name == "nt", "links need a right on Windows")
    def test_a_path_with_spaces(self):
        program = self.python_at("My Programs", "it's here", "python3")
        with mock.patch.object(gi.sys, "executable", program):
            command = gi.hook_command(self.home, 330)
        self.assertIsNone(gi.missing_part(self.hook(command)))
        os.rename(program, program + ".old")
        self.assertEqual(gi.missing_part(self.hook(command)), program)

    @unittest.skipIf(os.name == "nt", "a POSIX command line")
    @mock.patch.object(gi, "_finds_lunete", lambda: True)
    def test_an_older_hook_whose_python_is_there_is_renewed_not_called_broken(self):
        old = f"{gi.shlex.quote(gi.sys.executable)} -m lunete gate check --home {gi.shlex.quote(str(self.home.resolve()))}"
        data = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [self.hook(old)]}]}}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        with mock.patch.object(gi, "_finds_lunete", return_value=True):
            self.assertEqual(self.install(), 0)
        self.assertNotIn("can't start", "\n".join(self.lines))
        [group] = json.loads(self.path.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        self.assertFalse(gi.old_launcher(*group["hooks"]), group)

    @unittest.skipIf(os.name == "nt", "a POSIX command line")
    def test_what_cannot_be_told_is_not_called_broken(self):
        for command in ("$VENV/bin/python -m lunete gate check", ".venv/bin/python -m lunete gate check",
                        "cd /nowhere && python3 -m lunete gate check", "FOO=1 python3 -m lunete gate check",
                        "python3 'unbalanced -m lunete gate check"):
            with self.subTest(command):
                self.assertIsNone(gi.missing_part(self.hook(command)))

    def test_a_dead_hook_of_another_tool_is_never_touched(self):
        other = self.hook("/gone/guard --before-bash")
        data = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [other]}]}}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        with mock.patch.object(gi.sys, "executable", str(self.dir / "gone" / "python3")):
            self.install()
        self.install()
        groups = json.loads(self.path.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        self.assertEqual(groups[0], data["hooks"]["PreToolUse"][0])
        self.assertEqual(len(groups), 2)

    def test_only_the_permission_prompt_hook_is_gone(self):
        self.install()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        with mock.patch.object(gi.sys, "executable", str(self.dir / "gone" / "python3")):
            data["hooks"]["Notification"][0]["hooks"][0]["command"] = gi.notify_command(self.home)
        self.path.write_text(json.dumps(data), encoding="utf-8")
        gi.status(self.path, self.home, out=self.lines.append, user_settings=self.other)
        self.assertIn("Permission prompts: not reported", "\n".join(self.lines))
        self.install()
        after = json.loads(self.path.read_text(encoding="utf-8"))["hooks"]
        self.assertEqual([len(after["PreToolUse"]), len(after["Notification"])], [1, 1])
        self.assertNotIn("gone", json.dumps(after["Notification"]))


class RoundTripTest(Base):
    def test_install_then_remove_gives_back_every_byte(self):
        for name, original in SHAPES.items():
            with self.subTest(name):
                for p in self.dir.iterdir():
                    p.unlink()
                self.path.write_bytes(original)
                self.lines.clear()
                self.assertEqual(self.install(), 0, "\n".join(self.lines))
                self.assertIn(b"lunete", self.path.read_bytes().lower() if original.strip() else b"lunete")
                json.loads(self.path.read_text(encoding="utf-8"))  # what was written is JSON
                self.assertEqual(self.remove(), 0, "\n".join(self.lines))
                self.assertEqual(self.path.read_bytes(), original)
                self.assertEqual(self.leftovers(), [])

    def test_the_diff_it_shows_is_the_change_it_makes_and_leaves_the_rest(self):
        for name, original in SHAPES.items():
            if not original.strip() or b"\r\n" in original:
                continue
            with self.subTest(name):
                for p in self.dir.iterdir():
                    p.unlink()
                self.path.write_bytes(original)
                self.assertEqual(self.install(), 0)
                after = json.loads(self.path.read_text(encoding="utf-8"))
                before = json.loads(original, object_pairs_hook=dict)
                for key, value in before.items():
                    if key != "hooks":
                        self.assertEqual(after[key], value, key)

    def test_a_file_edited_after_install_loses_only_our_hooks(self):
        self.path.write_bytes(SHAPES["other tools' hooks"])
        self.assertEqual(self.install(), 0)
        data = json.loads(self.path.read_text())
        data["theme"] = "light"
        self.path.write_text(json.dumps(data, indent=2) + "\n")
        self.assertEqual(self.remove(), 0)
        after = json.loads(self.path.read_text())
        self.assertEqual(after["theme"], "light")
        commands = [h["command"] for g in after["hooks"]["PreToolUse"] for h in g["hooks"]]
        self.assertEqual(commands, ["guard.sh"])
        self.assertEqual(after["hooks"]["PostToolUse"][0]["hooks"][0]["command"], "fmt.sh")
        self.assertNotIn("lunete", json.dumps(after).lower())

    def test_install_twice_is_one_install_and_remove_when_never_installed_changes_nothing(self):
        self.path.write_bytes(SHAPES["two spaces"])
        self.assertEqual(self.install(), 0)
        once = self.path.read_bytes()
        self.assertEqual(self.install(), 0)
        self.assertEqual(self.path.read_bytes(), once)
        self.assertEqual(self.remove(), 0)
        self.assertEqual(self.path.read_bytes(), SHAPES["two spaces"])
        self.assertEqual(self.remove(), 0)  # nothing to remove
        self.assertEqual(self.path.read_bytes(), SHAPES["two spaces"])

    def test_two_settings_files_installed_one_after_the_other_each_come_back(self):
        a, b = self.dir / "a.json", self.dir / "b.json"
        a.write_bytes(SHAPES["tabs"])
        b.write_bytes(SHAPES["CRLF"])
        for p in (a, b):
            self.assertEqual(gi.install(p, self.home, yes=True, out=self.lines.append, user_settings=self.other), 0)
        for p in (b, a):
            self.assertEqual(gi.remove(p, self.home, out=self.lines.append), 0)
        self.assertEqual((a.read_bytes(), b.read_bytes()), (SHAPES["tabs"], SHAPES["CRLF"]))


class RefusedShapesTest(Base):
    """Files Lunete must not edit: refused with a message, and not one byte changed, and nothing left beside them."""

    def refused(self, content: bytes, label: str):
        for p in self.dir.iterdir():
            p.unlink()
        self.path.write_bytes(content)
        self.lines.clear()
        for act in (self.install, self.remove):
            try:
                code = act()
            except Exception as e:  # noqa: BLE001
                self.fail(f"{label}: {act.__name__} raised {type(e).__name__}: {e}")
            self.assertIn(code, (0, 1), label)
            self.assertEqual(self.path.read_bytes(), content, f"{label}: {act.__name__} changed the file")
        self.assertEqual(self.leftovers(), [], label)

    def test_files_that_are_not_one_json_object(self):
        for label, content in {"text": b"hello", "list": b"[]", "null": b"null", "number": b"5", "truncated": b'{"a": ',
                               "comments": b'{\n  // a comment\n  "a": 1\n}\n', "trailing comma": b'{"a": 1,}', "BOM": b'\xef\xbb\xbf{"a": 1}',
                               "UTF-16": '{"a": 1}'.encode("utf-16"), "binary": b"\xff\xfe\x00\x01", "NaN": b'{"a": NaN}',
                               "two objects": b"{} {}", "single quotes": b"{'a': 1}"}.items():
            with self.subTest(label):
                self.refused(content, label)

    def test_hooks_of_the_wrong_shape(self):
        for label, content in {"hooks list": b'{"hooks": []}', "hooks string": b'{"hooks": "x"}', "hooks number": b'{"hooks": 5}',
                               "event dict": b'{"hooks": {"PreToolUse": {}}}', "event string": b'{"hooks": {"PreToolUse": "x"}}',
                               "notification dict": b'{"hooks": {"Notification": {"a": 1}}}'}.items():
            with self.subTest(label):
                self.refused(content, label)

    def test_groups_of_odd_shape_are_kept_and_never_make_a_traceback(self):
        for label, groups in {"string": ["x"], "number": [5], "null": [None], "list": [[]], "no hooks": [{"matcher": "Bash"}],
                              "hooks dict": [{"matcher": "Bash", "hooks": {}}], "hooks string": [{"hooks": "x"}],
                              "matcher number": [{"matcher": 5, "hooks": []}], "matcher regex": [{"matcher": "(", "hooks": []}],
                              "command number": [{"matcher": "Bash", "hooks": [{"type": "command", "command": 5}]}]}.items():
            with self.subTest(label):
                for p in self.dir.iterdir():
                    p.unlink()
                original = json.dumps({"hooks": {"PreToolUse": groups}}, indent=2).encode() + b"\n"
                self.path.write_bytes(original)
                self.assertEqual(self.install(), 0, "\n".join(self.lines))
                after = json.loads(self.path.read_text())
                self.assertEqual(after["hooks"]["PreToolUse"][:len(groups)], groups)  # theirs are still there, in order
                self.assertEqual(self.remove(), 0)
                self.assertEqual(self.path.read_bytes(), original)


class FilesystemTest(Base):
    def test_a_read_only_file_is_edited_in_place_and_comes_back_read_only(self):
        self.path.write_bytes(SHAPES["two spaces"])
        self.path.chmod(0o444)
        self.assertEqual(self.install(), 0)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o444)
        self.assertEqual(self.remove(), 0)
        self.assertEqual(self.path.read_bytes(), SHAPES["two spaces"])
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o444)

    def test_a_system_that_wont_replace_a_read_only_file_still_gets_the_edit_and_the_flag_back(self):
        # Windows refuses os.replace onto a read-only file (CI, 19 Dec: install gave 1); POSIX allows it, so a stand-in
        # replace refuses the way Windows does
        real = os.replace

        def like_windows(src, dst):
            if os.path.exists(dst) and not os.stat(dst).st_mode & 0o200:
                raise PermissionError(13, "Access is denied", str(dst))
            real(src, dst)
        with mock.patch.object(gi.os, "replace", like_windows):
            self.test_a_read_only_file_is_edited_in_place_and_comes_back_read_only()
        self.assertEqual(self.leftovers(), [])

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs a folder that refuses writes")
    def test_a_folder_that_refuses_writes_gives_a_message_and_changes_nothing(self):
        self.path.write_bytes(SHAPES["two spaces"])
        self.dir.chmod(0o555)
        self.addCleanup(self.dir.chmod, 0o755)
        try:
            code = self.install()
        except Exception as e:  # noqa: BLE001
            self.fail(f"install raised {type(e).__name__}: {e}")
        self.assertEqual(code, 1)
        self.assertEqual(self.path.read_bytes(), SHAPES["two spaces"])
        self.assertTrue(any("can't be written" in ln for ln in self.lines), self.lines)

    def test_an_unreadable_file_is_refused_with_its_name(self):
        if os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0):
            self.skipTest("needs a file that refuses reads")
        self.path.write_bytes(SHAPES["two spaces"])
        self.path.chmod(0)
        self.addCleanup(self.path.chmod, 0o644)
        self.assertEqual(self.install(), 1)
        self.assertTrue(any(str(self.path) in ln for ln in self.lines))

    def test_a_folder_where_the_file_should_be_is_refused_not_a_traceback(self):
        self.path.mkdir()
        try:
            code = self.install()
        except Exception as e:  # noqa: BLE001
            self.fail(f"install raised {type(e).__name__}: {e}")
        self.assertEqual(code, 1)

    def test_links_that_lead_nowhere_are_refused_or_followed_never_a_traceback(self):
        loop = self.dir / "loop.json"
        loop.symlink_to(loop.name)
        for link, label in ((loop, "loop"),):
            for act in (lambda p=link: gi.install(p, self.home, yes=True, out=self.lines.append, user_settings=self.other),
                        lambda p=link: gi.remove(p, self.home, out=self.lines.append),
                        lambda p=link: gi.status(p, self.home, out=self.lines.append, user_settings=self.other)):
                try:
                    act()
                except Exception as e:  # noqa: BLE001
                    self.fail(f"{label}: raised {type(e).__name__}: {e}")

    def test_no_temporary_file_is_left_when_the_write_fails_halfway(self):
        self.path.write_bytes(SHAPES["two spaces"])
        real = os.replace

        def boom(src, dst):
            raise OSError("disk full")
        os.replace = boom
        try:
            self.assertEqual(self.install(), 1)
        finally:
            os.replace = real
        self.assertEqual(self.path.read_bytes(), SHAPES["two spaces"])
        self.assertEqual(self.leftovers(), [])
        self.assertEqual([p.name for p in self.dir.iterdir() if "backup" in p.name], [])  # no backup of a change never made
        self.assertTrue(any("can't be written" in ln for ln in self.lines), self.lines)

    def test_a_dry_run_and_a_refusal_to_confirm_write_nothing_at_all(self):
        self.path.write_bytes(SHAPES["two spaces"])
        before = sorted(p.name for p in self.dir.iterdir())
        self.assertEqual(gi.install(self.path, self.home, dry_run=True, out=self.lines.append, user_settings=self.other), 0)
        self.assertEqual(gi.install(self.path, self.home, confirm=lambda _q: False, out=self.lines.append, user_settings=self.other), 1)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), before)
        self.assertEqual(self.path.read_bytes(), SHAPES["two spaces"])
        self.assertFalse((self.home / gi.STATE).exists())


class BackupTest(Base):
    """Bug hunt, 25 Dec 2026: "env" in the settings can hold keys, and the backup stays after `gate remove`."""

    def backup(self) -> Path:
        return next(p for p in self.dir.iterdir() if ".lunete-backup-" in p.name)

    @unittest.skipIf(os.name == "nt", "Windows has no such permissions")
    def test_the_backup_can_be_read_by_no_more_people_than_the_file(self):
        self.addCleanup(os.umask, os.umask(0o022))
        for mode, want in ((0o600, 0o600), (0o640, 0o640), (0o644, 0o644), (0o400, 0o600)):
            with self.subTest(oct(mode)):
                for p in self.dir.iterdir():
                    p.unlink()
                self.path.write_bytes(SHAPES["two spaces"])
                self.path.chmod(mode)
                self.assertEqual(self.install(), 0)
                self.assertEqual(oct(stat.S_IMODE(self.backup().stat().st_mode)), oct(want))
                self.assertEqual(self.backup().read_bytes(), SHAPES["two spaces"])
                self.assertEqual(self.remove(), 0)


class LineEndingsTest(Base):
    """Bug hunt, 25 Dec 2026: every CRLF became LF, and the diff on screen didn't show it."""

    def test_install_and_remove_keep_the_files_own_line_endings(self):
        for name, original in {"no hooks yet": SHAPES["CRLF"], "hooks of its own": SHAPES["other tools' hooks"].replace(b"\n", b"\r\n")}.items():
            with self.subTest(name):
                for p in self.dir.iterdir():
                    p.unlink()
                self.path.write_bytes(original)
                self.assertEqual(self.install(), 0)
                installed = self.path.read_bytes()
                self.assertEqual(installed.count(b"\n"), installed.count(b"\r\n"))
                self.assertGreater(installed.count(b"\r\n"), original.count(b"\r\n"))
                self.path.write_bytes(installed.replace(b"{", b'{\r\n  "edited": true,', 1))  # so `remove` can't bring the backup back
                self.assertEqual(self.remove(), 0)
                left = self.path.read_bytes()
                self.assertEqual(left.count(b"\n"), left.count(b"\r\n"))
                self.assertTrue(json.loads(left)["edited"])
                self.assertNotIn(b"lunete", left)

    def test_the_lines_that_were_there_are_not_touched(self):
        self.path.write_bytes(SHAPES["CRLF"])
        self.assertEqual(self.install(), 0)
        self.assertTrue(self.path.read_bytes().startswith(SHAPES["CRLF"].rstrip(b"\r\n}")))


class HalfAnInstallTest(Base):
    """Bug hunt, 25 Dec 2026: one of the two hooks taken out by hand, and a disk that fills up between the two files."""

    def test_an_approvals_hook_taken_out_by_hand_comes_back_without_a_second_other_one(self):
        self.path.write_bytes(SHAPES["two spaces"])
        self.assertEqual(self.install(), 0)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        del data["hooks"]["PreToolUse"]
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        self.assertEqual(self.install(), 0)
        after = json.loads(self.path.read_text(encoding="utf-8"))["hooks"]
        self.assertEqual({event: len(groups) for event, groups in after.items()}, {"PreToolUse": 1, "Notification": 1})

    def no_space(self):
        return mock.patch.object(gi, "_save_state", side_effect=OSError(28, "No space left on device"))

    def test_an_install_whose_note_cannot_be_saved_says_what_it_wrote_and_can_be_undone(self):
        self.path.write_bytes(SHAPES["two spaces"])
        with self.no_space():
            self.assertEqual(self.install(), 0)
        said = "\n".join(self.lines)
        self.assertIn("Installed. Backup: ", said)
        self.assertIn("No space left on device", said)
        self.assertEqual(self.remove(), 0)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), json.loads(SHAPES["two spaces"]))

    def test_a_remove_whose_note_cannot_be_saved_says_that_the_hooks_are_out(self):
        self.path.write_bytes(SHAPES["two spaces"])
        self.assertEqual(self.install(), 0)
        with self.no_space():
            self.assertEqual(self.remove(), 0)
        self.assertEqual(self.path.read_bytes(), SHAPES["two spaces"])
        said = "\n".join(self.lines)
        self.assertIn("Removed Lunete's hooks.", said)
        self.assertIn("No space left on device", said)
        self.assertEqual(self.install(), 0)  # the old note gets in nobody's way
        self.assertEqual(self.remove(), 0)
        self.assertEqual(self.path.read_bytes(), SHAPES["two spaces"])


class HalfACharacterTest(Base):
    """Bug hunt, 25 Dec 2026: JSON can carry half of a surrogate pair, which no file can hold unescaped."""

    def test_another_bash_hook_with_one_in_its_command_can_be_printed(self):
        self.path.write_text('{"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo \\ud800"}]}]}}\n',
                             encoding="utf-8")
        self.assertEqual(self.install(), 0, self.lines)
        self.assertIn("Another hook already runs before Bash commands: echo \\ud800", "\n".join(self.lines))
        "\n".join(self.lines).encode("utf-8")  # as a terminal needs it

    def test_it_stays_as_it_was_written(self):
        self.path.write_text('{\n  "hooks": {},\n  "note": "\\ud800 caf\u00e9"\n}\n', encoding="utf-8")
        self.assertEqual(self.install(), 0, self.lines)
        self.assertIn('"note": "\\ud800 caf\u00e9"', self.path.read_text(encoding="utf-8"))
        self.path.write_text(self.path.read_text(encoding="utf-8").replace("caf\u00e9", "tea"), encoding="utf-8")  # edited since
        self.assertEqual(self.remove(), 0, self.lines)
        self.assertIn('"note": "\\ud800 tea"', self.path.read_text(encoding="utf-8"))


class RecognitionTest(unittest.TestCase):
    def test_only_lunetes_own_commands_are_taken_for_lunetes(self):
        ours = [gi.hook_command(None, 330), gi.hook_command(Path("/tmp/x"), 330)]
        for command in ours:
            self.assertTrue(gi.HOOK_RE.search(command), command)
        for other in ("guard.sh", "python3 -m lunetest gate check", "python3 -m lunete gate checkout", "python3 -m lunete gate status",
                      "python3 -m other gate check", "echo lunete", "python3 -m lunete gate", "rm -rf /tmp/lunete gate check"):
            self.assertFalse(gi.HOOK_RE.search(other), other)


if __name__ == "__main__":
    unittest.main()
