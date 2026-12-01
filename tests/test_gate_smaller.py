"""Findings 8-12 of the gate fixes brief: the smaller ones."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from lunete import gate_install as gi
from tests.test_gate import temp_home


def quiet(*_a, **_k):
    return None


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
        self.assertEqual(Path(os.readlink(self.link)), self.target)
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


if __name__ == "__main__":
    unittest.main()
