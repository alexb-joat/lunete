# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Every source file of the project's own code names the licence and the copyright holder.

Third-party files (vendor/) are not ours and carry no header. A new file without the two
SPDX lines fails here, and so does a pyproject.toml or LICENSE that names a different
licence from the headers.
"""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LICENSE_ID = "FSL-1.1-ALv2"
SPDX = f"SPDX-License-Identifier: {LICENSE_ID}"
COPYRIGHT = "SPDX-FileCopyrightText: 2026 Alex Bubnov"
SUFFIXES = (".py", ".rs", ".sh", ".ps1", ".js", ".css", ".html")


def _tracked() -> list[str] | None:
    try:
        return subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                              check=True, timeout=30).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return None


class LicenseHeaders(unittest.TestCase):
    def setUp(self):
        self.files = _tracked()
        if self.files is None:
            self.skipTest("not a git checkout, so the tracked source files can't be listed")

    def test_every_own_source_file_has_the_licence_header(self):
        own = [rel for rel in self.files
               if not rel.startswith("docs/") and "/vendor/" not in rel
               and (rel.endswith(".py") or (rel.endswith(SUFFIXES) and not rel.startswith("tests/")))]
        self.assertTrue(own, "git ls-files found no source files")
        missing = []
        for rel in own:
            head = "\n".join((ROOT / rel).read_text(encoding="utf-8").splitlines()[:4])
            if SPDX not in head or COPYRIGHT not in head:
                missing.append(rel)
        self.assertEqual(missing, [], f"source files without the two header lines; put {SPDX!r} and "
                                  f"{COPYRIGHT!r} as comments in the first 4 lines")

    def test_vendored_files_carry_no_header_of_ours(self):
        for rel in (r for r in self.files if "/vendor/" in r):
            text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")[:2000]
            self.assertNotIn(COPYRIGHT, text, rel)


class LicenseFiles(unittest.TestCase):
    def test_package_metadata_names_the_same_licence(self):
        self.assertIn(f'license = "{LICENSE_ID}"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    def test_license_file_is_the_named_licence(self):
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Functional Source License, Version 1.1, ALv2 Future License\n"))
        self.assertIn(f"\n{LICENSE_ID}\n", text)
        self.assertIn("Copyright 2026 Alex Bubnov", text)


if __name__ == "__main__":
    unittest.main()
