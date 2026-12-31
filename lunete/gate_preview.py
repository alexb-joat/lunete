# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""What a destructive `rm` would delete, measured read only, for the card in Review.

Only `rm` gets a preview (the approvals plan, "Found 29 Nov"); every other rule shows none. The command is never run.
The paths are worked out the way the shell would: `cd` words move the folder, `~` and exactly `$HOME` are expanded, an
unquoted `*` `?` `[` is globbed. When the paths can't be told without running something, the preview is none at all,
never a guess. That is the case for: a newline, a redirect, a subshell or group, backticks, a variable other than exactly
`$HOME` or `${HOME}`, a quoted glob character, a brace list, a `cd` that may not reach the `rm` (`||`, a pipe, `&`),
a name whose folder depends on a `cd` that may not have run (`test -d x && cd x; rm -rf y`) or on what `eval` or `source`
did, a home folder the command changes, no absolute working folder, a pattern that shells or Python read differently
(`**`, `[[:digit:]]`, `*/..`), and a link with a slash after it. The card then says that it can't tell.

One budget covers the whole preview, glob expansion included: MAX_SECONDS and MAX_ENTRIES. When it runs out the numbers
are "at least" (`partial`). The work runs on a thread that is waited for only JOIN_SECONDS, so a hung network mount gives
no preview instead of holding the request. Symlinks are counted and never followed.
"""

from __future__ import annotations

import glob
import os
import re
import threading
import time
from pathlib import Path

from .redact import redact, visible
from .risks import RULES

RM_RULE = RULES[0][3]  # the one rule this preview belongs to: "Deletes files and folders for good. ..."
MAX_NAMES = 10
MAX_ENTRIES = 10_000
MAX_SECONDS = 1.0
JOIN_SECONDS = MAX_SECONDS + 0.5  # how long a request waits for the preview, however long the disk takes
WRAPPERS = {"sudo", "command", "builtin", "exec", "nohup", "time", "env", "nice"}
RESERVED = {"{", "}", "!", "if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for", "case", "esac", "in",
            "select", "function", "[[", "coproc"}  # a word like these first in a command changes what runs: no guessing
CD_LIKE = {"cd", "pushd", "popd", "chdir"}
KEEPS_CD = {"&&", ";"}  # the only separators after which a `cd` still holds for the next command
RUNS_HERE = {"command", "builtin", "time"}  # the wrappers behind which a `cd` still moves this shell
ALWAYS_WORKS = {"echo", "true", ":", "pwd", "export"}  # what follows one of these and `&&` runs for sure
RUNS_TEXT = {"eval", "source", "."}  # they can move the folder and the home, and the command doesn't show how
SETS_VARIABLES = {"export", "declare", "typeset", "readonly", "local", "unset", "read"}
SETS_HOME = re.compile(r"HOME(\+?=|$)")
SETS_CDPATH = re.compile(r"CDPATH\+?=")  # with it, `cd name` may land in another folder than the one here
DELETES = re.compile(r"(?<![\w.-])(?:rm|rmdir|unlink|shred)(?![\w.-])|(?<!\S)-delete(?!\S)")
NESTED_SET = re.compile(r"\[[^\]]*\[")  # `[[:digit:]]` and the like, which Python's glob reads as something else
ONLY_TEXT = {"echo", "printf", "grep"}  # a delete in their words is only text, unless a pipe hands it on
FROM_HOME = "home"  # in a Word, in place of True: a character that came from `$HOME`


class Unknown(Exception):
    """The paths can't be told without running something."""


class Budget:
    """Time and entries for one preview, shared by the glob expansion and the walk."""

    def __init__(self, seconds: float = MAX_SECONDS, entries: int = MAX_ENTRIES):
        self.deadline = time.monotonic() + seconds
        self.left = entries
        self.partial = False

    def spend(self, n: int = 1) -> bool:
        """Take n entries; False (and `partial` from now on) when they or the time are used up."""
        if self.partial or self.left < n or time.monotonic() > self.deadline:
            self.partial = True
            return False
        self.left -= n
        return True


Word = list[tuple[str, bool | str]] # (character, quoted): a quoted character is literal, never globbed or expanded


def _home() -> str:
    home = os.path.expanduser("~")
    if not os.path.isabs(home) or any(c in home for c in " \t*?[{"):
        raise Unknown("home")
    return home


def _variable(command: str, i: int) -> tuple[str, int]:
    """The text of the `$HOME` or `${HOME}` at command[i] and where it ends. Any other `$` raises Unknown."""
    if command.startswith("${HOME}", i):
        return _home(), i + len("${HOME}")
    end = i + len("$HOME")
    if command.startswith("$HOME", i) and not (end < len(command) and (command[end].isalnum() or command[end] == "_")):
        return _home(), end
    raise Unknown("variable")


def _tokens(command: str) -> list[tuple[str, object]]:
    """("word", Word) and ("op", "&&" | "||" | ";" | "|" | "&" | ...) in order, following the shell's quoting for the
    small part of it that matters here. Raises Unknown for what changes the meaning in ways not followed."""
    if any(c in command for c in "\n\r`"):
        raise Unknown("newline or backtick")
    toks: list[tuple[str, object]] = []
    word: Word = []
    started = False
    i, n = 0, len(command)

    def end_word():
        nonlocal word, started
        if started:
            toks.append(("word", word))
        word, started = [], False

    while i < n:
        c = command[i]
        if c in " \t":
            end_word()
            i += 1
        elif c in "<>":
            raise Unknown("redirect")
        elif c in "()":
            raise Unknown("subshell")
        elif c in ";&|":
            end_word()
            op = command[i:i + 2] if command[i:i + 2] in ("&&", "||", "|&", ";;") else c
            toks.append(("op", op))
            i += len(op)
        elif c == "#" and not started:
            break  # a comment runs to the end of the line
        elif c == "\\":
            if i + 1 >= n:
                raise Unknown("backslash")
            word.append((command[i + 1], True))
            started, i = True, i + 2
        elif c == "'":
            j = command.find("'", i + 1)
            if j < 0:
                raise Unknown("unclosed quote")
            word += [(ch, True) for ch in command[i + 1:j]]
            started, i = True, j + 1
        elif c == '"':
            i, started = i + 1, True
            while True:
                if i >= n:
                    raise Unknown("unclosed quote")
                d = command[i]
                if d == '"':
                    i += 1
                    break
                if d == "\\" and i + 1 < n and command[i + 1] in '$`"\\':
                    word.append((command[i + 1], True))
                    i += 2
                elif d == "$":
                    text, i = _variable(command, i)
                    word += [(ch, FROM_HOME) for ch in text]
                else:
                    word.append((d, True))
                    i += 1
        elif c == "$":
            text, i = _variable(command, i)
            word += [(ch, FROM_HOME) for ch in text]
            started = True
        else:
            word.append((c, False))
            started, i = True, i + 1
    end_word()
    return toks


def _text(word: Word) -> str:
    return "".join(ch for ch, _ in word)


def _resolve(word: Word) -> tuple[str, bool]:
    """(the word as the shell passes it before globbing, whether it is a pattern). Raises Unknown."""
    if any(q and ch in "*?[" for ch, q in word):
        raise Unknown("quoted glob")
    unquoted = {ch for ch, q in word if not q}
    if "{" in unquoted and "}" in unquoted:
        raise Unknown("brace list")
    text = _text(word)
    if word and word[0] == ("~", False):
        if len(word) > 1 and word[1] != ("/", False):
            raise Unknown("another user's home")  # ~user, ~+, ~-
        text = _home() + text[1:]
    return text, any(ch in "*?[" for ch, q in word if not q)


def _through_link(joined: str) -> bool:
    """Whether a `..` in this path comes right after a symbolic link. The system takes `..` from the folder the link
    leads to, and text can't tell where that is, so `link/../x` is not `x` of the folder holding the link."""
    drive, rest = os.path.splitdrive(joined)
    if os.altsep:  # Windows: the folder a cd led to is spelled with \ and the word after it with /, and both divide
        rest = rest.replace(os.altsep, os.sep)
    cur = drive + os.sep
    for part in rest.split(os.sep):
        if part == "..":
            if os.path.islink(cur):
                return True
            cur = os.path.dirname(cur) or os.sep
        elif part and part != ".":
            cur = os.path.join(cur, part)
    return False


def _expand(here: str, target: str, budget: Budget) -> list[str]:
    """What the shell makes of the pattern `target` in the folder `here`: only the command's own words are a pattern, never
    the folder's name (`app/[id]`). Raises Unknown for a pattern that shells, or Python, read differently."""
    parts = target.split("/")
    first = next(i for i, part in enumerate(parts) if any(c in part for c in "*?["))
    if "**" in target:  # any depth in zsh and with bash's globstar, one level without it
        raise Unknown("**")
    if NESTED_SET.search(target):
        raise Unknown("a set inside a set")
    if ".." in parts[first:]:  # the pattern may match a link, and `..` goes on from where the link leads
        raise Unknown("a `..` after a pattern")
    pattern = os.path.normpath(os.path.join(glob.escape(here), target.replace("[^", "[!")))  # Python knows only [!
    matches = []
    for m in glob.iglob(pattern):
        if not budget.spend():
            break
        if target.endswith("/"):  # only folders match, and a link to one does too
            if os.path.islink(m) and os.path.isdir(m):
                raise Unknown("a link with a slash after it")
            if not os.path.isdir(m):
                continue
        matches.append(m)
    return sorted(matches)


def _segments(toks) -> list[tuple[str, list[Word]]]:
    """Each command of the list, with the separator before it (";" for the first)."""
    segments: list[tuple[str, list[Word]]] = [(";", [])]
    for kind, value in toks:
        if kind == "op":
            segments.append((value, []))
        else:
            segments[-1][1].append(value)
    return [s for s in segments if s[1]]


def _program_at(seg: list[Word]) -> int:
    """Where the program's own name is in a command, past `sudo`, `env`, `A=1` and the like; len(seg) when there is none."""
    i = 0
    while i < len(seg) and (_text(seg[i]) in WRAPPERS or ("=" in _text(seg[i]) and not _text(seg[i]).startswith(("-", "/", ".")))):
        i += 1
    return i


def _program(seg: list[Word]) -> str:
    i = _program_at(seg)
    return os.path.basename(_text(seg[i])) if i < len(seg) else ""


def operands(command: str, cwd: str, budget: Budget | None = None) -> list[str]:
    """Absolute paths named by the `rm` words of `command`, as the shell would pass them. Raises Unknown. Glob
    expansion takes from `budget` (a new one when none is given); when it runs out, the paths found so far are returned."""
    if not cwd or not os.path.isabs(cwd):
        raise Unknown("no working folder")
    budget = budget or Budget()
    toks = _tokens(command)
    segments = _segments(toks)
    if any(kind == "op" and value not in KEEPS_CD for kind, value in toks) and any(_program(s) in CD_LIKE for _, s in segments):
        raise Unknown("a cd that may not reach the rm")
    here: str | None = cwd  # None: it can't be told which folder the shell is in, so only absolute names are known
    home_known = patterns_known = True
    runs = True  # whether this command runs for sure, as far as the `&&` before it go
    maybe_moved = False  # a `cd` that may not have run: its `&&` lead on in its folder, what comes after `;` may be elsewhere
    found: list[str] = []

    def place(word: Word) -> tuple[str, str]:
        """(the absolute path, the word itself when it is a pattern or "")."""
        target, is_pattern = _resolve(word)
        if not home_known and (word[:1] == [("~", False)] or any(q == FROM_HOME for _, q in word)):
            raise Unknown("the home folder was changed")
        if here is None and not os.path.isabs(target):
            raise Unknown("the folder can't be told")
        if is_pattern and not patterns_known:
            raise Unknown("shopt or set changes what a pattern takes")
        joined = os.path.join(here or "", target)
        if _through_link(joined):
            raise Unknown("a `..` after a link")
        return joined, target if is_pattern else ""

    for op, seg in segments:
        if op != "&&":
            runs = True
            if maybe_moved:
                here, maybe_moved = None, False
        i = _program_at(seg)
        before = [_text(w) for w in seg[:i]]
        if any(SETS_HOME.match(w) for w in before):
            raise Unknown("HOME is changed")
        if any(SETS_CDPATH.match(_text(w)) for w in seg):
            raise Unknown("CDPATH is changed")
        if i >= len(seg):
            continue
        if _text(seg[i]) in RESERVED:
            raise Unknown("a shell keyword")
        prog, args = os.path.basename(_text(seg[i])), seg[i + 1:]
        if prog in CD_LIKE:
            if prog != "cd" or len(args) != 1 or _text(args[0]) == "-" or any(w in WRAPPERS - RUNS_HERE for w in before):
                raise Unknown("cd")
            if here is None and not os.path.isabs(_resolve(args[0])[0]):
                runs = False
                continue  # from an unknown folder to an unknown folder: only a later name in it can't be told
            joined, pattern = place(args[0])
            if pattern:
                raise Unknown("cd to a pattern")
            if not os.path.isdir(joined):  # a failed cd leaves a `;` list running in the folder it started in
                raise Unknown("a cd to a folder that isn't there")
            here = os.path.normpath(joined)
            maybe_moved = maybe_moved or not runs
            continue  # the folder is there, so what follows this cd and `&&` is as sure to run as the cd
        if prog in RUNS_TEXT:
            here, home_known = None, False
        elif prog in SETS_VARIABLES and any(SETS_HOME.match(_text(a)) for a in args):
            home_known = False
        elif prog == "shopt" or prog == "set" and any("noglob" in t or t.startswith("-") and "f" in t for t in map(_text, args)):
            patterns_known = False
        elif prog == "rm":
            flags_done = False
            for a in args:
                text = _text(a)
                if not flags_done and text == "--":
                    flags_done = True
                elif not flags_done and text.startswith("-") and text != "-":
                    continue
                else:
                    joined, pattern = place(a)
                    path = os.path.normpath(joined)
                    if pattern:  # with no match the shell passes the pattern itself
                        found += _expand(here or "", pattern, budget) or ([] if budget.partial else [path])
                    elif joined.endswith("/") and os.path.islink(path):  # the link, the folder behind it or an error, by system
                        raise Unknown("a link with a slash after it")
                    else:
                        found.append(path)
        runs = runs and prog in ALWAYS_WORKS
    return list(dict.fromkeys(found))


def deletes_unseen(command: str) -> bool:
    """Whether the command has a delete besides the ones `operands` reads: behind a wrapper with options, `xargs`, `find`,
    a quoted script, or by another program than rm. The words decide, so a file called rm counts too: the card says "may"."""
    segments = _segments(_tokens(command))
    for n, (_, seg) in enumerate(segments):
        prog, piped = _program(seg), n + 1 < len(segments) and segments[n + 1][0] in ("|", "|&")
        words = [_text(w) for w in seg]
        if prog == "rm" or (not piped and (prog in ONLY_TEXT or (prog == "git" and "commit" in words))):
            continue
        plain = " ".join(re.sub(r"[\\'\"]", "", w) for w in words)  # a script inside quotes can have quotes of its own
        if DELETES.search(plain) or (prog == "git" and "clean" in words):
            return True
    return False


def _shown(path: str, cwd: str) -> str:
    try:
        shown = os.path.relpath(path, cwd) if cwd not in ("", "/") and os.path.isabs(cwd) and Path(path).is_relative_to(cwd) else path
    except ValueError:
        shown = path
    home = os.path.expanduser("~")
    if shown == home or shown.startswith(home + os.sep):
        shown = "~" + shown[len(home):]
    shown = shown.replace(os.sep, "/")  # the shell here is bash (Git Bash on Windows): name things the way the command wrote them
    # One folder or file name at a time: the redactor takes any 40 characters of letters, digits, "/" and "-" for a key, so
    # a long path like macOS's /var/folders/xx/<random>/T/... would otherwise show as "/•••". A key in a name is still masked.
    shown = "".join(part if part in ("/", "\\") else redact(part, limit=10_000) for part in re.split(r"([/\\])", shown))
    shown = visible(shown)
    return shown if len(shown) <= 200 else shown[:199] + "…"


def measure(paths: list[str], cwd: str, *, seconds: float = MAX_SECONDS, entries: int = MAX_ENTRIES,
            budget: Budget | None = None) -> dict:
    """{names, more, items, bytes, partial, missing, unseen}: up to MAX_NAMES of the things named, how many more, and everything
    inside them (files, folders and links each count one; bytes are file sizes, links count their own length). `unseen`: one of
    the paths is where this account can't look, so nobody can say it is missing. A folder that can't be opened makes it `partial`."""
    budget = budget or Budget(seconds, entries)
    items, size = 0, 0
    unseen = shut = False
    names, missing, total = [], [], 0
    for p in paths:
        try:
            st = os.lstat(p)
        except PermissionError:  # with sudo the command may well reach it
            unseen = True
            continue
        except OSError:
            missing.append(_shown(p, cwd))
            continue
        total += 1
        is_dir = os.path.isdir(p) and not os.path.islink(p)
        if len(names) < MAX_NAMES:
            names.append(_shown(p, cwd) + ("/" if is_dir else ""))
        items += 1  # (a path from a glob was paid for when it was expanded; the others are few, as long as the command)
        size += st.st_size if not is_dir else 0
        if not is_dir or not budget.spend():  # once the budget is spent, the rest are only named and counted
            continue
        stack = [p]
        while stack and not budget.partial:
            try:
                with os.scandir(stack.pop()) as it:
                    for e in it:
                        if not budget.spend():
                            break
                        items += 1
                        try:
                            if e.is_dir(follow_symlinks=False):
                                stack.append(e.path)
                            else:
                                size += e.stat(follow_symlinks=False).st_size
                        except OSError:
                            pass
            except PermissionError:
                shut = True
            except OSError:
                pass
    return {"names": names, "more": max(0, total - len(names)), "items": items, "bytes": size, "partial": budget.partial or shut,
            "missing": missing[:5], "unseen": unseen}


def _preview(command: str, cwd: str, seconds: float, entries: int) -> dict | None:
    budget = Budget(seconds, entries)
    try:
        paths = operands(command, cwd, budget)
    except (Unknown, ValueError, OSError):
        return None
    measured = measure(paths, cwd, budget=budget)
    # With no name to show, the card says "Nothing there": only when every path was looked at and is missing.
    if not measured["names"] and (not measured["missing"] or measured["partial"] or measured["unseen"]):
        return None
    return measured | {"unseen": measured["unseen"] or deletes_unseen(command)}


def preview(command: str, cwd: str, *, seconds: float = MAX_SECONDS, entries: int = MAX_ENTRIES,
            join: float | None = None) -> dict | None:
    """The measurement for a command whose rules include the destructive `rm`; None when it can't be told, or when the
    disk didn't answer in time (the work is left to finish on its own thread, and its result is dropped)."""
    box: list[dict | None] = []
    done = threading.Event()  # not Thread.join(timeout): CPython can turn that wait into an endless one (python/cpython#161712)

    def work():
        try:
            box.append(_preview(command, cwd, seconds, entries))
        except Exception:
            box.append(None)
        finally:
            done.set()
    worker = threading.Thread(target=work, daemon=True, name="gate-preview")
    worker.start()
    done.wait(JOIN_SECONDS if join is None else join)
    return box[0] if box else None
