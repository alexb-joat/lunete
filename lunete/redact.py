# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Mask secrets in text before it is shown on screen or written to a session file."""

from __future__ import annotations

import re
import sys
from bisect import bisect_left, bisect_right
from functools import lru_cache

from . import risks

MASK = "•••"

# Every pattern here takes time in step with the text, also on text written to be slow (tests/test_redact_shapes.py): a
# held command is masked before a person can see it.
_DOUBLE = r"\"(?:[^\"\\]|\\[\s\S])*\""  # "..." with escaped quotes inside
# A private key with its lines, also in a "..." with \n in it, quoted with ">", in a diff, numbered or as a list of strings.
# A short last line needs a sign that it is no plain word. It is hidden before the end line also when the start was cut off
_EOL = r"(?:[ \t]*(?:[\"'],)?(?:\r?\n|(?:\\r)?\\n)[ \t]*(?:(?:>|\d+[\t:])[ \t]*)?[\"']?)"
_BEGIN = r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----"
_END = r"-----END [A-Z ]*PRIVATE KEY"
_LAST = r"(?=[a-z/]*[A-Z0-9+=])[A-Za-z0-9+/=]+"
_KEY = re.compile(
    rf"{_BEGIN}(?:{_EOL}\+?(?:Proc-Type|DEK-Info|Version|Comment):[\w ,.:()/+-]*)*(?:{_EOL}\+?(?={_EOL}))?"
    rf"(?:(?:{_EOL}[A-Za-z0-9+/=]{{40,}})*(?:{_EOL}{_LAST}(?=(?:{_EOL}\+?)?(?:-----END|\Z)|[\"']))?)"
    rf"|(?<![A-Za-z0-9+/=]){_LAST}(?={_EOL}\+?{_END})")
# Whole lines before an end line, for a key whose start was cut off. A run without one is read once too, and left alone
_CUT = re.compile(rf"(?<![A-Za-z0-9+/=])(?:[A-Za-z0-9+/=]{{40,}}{_EOL})+(?:(?:{MASK}|{_LAST}){_EOL})?(\+?{_END})?")
# Well-known key shapes. None can hold a space, a quote or a ; so these are safe on a command as they are
_SHAPES = [re.compile(p) for p in (
    r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}", r"\bsk-ant-[A-Za-z0-9_-]{16,}", r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    r"\bgithub_pat_[A-Za-z0-9_]{20,}", r"\bxox[abprs]-[A-Za-z0-9-]{10,}", r"\bAKIA[0-9A-Z]{16}\b",
    r"\bAIza[0-9A-Za-z_-]{30,}", _BEGIN)]
# A name with a secret word in it whose value is a program that will run (apiKeyHelper, PASSWORD_COMMAND), or says something
# about the secret (token_limit, PASSWORD_FILE): shown, not hidden
_RUNNABLE = r"(?:HELPER|EXPORT|COMMAND|CMD|PROGRAM|SCRIPT)"
_ABOUT = r"(?:LIMIT|COUNT|USAGE|BUDGET|LENGTH|SIZE|TYPE|TTL|URL|URI|ENDPOINT|FILE|PATH)"
_NAME = rf"\b(?=[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|PWD|CREDENTIALS?))(?![A-Z0-9_]*(?:{_RUNNABLE}|{_ABOUT})\b)[A-Z0-9_]+"
_FLAG = r"--?(?:password|passwd|token|api[-_]?key|secret)"
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # NAME=value where the name looks secret (API_KEY=..., GITHUB_TOKEN=..., DB_PASSWORD=...)
    (re.compile(rf"(?i)({_NAME}\s*[=:]\s*)({_DOUBLE}|'[^']*'|\S+)"), rf"\1{MASK}"),
    # --password value / --token=value / --api-key value
    (re.compile(rf"(?i)({_FLAG}(?:=|\s+))({_DOUBLE}|'[^']*'|\S+)"), rf"\1{MASK}"),
    # Authorization headers
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), rf"\1 {MASK}"),
    (_KEY, MASK),
    *((shape, MASK) for shape in _SHAPES),
]
# Long random-looking strings (hex or base64-ish, 40+ chars)
_LONG = re.compile(r"\b[A-Za-z0-9+/_-]{40,}={0,2}")
_LONG_NAME = re.compile(r"\b[A-Za-z0-9+_-]{40,}={0,2}")  # the same inside one name of a path


# Credentials inside URLs: https://user:pass@host, redis://:pass@host. (A scheme is short; the bound keeps a.a.a.a… quick.)
_URL = re.compile(r"(?i)(?<![a-z0-9])([a-z][a-z0-9+.-]{0,40}://)([^/\s]+)")
_AUTHORITY = re.compile(r"[^?#\"'\\]*")
_USER_PASS = re.compile(r"[^:@]*:[^@]+@")
_PORT = re.compile(r"[^:@]*:\d{1,5}[?#\"'\\]")  # h:80?to=me@x.org: h is the host, and there is no password
# The rest of a password with a / in it, which should have been encoded. What stands before it is no port: https://h:80/a@b
_SLASHED = re.compile(r"/[^\s@\"'?#;|&$`\\]{0,200}(?=@)")
_NO_PORT = re.compile(r"[^:@\[\]\"']*:(?!\d*$)[^@$<{\"']+$")


def _user_pass(rest: str) -> int:
    """How much of a URL after its scheme is a name and password, 0 for none: everything up to the last @ of the authority, the
    part before the path. A password may hold an @ itself."""
    at = rest.rfind("@", 0, _AUTHORITY.match(rest).end())
    if at > 0 and ":" in rest[:at]:
        return at
    if at < 0 and not _PORT.match(rest) and (odd := _USER_PASS.match(rest)):  # a password with a ?, # or quote in it, which should have been encoded
        return odd.end() - 1
    return 0


def _credentials(text: str, m: re.Match[str], limit: int) -> int:
    """Where the name and password end that this URL (a match of _URL) starts with; its own start when it has none."""
    if hidden := _user_pass(m[2]):
        return m.start(2) + hidden
    rest = _SLASHED.match(text, m.end(), limit + 1) if _NO_PORT.match(m[2]) else None
    return rest.end() if rest and rest.end() < limit else m.start(2)


def _urls(text: str) -> str:
    out, pos = [], 0
    for m in _URL.finditer(text):
        end = _credentials(text, m, len(text))
        if m.start(2) >= pos and end > m.start(2):
            out += [text[pos:m.start(2)], MASK]
            pos = end
    return "".join([*out, text[pos:]])


# A secret-looking name in quotes, then its value: "password": "x", {'token': 'x'}, env["API_KEY"] = "x", and the same with
# the quotes escaped, as inside a shell string. Only text and numbers are hidden: null and true say nothing secret.
_QUOTED_NAME = re.compile(rf"""(?ix) (["']) (?=[\w.-]*(?:PASSWORD|PASSWD|PWD|SECRET|CREDENTIAL|TOKEN|(?:API|ACCESS|PRIVATE)[_-]?KEY))
    (?![\w.-]*(?:{_RUNNABLE}|{_ABOUT})\\*["']) ([\w.-]{{1,100}}) \\* \1 \s*(?:\]\s*)?
    (?: : | => | ==? ) \s* (?: [bru]{{0,2}} (\\*) (["']) | (-?\d[\w.]*) | ([\[{{]) )""")
# ("password", "x")
_PAIR = re.compile(rf"""(?ix) \(\s* \\*(["']) (?=[\w.-]*(?:PASSWORD|PASSWD|PWD|SECRET|CREDENTIAL|TOKEN|(?:API|ACCESS|PRIVATE)[_-]?KEY))
    (?![\w.-]*(?:{_RUNNABLE}|{_ABOUT})\\*["']) [\w.-]{{1,100}} \\* \1 \s*,\s* [bru]{{0,2}} (\\*) (["'])""")
_PAIR_END = re.compile(r"\s*\)")
_PIECE = re.compile(r"""(?<!\\)(\\*)(["'])|[\[\]{}]""")
_IS_NAME = re.compile(r"\s*:")
_RUNNABLE_NAME = re.compile(rf"(?i).*{_RUNNABLE}$")
_WORD = re.compile(r"\S*")
_NUMBER_NAME = re.compile(r"(?i)PASSWORD|PASSWD|PWD|SECRET")  # "max_tokens": 4096 is no secret
_TO_QUOTE = {q: re.compile(rf"[^\\{q}\n]*(\\*)([{q}\n]?)") for q in "\"'"}


def _closing(text: str, start: int, quote: str, depth: int) -> int | None:
    """Where the string that began before `start` ends (at its closing quote, or the backslashes that belong to it). `depth`
    is how many backslashes stood before the opening quote; a quote inside the string has more. None: not on this line."""
    pos = start
    while pos < len(text):
        m = _TO_QUOTE[quote].match(text, pos)
        slashes = len(m[1])
        if m[2] == "\n":
            return None
        if m[2] and (slashes <= depth or (slashes - depth) // (depth + 1) % 2 == 0):
            return m.end() - 1 - min(slashes, depth)
        pos = m.end()
    return None


def _within(text: str, pos: int, limit: int) -> tuple[list[tuple[int, int]], int]:
    """The strings in the list or object that opens at `pos`, without the names of its own members, and where it ends."""
    found: list[tuple[int, int]] = []
    depth, program = 0, False
    while m := _PIECE.search(text, pos, limit):
        pos = m.end()
        if m[2] is None:
            depth += 1 if m[0] in "[{" else -1
            if depth <= 0:
                break
            continue
        end = _closing(text, pos, m[2], len(m[1]))
        if end is None or end > limit:  # never closed: the first word, as in _quoted
            end = min(limit, _WORD.match(text, pos).end())
            return ([*found, (pos, end)] if end > pos else found), max(end, pos)
        after = text.index(m[2], end) + 1
        if _IS_NAME.match(text, after, limit):
            program = bool(_RUNNABLE_NAME.match(text, pos, end))
        elif end > pos and not program:
            found.append((pos, end))
        pos = after
    return found, pos


def _pairs(text: str, first: int, last: int) -> list[tuple[int, int]]:
    found = []
    for m in _PAIR.finditer(text, first, last):
        end = _closing(text, m.end(), m[3], len(m[2]))
        if end is not None and end > m.end() and _PAIR_END.match(text, text.index(m[3], end) + 1):
            found.append((m.end(), end))
    return found


def _quoted(text: str) -> str:
    for start, end in reversed(_pairs(text, 0, len(text))):
        text = text[:start] + MASK + text[end:]
    out, pos = [], 0
    while m := _QUOTED_NAME.search(text, pos):
        if m[6] is not None:
            spans, stop = _within(text, m.start(6), len(text))
            for start, end in spans:
                out += [text[pos:start], MASK]
                pos = end
            out.append(text[pos:stop])
            pos = stop
            continue
        if m[5] is not None:
            start, end = m.span(5)
            if not _NUMBER_NAME.search(m[2]):
                start = end
        else:
            start = m.end()
            end = _closing(text, start, m[4], len(m[3]))
            if end is None:  # never closed: the first word, so that what follows it stays readable
                end = _WORD.match(text, start).end()
        out += [text[pos:start], MASK if end > start else ""]
        pos = end
    return "".join([*out, text[pos:]])


def _known(text: str) -> str:
    text = _urls(_quoted(text))
    for pat, repl in _PATTERNS:
        text = pat.sub(repl, text)
    return text


# ---------------------------------------------------------------- a shell command
# The patterns above read text, where a quote after `KEY=` starts a value. In a command it may as well end the word, and
# `grep 'API_KEY=' f && other-command && echo 'done'` lost everything up to the next quote. A person approves a command by
# reading it, so here the command is cut into words first, and no mask leaves the word it starts in.
_BLANK = r"(?:[ \t]|\\\r?\n)"
_ASKS = [re.compile(p) for p in (  # what stands before a secret; `KEY= word` is not here: that word is the command that runs
    rf"(?i){_NAME}(?:=|{_BLANK}+==?{_BLANK}*|{_BLANK}*:{_BLANK}*)",
    rf"(?i){_FLAG}(?:=|{_BLANK}+)",
    rf"(?i)\b(?:bearer|basic){_BLANK}+(?=[A-Za-z0-9._~+/=-]{{8}})")]
_TOKEN = re.compile(rf"""(?P<gap>{_BLANK}+)|(?P<here><<-?[ \t]*(?:'[^'\n]+'|"[^"\n]+"|\\?\w+))|(?P<end><<<|\$\(|[\n;&|()<>`])"""
                    rf"""|(?P<quote>'[^']*'|{_DOUBLE})|(?P<ansi>\$'(?:[^'\\]|\\[\s\S])*')|(?P<escape>\\[\s\S])"""
                    r"""|(?P<text>=>|[^\s;&|()<>`"'\\$=\#]+|[\s\S])""")
_RUNS = re.compile(r"\$\(|`")  # a command inside a word: it runs, so it is shown
_SHELL_READS = re.compile(r"(?:[ \t]-\w{0,5}c|\beval)[ \t]+$")  # bash -c '...': commands, also with no space in them
_PROGRAM = re.compile(r"(?:[^\s'\"]*/)?([\w.-]+)$")  # the program's name in a word such as /bin/sh
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "mksh", "ash", "fish", "su"}
_JOINERS = {"eval", "ssh", "watch"}  # they make one command of the words after them
_DASH_C = re.compile(r"-\w{0,5}c")
_SHELL_INPUT = re.compile(  # ... | sh and sh <<< '...': what stands in quotes may be a command for the shell
    r"\|&?[^\n|;&]{0,80}?(?<![\w.-])(?:(?:ba|z|da|k|mk|a|fi)?sh|ssh)\b|(?<![\w.-])(?:(?:ba|z|da|k|mk|a|fi)?sh|ssh)\b[^\n|;&]{0,80}<<<")
_DOUBLE_ESCAPE = re.compile(r"\\([\\\"$`])")
_ANSI_ESCAPE = re.compile(r"\\([\s\S])")
_MAX_DEPTH = 8  # quotes in quotes in quotes; every level reads the text once more
_ARRAY = re.compile(rf"(?i){_NAME}(?:\[[^\]\n]*\])?\+?=")  # NAME=( or NAME+=( opens a bash array under a secret name

Span = tuple[int, int]


def _part(parts: list[Span], pos: int) -> Span | None:
    """The one of these parts, in order, that `pos` is in."""
    i = bisect_right(parts, (pos, sys.maxsize)) - 1
    return parts[i] if i >= 0 and pos < parts[i][1] else None


def _commands(text: str, words: list[Span]) -> list[Span]:
    """The words of one simple command that a shell reads again as a command: `eval ...`, `ssh host ...`, `bash -c ...`."""
    found: list[Span] = []
    shell = False
    for i, (start, end) in enumerate(words[:-1]):
        program = _PROGRAM.match(text, start, end)
        if program and program[1] in _JOINERS:
            return [*found, (words[i + 1][0], words[-1][1])]
        shell = shell or bool(program and program[1] in _SHELLS)
        if shell and _DASH_C.fullmatch(text, start, end):
            found.append(words[i + 1])
    return found


def _values(text: str, words: list[Span], quotes: list[Span], runs: bool = False) -> list[Span]:
    """The secrets of one simple command, whose words and quoted parts these are. What stands inside quotes is left out: it is
    read apart, the way the program gets it. `runs`: `$(...)` runs in single quotes too, because this all stands in double
    quotes or in a here-document."""
    found: list[Span] = []

    def add(start: int, end: int) -> None:
        for m in _RUNS.finditer(text, start, end):
            part = _part(quotes, m.start())
            if runs or part is None or text[part[0]] == '"':
                end = m.start()
                break
        if text[start:end] not in ("", '"'):
            found.append((start, end))

    first, last = words[0][0], words[-1][1]
    named: list[Span] = []
    for asks in _ASKS:
        done = 0
        for m in asks.finditer(text, first, last):
            start = m.end()
            word, quote = _part(words, start), _part(quotes, start)
            if m.start() < done or not word or _part(named, m.start()):  # TOKEN=--token run: the value is no option, and run runs
                continue
            end = word[1]
            if quote and quote[1] - 1 == start:  # 'KEY='value: this quote closes, and the word goes on, up to the next one
                start += 1
                following = bisect_right(quotes, quote)
                end = min(end, quotes[following][0]) if following < len(quotes) else end
                if text[start:start + 1] in ("\\", "$"):
                    continue
            elif quote and quote[0] < start:
                continue
            add(start, end)
            done = max(done, found[-1][1] if found else 0)
        named = named or list(found)
    done = 0
    for m in _QUOTED_NAME.finditer(text, first, last):
        if m.end() <= done or not _part(words, m.start()):
            continue
        if m[5] is not None:
            if _NUMBER_NAME.search(m[2]) and not _part(quotes, m.start(5)):
                found.append(m.span(5))
            continue
        if m[6] is not None:
            if not _part(quotes, m.start(6)):
                spans, done = _within(text, m.start(6), last)
                for span in spans:
                    add(*span)
            continue
        start = m.end()
        quote, word = _part(quotes, start - 1), _part(words, start)
        if quote is None and word:  # never closed
            add(start, word[1])
            done = word[1]
        elif quote and quote[0] == start - 1:  # else this quote closes, and what follows it is no value
            add(start, quote[1] - 1)
    for start, end in _pairs(text, max(0, first - 1), last):  # the ( stands before the word
        if (quote := _part(quotes, start - 1)) and quote[0] == start - 1:
            add(start, end)
    for word in words:
        for m in _URL.finditer(text, *word):
            if (end := _credentials(text, m, word[1])) > m.start(2) and not _part(quotes, m.start()):
                add(m.start(2), end)
    return found


def _as_passed(text: str, part: Span) -> tuple[str, list[int]]:
    """A quoted part as the program gets it, without its quotes and backslashes, and where each character stands in `text`."""
    out, at = [], []

    def keep(start: int, end: int) -> None:
        out.append(text[start:end])
        at.extend(range(start, end))

    pos, end = part
    while pos < end:
        m = _TOKEN.match(text, pos, end)
        start, pos = m.span()
        escape = {"quote": _DOUBLE_ESCAPE if text[start] == '"' else None, "ansi": _ANSI_ESCAPE}.get(m.lastgroup)
        if m.lastgroup == "escape":
            keep(start + 1, pos)
        elif m.lastgroup in ("quote", "ansi"):
            start += 1 if m.lastgroup == "quote" else 2
            for e in escape.finditer(text, start, pos - 1) if escape else ():
                keep(start, e.start())
                keep(e.start() + 1, e.end())
                start = e.end()
            keep(start, pos - 1)
        else:
            keep(start, pos)
    return "".join(out), at


def _elements(text: str, pos: int) -> list[Span]:
    """The secrets of the bash array whose "(" stands before `pos`: each of its words, inside the quotes of a quoted one. It
    ends at the ")", or at anything else that no array holds, so that a mask never reaches a command."""
    found: list[Span] = []
    word: list[re.Match[str]] = []  # the parts of the word being read

    def end_word() -> None:
        if not word:
            return
        start, end = word[0].start(), word[-1].end()
        if len(word) == 1 and word[0].lastgroup in ("quote", "ansi"):
            start, end = start + (2 if word[0].lastgroup == "ansi" else 1), end - 1
        for part in word:  # "$(...)" runs, so it is shown
            if part[0].startswith('"') and (runs := _RUNS.search(text, part.start(), part.end())):
                end = runs.start()
                break
        if end > start:
            found.append((start, end))
        word.clear()

    while pos < len(text):
        if not word and text[pos] == "#":  # a comment: it ends with its line
            end = text.find("\n", pos)
            pos = len(text) if end < 0 else end
            continue
        m = _TOKEN.match(text, pos)
        pos = m.end()
        if m.lastgroup == "gap" or m[0] == "\n":
            end_word()
        elif m.lastgroup in ("end", "here"):
            break
        else:
            word.append(m)
    end_word()
    return found


def _secrets(text: str, depth: int = 0, split: bool = True, runs: bool = False) -> list[Span]:
    """Where the secrets of a command are. Text in quotes may be a command itself (`bash -c '...'`) or a program, JSON, a
    header: it is read again by the same rules, without its quotes. With no space in it, it is one word (not `split`), so that
    'PASSWORD=a;b' is masked whole, unless a shell reads it. `runs` is as in `_values`."""
    found: list[Span] = []
    words: list[Span] = []
    quotes: list[Span] = []
    again: list[tuple[int, int, bool]] = []  # the same, but one for quotes that touch: 'it'\\''s' is one text; any "..." in it?
    commands: list[Span] = []  # the words that a shell reads again
    heres: list[tuple[str, bool]] = []
    lines: dict[str, list[int]] | None = None
    pos = word = 0
    open_ = touching = False

    def inner(piece: str, at, command: bool = True, expands: bool = False) -> None:
        if depth < _MAX_DEPTH:
            spaced = command or any(c in piece for c in " \t\n")
            found.extend((at[a], at[b - 1] + 1) for a, b in _secrets(piece, depth + 1, spaced, runs or expands))

    def end_word(end: int) -> None:
        nonlocal open_, touching
        if open_:
            words.append((word, end))
        open_ = touching = False

    def end_command(end: int) -> None:
        end_word(end)
        if words:
            read = _commands(text, words) if split and depth < _MAX_DEPTH else []
            # Looked up, not searched: with many `sh -c` in one command, going through every quote for each grew with the square
            doubles = [q for q, _ in quotes if text[q] == '"']
            for part in read:
                i = bisect_left(doubles, part[0])
                inner(*_as_passed(text, part), expands=i < len(doubles) and doubles[i] < part[1])
            commands.extend(read)
            found.extend(_values(text, [w for w in words if not _part(read, w[0])], [q for q in quotes if not _part(read, q[0])], runs))
        words.clear()
        quotes.clear()

    while pos < len(text):
        if split and not open_ and text[pos] == "#":  # a comment: its quotes are only characters, so they end with its line
            end = text.find("\n", pos)
            end = len(text) if end < 0 else end
            inner(text[pos + 1:end], range(pos + 1, end))
            pos = end
            continue
        m = _TOKEN.match(text, pos)
        kind, start, pos = m.lastgroup, m.start(), m.end()
        if split and kind == "gap":
            end_word(start)
        elif split and kind in ("end", "here"):
            if m[0] == "(" and open_ and _ARRAY.fullmatch(text, word, start):
                found.extend(_elements(text, pos))
            end_command(start)
            if kind == "here":
                heres.append((m[0].lstrip("<-").strip(" \t\\'\""), not any(c in m[0] for c in "\\'\"")))
            elif m[0] == "\n" and heres:  # the lines of a here-document: text for a program, read line by line
                if lines is None:
                    lines, begin = {}, 0
                    for line in text.split("\n"):
                        lines.setdefault(line.strip("\t\r"), []).append(begin)
                        begin += len(line) + 1
                for name, expands in heres:
                    ends = lines.get(name, [])
                    i = bisect_right(ends, pos - 1)
                    if i == len(ends):  # not a here-document after all, or one without an end, which bash still reads as one
                        runs = runs or expands
                        continue
                    while pos < ends[i]:
                        end = text.index("\n", pos)
                        inner(text[pos:end], range(pos, end), expands=expands)
                        pos = end + 1
                    pos = min(len(text), pos + len(name))
                heres.clear()
        else:
            if not open_:
                open_, word = True, start
            if kind in ("quote", "ansi"):
                quotes.append((start + (kind == "ansi"), pos))
                before = again.pop() if touching else (start, pos, False)
                again.append((before[0], pos, before[2] or text[start] == '"'))
                touching = True
            elif kind != "escape":
                touching = False
    end_command(len(text))
    fed = bool(_SHELL_INPUT.search(text))
    for start, end, double in again:
        if not _part(commands, start):
            inner(*_as_passed(text, (start, end)), command=fed or bool(_SHELL_READS.search(text[max(0, start - 12):start])),
                  expands=double)
    return found


_MAX_SINGLE = 40  # so many masks are tried one by one; with more, all are lifted
# A rule in risks.py may read the rest of the line again for each of these words, and the rest of the command for a download
_READ_ON = re.compile(r"(?i)\b(?:rm|rd|rmdir|remove-item|git|chmod|cat|type|get-content|more|less|echo)\b")
_DOWNLOADS = re.compile(r"(?i)\b(?:curl|wget|iwr|invoke-webrequest)\b")
_QUOTING = str.maketrans("", "", "'\"\\$")
_BREAKS = re.compile(r"[()`\n]")
_MOST_READING = 3_000_000  # characters, about a second


def _reading(text: str) -> int:
    """About how many characters the rules read in this text. A line end in brackets is none: the rules take those out."""
    text = text.replace("\\\n", " ").replace("\\\r\n", " ").translate(_QUOTING)
    cost, begin, depth, ticks = len(text) * (12 + len(_DOWNLOADS.findall(text))), 0, 0, False
    for m in _BREAKS.finditer(text):
        if m[0] == "(":
            depth += 1
        elif m[0] == ")":
            depth = max(0, depth - 1)
        elif m[0] == "`":
            ticks = not ticks
        elif not depth and not ticks:
            cost += (m.end() - begin) * len(_READ_ON.findall(text, begin, m.end()))
            begin = m.end()
    return cost + (len(text) - begin) * len(_READ_ON.findall(text, begin))


class _TooSlow(Exception):
    """The rules would need too long to say, mask by mask, whether one hides what the command is held for."""


class _Rules:
    """What a text is held for, asked again for every mask that is tried, up to a limit: a person waits for the card."""

    def __init__(self) -> None:
        self.left = _MOST_READING
        self.known: dict[str, set[str]] = {}

    def dangers(self, text: str) -> set[str]:
        if text not in self.known:
            self.left -= _reading(text)
            if self.left < 0:
                raise _TooSlow
            self.known[text] = _dangers(text)
        return self.known[text]


def _dangers(text: str) -> set[str]:
    return {meaning for level, meaning in risks.classify(text) if level == "danger"}


def _masked(text: str, spans: list[Span]) -> str:
    out, pos = [], 0
    for start, end in spans:
        out += [text[pos:start], _per_line(text[start:end])]
        pos = end
    return "".join([*out, text[pos:]])


def _per_line(found: str) -> str:
    """The mask of one part of a command. No mask takes a line end: what stands on the next line may run."""
    if "\n" not in found:
        return MASK
    return "\n".join(MASK * bool(line.strip("\r")) + "\r" * line.endswith("\r") for line in found.split("\n"))


def _joined(spans: list[Span]) -> list[Span]:
    """The same in order, with those that overlap as one."""
    out: list[Span] = []
    for start, end in sorted(spans):
        if not out or start >= out[-1][1]:
            out.append((start, end))
        else:
            out[-1] = (out[-1][0], max(end, out[-1][1]))
    return out


def _lifted(text: str, rules: _Rules, depth: int = 0) -> list[Span]:
    """What to mask in a command, in order. What Lunete holds the command for is never in it: a value that is risky as a
    command, or without which a rule no longer matches, is read as a command itself, and only the secrets in it are
    masked."""
    spans = _joined(_secrets(text))
    if not spans or len(text) > risks.MAX_CHECKED or not (held := rules.dangers(text)):  # one that long is held unread
        return spans

    def inside(span: Span) -> list[Span]:
        if depth >= _MAX_DEPTH:
            return []
        return [(span[0] + a, span[0] + b) for a, b in _lifted(text[span[0]:span[1]], rules, depth + 1)]

    spans = [s for span in spans for s in (inside(span) if rules.dangers(text[span[0]:span[1]]) else [span])]
    lost = held - rules.dangers(_masked(text, spans))
    if lost and len(spans) <= _MAX_SINGLE:
        for span in list(spans):
            i = spans.index(span)
            shown = [*spans[:i], *spans[i + 1:]]
            if lost & (found := rules.dangers(_masked(text, shown))):
                spans, lost = shown, held - found
                if not lost:
                    break
    return [] if lost else spans


@lru_cache(maxsize=1)  # one command is masked for its card, then for the log: read it once
def _spans(text: str) -> tuple[list[Span], bool]:
    """`_lifted`, and whether the masks could not be checked. That is so for a command made to be slow to read. Then every
    secret stays masked, and the flag is set when a mask may hide what the command is held for: the rules are asked once
    for the command, once without the masked parts and once for each of them, which together is as long as the command."""
    try:
        return _lifted(text, _Rules()), False
    except _TooSlow:
        spans = _joined(_secrets(text))
        hides = bool(_dangers(text) - _dangers(_masked(text, spans))) or any(_dangers(text[a:b]) for a, b in spans)
        return spans, hides


def unchecked(text: str) -> int:
    """How many characters of a held command stand behind masks that may hide what it runs, because the command takes too
    long to check mask by mask; 0 for none. Such a command can't be allowed from its card (gate.py)."""
    spans, hides = _spans(text)
    return sum(end - start for start, end in spans) if hides else 0


# Characters nobody sees, some of which show the text after them in another order: with U+202E in it, a command that deletes
# "gpj.sotohp" reads "photos.jpg". An emoji may hold a few of them, and there they stay.
_EMOJI = "[\u00a9\u00ae\u203c\u2049\u2122\u2139\u2190-\u2bff\u3030\u303d\u3297\u3299\U0001f000-\U0001faff][\ufe0e\ufe0f]?[\U0001f3fb-\U0001f3ff]?"
_MARKS = re.compile(
    f"(\U0001f3f4[\U000e0030-\U000e0039\U000e0061-\U000e007a]{{3,6}}\U000e007f|{_EMOJI}(?:\u200d{_EMOJI})*|[0-9#*]\ufe0f\u20e3)"
    "|[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f-\\x9f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u2028-\u202e"
    "\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff9-\ufffb\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff]|\\r(?!\\n)")


def visible(text: str) -> str:
    """The text with a label such as ⟨U+202E⟩ in the place of every character that can't be seen or that changes the order."""
    return _MARKS.sub(lambda m: m[0] if m[1] else f"\u27e8U+{ord(m[0]):04X}\u27e9", text)


# In a command only a space or a tab ends a word. These look like a space, or like nothing, and are part of the word they
# stand in, so there they show as their code too. In a file name they are ordinary and stay.
_BLANKS = re.compile("[\u00a0\u1680\u2000-\u200a\u202f\u205f\u2800\u3000\U00016fe4\U0001d159]")


def visible_command(text: str) -> str:
    """`visible` for a command: the blank characters that don't end a word are labelled as well."""
    return _BLANKS.sub(lambda m: f"\u27e8U+{ord(m[0]):04X}\u27e9", visible(text))


# ---------------------------------------------------------------- the lines of a private key in a command
# _KEY and _CUT read text. In a command a line that looks like a key's may as well be a program that runs (`bin/Deploy2`)
# or a file that is emptied (`>Thesis2`). So on a command they only hide where the text is certainly data: in a comment, or
# in the quotes, here-document or arguments of a program that doesn't run them. Anywhere else, and in every case of doubt,
# the line is shown.
_HOLDS = {"echo", "printf", "cat", "tee", "git", "gh", "python", "python3", "node", "openssl", "kubectl", "gpg", "ssh-add"}
_ASSIGNS = re.compile(r"[A-Za-z_]\w*\+?=")
_DECLARES = {"export", "declare", "local", "readonly"}
_RUNS_DATA = re.compile(  # something here may run text it is handed, or a file that was just written
    r"(?<![\w.-])(?:(?:ba|z|da|k|mk|a|fi|c|tc|pw)?sh|su|eval|source|trap|alias|xargs|parallel|at|batch|watch|iex|pwsh)(?![\w.-])"
    r"|\|[^\n]*\bssh\b|\bpowershell\b|(?i:invoke-expression)|\$\{?SHELL|(?<!\S)-c(?!\S)|<\(|(?:^|[\n;&|(])[ \t]*\.{0,2}/"
    r"|(?:^|[\n;&|(])[ \t]*\.[ \t]|\bchmod\b[^\n;&|]*(?:\+[rwst]*x|\b0?[1357][0-7][0-7]\b(?![^\n;&|]*(?:\.ssh|\.pem|\.key)))")
# The head of a line stays: blanks, a quoting ">" or a line number, a quote. So does its end: a quote and a comma
_KEY_LINE = re.compile(r"""([ \t]*(?:(?:>|\d+[\t:])[ \t]*)?(?:["'](?=.))?)(.*?)((?:["'],?)?[ \t]*\r?)""")


def _data(text: str) -> list[Span]:
    """The parts of a command that certainly don't run, in order. It stops at the first thing it can't read for sure."""
    found: list[Span] = []
    holds = not _RUNS_DATA.search(text)  # else only comments are certain
    words: list[str] = []  # of the simple command being read
    pending: list[tuple[str, bool, bool, bool]] = []  # here-documents: delimiter, <<-, quoted, its command holds text
    pos, in_word, target = 0, False, False  # target: the next word is the file of a ">" or "<", no argument

    def holding() -> bool:
        if not words:
            return False
        program = _PROGRAM.match(words[0])
        return bool(program and program[1] in _HOLDS)

    while pos < len(text):
        if not in_word and text[pos] == "#":
            end = text.find("\n", pos)
            end = len(text) if end < 0 else end
            found.append((pos, end))
            pos = end
            continue
        m = _TOKEN.match(text, pos)
        start, pos = m.span()
        kind = m.lastgroup
        if kind == "gap":
            in_word = False
        elif kind == "here":
            delimiter = m[0].lstrip("<").lstrip("-").strip()
            pending.append((delimiter.strip("'\"\\"), m[0].startswith("<<-"), delimiter[0] in "'\"\\", holding()))
            in_word = False
        elif kind == "end":
            in_word = False
            if m[0] in ("<", ">", "<<<") or (m[0] in "&|" and text[start - 1:start] == ">"):  # the same command goes on
                target = m[0] != "<<<"
                continue
            words, target = [], False
            if m[0] != "\n" or not pending:
                continue
            if "((" in text:  # "<<" may be a shift there, and no here-document
                return found
            for delimiter, tabs, quoted, held in pending:
                begin = pos
                while True:
                    end = text.find("\n", pos)
                    line = text[pos:] if end < 0 else text[pos:end]
                    if (line.lstrip("\t") if tabs else line) == delimiter:
                        break
                    if end < 0:
                        return found
                    pos = end + 1
                if holds and held and (quoted or not _RUNS.search(text, begin, pos)):
                    found.append((begin, pos))
                pos += len(line)
            pending = []
        else:
            if m[0] in ("'", '"') or (kind == "quote" and m[0][0] == '"' and _RUNS.search(m[0])):
                return found  # a quote that is never closed, or one with a command in it, where quotes nest
            if target:  # never data: the file that is written or emptied
                target, in_word = False, True
                while (more := _TOKEN.match(text, pos)) and more.lastgroup in ("text", "quote", "escape", "ansi"):
                    pos = more.end()
                continue
            if not in_word:
                words.append(m[0])
                in_word = True
            elif len(words) == 1:
                words[0] += m[0]
            if words[0].startswith(("$", "\\", "'", '"')):
                holds = False  # which program this is can't be said
            if not holds:
                continue
            if kind in ("quote", "ansi"):
                value = bool(_ASSIGNS.match(words[0])) or words[0] in _DECLARES
                if value or (holding() and (len(words) > 1 or "\n" in m[0])):
                    found.append((start, pos))
            elif len(words) > 1 and words[0] in ("echo", "printf"):
                found.append((start, pos))
    return found


_MARKER = re.compile(rf"{_BEGIN}|{_END}")
_FULL_LINE = re.compile(r"(?<![A-Za-z0-9+/=])(?=[a-z/]*[A-Z0-9+=])[A-Za-z0-9+/=]{40,}")


def _key_spans(text: str) -> list[Span]:
    """What of a private key's lines to mask in a command: line by line, so no line end goes, and only what is data."""
    blocks = [m.span() for m in _KEY.finditer(text)]
    blocks += [(m.start(), m.start(1)) for m in _CUT.finditer(text) if m[1]]
    if not blocks and not _MARKER.search(text):
        return []
    data = _data(text)
    found: list[Span] = []
    for first, last in data:  # "# MIIE..." never runs, also where a "/" makes the line look like a path
        if text[first] == "#" and "`" not in text[first:last] and "#>" not in text[first:last]:  # there a comment ends early
            found += [run.span() for run in _FULL_LINE.finditer(text, first, last)]
    for first, last in blocks:
        for line in re.compile(r"[^\n]+").finditer(text, first, last):
            start, end = _KEY_LINE.fullmatch(text, *line.span()).span(2)
            if end > start and _part(data, start):
                found.append((start, end))
    return found


def redact_command(text: str, limit: int | None = 500, paths: bool = False) -> str:
    """A shell command as it may be shown: `redact` for its secrets, while every other word and command stays readable, also
    after a secret; and `visible` for its hidden characters. With no limit it is not cut. `paths` is for the approval card: a
    long path is shown, because it can be what the command deletes. A bare key with a "/" in it looks the same, and shows too."""
    text = _masked(text, _spans(text)[0])
    whole = _masked(text, _joined(_key_spans(text)))
    if whole != text and (len(text) > risks.MAX_CHECKED or _dangers(text) <= _dangers(whole)):  # else a line of it is what Lunete holds
        text = whole
    for shape in [*_SHAPES, _LONG_NAME if paths else _LONG]:
        text = shape.sub(MASK, text)
    text = visible_command(text)
    return text if limit is None else _cut(text, limit)


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def redact(text: str, limit: int = 500) -> str:
    """Return text with likely secrets masked, trimmed to `limit` characters."""
    return _cut(_LONG.sub(MASK, _known(text)), limit)


def redact_path(path: str, limit: int = 500) -> str:
    """`redact` for a folder's path. "/" is in the long-random-string pattern, so an ordinary path of 40 letters, digits
    and hyphens would be masked whole: that pattern reads one name at a time, the others the whole path."""
    return _cut("".join(_LONG.sub(MASK, part) for part in re.split(r"([\\/])", _known(path))), limit)
