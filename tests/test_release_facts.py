# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""The version is written in three places; they must say the same thing, and the changelog must date it.

`pyproject.toml` (what pip installs), `lunete/__init__.py` (what `lunete --version` prints) and the newest
`## x.y.z (date)` heading in `CHANGELOG.md`. Standard library only: `tomllib` needs Python 3.11 and CI runs 3.10,
so the one line is read with a regex."""
import datetime
import re
import unittest
from pathlib import Path

import lunete

ROOT = Path(__file__).resolve().parent.parent


def _pyproject_version():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
    assert m, "pyproject.toml has no `version = \"...\"` line"
    return m.group(1)


def _newest_changelog_heading():
    """The first `## x.y.z (date)` heading: (version, date text). Headings like `## Before 0.3.0` are skipped."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(r"^## (\d+\.\d+\.\d+) \(([^)]*)\)\s*$", text, re.M)
    assert m, "CHANGELOG.md has no `## x.y.z (date)` heading"
    return m.group(1), m.group(2)


class ReleaseFactsTest(unittest.TestCase):
    def test_pyproject_and_package_agree(self):
        self.assertEqual(_pyproject_version(), lunete.__version__)

    def test_newest_changelog_entry_is_this_version(self):
        version, _ = _newest_changelog_heading()
        self.assertEqual(version, lunete.__version__, "CHANGELOG.md's newest heading is not the version being built")

    def test_changelog_date_is_a_real_day(self):
        _, date = _newest_changelog_heading()
        self.assertRegex(date, r"^\d{4}-\d{2}-\d{2}$", "write the date as YYYY-MM-DD")
        datetime.date.fromisoformat(date)  # 2026-02-30 would pass the pattern but is not a day


if __name__ == "__main__":
    unittest.main()
