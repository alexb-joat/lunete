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

History lives in memory only: one sample every 10 s, 360 per series (1 hour), gone when Lunete stops.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from .nodes import ATTENTION, ON, STOPPED, Nodes, fmt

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


class Board:
    """Samples the machine every INTERVAL_S and keeps an hour of each number. Everything outside is injected."""

    def __init__(self, nodes: Nodes, metrics: Callable[[], Path | None] = lambda: None, *,
                 clock: Callable[[], float] = time.time, interval: float = INTERVAL_S, cores: int | None = None):
        self.nodes = nodes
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
            self._last = {"read_at": now, "interval": self.interval, "window": POINTS * self.interval,
                          "note": st.get("systemd_note", ""),
                          "lanes": [{"id": "computer", "title": "On this computer", "rows": rows,
                                     "empty": "No programs found yet: Lunete looks for Trioditis, Ninshubur, Euboulia and Ollama."}]}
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
        for x in numbers:
            self._rings.setdefault((node["id"], x["label"]), Ring()).add(now, x["value"])
        trend = None
        if numbers:
            first = numbers[0]
            trend = {"label": first["label"], "unit": first["unit"], "points": self._rings[(node["id"], first["label"])].points()}
        return {"id": node["id"], "name": node["name"], "role": node["role"], "state": state, "word": WORDS[state],
                "reason": reason, "last_ok": self._last_ok.get(node["id"]), "numbers": numbers[:SHOWN],
                "more": numbers[SHOWN:], "trend": trend, "open": {"view": "nodes", "id": node["id"]}}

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
