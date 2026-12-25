# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""`gate notify`: Claude Code's Notification hook for permission prompts, and the file it writes.

Claude Code runs the hook once a permission prompt has waited about six seconds (`permission_prompt` in its hooks
docs). The hook appends one line to permission-prompts.jsonl in Lunete's data folder: when, which session and
transcript, the folder, and the prompt's own words, masked. Nothing else is read and nothing goes over the network,
so it works while Lunete is closed and costs Claude Code no wait. The watcher (sources.py) lists a session from this
file until its transcript moves on, and raises one alert per prompt. No hook fires when a prompt is answered; a
later line in the transcript is the only sign of the answer.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .redact import redact

FILE = "permission-prompts.jsonl"
MAX_BYTES = 256 * 1024  # past this, the older half goes: a day of prompts is a few kilobytes


def record(home: Path, raw: str, now: float | None = None) -> bool:
    """Append the prompt in this hook input (the JSON Claude Code sends on stdin). True when a line was written; False
    for any other notification, input that isn't the expected shape, or a write that failed. Never raises."""
    try:
        e = json.loads(raw)
    except (ValueError, RecursionError):  # not JSON, or nested past what the parser can hold
        return False
    if not isinstance(e, dict) or e.get("notification_type") != "permission_prompt":
        return False
    transcript = e.get("transcript_path")
    if not isinstance(transcript, str) or not transcript:
        return False
    text = lambda k: e.get(k) if isinstance(e.get(k), str) else ""  # noqa: E731
    line = json.dumps({"at": time.time() if now is None else now, "session": text("session_id")[:100],
                       "transcript": transcript[:1000], "cwd": text("cwd")[:1000],
                       "message": redact(text("message"), 300) or "Claude needs your permission"}) + "\n"
    path = Path(home) / FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _append(path, line.encode("utf-8"))
    except OSError:
        return False
    try:
        if path.stat().st_size > MAX_BYTES:
            _trim(path)
    except OSError:
        pass  # the line is in the file; the next prompt trims it
    return True


_LOCK_AT = 0x7FFFFFF0  # Windows: a byte far past any line, so writers wait on it and readers never meet it


def _append(path: Path, data: bytes) -> None:
    """One line, whole, at the end, even with several hooks writing at once. POSIX appends each write whole at the
    end. Windows doesn't: its C runtime seeks to the end, then writes, so two writers can land on the same place
    and one line is lost. There the writers take turns on a lock."""
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    try:
        if os.name != "nt":
            os.write(fd, data)
            return
        import msvcrt
        deadline = time.monotonic() + 5
        while True:
            os.lseek(fd, _LOCK_AT, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.005)
        try:
            os.write(fd, data)  # O_APPEND: the runtime moves to the end first
        finally:
            os.lseek(fd, _LOCK_AT, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(fd)


def _trim(path: Path) -> None:
    """Keep the newer whole lines that fit in half the cap, written atomically (a reader never sees half a file)."""
    data = path.read_bytes()[-(MAX_BYTES // 2):]
    data = data[data.find(b"\n") + 1:]
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def read(path: Path | None) -> list[dict]:
    """Every whole, well-formed line of the file, oldest first; none when it is missing or can't be read."""
    if path is None:
        return []
    try:
        lines = Path(path).read_bytes()[-MAX_BYTES:].splitlines()
    except OSError:
        return []
    out = []
    for raw in lines:
        try:
            r = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        if (isinstance(r, dict) and isinstance(r.get("at"), int | float) and isinstance(r.get("transcript"), str)
                and r["transcript"]):
            out.append(r)
    return out
