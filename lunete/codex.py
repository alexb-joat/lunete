# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""AI steps and commands from Codex CLI's own session logs, read only.

Codex writes one file per session, `<CODEX_HOME or ~/.codex>/sessions/YYYY/MM/DD/rollout-<time>-<id>.jsonl`, whatever folder
it works in; the first line (`session_meta`) names the folder. Only sessions started in the watched folder or below it are
read. Taken from them: the model and token counts of each answer, and each shell command Codex ran, masked like a typed one.
Prompts, answers and command output are never read into an event.

The format isn't a documented interface. The lines read here were checked against files that Codex 0.180.0 wrote on 23 Dec
2026, talking to a stand-in server; not against a session with a real model:
- `token_usage_record`: one per answer, with its model. A log without them (an older Codex) has `token_count` events
  instead, and the model in the `turn_context` before them.
- `item_completed` with a `CommandExecution`: a command that ran, whichever way the model asked for it. A log without
  them has the `exec_command` or `shell` call and, once it ran, its output.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

from .redact import redact_command
from .sources import Tail, raise_risk

RESCAN_S = 5.0  # how often the sessions folder is listed for new files; known ones are read at every poll
META_MAX = 1024 * 1024  # the most read of a session's first line, which carries Codex's own instructions
MAX_SEEN = 20_000
_WANTED = ('"token_usage_record"', '"token_count"', '"turn_context"', '"CommandExecution"', '"function_call"', '"function_call_output"')
_SHELLS = ("bash", "sh", "zsh", "dash", "fish", "powershell", "pwsh", "cmd")


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _count(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _command_text(v) -> str:
    """A command as a person would type it: Codex logs ["/bin/bash", "-lc", "ls"] for `ls`."""
    if isinstance(v, str):
        return v
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        return ""
    shell = v[0].replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe") if v else ""
    return v[-1] if len(v) >= 3 and shell in _SHELLS else " ".join(v)


class _Session:
    def __init__(self, path: Path, agent: str, folder: Path, worktree: str | None):
        self.tail, self.agent, self.folder, self.worktree = Tail(path), agent, folder, worktree
        self.model: str | None = None
        self.records = False  # it has usage records, so its token_count events repeat them
        self.asked: dict[str, tuple[str, str | None]] = {}  # shell calls without an answer yet: call id -> command, folder


class CodexWatcher:
    def __init__(self, root: Path, codex_home: Path | None = None):
        self.root = root
        self.dir = (codex_home or Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")) / "sessions"
        self.alerter = None  # set by watch(): a risky command Codex ran becomes an alert, as for Claude Code
        self.known: dict[Path, _Session | None] = {}  # None: another folder's session
        self.seen: dict[str, None] = {}
        self._listed = 0.0
        self._scan(from_start=False)  # history from before this watch is skipped

    def available(self) -> bool:
        return any(self.known.values())

    def look_again(self) -> None:
        self._listed = 0.0

    def _scan(self, from_start: bool) -> None:
        self._listed = time.monotonic()
        found = set(self.dir.glob("*/*/*/rollout-*.jsonl")) if self.dir.is_dir() else set()
        for p in [p for p in self.known if p not in found]:
            del self.known[p]
        for p in sorted(found - self.known.keys()):
            first = self._first_line(p)
            if first is None:
                continue  # not written yet: look again next time
            self.known[p] = s = self._session(p, first)
            if s and from_start:
                s.tail.offset = 0

    @staticmethod
    def _first_line(p: Path) -> bytes | None:
        try:
            with p.open("rb") as f:
                line = f.readline(META_MAX)
        except OSError:
            return None
        return line if line.endswith(b"\n") or len(line) == META_MAX else None

    def _session(self, p: Path, first: bytes) -> _Session | None:
        try:
            r = _dict(json.loads(first))
        except ValueError:
            return None
        meta = _dict(r.get("payload"))
        cwd = meta.get("cwd")
        if r.get("type") != "session_meta" or not isinstance(cwd, str) or not cwd:
            return None
        try:
            folder = Path(cwd).resolve()
            parts = folder.relative_to(self.root).parts
        except (ValueError, OSError):
            return None
        worktree = parts[2][:60] if len(parts) > 2 and parts[:2] == (".claude", "worktrees") else None
        return _Session(p, "Codex (subagent)" if isinstance(meta.get("source"), dict) and "subagent" in meta["source"] else "Codex", folder, worktree)

    def _once(self, key: str) -> bool:
        if key in self.seen:
            return False
        self.seen[key] = None
        if len(self.seen) > MAX_SEEN:
            for old in list(self.seen)[: MAX_SEEN // 2]:
                del self.seen[old]
        return True

    def poll(self) -> list[dict]:
        if not self._listed or time.monotonic() - self._listed >= RESCAN_S:
            self._scan(from_start=True)
        out = []
        for s in [s for s in self.known.values() if s]:
            for line in s.tail.lines():
                if not any(w in line for w in _WANTED):
                    continue
                try:
                    r = json.loads(line)
                    ev = self._event(s, r.get("type"), _dict(r.get("payload"))) if isinstance(r, dict) else None
                except (ValueError, RecursionError, TypeError, AttributeError, OSError):
                    continue  # a line of the wrong shape costs only itself
                if ev:
                    out.append({**ev, "worktree": s.worktree} if s.worktree else ev)
        return out

    def _event(self, s: _Session, kind, p: dict) -> dict | None:
        what = p.get("type")
        if kind == "turn_context":
            s.model = p["model"][:60] if isinstance(p.get("model"), str) and p["model"] else s.model
        elif kind == "token_usage_record":
            s.records = True
            s.model = p["model"][:60] if isinstance(p.get("model"), str) and p["model"] else s.model
            rid = p.get("response_id")
            return self._step(s, _dict(p.get("usage"))) if not isinstance(rid, str) or self._once("r-" + rid) else None
        elif kind == "event_msg" and what == "token_count" and not s.records:
            return self._step(s, _dict(_dict(p.get("info")).get("last_token_usage")))
        elif kind == "event_msg" and what == "item_completed" and _dict(p.get("item")).get("type") == "CommandExecution":
            it = p["item"]
            if it.get("status") != "declined":
                return self._command(s, it.get("id"), _command_text(it.get("command")), it.get("cwd"))
            cid = it.get("id")  # refused: forget the call, or its output would list it as run
            if isinstance(cid, str) and cid:
                s.asked.pop(cid, None)
                self._once(f"c-{s.tail.path}-{cid}")
        elif kind == "response_item" and what == "function_call" and p.get("name") in ("exec_command", "shell", "shell_command"):
            a = _dict(json.loads(p.get("arguments") or "{}"))
            s.asked[p["call_id"]] = (_command_text(a.get("cmd") or a.get("command")), a.get("workdir"))
        elif kind == "response_item" and what == "function_call_output" and p.get("call_id") in s.asked:
            cmd, cwd = s.asked.pop(p["call_id"])
            failed = isinstance(p.get("output"), str) and p["output"].startswith("exec_command failed")  # refused, or it never started
            return None if failed else self._command(s, p["call_id"], cmd, cwd)
        return None

    def _step(self, s: _Session, u: dict) -> dict | None:
        tin, out = _count(u.get("input_tokens")), _count(u.get("output_tokens"))
        if tin is None and out is None:
            return None
        return {"type": "ai_call", "route": "codex", "client": s.agent, "model": s.model or "model not named", "local": False,
                "status": 200, "latency_ms": None, "tokens_in": tin, "tokens_cached": _count(u.get("cached_input_tokens")),
                "tokens_out": out, "cost": None, "sensitive": [], "fallbacks": 0}

    def _command(self, s: _Session, cid, cmd: str, cwd) -> dict | None:
        if not isinstance(cid, str) or not cid or not cmd.strip() or not self._once(f"c-{s.tail.path}-{cid}"):
            return None
        folder = s.folder
        if isinstance(cwd, str) and cwd:
            folder = Path(url2pathname(unquote(urlsplit(cwd).path)) if cwd.startswith("file:") else cwd)
        try:
            where = folder.resolve().relative_to(self.root).as_posix()
        except (ValueError, OSError):
            home = str(Path.home())
            where = "~" + str(folder)[len(home):] if str(folder).startswith(home) else str(folder)
        ev = {"type": "command", "cmd": redact_command(cmd, 1000), "cwd": where[:300], "actor": "ai", "agent": s.agent, "why": None,
              **({"model": s.model} if s.model else {})}
        if s.worktree:
            ev["worktree"] = s.worktree
        raise_risk(self.alerter, f"codex-{cid}", cmd, ev)
        return ev
