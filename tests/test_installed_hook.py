# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The approvals hook from start to end: `gate install` run as a person runs it, then the line it wrote into
the settings file, unchanged, started by the shell Claude Code uses (`sh -c` on Linux and macOS; Git Bash on Windows,
or PowerShell without it: code.claude.com/docs/en/hooks, "Exec form and shell form", read 27 Dec 2026). The commands
below are text on the hook's stdin for it to judge; nothing here runs them. Every folder is a throw-away one."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from lunete import gate

from .test_gate import FakeLunete
from .test_windows_hook import BASH

ROOT = Path(__file__).resolve().parent.parent
DANGEROUS = "rm -rf ~/lunete-sample-that-is-never-run"
HARMLESS = "ls -la"
HELD = "held, and the test said no"


def shells(entry: dict) -> dict[str, list[str]]:
    """Each way Claude Code may start this hook entry on this system, as a name and an argv."""
    line = entry["command"]
    if os.name != "nt":
        return {"sh": ["/bin/sh", "-c", line]}
    powershell = ["powershell", "-NoProfile", "-NonInteractive", "-Command", line]
    if entry.get("shell") == "powershell":
        return {"PowerShell": powershell}
    # A missing Git Bash must fail, not quietly leave PowerShell as the only shell tried.
    return {"Git Bash": [BASH or "git-bash-not-found", "-c", line], "PowerShell": powershell}


class InstalledHookTest(unittest.TestCase):
    def setUp(self):
        base = Path(tempfile.mkdtemp(prefix="lunete-installed-"))
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        self.user = base / "Ann Lee"  # a home folder with a space, as many Windows accounts have
        self.project = self.user / "my project"
        self.project.mkdir(parents=True)
        # Only what a shell and Python need: no LUNETE_*, CLAUDE_* or PYTHON* of whoever runs the tests.
        keep = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "PSMODULEPATH", "TEMP", "TMP", "PROGRAMFILES")
        self.env = {k: v for k, v in os.environ.items() if k.upper() in keep}
        self.env.update(PATH=os.environ.get("PATH", "") if os.name == "nt" else "/usr/bin:/bin",
                        HOME=str(self.user), USERPROFILE=str(self.user))

    def run_it(self, argv: list[str], stdin: str, env: dict) -> subprocess.CompletedProcess:
        return subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=60, cwd=self.project, env=env,
                              check=False)

    def install(self, python: str) -> dict:
        """`gate install --yes` (piped answers are refused by design); the PreToolUse entry it wrote. PYTHONPATH stands for `pip install`, and only
        the installer gets it: the hook starts Python with -I."""
        done = self.run_it([python, "-m", "lunete", "gate", "install", "--yes"], "", {**self.env, "PYTHONPATH": str(ROOT)})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        settings = json.loads((self.user / ".claude" / "settings.json").read_text(encoding="utf-8"))
        entries = [h for group in settings["hooks"]["PreToolUse"] for h in group["hooks"]]
        self.assertEqual(len(entries), 1, entries)
        return entries[0]

    def lunete(self) -> FakeLunete:
        """A stand-in for the running Lunete in the data folder the install used, which refuses whatever it is asked."""
        data = self.user / ".lunete"
        data.mkdir(exist_ok=True)
        server = FakeLunete((200, {"decision": "deny", "reason": HELD}), token=gate.ensure_token(data))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        (data / "server.json").write_text(json.dumps({"port": server.server_address[1]}), encoding="utf-8")
        return server

    def check(self, python: str) -> None:
        entry = self.install(python)
        server = self.lunete()
        for name, argv in shells(entry).items():
            with self.subTest(shell=name, line=entry["command"]):
                server.seen.clear()
                p = self.run_it(argv, call(DANGEROUS), self.env)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual([body["command"] for _, _, body in server.seen], [DANGEROUS], p.stderr)
                answer = json.loads(p.stdout)["hookSpecificOutput"]
                self.assertEqual((answer["permissionDecision"], answer["permissionDecisionReason"]), ("deny", HELD))

                server.seen.clear()
                p = self.run_it(argv, call(HARMLESS), self.env)
                # Silence alone isn't a pass: a hook that never started is silent on stdout too.
                self.assertEqual((p.returncode, p.stdout.strip(), p.stderr.strip()), (0, "", ""))
                self.assertEqual(server.seen, [])

    def test_the_installed_line_holds_a_dangerous_command_and_passes_a_harmless_one(self):
        self.check(sys.executable)

    def test_the_same_when_python_itself_is_in_a_folder_with_a_space(self):
        venv = self.user / "lunete env"
        made = subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], capture_output=True, text=True,
                              timeout=120, check=False)
        self.assertEqual(made.returncode, 0, made.stderr)
        self.check(str(venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")))


def call(command: str) -> str:
    """What Claude Code writes to a PreToolUse hook's stdin."""
    return json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                       "permission_mode": "default", "session_id": "s", "tool_use_id": "t", "cwd": "."})


if __name__ == "__main__":
    unittest.main()
