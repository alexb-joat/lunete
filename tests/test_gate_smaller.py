# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""Findings 8-12 of the gate fixes brief: the smaller ones."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lunete import __main__ as M
from lunete import gate_install as gi
from tests.test_gate import temp_home


def quiet(*_a, **_k):
    return None


class AskYesTest(unittest.TestCase):
    def test_a_closed_input_is_a_no_not_a_traceback(self):
        """Windows reports a NUL stdin as a terminal, and input() then finds the end of the file."""
        with mock.patch("builtins.input", side_effect=EOFError), mock.patch("builtins.print"):
            self.assertIs(M.ask_yes("Write this change? [y/N] "), False)
        for said, answer in (("y", True), (" YES ", True), ("n", False), ("", False)):
            with mock.patch("builtins.input", return_value=said):
                self.assertIs(M.ask_yes("?"), answer, said)


class SymlinkedSettingsTest(unittest.TestCase):
    """Finding 8: a dotfiles link stays a link."""

    def setUp(self):
        self.home = temp_home(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "dotfiles").mkdir()
        self.target = self.dir / "dotfiles" / "settings.json"
        self.link = self.dir / "settings.json"

    def test_install_and_remove_keep_the_link_and_update_its_target(self):
        original = '{\n  "theme": "dark"\n}\n'
        self.target.write_text(original)
        os.symlink(self.target, self.link)
        self.assertEqual(gi.install(self.link, self.home, yes=True, out=quiet), 0)
        self.assertTrue(self.link.is_symlink())
        pointing = os.readlink(self.link)
        if os.name == "nt":
            pointing = pointing.removeprefix("\\\\?\\")  # Windows answers with the extended-length prefix, the same place
        self.assertEqual(Path(pointing), self.target)  # untouched: still the target the link was made with
        self.assertIn("gate check", self.target.read_text())
        self.assertIsNotNone(gi.installed(json.loads(self.target.read_text()), self.link))
        self.assertEqual(gi.remove(self.link, self.home, out=quiet), 0)
        self.assertTrue(self.link.is_symlink())
        self.assertEqual(self.target.read_text(), original)  # byte-exact

    def test_an_edited_file_behind_a_link_also_keeps_the_link(self):
        self.target.write_text('{"theme": "dark"}\n')
        os.symlink(self.target, self.link)
        gi.install(self.link, self.home, yes=True, out=quiet)
        text = self.target.read_text().replace('"dark"', '"light"')  # the user edits it after install
        self.target.write_text(text)
        self.assertEqual(gi.remove(self.link, self.home, out=quiet), 0)
        self.assertTrue(self.link.is_symlink())
        self.assertIn('"light"', self.target.read_text())
        self.assertNotIn("gate check", self.target.read_text())

    def test_a_link_to_a_file_that_does_not_exist_yet_stays_a_link_after_remove(self):
        os.symlink(self.target, self.link)
        self.assertEqual(gi.install(self.link, self.home, yes=True, out=quiet), 0)
        self.assertTrue(self.link.is_symlink())
        self.assertTrue(self.target.is_file())
        self.assertEqual(gi.remove(self.link, self.home, out=quiet), 0)
        self.assertTrue(self.link.is_symlink())
        self.assertFalse(self.target.exists())  # what install made is gone, the user's link is not


class RemoveKeepsUsersGroupsTest(unittest.TestCase):
    """Finding 9."""

    def test_a_group_the_user_left_with_an_empty_hooks_list_survives_remove(self):
        home = temp_home(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "settings.json"
        path.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "Edit", "hooks": []}]}}, indent=2) + "\n")
        gi.install(path, home, yes=True, out=quiet)
        path.write_text(path.read_text() + "\n")  # no longer exactly as install left it: remove edits the file
        self.assertEqual(gi.remove(path, home, out=quiet), 0)
        data = json.loads(path.read_text())
        self.assertEqual(data["hooks"]["PreToolUse"], [{"matcher": "Edit", "hooks": []}])

    def test_our_own_group_goes_and_an_empty_PreToolUse_is_dropped(self):
        home = temp_home(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "settings.json"
        path.write_text('{"theme": "dark"}\n')
        gi.install(path, home, yes=True, out=quiet)
        path.write_text(path.read_text() + "\n")
        gi.remove(path, home, out=quiet)
        self.assertEqual(json.loads(path.read_text()), {"theme": "dark"})


class DangerRmSpellingsTest(unittest.TestCase):
    """Finding 10: only danger rules are held, so every spelling of a forced recursive delete must be one."""

    def level(self, cmd):
        from lunete import risks
        return risks.severity(risks.classify(cmd))

    def test_every_spelling_of_recursive_and_force_is_held(self):
        from lunete import risks
        for cmd in ("rm -rf x", "rm -fr x", "rm -rfv x", "rm -vrf x", "rm -fvr x", "rm -r -f x", "rm -f -r x",
                    "rm --recursive --force x", "rm --force --recursive x", "rm -r --force x", "rm --recursive -f x",
                    "rm -Rf x", "rm -R -f x", "rm -f dir -r", "RM -RF x", "cd a && rm -rfv build", "sudo rm -rf x"):
            self.assertTrue(risks.holds(risks.classify(cmd)), cmd)

    def test_plain_and_single_flag_deletes_keep_their_level(self):
        for cmd in ("rm file.txt", "rm -r", "rm -r dir", "rm -f file", "rm --recursive dir", "rm --force file",
                    "rm -i file", "rm file-r.txt", "echo -rf", "ls -rf"):
            self.assertIsNone(self.level(cmd), cmd)

    def test_flags_after_a_separator_still_hold_as_they_did_before(self):
        # When in doubt the gate holds: a `;` inside quotes must not hide the flags from the rule.
        self.assertEqual(self.level("rm -r dir; ls -f"), "high")
        self.assertEqual(self.level("rm -r 'a;b' -f"), "high")


if __name__ == "__main__":
    unittest.main()
