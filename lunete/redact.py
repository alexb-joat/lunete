# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Mask secrets in text before it is shown on screen or written to a session file."""

from __future__ import annotations

import re

MASK = "•••"

# Every pattern here takes time in step with the text, also on text written to be slow (tests/test_redact_shapes.py): a
# held command is masked before a person can see it.
_DOUBLE = r"\"(?:[^\"\\]|\\[\s\S])*\""  # "..." with escaped quotes inside
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # NAME=value where the name looks secret (API_KEY=..., GITHUB_TOKEN=..., DB_PASSWORD=...)
    (re.compile(r"(?i)\b(?=[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|PWD|CREDENTIALS?))([A-Z0-9_]+)"
                rf"(\s*[=:]\s*)({_DOUBLE}|'[^']*'|\S+)"), rf"\1\2{MASK}"),
    # --password value / --token=value / --api-key value
    (re.compile(r"(?i)(--?(?:password|passwd|token|api[-_]?key|secret)(?:=|\s+))"
                rf"({_DOUBLE}|'[^']*'|\S+)"),
     rf"\1{MASK}"),
    # Authorization headers
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), rf"\1 {MASK}"),
    # Well-known key shapes
    (re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}"), MASK),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}"), MASK),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), MASK),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), MASK),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), MASK),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), MASK),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), MASK),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), MASK),
]
# Long random-looking strings (hex or base64-ish, 40+ chars)
_LONG = re.compile(r"\b[A-Za-z0-9+/_-]{40,}={0,2}")


# Credentials inside URLs: https://user:pass@host, redis://:pass@host. (A scheme is short; the bound keeps a.a.a.a… quick.)
_URL = re.compile(r"(?i)(?<![a-z0-9])([a-z][a-z0-9+.-]{0,40}://)([^/\s]+)")
_AUTHORITY = re.compile(r"[^?#\"'\\]*")
_USER_PASS = re.compile(r"[^:@]*:[^@]+@")


def _url(m: re.Match[str]) -> str:
    """Hide everything up to the last @ of the authority, the part before the path: a password may hold an @ itself."""
    scheme, rest = m.groups()
    end = _AUTHORITY.match(rest).end()
    at = rest.rfind("@", 0, end)
    if at > 0 and ":" in rest[:at]:
        return f"{scheme}{MASK}{rest[at:]}"
    if at < 0 and (odd := _USER_PASS.match(rest)):  # a password with a ?, # or quote in it, which should have been encoded
        return f"{scheme}{MASK}{rest[odd.end() - 1:]}"
    return m[0]


# A secret-looking name in quotes, then its value: "password": "x", {'token': 'x'}, env["API_KEY"] = "x", and the same with
# the quotes escaped, as inside a shell string. Only text and numbers are hidden: null and true say nothing secret.
_QUOTED_NAME = re.compile(r"""(?ix) (["']) (?=[\w.-]*(?:PASSWORD|PASSWD|PWD|SECRET|CREDENTIAL|TOKEN|(?:API|ACCESS|PRIVATE)[_-]?KEY))
    ([\w.-]{1,100}) \\* \1 \s*(?:\]\s*)? (?: : | => | ==? ) \s* (?: [bru]{0,2} (\\*) (["']) | (-?\d[\w.]*) )""")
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


def _quoted(text: str) -> str:
    out, pos = [], 0
    while m := _QUOTED_NAME.search(text, pos):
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
    text = _URL.sub(_url, _quoted(text))
    for pat, repl in _PATTERNS:
        text = pat.sub(repl, text)
    return text


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def redact(text: str, limit: int = 500) -> str:
    """Return text with likely secrets masked, trimmed to `limit` characters."""
    return _cut(_LONG.sub(MASK, _known(text)), limit)


def redact_path(path: str, limit: int = 500) -> str:
    """`redact` for a folder's path. "/" is in the long-random-string pattern, so an ordinary path of 40 letters, digits
    and hyphens would be masked whole: that pattern reads one name at a time, the others the whole path."""
    return _cut("".join(_LONG.sub(MASK, part) for part in re.split(r"([\\/])", _known(path))), limit)
