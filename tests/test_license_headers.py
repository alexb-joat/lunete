# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""Every source file of the project's own code points to NOTICE, as section 7 of the AGPL asks.

The licence says whoever adds terms "must place, in the relevant source files, a
statement of the additional terms ... or a notice indicating where to find the
applicable terms". Third-party files (vendor/) are not ours and carry no header.
A new file without the two lines fails here.
"""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPDX = "SPDX-License-Identifier: AGPL-3.0-or-later"
POINTER = "Part of Lunete; additional terms under section 7 of the licence are in NOTICE."
SUFFIXES = (".py", ".sh", ".ps1", ".js", ".css", ".html")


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

    def test_every_own_source_file_points_to_notice(self):
        own = [rel for rel in self.files
               if not rel.startswith("docs/") and "/vendor/" not in rel
               and (rel.endswith(".py") or (rel.endswith(SUFFIXES) and not rel.startswith("tests/")))]
        self.assertTrue(own, "git ls-files found no source files")
        missing = []
        for rel in own:
            head = "\n".join((ROOT / rel).read_text(encoding="utf-8").splitlines()[:4])
            if SPDX not in head or POINTER not in head:
                missing.append(rel)
        self.assertEqual(missing, [], "source files without the SPDX line and the NOTICE pointer")

    def test_vendored_files_carry_no_header_of_ours(self):
        for rel in (r for r in self.files if "/vendor/" in r):
            text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")[:2000]
            self.assertNotIn(POINTER, text, rel)


if __name__ == "__main__":
    unittest.main()
