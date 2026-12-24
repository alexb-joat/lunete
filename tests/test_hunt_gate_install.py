# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, gate round 1 (16 Dec 2026): `gate install` and `gate remove` on settings files of every odd shape.

Every file here is a temporary one; nothing touches a real Claude Code settings file.
"""
from __future__ import annotations

import json
import os
import stat
import unittest
from pathlib import Path
from unittest import mock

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
        self.gone = str(self.dir / "old-lunete" / "bin" / "python3")
        with mock.patch.object(gi.sys, "executable", self.gone):
            self.assertEqual(self.install(), 0, "\n".join(self.lines))
        self.lines.clear()

    def test_status_says_that_the_hooks_program_is_gone(self):
        gi.status(self.path, self.home, out=self.lines.append, user_settings=self.other)
        self.assertIn(self.gone, "\n".join(self.lines))

    def test_install_puts_a_hook_that_runs_in_its_place(self):
        self.install()
        self.assertNotIn(self.gone, self.path.read_text(encoding="utf-8"), "\n".join(self.lines))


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
