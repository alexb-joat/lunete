# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""What became of a command a person allowed: its result, read from the session's own transcript.

Claude Code writes each tool call's result to `<claude>/projects/<folder>/<session>.jsonl` (a subagent's to
`<session>/subagents/*.jsonl` beside it), under the same `tool_use_id` the hook sent. So no second hook is needed, and
Claude Code's settings stay as they are. Only the lines written after the Allow are read, only the one with that id is
parsed, and only its state, exit code and last error line are kept (masked); what a command printed when it worked is not.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from .redact import MASK, redact

STEP = 8 * 1024 * 1024  # bytes read from one transcript at a time
MAX_LINE = 200  # characters of the error line kept
AROUND = 4000  # characters of the last line, and of what stands before it, looked at for secrets: masking is slow on long text
_SESSION = re.compile(r"[A-Za-z0-9_-]{1,100}\Z")  # it becomes part of a file pattern
_EXIT = re.compile(r"Exit code (\d{1,5})\b")
# An error without an exit code. Claude Code words a call stopped halfway much like one refused before it began, so what says
# it was running is looked for first; text that says neither (another hook's reason, say) is `unknown`, never "it ran".
_STOPPED = re.compile(r"this call was stopped while running|\AInterrupted: the response that made this tool call was stopped")
_INTERRUPTED = "[Request interrupted by user"  # what follows the exit code of a command somebody stopped
_RAN = re.compile(r"^Command (?:timed out after|killed:)", re.M)
_REFUSED = re.compile(r"doesn't want to proceed|has been denied|was denied|requires approval|Claude requested permissions|"
                      r"The action did not run|\A<tool_use_error>(?!Cancelled|Error: Streaming)|"
                      r"\APreToolUse:\S+ hook error|\A\[Tool call skipped|\ANot started:", re.I)
# links and titles, colours, the rest
_ESCAPES = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]|\x1b[ -/]*[0-~]")
_ADDED = re.compile(r"<sandbox_violations>.*?(?:</sandbox_violations>|\Z)", re.S)  # by Claude Code, after what the command printed
_CWD = "Shell cwd was reset to "  # the same
_KEY_BLOCK = re.compile(r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----.*?(?:-----END [A-Z ]{0,40}PRIVATE KEY-----|\Z)", re.S)
_ONE_WORD = re.compile(r"[A-Za-z0-9+/_=.-]{8,}\Z")
# What the text of a result says when its details (`toolUseResult`) are missing, as they can be for a subagent.
_BACKGROUND = re.compile(r"^Command (?:running in background with ID:|was manually backgrounded|"
                         r"did not complete within .* moved to the background)", re.M)
_ABORTED = "<error>Command was aborted before completion</error>"


def transcripts_of(projects: Path, session: str) -> list[Path]:
    if not _SESSION.match(session):
        return []
    return [*projects.glob(f"*/{session}.jsonl"), *projects.glob(f"*/{session}/subagents/*.jsonl")]


def sizes(projects: Path, session: str) -> dict[Path, int]:
    """Where each of the session's transcripts ends now: what is written after this is new."""
    out = {}
    for p in transcripts_of(projects, session):
        try:
            out[p] = p.stat().st_size
        except OSError:
            continue
    return out


def _last_line(text: str) -> str:
    """The last line a command printed, as plain words, masked. Colour codes and invisible characters go first (they can stand
    between a secret and what gives it away), and the lines before it are masked with it (a secret can start there)."""
    lines = _ADDED.sub("", _ESCAPES.sub("", text)).splitlines()
    lines = ["".join(" " if c == "\t" else "" if unicodedata.category(c) in ("Cc", "Cf") else c for c in x).strip() for x in lines]
    lines = [x for x in lines if x and not x.startswith(_CWD)]
    if not lines:
        return ""
    before, last = "\n".join(lines[:-1])[-AROUND:], lines[-1][:AROUND]
    if _ONE_WORD.match(last) and redact(before, limit=2 * AROUND).endswith(MASK):  # the rest of a key broken over lines
        return MASK
    masked = redact(_KEY_BLOCK.sub(MASK, f"{before}\n{last}"), limit=3 * AROUND)
    line = "".join(c if c.isprintable() else " " for c in masked.rsplit("\n", 1)[-1])
    return line if len(line) <= MAX_LINE else line[:MAX_LINE - 1] + "…"


def outcome_of(record, tool_id: str) -> dict | None:
    """{"state": worked | failed | refused | stopped | background | unknown, "code": int or None, "line": text} when this transcript
    record holds that call's result, else None."""
    msg = record.get("message") if isinstance(record, dict) else None
    content = msg.get("content") if isinstance(msg, dict) else None
    block = next((b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"
                  and b.get("tool_use_id") == tool_id), None) if isinstance(content, list) else None
    if block is None:
        return None
    text = block.get("content")
    if isinstance(text, list):
        text = "\n".join(str(b.get("text") or "") for b in text if isinstance(b, dict))
    text = text if isinstance(text, str) else ""
    more = record.get("toolUseResult")
    if not isinstance(more, dict):
        more = {"interrupted": text.rstrip().endswith(_ABORTED), "backgroundTaskId": _BACKGROUND.search(text)}
    if more.get("interrupted") is True:
        return {"state": "stopped", "code": None, "line": ""}
    if block.get("is_error") is not True:
        return {"state": "background" if more.get("backgroundTaskId") else "worked", "code": None, "line": ""}
    code = _EXIT.match(text)
    if _STOPPED.search(text) if code is None else text[code.end():].lstrip().startswith(_INTERRUPTED):
        return {"state": "stopped", "code": None, "line": ""}
    if code:
        return {"state": "failed", "code": int(code.group(1)), "line": _last_line(text[code.end():])}
    state = "failed" if _RAN.search(text) else "refused" if _REFUSED.search(text) else "unknown"
    # why it was refused can be a person's own words or another hook's: not what the command printed, so not kept
    return {"state": state, "code": None, "line": _last_line(text) if state == "failed" else ""}


def find(projects: Path, session: str, tool_id: str, offsets: dict[Path, int]) -> dict | None:
    """Read what is new in the session's transcripts since `offsets` (moved on as it goes) and return the call's outcome."""
    wanted = tool_id.encode()
    for p in transcripts_of(projects, session):
        try:
            with p.open("rb") as f:
                if f.seek(0, 2) < offsets.get(p, 0):  # written anew and shorter: where it ended says nothing now
                    offsets[p] = 0
                while True:
                    at = offsets.get(p, 0)
                    f.seek(at)
                    data = f.read(STEP)
                    end = data.rfind(b"\n") + 1
                    if not end:
                        if len(data) == STEP:  # one line longer than a step: never a short result, so pass over it
                            offsets[p] = at + STEP
                            continue
                        break  # nothing new, or a line still being written
                    offsets[p] = at + end
                    for raw in data[:end].splitlines():
                        if wanted not in raw:
                            continue
                        try:
                            found = outcome_of(json.loads(raw), tool_id)
                        except ValueError:
                            continue
                        if found:
                            return found
        except OSError:
            continue
    return None
