# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Dashboard: everything your work leans on, one row each, with its state on the row.

A row has a state word (ok, slow, down, no data), when it was last OK, at most three numbers (more go to its
detail) and a 1-hour trend line of its first number. The page draws what this module says.

Where the numbers come from, all read only and all on this computer:

- **On this computer** (the programs lane): the Nodes read (`nodes.py`: systemd units and local pages), plus
  four more `systemctl show` fields per unit (memory, CPU time, restarts, start time), the figures a tool puts in
  its own /healthz `numbers`, Trioditis's requests and errors in the last hour from its metrics.db (opened read
  only), and how long Lunete's own read took.
- **Agents' tools**: the tool calls in Claude Code's session transcripts for the watched folder (the files
  `sources.ClaudeCodeWatcher` tails). A call is a `tool_use` in an assistant line and its `tool_result` in a later
  line; that pair gives one call, whether it failed (`is_error`) and how long it waited. Only the tool's name is
  kept, never its input or output. Claude Code's own tools share one row; each MCP server (`mcp__<server>__*`) has
  its own.

History lives in memory only: one sample every 10 s, 360 per series (1 hour), gone when Lunete stops.
"""

from __future__ import annotations

import json
import os
import sqlite3
import statistics
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from .nodes import ATTENTION, ON, STOPPED, Nodes, fmt
from .sources import Tail, _epoch

INTERVAL_S = 10.0  # one sample of everything
POINTS = 360  # per series: 1 hour at INTERVAL_S
SHOWN = 3  # numbers on a row (Alex, 16 Dec: layout A); the rest go to the row's detail
WORDS = {"ok": "ok", "slow": "slow", "down": "down", "nodata": "no data"}
_WORST = ("down", "slow", "ok", "nodata")  # a row takes the first of these that any counted service has
_PASSING = ("starting", "stopping", "reloading", "restarting after a failure")  # attention that should pass by itself


class Ring:
    """The last POINTS samples of one series, oldest first."""

    def __init__(self) -> None:
        self._points: deque[tuple[float, float]] = deque(maxlen=POINTS)

    def add(self, t: float, value: float) -> None:
        self._points.append((t, value))

    def points(self) -> list[list[float]]:
        return [[int(t), v] for t, v in self._points]


def _service_state(s: dict) -> str:
    if s["state"] == ON:
        return "ok"
    if s["state"] == ATTENTION:
        return "slow" if s["detail"] in _PASSING else "down"
    if s["state"] == STOPPED:
        return "down"
    return "nodata"


def _counted(node: dict) -> list[dict]:
    """The services a row's state stands for: a program's long-running units (not its timers), else its pages,
    else whatever it has. Lunete's row is the page you are reading, not its login item."""
    svcs = [s for s in node["services"] if s["kind"] != "manual"]
    if node["id"] == "lunete":
        return [s for s in svcs if s["kind"] == "port"]
    units = [s for s in svcs if s["kind"] == "unit" and not (s["unit"] or "").endswith(".timer")]
    return units or [s for s in svcs if s["kind"] == "port"] or svcs


def _number(label: str, value: float, unit: str = "") -> dict:
    return {"label": label, "value": value, "unit": unit, "text": fmt(value) + (f" {unit}" if unit else "")}


def _waited(s: float) -> str:
    s = round(s)
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60} s" if s % 60 else f"{s // 60} min"


HOUR = 3600.0
PERSON_TOOLS = frozenset({"AskUserQuestion", "EnterPlanMode", "ExitPlanMode"})  # they wait on you, not on the tool
STUCK_S = 60.0  # an MCP call still waiting after this turns its server's row slow
DOWN_AFTER = 3  # an MCP server whose last this-many calls all failed is down
CATCH_UP = 64  # reads of READ_MAX (64 MB) per transcript per sample, so a big fresh transcript can't stall the board


class AgentTools:
    """The Agents' tools lane: an hour of tool calls from Claude Code transcripts, tool names only.

    `transcripts` gives the transcript files to read (it is asked on every sample, so new sessions and worktrees
    join). A transcript written to in the last hour is read from its start the first time, so the lane has the hour
    behind it when Lunete starts; an older one only from its end."""

    def __init__(self, transcripts: Callable[[], list[Path]], *, clock: Callable[[], float] = time.time):
        self._transcripts, self._clock = transcripts, clock
        self._tails: dict[Path, Tail] = {}
        self._pending: dict[str, tuple[str, str, float]] = {}  # tool_use id -> (row, tool, started)
        self._done: deque[tuple[float, str, bool, float]] = deque()  # (finished, row, failed, waited), oldest first

    @staticmethod
    def row_of(tool: str) -> str:
        if tool.startswith("mcp__"):
            server = tool[5:].split("__", 1)[0]
            if server:
                return "mcp:" + server[:60]
        return "claude-code"

    def _read(self, now: float) -> None:
        paths = set(self._transcripts())
        for gone in [p for p in self._tails if p not in paths]:
            del self._tails[gone]
        for p in sorted(paths):
            tail = self._tails.get(p)
            if tail is None:
                tail = self._tails[p] = Tail(p)  # from its end ...
                try:
                    if p.stat().st_mtime >= now - HOUR:
                        tail.offset = 0  # ... unless it was written to in the last hour
                except OSError:
                    pass
            for _ in range(CATCH_UP):
                lines = tail.lines()
                if not lines:
                    break
                for line in lines:
                    self._line(line)

    def _line(self, line: str) -> None:
        if '"tool_use"' not in line and '"tool_result"' not in line:  # cheap pre-filter: most lines are neither
            return
        try:
            r = json.loads(line)
        except ValueError:
            return
        if not isinstance(r, dict) or r.get("type") not in ("assistant", "user"):  # api-request copies repeat both
            return
        at = _epoch(r.get("timestamp"))
        msg = r.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if at is None or not isinstance(content, list):
            return
        for b in content:
            if not isinstance(b, dict):
                continue
            if r["type"] == "assistant" and b.get("type") == "tool_use":
                tid, name = b.get("id"), b.get("name")
                if isinstance(tid, str) and isinstance(name, str) and name and name not in PERSON_TOOLS:
                    self._pending[tid] = (self.row_of(name), name[:80], at)
            elif r["type"] == "user" and b.get("type") == "tool_result" and isinstance(b.get("tool_use_id"), str):
                started = self._pending.pop(b["tool_use_id"], None)
                if started:
                    self._done.append((at, started[0], b.get("is_error") is True, max(0.0, at - started[2])))

    def rows(self, now: float) -> list[dict]:
        """One row per tool group with a call in the last hour: Claude Code's own tools first, then MCP servers by name."""
        self._read(now)
        since = now - HOUR
        while self._done and self._done[0][0] < since:
            self._done.popleft()
        for tid in [k for k, v in self._pending.items() if v[2] < since]:
            del self._pending[tid]  # a call with no answer for an hour: its session ended without one
        done: dict[str, list[tuple[float, bool, float]]] = {}
        for t, row, failed, waited in sorted(self._done):  # results can arrive from several transcripts out of order
            done.setdefault(row, []).append((t, failed, waited))
        waiting: dict[str, float] = {}
        for row, _, started in self._pending.values():
            waiting[row] = min(started, waiting.get(row, started))
        ids = sorted(set(done) | set(waiting), key=lambda i: (i != "claude-code", i))
        return [self._row(i, done.get(i, []), waiting.get(i), now) for i in ids]

    def _row(self, rid: str, calls: list[tuple[float, bool, float]], oldest_wait: float | None, now: float) -> dict:
        mcp = rid.startswith("mcp:")
        failed = [c for c in calls if c[1]]
        ok_at = max((c[0] for c in calls if not c[1]), default=None)
        state, reason = "ok", ""
        # Claude Code's own tools stay ok: a failed Bash call is a command that failed, not a broken tool. An MCP
        # server is a program of its own, and its failures are usually it being down or unreachable.
        if mcp:
            last = [c[1] for c in calls[-DOWN_AFTER:]]
            if len(last) == DOWN_AFTER and all(last):
                state, reason = "down", f"its last {DOWN_AFTER} calls failed"
            elif last and last[-1]:
                state, reason = "slow", "its last call failed"
            elif oldest_wait is not None and now - oldest_wait > STUCK_S:
                state, reason = "slow", f"a call has waited {_waited(now - oldest_wait)}"
        numbers = [_number("calls, last hour", len(calls)), _number("failed, last hour", len(failed))]
        if calls:
            numbers.append(_number("median wait", round(statistics.median(c[2] for c in calls), 1), "s"))
        if mcp:
            server = rid[4:]
            name, role = f"{server} (MCP)", f"The MCP server {server}, as Claude Code's agents call it here."
        else:
            name, role = "Claude Code tools", "Claude Code's own tools (Bash, Read, Edit and the rest), as its agents call them here."
        role += " A wait runs from the call to its answer, including any time it waited for your permission."
        return {"id": rid, "name": name, "role": role, "state": state, "word": WORDS[state], "reason": reason,
                "last_ok": ok_at, "never": "no call has worked in the last hour", "numbers": numbers}


class Board:
    """Samples the machine every INTERVAL_S and keeps an hour of each number. Everything outside is injected."""

    def __init__(self, nodes: Nodes, metrics: Callable[[], Path | None] = lambda: None, *,
                 clock: Callable[[], float] = time.time, interval: float = INTERVAL_S, cores: int | None = None,
                 tools: AgentTools | None = None):
        self.nodes = nodes
        self.tools = tools  # None: Claude Code's transcripts aren't read here (switched off, or no watched folder)
        self._metrics, self._clock, self.interval = metrics, clock, interval
        self._cores = cores or os.cpu_count() or 1  # CPU is shown as a share of the whole machine, never over 100 %
        self._lock = threading.Lock()
        self._rings: dict[tuple[str, str], Ring] = {}
        self._last_ok: dict[str, float] = {}
        self._cpu: dict[str, tuple[float, int]] = {}  # row -> (when, CPU ns) at the previous sample
        self._last: dict | None = None
        self._at = 0.0
        self._stop = threading.Event()
        self.error = ""  # why the last background sample failed, shown with the rows until one succeeds

    # -- sampling

    def start(self) -> None:
        """Sample in the background for as long as Lunete runs, so the trend lines have history when the tab opens."""
        def loop():
            while not self._stop.is_set():
                began = time.monotonic()
                try:
                    self.sample()
                except Exception as e:  # noqa: BLE001 - one bad read must not end the history; the next one tries again
                    with self._lock:
                        self.error = f"{type(e).__name__}: {e}"[:200]
                # one sample starts every interval, however long the read took (about 0.5 s here), so 360 points stay 1 hour
                if self._stop.wait(max(0.0, self.interval - (time.monotonic() - began))):
                    break
        threading.Thread(target=loop, name="lunete-board", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def sample(self) -> dict:
        t0 = time.perf_counter()
        st = self.nodes.state(force=True)
        took_ms = (time.perf_counter() - t0) * 1000
        now = self._clock()
        calls = self._trioditis_calls(now)
        with self._lock:
            rows = [self._row(n, now, took_ms, calls) for n in st["nodes"] if not n["outside"]]
            rows.sort(key=lambda r: r["id"] == "lunete")  # the page you are reading goes last
            tool_rows = [self._trended("tools/" + r["id"], {**r, "open": None, "more": r["numbers"][SHOWN:],
                                                            "numbers": r["numbers"][:SHOWN]}, now)
                         for r in (self.tools.rows(now) if self.tools else [])]
            self._last = {"read_at": now, "interval": self.interval, "window": POINTS * self.interval,
                          "note": st.get("systemd_note", ""),
                          "lanes": [{"id": "computer", "title": "On this computer", "rows": rows,
                                     "empty": "No programs found yet: Lunete looks for Trioditis, Ninshubur, Euboulia and Ollama."},
                                    {"id": "tools", "title": "Agents' tools", "rows": tool_rows, "empty": (
                                        "No tool calls in the last hour. Claude Code's tools and each MCP server get a row "
                                        "once an agent here uses them." if self.tools else
                                        "Lunete reads agents' tool calls while it watches a folder (lunete watch) with "
                                        "Claude Code on in Settings → Sources.")}]}
            self._at, self.error = now, ""
            return self._last

    def state(self) -> dict:
        with self._lock:
            last, fresh = self._last, self._last is not None and self._clock() - self._at < self.interval
        out = last if fresh else self.sample()
        with self._lock:  # age: the page asks again just after the next sample is due
            return {**out, "age": round(max(0.0, self._clock() - self._at), 1), "error": self.error}

    # -- one row

    def _row(self, node: dict, now: float, took_ms: float, calls: tuple[int, int] | None) -> dict:
        counted = _counted(node)
        states = [_service_state(s) for s in counted]
        state = next((w for w in _WORST if w in states), "nodata")
        reason = ""
        if state != "ok":
            bad = next((s for s in counted if _service_state(s) == state), None)
            reason = f"{bad['label']}: {bad['detail']}" if bad else ""
        if state == "ok":
            self._last_ok[node["id"]] = now
        numbers = self._numbers(node, now, took_ms, calls)
        return self._trended(node["id"], {
            "id": node["id"], "name": node["name"], "role": node["role"], "state": state, "word": WORDS[state],
            "reason": reason, "last_ok": self._last_ok.get(node["id"]), "numbers": numbers[:SHOWN],
            "more": numbers[SHOWN:], "open": {"view": "nodes", "id": node["id"]}}, now)

    def _trended(self, key: str, row: dict, now: float) -> dict:
        """Adds this sample of each of the row's numbers to its hour, and the hour of the first one as the row's trend."""
        numbers = row["numbers"] + row["more"]
        for x in numbers:
            self._rings.setdefault((key, x["label"]), Ring()).add(now, x["value"])
        first = numbers[0] if numbers else None
        row["trend"] = first and {"label": first["label"], "unit": first["unit"], "points": self._rings[(key, first["label"])].points()}
        return row

    def _numbers(self, node: dict, now: float, took_ms: float, calls: tuple[int, int] | None) -> list[dict]:
        out = []
        if node["id"] == "lunete":
            out.append(_number("read time", round(took_ms), "ms"))
        if node["id"] == "trioditis" and calls is not None:
            out += [_number("requests, last hour", calls[0]), _number("errors, last hour", calls[1])]
        out += [_number(x["label"], x["n"], x.get("unit", "")) for x in node["numbers"] if "n" in x]
        units = [s for s in node["services"] if s["kind"] == "unit"]
        mem = [s["memory"] for s in units if s.get("memory") is not None]
        if mem:
            out.append(_number("memory", round(sum(mem) / 1_000_000, 1), "MB"))
        cpu = [s["cpu_ns"] for s in units if s.get("cpu_ns") is not None]
        if cpu:
            total, prev = sum(cpu), self._cpu.get(node["id"])
            self._cpu[node["id"]] = (now, total)
            if prev and now > prev[0] and total >= prev[1]:
                out.append(_number("CPU", round(min(100.0, (total - prev[1]) / ((now - prev[0]) * 1e9 * self._cores) * 100), 1), "%"))
        restarts = [s["restarts"] for s in units if s.get("restarts") is not None]
        if restarts:
            out.append(_number("restarts", sum(restarts)))
        return out

    # -- Trioditis

    def _trioditis_calls(self, now: float) -> tuple[int, int] | None:
        """(requests, errors) in the last hour from Trioditis's metrics.db, or None when there is none to read."""
        db = self._metrics()
        if db is None or not db.is_file():
            return None
        try:
            con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
            try:
                total, errors = con.execute("SELECT COUNT(*), COALESCE(SUM(CASE WHEN status>=400 THEN 1 ELSE 0 END),0) "
                                            "FROM calls WHERE ts>=?", (now - 3600,)).fetchone()
            finally:
                con.close()
        except sqlite3.Error:
            return None
        return int(total), int(errors)
