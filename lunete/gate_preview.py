"""What a destructive `rm` would delete, measured read only, for the card in Review.

Only `rm` gets a preview (the approvals plan, "Found 29 Nov"); every other rule shows none. The command is never run.
The paths are worked out the way the shell would: `cd` words move the folder, `~` and `$HOME` are expanded, `*` `?` `[`
are globbed. Anything that can't be told without running something (a command substitution, another variable, a brace
list) gives no preview at all, rather than a guess. Symlinks are counted and never followed. The walk stops after
MAX_SECONDS or MAX_ENTRIES entries, and then says so (`partial`: the numbers are "at least").
"""

from __future__ import annotations

import glob
import os
import shlex
import time
from pathlib import Path

from .redact import redact
from .risks import RULES

RM_RULE = RULES[0][3]  # the one rule this preview belongs to: "Deletes files and folders for good. ..."
MAX_NAMES = 10
MAX_ENTRIES = 10_000
MAX_SECONDS = 1.0
SEPARATORS = {"&&", "||", ";", "|", "&", ";;", "(", ")", "|&"}
WRAPPERS = {"sudo", "command", "builtin", "exec", "nohup", "time", "env", "nice"}


class Unknown(Exception):
    """The paths can't be told without running something."""


def _words(command: str) -> list[list[str]]:
    lex = shlex.shlex(command, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    segments, cur = [], []
    for w in lex:
        if w in SEPARATORS or (w and set(w) <= set("&|;()")):
            segments.append(cur)
            cur = []
        else:
            cur.append(w)
    segments.append(cur)
    return [s for s in segments if s]


def _expand(word: str) -> str:
    if "`" in word or "$(" in word or ("{" in word and "," in word):
        raise Unknown(word)
    home = os.path.expanduser("~")
    for var in ("${HOME}", "$HOME"):
        word = word.replace(var, home)
    if "$" in word:
        raise Unknown(word)
    return os.path.expanduser(word)


def operands(command: str, cwd: str) -> list[str]:
    """Absolute paths named by the `rm` words of `command`, as the shell would pass them. Raises Unknown."""
    here = Path(cwd or "/")
    found: list[str] = []
    for seg in _words(command):
        i = 0
        while i < len(seg) and (seg[i] in WRAPPERS or ("=" in seg[i] and not seg[i].startswith(("-", "/", ".")))):
            i += 1
        if i >= len(seg):
            continue
        prog, args = os.path.basename(seg[i]), seg[i + 1:]
        if prog == "cd":
            if len(args) != 1 or args[0] == "-":
                raise Unknown("cd")
            here = Path(os.path.normpath(os.path.join(here, _expand(args[0]))))
        elif prog == "rm":
            flags_done = False
            for a in args:
                if not flags_done and a == "--":
                    flags_done = True
                elif not flags_done and a.startswith("-") and a != "-":
                    continue
                else:
                    path = os.path.normpath(os.path.join(here, _expand(a)))
                    if any(c in a for c in "*?["):
                        found += sorted(glob.glob(path)) or [path]  # no match: the shell passes the pattern itself
                    else:
                        found.append(path)
    return list(dict.fromkeys(found))


def _shown(path: str, cwd: str) -> str:
    try:
        shown = os.path.relpath(path, cwd) if cwd not in ("", "/") and os.path.isabs(cwd) and Path(path).is_relative_to(cwd) else path
    except ValueError:
        shown = path
    home = os.path.expanduser("~")
    if shown == home or shown.startswith(home + os.sep):
        shown = "~" + shown[len(home):]
    return redact(shown, limit=200)


def measure(paths: list[str], cwd: str, *, seconds: float = MAX_SECONDS, entries: int = MAX_ENTRIES) -> dict:
    """{names, more, items, bytes, partial, missing}: up to MAX_NAMES of the things named, how many more, and everything
    inside them (files, folders and links each count one; bytes are file sizes, links count their own length)."""
    t0, items, size, partial = time.monotonic(), 0, 0, False
    names, missing, total = [], [], 0
    for p in paths:
        try:
            st = os.lstat(p)
        except OSError:
            missing.append(_shown(p, cwd))
            continue
        total += 1
        is_dir = os.path.isdir(p) and not os.path.islink(p)
        if len(names) < MAX_NAMES:
            names.append(_shown(p, cwd) + ("/" if is_dir else ""))
        items += 1
        size += st.st_size if not is_dir else 0
        if not is_dir or partial:  # (once stopped, the rest are only named)
            continue
        stack = [p]
        while stack and not partial:
            try:
                with os.scandir(stack.pop()) as it:
                    for e in it:
                        if items >= entries or time.monotonic() - t0 > seconds:
                            partial = True
                            break
                        items += 1
                        try:
                            if e.is_dir(follow_symlinks=False):
                                stack.append(e.path)
                            else:
                                size += e.stat(follow_symlinks=False).st_size
                        except OSError:
                            pass
            except OSError:
                pass
    return {"names": names, "more": max(0, total - len(names)), "items": items, "bytes": size, "partial": partial,
            "missing": missing[:5]}


def preview(command: str, cwd: str) -> dict | None:
    """The measurement for a command whose rules include the destructive `rm`; None when it can't be told."""
    try:
        paths = operands(command, cwd)
    except (Unknown, ValueError, OSError):
        return None
    return measure(paths, cwd) if paths else None
