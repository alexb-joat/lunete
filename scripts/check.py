# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Run CI's test and lint steps on this machine, in one command, before a push.

    python scripts/check.py            # unit tests and lint
    python scripts/check.py --full     # also the app's tests (needs Rust) and the browser tests in Firefox and WebKit (needs Playwright)
    python scripts/check.py --dry-run  # list the steps and their commands, run nothing

One line per step: ok or FAIL with its duration. A failed step prints the end of
its output. The exit code is the number of failed steps, so 0 means all passed. A default
step that cannot run (its program or module is missing) counts as failed; a --full or
--online step that cannot run is skipped. On Linux the --full steps are the first to be
stopped when memory runs out, so they don't take your editor down.

The steps mirror .github/workflows/ci.yml. tests/test_check_matches_ci.py fails when
CI gains a step that is neither here nor listed in CI_ONLY with a reason.
The pre-push hook in .githooks runs this file: `git config core.hooksPath .githooks`.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import time
import venv
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAIL_LINES = 40
FROZEN = "{installed}"  # in an audit step: the packages installed in this interpreter, pinned (pip freeze)


@dataclass(frozen=True)
class Step:
    name: str
    argv: list[str]  # "python" = this interpreter; "audit" = pip-audit from requirements-audit.txt in a throwaway venv
    ci: str  # the ci.yml command this step stands for (kept equal by the test)
    when: str = "always"  # always | full | online
    env: dict[str, str] = field(default_factory=dict)
    modules: list[str] = field(default_factory=list)  # must import in this interpreter, else the step is skipped
    hint: str = ""  # how to get what a skipped step needs


STEPS = [
    Step("tests", ["python", "-m", "unittest", "discover", "-s", "tests", "-t", "."], ci="python -m unittest discover -s tests -t . -v"),
    Step("lint", ["ruff", "check", "."], ci="ruff check --output-format=github .",
         hint="pip install --require-hashes --no-deps -r requirements-dev.txt"),
    Step("app", ["cargo", "test", "--manifest-path", "app/Cargo.toml", "--locked", "-p", "lunete-app-core"],
         ci="cargo test --manifest-path app/Cargo.toml --locked -p lunete-app-core", when="full", hint="install Rust (app/README.md)"),
    Step("e2e", ["python", "-m", "unittest", "discover", "-s", "tests/e2e", "-t", "."],
         ci="python -m unittest discover -s tests/e2e -t . -v -k ${{ matrix.classes }}", when="full",
         env={"LUNETE_E2E": "1"}, modules=["playwright"],
         hint="pip install --require-hashes --no-deps -r requirements-e2e.txt && python -m playwright install firefox webkit"),
]

# CI commands that are deliberately not run here, each with its reason.
CI_ONLY = {
    "pip install": "environment setup: done once (CONTRIBUTING.md)",
    "python -m playwright install": "browser setup: done once per machine (CONTRIBUTING.md)",
    "apt-get": "the app's system libraries: installed once per machine (app/README.md)",
    "python app/package.py": "the app's package: minutes of compiling, so by hand when app/ changes (app/README.md)",
}


def find_program(name: str) -> str | None:
    """A program next to this interpreter first (an unactivated .venv), then on PATH."""
    return shutil.which(name, path=os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", "")]))


def run_audit(args: list[str]) -> subprocess.CompletedProcess[str]:
    """pip-audit from its own hash-pinned lockfile, in a throwaway environment, as CI does."""
    with tempfile.TemporaryDirectory(prefix="check-audit-") as tmp:
        if FROZEN in args:
            frozen = subprocess.run([sys.executable, "-m", "pip", "freeze", "--exclude-editable"], cwd=ROOT,
                                    capture_output=True, text=True)
            if frozen.returncode:
                return frozen
            installed = Path(tmp) / "installed.txt"
            installed.write_text(frozen.stdout, encoding="utf-8")
            args = [str(installed) if a == FROZEN else a for a in args]
        env_dir = Path(tmp) / "venv"
        venv.create(env_dir, with_pip=True)
        py = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        install = subprocess.run([str(py), "-m", "pip", "install", "-q", "--require-hashes", "--no-deps",
                                  "-r", "requirements-audit.txt"], cwd=ROOT, capture_output=True, text=True)
        if install.returncode:
            return install
        return subprocess.run([str(py), "-m", "pip_audit", *args], cwd=ROOT, capture_output=True, text=True)


def gives_way(argv: list[str]) -> list[str]:
    """The command, set to be the first to go when memory runs out (Linux). The kernel weighs size against a score, and an
    editor's windows carry 300, so a test browser or a compiler could outgrow the memory and the editor was killed for it.
    With a user systemd it also gets a limit of its own: 40% of the memory and 1 GB of swap."""
    if not sys.platform.startswith("linux"):
        return argv
    if choom := shutil.which("choom"):
        argv = [choom, "--adjust=1000", "--", *argv]
    if systemd_run := shutil.which("systemd-run"):
        scope = [systemd_run, "--user", "--scope", "--quiet", "--collect", "--slice-inherit", "--property=MemoryMax=40%",
                 "--property=MemorySwapMax=1G", "--property=OOMPolicy=continue"]
        if subprocess.run([*scope, "true"], capture_output=True).returncode == 0:  # CI and containers have no user systemd
            argv = [*scope, *argv]
    return argv


def run_step(step: Step) -> tuple[str, float, str]:
    """Return (status, seconds, output tail); status is ok, FAIL or skip."""
    missing = [m for m in step.modules if importlib.util.find_spec(m) is None]
    if missing:
        return "skip", 0.0, f"{', '.join(missing)} not installed in {sys.executable}" + (f"; {step.hint}" if step.hint else "")
    start = time.monotonic()
    if step.argv[0] == "audit":
        proc = run_audit(step.argv[1:])
    else:
        program = sys.executable if step.argv[0] == "python" else find_program(step.argv[0])
        if program is None:
            return "skip", 0.0, f"{step.argv[0]} not found next to {sys.executable} or on PATH" + (f"; {step.hint}" if step.hint else "")
        argv = [program, *step.argv[1:]]
        proc = subprocess.run(gives_way(argv) if step.when == "full" else argv, cwd=ROOT, capture_output=True, text=True,
                              env={**os.environ, **step.env})
    took = time.monotonic() - start
    out = (proc.stdout + proc.stderr).rstrip().splitlines()
    return ("ok" if proc.returncode == 0 else "FAIL"), took, "\n".join(out[-TAIL_LINES:])


def selected(steps: list[Step], full: bool, online: bool) -> list[Step]:
    return [s for s in steps if s.when == "always" or (s.when == "full" and full) or (s.when == "online" and online)]


def main(argv: list[str] | None = None, steps: list[Step] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run CI's test and lint steps locally.")
    ap.add_argument("--full", action="store_true", help="also run the slow steps (the app's tests, the browser tests)")
    ap.add_argument("--online", action="store_true", help="also run steps that need the network (none in this repo yet)")
    ap.add_argument("--dry-run", action="store_true", help="list the steps and commands; run nothing")
    args = ap.parse_args(argv)
    every = steps if steps is not None else STEPS
    todo = selected(every, args.full, args.online)
    if args.dry_run:
        for s in todo:
            env = "".join(f"{k}={v} " for k, v in s.env.items())
            print(f"{s.name:<8} {env}{' '.join(s.argv)}")
        return 0
    failed = 0
    for s in todo:
        status, took, tail = run_step(s)
        if status == "skip" and s.when == "always":
            status = "FAIL"  # a default step that cannot run would let a push through untested
        print(f"{status:<5} {s.name:<8} {took:6.1f} s" + (f"  ({tail})" if status == "skip" else ""), flush=True)
        if status == "FAIL":
            failed += 1
            print("      " + tail.replace("\n", "\n      "), flush=True)
    skipped = [s.name for s in every if s not in todo]
    if skipped:
        print(f"not run: {', '.join(skipped)} (see --full, --online)")
    return min(failed, 125)


if __name__ == "__main__":
    sys.exit(main())
