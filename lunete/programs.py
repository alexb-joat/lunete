# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Find system programs without trusting PATH.

Lunete runs git, crontab, journalctl, systemctl and launchctl to do its
job. A malicious package that drops a fake `git` into ~/.local/bin (which
is usually on PATH) must not be able to run itself through the tool meant
to notice it, so programs are looked up in system directories only. The
shell for the Terminal tab is the exception: that is deliberately yours
($SHELL), checked to be an absolute, executable path in terminal.py.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping

if os.name == "nt":
    _root = os.environ.get("SystemRoot") or r"C:\Windows"
    SYSTEM_PATH = os.pathsep.join([os.path.join(_root, "System32"), _root,
                                   os.path.join(_root, "System32", "WindowsPowerShell", "v1.0"),
                                   r"C:\Program Files\Git\cmd", r"C:\Program Files\PowerShell\7"])
else:
    SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin"


def which(name: str) -> str | None:
    """Absolute path of a program from the system directories, or None."""
    exe = shutil.which(name, path=SYSTEM_PATH)
    return exe if exe and os.path.isabs(exe) else None


# What git may take over from the environment Lunete was started in: where your own settings are, what Windows and
# macOS need to run a program at all, and limits on where git looks. Everything else stays behind, above all the GIT_
# variables that point git at another repository or name a program.
GIT_KEEPS = frozenset({
    "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "XDG_CONFIG_HOME", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM",
    "GIT_CONFIG_NOSYSTEM", "GIT_CEILING_DIRECTORIES", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT",
    "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "TEMP", "TMP", "TMPDIR", "DEVELOPER_DIR",
})


def git_environment(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """The whole environment of a git command. LC_ALL=C, because Lunete reads the words git prints."""
    env = os.environ if env is None else env
    return {**{k: v for k, v in env.items() if k.upper() in GIT_KEEPS}, "PATH": SYSTEM_PATH, "LC_ALL": "C"}
