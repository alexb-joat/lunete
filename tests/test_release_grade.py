# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""scripts/release_grade.py keeps the CHANGELOG readable for the release check (RELEASING.md)."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import release_grade as rg  # noqa: E402


class ChangelogGradeTest(unittest.TestCase):
    def setUp(self):
        self.sections = rg.parse_changelog((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        self.released = sorted(rg.parse_version(v) for v in self.sections if v[0].isdigit())

    def test_the_newest_entry_fits_its_number(self):
        new, prev = self.released[-1], self.released[-2]
        problems, _, _ = rg.judge(self.sections[rg.show(new)], prev, new, [])
        self.assertEqual(problems, [], f"## {rg.show(new)} after {rg.show(prev)}")

    def test_unreleased_uses_only_standard_headings(self):
        unreleased = self.sections.get("Unreleased")
        if unreleased is None:
            self.skipTest("no ## Unreleased section")
        self.assertEqual((unreleased.unknown, unreleased.loose), ([], 0))

    def test_a_patch_that_adds_something_is_refused(self):
        s = rg.parse_changelog("## 0.7.1 (2026-12-04)\n\nPatch: adds x.\n\n**Added**\n- x\n")["0.7.1"]
        problems, want, _ = rg.judge(s, (0, 7, 0), (0, 7, 1), [])
        self.assertEqual(want, "minor")
        self.assertTrue(any("release it as 0.8.0" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
