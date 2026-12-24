# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Lunete: a local, live view of what you and your AI helper do in a project."""

__version__ = "0.8.3"

import os
import sys

#: Each env var's names, newest first: the 0.5 name, then the names it had before the renames.
ENV_NAMES = {
    "HOME": ("LUNETE_HOME", "HLIDSKJALV_HOME", "ARCADE_HOME"),
    "PORT": ("LUNETE_PORT", "HLIDSKJALV_PORT", "ARCADE_PORT"),
    "TRIODITIS_LOG": ("LUNETE_TRIODITIS_LOG", "HLIDSKJALV_TRIODITIS_LOG", "ARCADE_SWITCHBOARD_LOG"),
    "SSO_FAKE": ("LUNETE_SSO_FAKE", "HLIDSKJALV_SSO_FAKE"),
}


_warned: set[str] = set()


def deprecated(old: str, new: str, same: str = "same value") -> None:
    """One line on stderr the first time an old name is used in this run. The old name still works;
    the line says what to rename it to, so a later release can drop it."""
    if old not in _warned:
        _warned.add(old)
        print(f"lunete: warning: {old} is deprecated and will be removed; rename it to {new} ({same})", file=sys.stderr)


def me(system: str = os.name) -> str:
    """How this person starts Lunete, for the commands it prints: `lunete` when that is what they typed (pipx puts it on
    the PATH, and there `python3 -m lunete` finds no module), else Python's launcher as the README has it."""
    program = sys.argv[0].replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe")
    if program in ("lunete", "hlidskjalv"):
        return "lunete"
    return "py -3 -m lunete" if system == "nt" else "python3 -m lunete"


def env(what: str) -> str | None:
    """The first of a setting's env var names that is set and not empty (LUNETE_* first; the
    HLIDSKJALV_* and ARCADE_* names still work for one release, with a warning)."""
    names = ENV_NAMES[what]
    for name in names:
        value = os.environ.get(name)
        if value:
            if name != names[0]:
                deprecated(name, names[0])
            return value
    return None
