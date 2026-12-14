# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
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
        if new <= (0, 8, 0):
            self.skipTest("0.8.0 was the last release under the 3 Dec rule (Added bumped the middle number)")
        problems, _, _ = rg.judge(self.sections[rg.show(new)], prev, new, [])
        self.assertEqual(problems, [], f"## {rg.show(new)} after {rg.show(prev)}")

    def test_unreleased_uses_only_standard_headings(self):
        unreleased = self.sections.get("Unreleased")
        if unreleased is None:
            self.skipTest("no ## Unreleased section")
        self.assertEqual((unreleased.unknown, unreleased.loose), ([], 0))

    def judge(self, first, heading, new):
        s = rg.parse_changelog(f"## {rg.show(new)} (2026-12-14)\n\n{first}\n\n**{heading}**\n- x\n")[rg.show(new)]
        return rg.judge(s, (0, 8, 0), new, [])

    def test_before_1_0_a_patch_may_add_something(self):
        problems, want, _ = self.judge("Patch: adds x.", "Added", (0, 8, 1))
        self.assertEqual((problems, want), ([], "patch"))

    def test_before_1_0_the_middle_number_needs_a_named_milestone(self):
        problems, _, _ = self.judge("Minor: adds x.", "Added", (0, 9, 0))
        self.assertTrue(any("release it as 0.8.1, or name the milestone" in p for p in problems), problems)
        self.assertEqual(self.judge("Minor (milestone: Runs board): adds x.", "Added", (0, 9, 0))[0], [])

    def test_before_1_0_a_breaking_change_waits_for_a_milestone(self):
        problems, _, _ = self.judge("Minor: renames a flag.", "Breaking", (0, 9, 0))
        self.assertTrue(any("Breaking entry before 1.0" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
