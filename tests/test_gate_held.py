# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""`gate status` and Settings say whether commands are held, not only whether the hook is in a file. A project's or an
organization's settings can switch the hook off (code.claude.com/docs/en/settings-reference, read 26 Dec 2026)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate_install as gi


class Held(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.user = self.dir / "home" / ".claude" / "settings.json"
        self.home = self.dir / "data"
        self.project = self.dir / "project"
        self.managed = self.dir / "managed-settings.json"
        (self.project / ".git").mkdir(parents=True)
        self.user.parent.mkdir(parents=True)
        self.home.mkdir()
        for patch in (mock.patch.dict(os.environ, {"HOME": str(self.dir / "home")}),
                      mock.patch.object(gi, "managed_settings_files", return_value=[self.managed])):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        self.assertEqual(gi.install(self.user, self.home, yes=True, out=lambda *_: None), 0)
        self.shared = self.project / ".claude" / "settings.json"
        self.local = self.project / ".claude" / "settings.local.json"

    def put(self, path, **keys):
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        path.write_text(json.dumps({**data, **keys}), encoding="utf-8")

    def held(self, folder=None):
        st = gi.state(self.user, self.home, user_settings=self.user, folders=[folder or self.project])
        return st["held"], "\n".join(st["held_lines"])

    def assertOff(self, path, key, folder=None):
        held, text = self.held(folder)
        self.assertIs(held, False, text)
        self.assertIn("NOT held", text)
        self.assertIn(str(path), text)
        self.assertIn(key, text)
        self.assertIn("To change", text)

    def test_nothing_switches_it_off(self):
        held, text = self.held()
        self.assertIs(held, True, text)
        for unseen in ("--settings", "--bare", "--safe-mode", "claude.ai", "trust", "running session", str(self.project)):
            self.assertIn(unseen, text)

    def test_project_files_switch_it_off(self):
        for path in (self.shared, self.local):
            with self.subTest(path.name):
                self.put(path, disableAllHooks=True)
                self.assertOff(path, "disableAllHooks")
                path.unlink()

    def test_local_file_of_the_repository_root_counts_from_a_subfolder(self):
        sub = self.project / "a" / "b"
        sub.mkdir(parents=True)
        self.put(self.local, disableAllHooks=True)
        self.assertOff(self.local, "disableAllHooks", sub)

    def test_the_higher_file_wins(self):
        self.put(self.shared, disableAllHooks=True)
        self.put(self.local, disableAllHooks=False)
        self.assertIs(self.held()[0], True)
        self.put(self.user, disableAllHooks=True)
        self.assertIs(self.held()[0], True)
        self.local.unlink()
        self.shared.unlink()
        self.assertOff(self.user, "disableAllHooks")

    def test_managed_settings(self):
        for keys in ({"disableAllHooks": True}, {"allowManagedHooksOnly": True}, {"strictPluginOnlyCustomization": True},
                     {"strictPluginOnlyCustomization": ["skills", "hooks"]}):
            with self.subTest(str(keys)):
                self.managed.write_text(json.dumps(keys), encoding="utf-8")
                self.assertOff(self.managed, next(iter(keys)))
                self.assertIn("administrator", self.held()[1])
        self.managed.write_text('{"strictPluginOnlyCustomization": ["skills"]}', encoding="utf-8")
        self.assertIs(self.held()[0], True)
        self.put(self.user, disableAllHooks=True)
        self.managed.write_text('{"disableAllHooks": false}', encoding="utf-8")
        self.assertIs(self.held()[0], True)

    def test_managed_only_keys_in_a_project_file_change_nothing(self):
        self.put(self.shared, allowManagedHooksOnly=True, strictPluginOnlyCustomization=True)
        self.assertIs(self.held()[0], True)

    def test_env_that_starts_claude_code_without_hooks_is_unknown(self):
        for name in ("CLAUDE_CODE_SAFE_MODE", "CLAUDE_CODE_SIMPLE"):
            with self.subTest(name):
                self.put(self.shared, env={name: "1"})
                held, text = self.held()
                self.assertIsNone(held, text)
                self.assertIn(name, text)
                self.assertIn(str(self.shared), text)

    def test_a_file_that_cannot_be_read_is_unknown(self):
        self.shared.parent.mkdir(parents=True)
        self.shared.write_text("{", encoding="utf-8")
        held, text = self.held()
        self.assertIsNone(held, text)
        self.assertIn(str(self.shared), text)

    def test_no_hook_is_not_held(self):
        self.user.write_text("{}", encoding="utf-8")
        held, text = self.held()
        self.assertIs(held, False)
        self.assertIn("gate install", text)

    def entry(self, **keys):
        """Change Lunete's own PreToolUse entry by hand, and hand back the data."""
        data = json.loads(self.user.read_text(encoding="utf-8"))
        data["hooks"]["PreToolUse"][0]["hooks"][0].update(keys)
        self.user.write_text(json.dumps(data), encoding="utf-8")
        return data

    def test_an_entry_that_does_not_hold_every_command_is_not_held(self):
        original = self.user.read_bytes()
        for name, value in (("async", True), ("asyncRewake", True), ("if", "Bash(git *)")):
            with self.subTest(name):
                self.user.write_bytes(original)
                self.entry(**{name: value})
                self.assertOff(self.user, name)

    def test_a_second_clean_entry_after_a_marked_one_is_held(self):
        clean = json.loads(self.user.read_text(encoding="utf-8"))["hooks"]["PreToolUse"][0]
        data = self.entry(**{"async": True})
        data["hooks"]["PreToolUse"].append(clean)
        self.user.write_text(json.dumps(data), encoding="utf-8")
        held, text = self.held()
        self.assertIs(held, True, text)

    def test_a_time_limit_too_short_to_answer_is_not_held(self):
        self.entry(timeout=1)
        self.assertOff(self.user, "time limit")

    def test_a_wait_raised_after_the_install_is_still_held(self):
        """The hook gives up at its own --limit, before Claude Code's timeout, and Claude Code then asks."""
        with mock.patch.object(gi.gate_hook, "configured_wait", return_value=1800.0):
            held, text = self.held()
        self.assertIs(held, True, text)

    def test_status_prints_the_verdict_and_writes_nothing(self):
        self.put(self.shared, disableAllHooks=True)
        before = (self.user.read_bytes(), self.shared.read_bytes())
        said = []
        with mock.patch.object(gi.Path, "cwd", return_value=self.project):
            gi.status(self.user, self.home, out=said.append, user_settings=self.user)
        text = "\n".join(said)
        self.assertIn("NOT held", text)
        self.assertIn(str(self.shared), text)
        self.assertEqual((self.user.read_bytes(), self.shared.read_bytes()), before)

    def test_status_with_lunete_not_running_is_not_held(self):
        said = []
        with mock.patch.object(gi.Path, "cwd", return_value=self.project), \
                mock.patch.object(gi.gate_hook, "server_port", return_value=None):
            gi.status(self.user, self.home, out=said.append, user_settings=self.user)
        self.assertIn("NOT held", "\n".join(said))
        self.assertIn("isn't answering", "\n".join(said))


if __name__ == "__main__":
    unittest.main()
