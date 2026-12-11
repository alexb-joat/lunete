# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""scripts/check.py must run every test and lint step CI runs, or say why it doesn't."""

import contextlib
import io
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check  # noqa: E402


def normalise(line):
    """One command, with the program's directory dropped: /tmp/audit/bin/pip-audit -> pip-audit."""
    words = line.split()
    if not words:
        return ""
    words[0] = words[0].rsplit("/", 1)[-1]
    return " ".join(words)


def ci_commands():
    """Every command in ci.yml's `run:` keys, one-line or block (standard library only: no YAML parser)."""
    lines, block = [], None
    for raw in (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8").splitlines():
        indent = len(raw) - len(raw.lstrip())
        if block is not None:
            if raw.strip() and indent > block:
                lines.append(normalise(raw.strip()))
                continue
            block = None
        m = re.match(r"\s*(?:- )?run:\s*(.*)$", raw)
        if m:
            value = m.group(1).strip()
            if value in ("|", ">", "|-", ">-"):
                block = indent
            elif value:
                lines.append(normalise(value))
    return lines


class CheckMatchesCI(unittest.TestCase):
    def test_ci_has_commands(self):
        self.assertIn("python -m unittest discover -s tests -t . -v", ci_commands())

    def test_every_ci_command_is_run_by_check_or_listed_as_ci_only(self):
        covered = {normalise(s.ci) for s in check.STEPS}
        missing = [c for c in ci_commands() if c not in covered and not any(key in c for key in check.CI_ONLY)]
        self.assertEqual(missing, [], "ci.yml runs these but scripts/check.py doesn't (add a Step, or a CI_ONLY entry with its reason)")

    def test_every_check_step_still_exists_in_ci(self):
        commands = set(ci_commands())
        stale = [s.name for s in check.STEPS if normalise(s.ci) not in commands]
        self.assertEqual(stale, [], "scripts/check.py steps whose ci command is gone from ci.yml")

    def test_dry_run_lists_default_steps_only(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(check.main(["--dry-run"]), 0)
        self.assertIn("unittest discover -s tests -t .", out.getvalue())
        self.assertNotIn("e2e", out.getvalue())

    def test_exit_code_counts_failed_steps(self):
        steps = [
            check.Step("pass", ["python", "-c", "pass"], ci=""),
            check.Step("fail1", ["python", "-c", "raise SystemExit(3)"], ci=""),
            check.Step("fail2", ["python", "-c", "print('boom'); raise SystemExit(1)"], ci=""),
            check.Step("absent", ["no-such-program-xyz"], ci="", when="full", hint="install it"),
            check.Step("nomodule", ["python", "-c", "pass"], ci="", when="full", modules=["no_such_module_xyz"]),
            check.Step("required", ["no-such-program-xyz"], ci=""),  # a default step that cannot run fails the push
        ]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(check.main(["--full"], steps=steps), 3)
        text = out.getvalue()
        for expected in ("ok    pass", "FAIL  fail1", "boom", "skip  absent", "install it", "skip  nomodule", "FAIL  required"):
            self.assertIn(expected, text)


if __name__ == "__main__":
    unittest.main()
