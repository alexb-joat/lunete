# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""The wheel carries what the app needs: every file under `lunete/static/` is named by a `package-data` pattern.

setuptools only ships static files that a pattern in `pyproject.toml` matches, and `*` does not cross a folder, so a file in
a new subfolder (say `static/img/x.png`) would pass every other test and be missing from the wheel. Standard library
only: `tomllib` needs Python 3.11 and CI runs 3.10, so the list is read with a regex."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "lunete"


def _toml_section(text, header):
    """The body of one `[header]` table: from its line to the next `[` line at the start of a line."""
    m = re.search(r"^\[" + re.escape(header) + r"\][^\n]*\n(.*?)(?=^\[|\Z)", text, re.M | re.S)
    assert m, f"pyproject.toml has no [{header}] table"
    return m.group(1)


def _string_list(body, key):
    m = re.search(r"^" + re.escape(key) + r"\s*=\s*\[(.*?)\]", body, re.M | re.S)
    assert m, f"no `{key} = [...]` in that table"
    return re.findall(r'"([^"]+)"', m.group(1))


def _patterns():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    return _string_list(_toml_section(text, "tool.setuptools.package-data"), "lunete")


class PackageDataTest(unittest.TestCase):
    def test_pattern_list_is_read(self):
        # If the regex ever stops matching, the next test would pass on an empty list; this one says why.
        self.assertTrue(_patterns(), "no package-data patterns found for the lunete package")

    def test_every_static_file_is_matched_by_a_pattern(self):
        matched = set()
        for pattern in _patterns():
            matched.update(p for p in PKG.glob(pattern) if p.is_file())  # pathlib's `*` stays inside one folder, like setuptools'
        static = {p for p in (PKG / "static").rglob("*") if p.is_file() and "__pycache__" not in p.parts}
        self.assertTrue(static, "no files under lunete/static/")
        missing = sorted(p.relative_to(PKG).as_posix() for p in static - matched)
        self.assertEqual(missing, [], "these static files are in no package-data pattern, so the wheel would leave them out: add a pattern in pyproject.toml")

    def test_every_pattern_matches_something(self):
        # A pattern that matches nothing is a leftover (a folder that was renamed) and hides the one that is missing.
        for pattern in _patterns():
            self.assertTrue([p for p in PKG.glob(pattern) if p.is_file()], f"package-data pattern {pattern!r} matches no file")

    def test_every_package_folder_is_listed_in_packages(self):
        # `packages = [...]` is explicit, so a new subfolder with Python files would be left out of the wheel too.
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        listed = set(_string_list(_toml_section(text, "tool.setuptools"), "packages"))
        found = set()
        for top in ("lunete", "hlidskjalv"):
            for init in (ROOT / top).rglob("__init__.py"):
                found.add(".".join(init.parent.relative_to(ROOT).parts))
            for py in (ROOT / top).rglob("*.py"):
                if "__pycache__" not in py.parts:
                    found.add(".".join(py.parent.relative_to(ROOT).parts))
        self.assertEqual(sorted(found - listed), [], "Python folders missing from `packages` in pyproject.toml")


if __name__ == "__main__":
    unittest.main()
