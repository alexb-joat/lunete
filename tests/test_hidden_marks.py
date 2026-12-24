# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Characters that hide or reorder text in a held command: shown as labels wherever the command is shown. The command itself
(what is judged, and what Claude Code runs) keeps them. Every command here is made up."""
from __future__ import annotations

import json
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate, gate_preview, sources
from lunete.redact import redact_command, visible
from tests.test_gate import ask_body, temp_home

SPOOF = "rm -rf build \u202e# gpj.sotohp\u202c"
LISTED = [*range(0x202A, 0x202F), *range(0x2066, 0x206A), 0x200E, 0x200F, 0x061C, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF,
          0x00, 0x07, 0x08, 0x0B, 0x0C, 0x0D, 0x1B, 0x7F, 0x85, 0x9B, 0xAD, 0x2028, 0x2029, 0x3164, 0xE0041]


class VisibleTest(unittest.TestCase):
    def test_every_mark_becomes_its_label_in_its_place(self):
        for code in LISTED:
            with self.subTest(f"U+{code:04X}"):
                self.assertEqual(visible(f"a{chr(code)}b"), f"a\u27e8U+{code:04X}\u27e9b")

    def test_ordinary_text_stays_as_it_is(self):
        for text in ("ls -la\n\techo hi", "one\r\ntwo", "\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd", "\u0645\u0631\u062d\u0628\u0627 \u0628\u0643",
                     "\u041f\u0440\u0438\u0432\u0435\u0442", "caf\u00e9 cafe\u0301", "\u2764\ufe0f 1\ufe0f\u20e3 \U0001f1f7\U0001f1f8",
                     "\U0001f468\u200d\U0001f4bb", "\U0001f468\U0001f3fd\u200d\U0001f4bb", "\U0001f3f3\ufe0f\u200d\U0001f308", "\U0001f9d1\u200d\u2696\ufe0f",
                     "\U0001f468\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466",
                     "\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f"):
            with self.subTest(ascii(text)):
                self.assertEqual(visible(text), text)

    def test_a_joiner_outside_an_emoji_is_shown(self):
        self.assertEqual(visible("r\u200dm \U0001f468\u200dx"), "r\u27e8U+200D\u27e9m \U0001f468\u27e8U+200D\u27e9x")

    def test_every_control_and_format_character_has_a_label(self):
        seen = {*range(0x600, 0x606), 0x6DD, 0x70F, 0x890, 0x891, 0x8E2, 0x110BD, 0x110CD, *range(0x13430, 0x13440)}  # these are drawn
        for code in range(0x110000):
            if unicodedata.category(chr(code)) in ("Cc", "Cf", "Zl", "Zp") and code not in seen and code not in (9, 10):
                self.assertEqual(visible(chr(code)), f"\u27e8U+{code:04X}\u27e9")

    def test_a_flag_carries_no_hidden_text(self):
        self.assertIn("\u27e8U+E0078\u27e9", visible("\U0001f3f4" + "\U000e0078" * 20 + "\U000e007f"))

    def test_a_mark_inside_a_secret_is_masked_with_it(self):
        self.assertEqual(redact_command("TOKEN=a\u202eb run"), "TOKEN=\u2022\u2022\u2022 run")

    def test_labelling_twice_changes_nothing(self):
        self.assertEqual(visible(visible(SPOOF)), visible(SPOOF))


class HeldCommandTest(unittest.TestCase):
    def setUp(self):
        self.home = temp_home(self)
        self.gate = gate.Gate(self.home)

    def test_the_card_gets_labels_and_says_so(self):
        view = self.gate.submit(ask_body(SPOOF)).view(True)
        self.assertEqual(view["command"], "rm -rf build \u27e8U+202E\u27e9# gpj.sotohp\u27e8U+202C\u27e9")
        self.assertTrue(view["hidden"])
        self.assertFalse(self.gate.submit(ask_body("rm -rf build", session="s2")).view(True)["hidden"])

    def test_the_command_is_judged_and_followed_as_written(self):
        with mock.patch.object(gate, "classify", wraps=gate.classify) as judged, \
                mock.patch.object(gate, "preview", return_value=None) as measured:
            self.gate.submit(ask_body(SPOOF))
        judged.assert_called_once_with(SPOOF)
        self.assertEqual(measured.call_args.args[0], SPOOF)

    def test_the_file_and_the_log_have_labels_also_for_rows_saved_before(self):
        req = self.gate.submit(ask_body(SPOOF))
        self.gate.decide(req.id, "deny")
        text = (self.home / gate.LOG_FILE).read_text(encoding="utf-8")
        self.assertNotIn("\u202e", text)
        self.assertIn("\u27e8U+202E\u27e9", text)
        with open(self.home / gate.LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": 1, "event": "outcome", "id": "old", "outcome": "denied", "command": SPOOF, "rules": []},
                               ensure_ascii=False) + "\n")
        self.assertNotIn("\u202e", json.dumps(self.gate.log_rows(), ensure_ascii=False))

    def test_a_tail_pushed_out_by_labels_is_not_cut_silently(self):
        view = self.gate.submit(ask_body("rm -rf build " + "\u200b" * 1000 + " other")).view(True)
        self.assertLessEqual(len(view["command"]), gate.SHOWN_COMMAND)
        self.assertTrue(view["truncated"])

    def test_the_names_it_would_delete(self):
        folder = temp_home(self)
        (folder / "a\u202egpj.b").write_text("x")
        self.assertEqual(gate_preview.measure([str(folder / "a\u202egpj.b")], str(folder))["names"], ["a\u27e8U+202E\u27e9gpj.b"])


class CommandsThatRanTest(unittest.TestCase):
    """An allowed command shows again in Activity, Review and the Log when it ran."""

    def test_every_reader_of_commands_labels_them(self):
        root = Path(sources.__file__).parent
        for name in ("sources.py", "codex.py"):
            source = (root / name).read_text(encoding="utf-8")
            with self.subTest(name):
                self.assertNotIn('"cmd": redact(', source)
                self.assertIn('"cmd": redact_command(', source)


if __name__ == "__main__":
    unittest.main()
