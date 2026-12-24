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
from pathlib import Path

from .redact import redact

STEP = 8 * 1024 * 1024  # bytes read from one transcript at a time
MAX_LINE = 200  # characters of the error line kept
_SESSION = re.compile(r"[A-Za-z0-9_-]{1,100}\Z")  # it becomes part of a file pattern
_EXIT = re.compile(r"Exit code (\d{1,5})\b")
# An error without an exit code: these say the command never started; anything else (a timeout, say) is a failure.
_REFUSED = re.compile(r"doesn't want to proceed|has been denied|was denied|requires approval|\A<tool_use_error>", re.I)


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
    # masked before it is cut, so a secret can't lose the part that gives it away
    line = next((x.strip() for x in reversed(text.splitlines()) if x.strip()), "")
    line = "".join(c if c.isprintable() else " " for c in redact(line[:20_000], limit=20_000))
    return line if len(line) <= MAX_LINE else line[:MAX_LINE - 1] + "…"


def outcome_of(record, tool_id: str) -> dict | None:
    """{"state": worked | failed | refused | stopped | background, "code": int or None, "line": text} when this transcript
    record holds that call's result, else None."""
    msg = record.get("message") if isinstance(record, dict) else None
    content = msg.get("content") if isinstance(msg, dict) else None
    block = next((b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"
                  and b.get("tool_use_id") == tool_id), None) if isinstance(content, list) else None
    if block is None:
        return None
    more = record.get("toolUseResult") if isinstance(record.get("toolUseResult"), dict) else {}
    if more.get("interrupted") is True:
        return {"state": "stopped", "code": None, "line": ""}
    if block.get("is_error") is not True:
        return {"state": "background" if more.get("backgroundTaskId") else "worked", "code": None, "line": ""}
    text = block.get("content")
    if isinstance(text, list):
        text = "\n".join(str(b.get("text") or "") for b in text if isinstance(b, dict))
    text = text if isinstance(text, str) else ""
    if code := _EXIT.match(text):
        return {"state": "failed", "code": int(code.group(1)), "line": _last_line(text[code.end():])}
    return {"state": "refused" if _REFUSED.search(text[:2000]) else "failed", "code": None, "line": _last_line(text)}


def find(projects: Path, session: str, tool_id: str, offsets: dict[Path, int]) -> dict | None:
    """Read what is new in the session's transcripts since `offsets` (moved on as it goes) and return the call's outcome."""
    wanted = tool_id.encode()
    for p in transcripts_of(projects, session):
        try:
            with p.open("rb") as f:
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
