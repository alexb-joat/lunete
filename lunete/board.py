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
- **Outside services**: each model provider Trioditis sends calls to (its calls, errors and spend from metrics.db,
  its caps from budget.json, the credit left from accounts.json, the rate limits Trioditis saw), the Claude plan's
  windows (counted from Claude Code's transcripts, as Details does) and the sessions here a usage limit stopped, and,
  only when `runs.remote_repos` lists repo folders, each one's GitHub Actions runs through `gh run list`: the only
  network call the Dashboard makes, at most once per folder every two minutes, in the background.
- **Team**: only while the team view is on (`team.py`), one row per teammate's computer from the four counts their
  Lunete puts in its sealed team file (the worst state on their Dashboard, how many rows are down, how many slow, how
  many in all), read from the team folder every 30 s in the background. This computer's own counts
  (`Board.summary`) travel the same way; which rows they are never does.

History lives in memory only: one sample every 10 s, 360 per series (1 hour), gone when Lunete stops.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import statistics
import subprocess
import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from pathlib import Path

from .nodes import ATTENTION, ON, STOPPED, Nodes, fmt
from .programs import SYSTEM_PATH, which
from .redact import redact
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
        while self._points and self._points[-1][0] > t:  # the clock stepped back: the points it already passed are not history
            self._points.pop()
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


def _num(v, default: float | None = None) -> float | None:
    """A figure out of a file another program wrote: a real number that is finite and not a bool, else `default`.
    NaN and Infinity are valid in Python's JSON but not in the browser's, so none may travel on."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return default
    try:
        return float(v) if math.isfinite(v) else default
    except OverflowError:  # an int too big for a float
        return default


_ODD_CHARS = re.compile("[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")  # controls and the marks that reorder text


def _clean(text: str) -> str:
    """A name from outside (a tool, a provider, a teammate) for a row: no control characters and no marks that make
    text read in another order than it is written."""
    return _ODD_CHARS.sub("", text).strip()


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _number(label: str, value: float, unit: str = "") -> dict:
    if _num(value) is None:  # a last guard: the page can't parse NaN or Infinity
        value = 0
    return {"label": label, "value": value, "unit": unit, "text": fmt(value) + (f" {unit}" if unit else "")}


def _waited(s: float) -> str:
    s = round(s)
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60} s" if s % 60 else f"{s // 60} min"


HOUR = 3600.0
YEAR_S = 366 * 86400.0  # a reset further off than this is not a rate limit's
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
        self._answered: dict[tuple[str, float], float] = {}  # (tool_use id, started) -> answered: a copy isn't a second call
        self._done: list[tuple[float, str, bool, float]] = []  # (finished, row, failed, waited), sorted at each rows()

    @staticmethod
    def row_of(tool: str) -> str:
        if tool.startswith("mcp__"):
            server = _clean(tool[5:].split("__", 1)[0])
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
        except (ValueError, RecursionError):
            return
        if not isinstance(r, dict) or r.get("type") not in ("assistant", "user"):  # api-request copies repeat both
            return
        at = _epoch(r.get("timestamp"))
        if at is not None:
            at = min(at, self._clock())  # a line stamped in the future (a clock that was wrong) counts as now, so it ages out
        msg = r.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if at is None or not isinstance(content, list):
            return
        for b in content:
            if not isinstance(b, dict):
                continue
            if r["type"] == "assistant" and b.get("type") == "tool_use":
                tid, name = b.get("id"), b.get("name")
                # a resumed or forked session's transcript holds copies of earlier lines: one id at one time is one
                # call. Not the id alone: nothing promises that it is never used again
                if (isinstance(tid, str) and (tid, at) not in self._answered and isinstance(name, str) and name
                        and name not in PERSON_TOOLS):
                    self._pending[tid] = (self.row_of(name), name[:80], at)
            elif r["type"] == "user" and b.get("type") == "tool_result" and isinstance(b.get("tool_use_id"), str):
                started = self._pending.pop(b["tool_use_id"], None)
                if started:
                    self._answered[b["tool_use_id"], started[2]] = at
                    self._done.append((at, started[0], b.get("is_error") is True, max(0.0, at - started[2])))

    def rows(self, now: float) -> list[dict]:
        """One row per tool group with a call in the last hour: Claude Code's own tools first, then MCP servers by name."""
        self._read(now)
        since = now - HOUR
        # calls come in file by file, not in time order: one recent call must not keep the old ones behind it
        self._done = sorted(c for c in self._done if c[0] >= since)
        for call in [k for k, t in self._answered.items() if t < since]:
            del self._answered[call]
        for tid in [k for k, v in self._pending.items() if v[2] < since]:
            del self._pending[tid]  # a call with no answer for an hour: its session ended without one
        done: dict[str, list[tuple[float, bool, float]]] = {}
        for t, row, failed, waited in self._done:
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


class Later:
    """A slow read kept off the 10 s beat: get() gives the last answer at once, and starts one fresh read (in a thread
    unless `background` is off) when the last one is `every` seconds old. A read that raises keeps the last answer."""

    def __init__(self, read: Callable[[], object], every: float, *, background: bool = True):
        self._read, self.every, self.background = read, every, background
        self._lock = threading.Lock()
        self._value: object = None
        self._error = ""
        self._at: float | None = None
        self._busy = threading.Event()

    def get(self, now: float) -> tuple[object, str]:
        with self._lock:
            # a clock that stepped back (now before the last read) counts as due, or the answer would stay put until it caught up
            start = (self._at is None or now < self._at or now - self._at >= self.every) and not self._busy.is_set()
            if start:
                self._busy.set()
        if start:
            if self.background:
                threading.Thread(target=self._run, args=(now,), name="lunete-board-read", daemon=True).start()
            else:
                self._run(now)
        with self._lock:
            return self._value, self._error

    def wait(self, timeout: float) -> None:
        """For tests: until the read in flight is done."""
        end = time.monotonic() + timeout
        while self._busy.is_set() and time.monotonic() < end:
            time.sleep(0.01)

    def _run(self, now: float) -> None:
        try:
            value, error = self._read(), ""
        except Exception as e:  # noqa: BLE001 - one failed read keeps the last answer and says why
            value, error = None, f"{type(e).__name__}: {e}"[:200]
        with self._lock:
            if not error:
                self._value = value
            self._error, self._at = error, now
            self._busy.clear()


# GitHub Actions, as the workspace branch's Runs tab reads it: `gh run list` in the folder, read only, no prompt.
GH_FIELDS = "databaseId,workflowName,displayTitle,status,conclusion,headBranch,event,createdAt,updatedAt,url"
GH_LIMIT = 5  # runs per repo
GH_EVERY_S = 120.0  # one gh call per folder per two minutes
GH_TIMEOUT_S = 10.0
GH_ENV = {"GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1", "GH_SPINNER_DISABLED": "1", "NO_COLOR": "1"}
MAIN_BRANCHES = ("main", "master")
CI_FAILED = {"failure", "timed_out", "startup_failure"}
CI_SLOW = {"cancelled", "action_required"}
CI_RUNNING = {"in_progress", "queued", "requested", "pending", "waiting"}
PLAN_EVERY_S = 60.0  # the account-wide window read parses every project's transcripts: about 0.4 s warm, 12 s cold


def real_gh(exe: str, folder: Path) -> tuple[int, str, str]:
    """`gh run list` in `folder`: (return code, stdout, stderr). Only this read-only command is ever run."""
    # gh starts git in the folder: it gets no GIT_ variable from outside and finds git where Lunete itself does.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_") and k.upper() != "PATH"}
    r = subprocess.run([exe, "run", "list", "--json", GH_FIELDS, "--limit", str(GH_LIMIT)], cwd=folder,  # noqa: S603
                       capture_output=True, text=True, timeout=GH_TIMEOUT_S, check=False, stdin=subprocess.DEVNULL,
                       env={**env, "PATH": SYSTEM_PATH, **GH_ENV})
    return r.returncode, r.stdout, r.stderr


def _money(v: float) -> str:
    return f"${v:,.2f}"


class Outside:
    """The Outside services lane. Every source is injected; the two slow ones (the Claude plan's windows and `gh`) are
    read through Later, so a reading never waits for them."""

    def __init__(self, *, metrics: Callable[[], Path | None] = lambda: None, budget: Callable[[], dict] = dict,
                 accounts: Callable[[], dict] = dict, windows: Callable[[], dict | None] = lambda: None,
                 stalls: Callable[[], list] = list, repos: Callable[[], list] = list,
                 gh: Callable[[], str | None] = lambda: which("gh"), run_gh: Callable = real_gh, background: bool = True):
        self._metrics, self._budget, self._accounts, self._stalls = metrics, budget, accounts, stalls
        self._repos, self._gh, self._run_gh, self._background = repos, gh, run_gh, background
        self._plan = Later(windows, PLAN_EVERY_S, background=background)
        self._ci: dict[str, Later] = {}
        self._plan_ok: float | None = None

    def rows(self, now: float) -> list[dict]:
        return [*self._providers(now), *self._claude(now), *self._ci_rows(now)]

    # -- model providers

    def _hour(self, now: float) -> dict[str, dict]:
        """Per outside provider: calls and errors in the last hour, its last 3 statuses, and its last good call."""
        db = self._metrics()
        if db is None or not db.is_file():
            return {}
        try:
            con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
            try:
                if "provider" not in {r[1] for r in con.execute("PRAGMA table_info(calls)")}:
                    return {}  # Trioditis before 0.3 kept no provider
                out: dict[str, dict] = {}
                for name, n, errors in con.execute(
                        "SELECT provider, COUNT(*), SUM(CASE WHEN status>=400 THEN 1 ELSE 0 END) FROM calls "
                        "WHERE ts>=? AND local=0 AND provider IS NOT NULL GROUP BY provider", (now - HOUR,)):
                    last = [r[0] for r in con.execute("SELECT status FROM calls WHERE provider=? AND local=0 AND ts>=? "
                                                      "ORDER BY ts DESC LIMIT ?", (name, now - HOUR, DOWN_AFTER))]
                    out[str(name)] = {"calls": int(n), "errors": int(errors or 0), "last": last}
                for name, ok in con.execute("SELECT provider, MAX(ts) FROM calls WHERE local=0 AND status<400 AND "
                                            "provider IS NOT NULL GROUP BY provider"):
                    out.setdefault(str(name), {"calls": 0, "errors": 0, "last": []})["ok"] = ok
            finally:
                con.close()
        except sqlite3.Error:
            return {}
        return out

    def _providers(self, now: float) -> list[dict]:
        hour = self._hour(now)
        b = _dict(self._budget())
        spent = _dict(b.get("providers"))
        acct = _dict(_dict(self._accounts()).get("providers"))
        limits = [x for x in (b.get("limits") if isinstance(b.get("limits"), list) else []) if isinstance(x, dict)]
        rows = []
        for name in sorted(n for n in set(hour) | set(spent) if hour.get(n, {}).get("calls") or n in spent):
            h, sp = hour.get(name, {"calls": 0, "errors": 0, "last": []}), _dict(spent.get(name))
            caps = _dict(sp.get("caps"))
            today, month = _num(sp.get("today"), 0.0), _num(sp.get("month"), 0.0)
            daily, monthly = _num(caps.get("daily_usd")), _num(caps.get("monthly_usd"))
            state, reason = "ok", ""
            used_up = next((x for x in limits if x.get("provider") == name and x.get("remaining") == 0
                            and _num(x.get("reset_at")) is not None and now < x["reset_at"] < now + YEAR_S), None)
            if not h["calls"]:
                state, reason = "nodata", "no calls in the last hour"
            elif len(h["last"]) == DOWN_AFTER and all(s >= 400 for s in h["last"]):
                state, reason = "down", f"its last {DOWN_AFTER} calls failed"
            elif h["last"] and h["last"][0] >= 400:
                state, reason = "slow", f"its last call failed ({h['last'][0]})"
            elif used_up:
                state, reason = "slow", f"its {used_up.get('name') or 'rate'} limit is used up; it resets in {_waited(used_up['reset_at'] - now)}"
            elif daily is not None and today >= daily:
                state, reason = "slow", f"spent {_money(today)} today, its daily cap is {_money(daily)}"
            elif monthly is not None and month >= monthly:
                state, reason = "slow", f"spent {_money(month)} this month, its monthly cap is {_money(monthly)}"
            numbers = [_number("calls, last hour", h["calls"]), _number("errors, last hour", h["errors"]),
                       _number("spent today", round(today, 2), "USD"), _number("spent this month", round(month, 2), "USD")]
            left = _num(_dict(acct.get(name)).get("remaining"))
            if left is not None:
                numbers.append(_number("credit left", round(left, 2), "USD"))
            shown = _clean(name)[:60] or "unnamed"
            rows.append({"id": "provider:" + shown, "name": shown, "state": state, "word": WORDS[state], "reason": reason,
                         "role": f"The model provider {shown}, as Trioditis calls it: errors are calls that came back 400 or higher.",
                         "last_ok": h.get("ok"), "never": "no call has worked yet", "numbers": numbers})
        return rows

    # -- the Claude plan

    def _claude(self, now: float) -> list[dict]:
        w, _ = self._plan.get(now)
        if not isinstance(w, dict) or not w.get("available"):
            return []
        session, week = _dict(w.get("session")), _dict(w.get("week"))
        resets = _num(session.get("resets_at"))
        numbers = [_number("turns, 5-h window", int(_num(session.get("turns"), 0)) if session.get("active") else 0)]
        if session.get("active") and resets is not None:
            numbers.append(_number("resets in", max(0, round((resets - now) / 60)), "min"))
        numbers.append(_number("turns, this week", int(_num(week.get("turns"), 0)) if week.get("active") else 0))
        # turns in a window that opened after a stop show the plan works again: a session left stopped isn't the plan's state
        opened = _num(session.get("started_at")) if session.get("active") else None
        stalls = [x for x in self._stalls() or [] if isinstance(x, dict) and (opened is None or _num(x.get("at"), opened) >= opened)]
        limited = [x for x in stalls if x.get("kind") == "usage_limit_reached"]
        cut_off = [x for x in stalls if x.get("kind") == "connection_failed"]
        if limited:
            n = len(limited)
            stops_at = next((x["resets"] for x in limited if isinstance(x.get("resets"), str) and x["resets"]), None)
            state = "down"
            reason = f"a usage limit stopped {'a session' if n == 1 else f'{n} sessions'} here" + (f"; it resets {stops_at[:60]}" if stops_at else "")
        elif cut_off:
            state, reason = "slow", "a session here couldn't reach the API"
        elif session.get("active") or week.get("active"):
            state, reason = "ok", ""
        else:
            state, reason = "nodata", "no Claude Code turns this week"
        if state == "ok":
            self._plan_ok = now
        return [{"id": "claude-plan", "name": "Claude plan", "state": state, "word": WORDS[state], "reason": reason,
                 "role": "Your Claude plan's 5-hour and weekly windows, counted from Claude Code's transcripts on this computer "
                         "(other apps and computers share the windows but leave no transcripts here). A stop shows for the "
                         "sessions of the folder Lunete watches.",
                 "last_ok": self._plan_ok, "numbers": numbers}]

    # -- GitHub Actions

    def _ci_rows(self, now: float) -> list[dict]:
        want = self._repos() or []
        listed: dict[str, str] = {}  # one folder written two ways (a slash at the end, ~) is one repo: its first spelling
        for w in want:
            if isinstance(w, str) and w.strip():
                listed.setdefault(str(Path(os.path.expanduser(w.strip()))), w.strip())
        wheres, folders = list(listed)[:10], list(listed.values())[:10]
        for gone in [k for k in self._ci if k not in folders]:
            del self._ci[gone]
        exe = self._gh() if folders else None
        rows = []
        for folder, where, (rid, name) in zip(folders, wheres, self._ci_names(wheres), strict=True):
            if not exe:
                got, err = {"note": "the GitHub CLI gh isn't installed"}, ""
            else:
                later = self._ci.get(folder)
                if later is None:
                    later = self._ci[folder] = Later(lambda f=folder: self._ci_read(exe, f), GH_EVERY_S, background=self._background)
                got, err = later.get(now)
            rows.append({**self._ci_row(rid, name, folder, got, err), "series": "ci:" + where})
        return rows

    @staticmethod
    def _ci_names(wheres: list[str]) -> list[tuple[str, str]]:
        """(row id, name) for each folder. A folder name nobody else has is both. Folders that share one are told apart
        by their parents (client/app, work/app), and their ids carry a mark of the whole path."""
        def tail(where: str, n: int) -> str:
            p = Path(where)
            return _clean("/".join([x for x in p.parts if x != p.anchor][-n:])) or _clean(where) or "folder"

        out = []
        for i, where in enumerate(wheres):
            others = wheres[:i] + wheres[i + 1:]
            plain = tail(where, 1)[:60]
            if all(tail(o, 1)[:60] != plain for o in others):
                out.append(("ci:" + plain, plain))
                continue
            deep = len(Path(where).parts)
            name = next((t for t in (tail(where, n) for n in range(1, deep + 1))
                         if all(tail(o, t.count("/") + 1) != t for o in others)), tail(where, deep))
            mark = hashlib.sha256(where.encode("utf-8", "surrogatepass")).hexdigest()[:8]
            out.append((f"ci:{plain}~{mark}", name[:60]))
        return out

    def _ci_read(self, exe: str, folder: str) -> dict:
        path = Path(folder).expanduser()
        if not path.is_absolute():
            return {"note": "this isn't an absolute path"}
        if not path.is_dir():
            return {"note": "this folder doesn't exist"}
        try:
            code, out, err = self._run_gh(exe, path)
        except subprocess.TimeoutExpired:
            return {"note": f"gh run list didn't answer within {GH_TIMEOUT_S:g} s"}
        except OSError as e:
            return {"note": f"gh couldn't start ({type(e).__name__})"}
        if code != 0:
            if code == 4 or "auth login" in (err or "") or "not logged in" in (err or "").lower():
                return {"note": "gh isn't logged in: run gh auth login"}
            first = next((ln for ln in (err or "").splitlines() if ln.strip()), "")
            return {"note": f"gh run list ended with code {code}" + (f": {redact(first, 120)}" if first else "")}
        try:
            items = json.loads(out)
        except ValueError:
            items = None
        if not isinstance(items, list):
            return {"note": "gh run list printed something that isn't a JSON list"}
        # only the text fields the row reads, and only as text: a run with a number where its conclusion should be is
        # still a run, and its word is just unknown
        keep = ("workflowName", "status", "conclusion", "headBranch", "event", "createdAt", "updatedAt")
        return {"runs": [{k: x[k] for k in keep if isinstance(x.get(k), str)} for x in items[:GH_LIMIT] if isinstance(x, dict)]}

    def _ci_row(self, rid: str, name: str, folder: str, got, err: str) -> dict:
        row = {"id": rid, "name": f"{name} CI", "state": "nodata", "word": WORDS["nodata"], "last_ok": None,
               "role": f"GitHub Actions for {redact(folder, 200)}, read with gh run list every 2 minutes (runs.remote_repos).",
               "never": "no passing run on main among the last 5", "numbers": [], "reason": ""}
        if not isinstance(got, dict):
            row["reason"] = redact(err, 160) if err else "reading GitHub Actions…"
            return row
        if "note" in got:
            row["reason"] = got["note"]
            return row
        runs = got["runs"]
        word = lambda x: x.get("conclusion") if x.get("status") == "completed" else x.get("status")  # noqa: E731
        # a pull request from a fork names the fork's branch, which is often main too: it says nothing about this main
        main = [x for x in runs if x.get("headBranch") in MAIN_BRANCHES and x.get("status") == "completed"
                and not x.get("event", "").startswith("pull_request")]
        failed = sum(1 for x in runs if word(x) in CI_FAILED)
        running = sum(1 for x in runs if word(x) in CI_RUNNING)
        numbers = [_number("failed, last 5 runs", failed), _number("running now", running)]
        newest = main[0] if main else None
        # one push starts every workflow: each one's newest run counts, and the worst of them is the row's state
        latest: dict[str, dict] = {}
        for x in main:
            latest.setdefault(x.get("workflowName", ""), x)
        bad = next((x for words in (CI_FAILED, CI_SLOW) for x in latest.values() if x.get("conclusion") in words), None)
        if newest:
            start, end = _epoch(newest.get("createdAt")), _epoch(newest.get("updatedAt"))
            if start is not None and end is not None and end >= start:
                numbers.append(_number("last run on main took", round((end - start) / 60), "min"))
        passed = next((x for x in main if x.get("conclusion") == "success"
                       and (bad is None or x.get("workflowName") == bad.get("workflowName"))), None)
        row["last_ok"] = _epoch(passed.get("updatedAt")) if passed else None
        workflow = redact(bad.get("workflowName") or "", 60) if bad else ""
        if newest is None:
            state, reason = "nodata", "no finished run on main among the last 5"
        elif bad and bad["conclusion"] in CI_FAILED:
            state, reason = "down", "the last run on main failed" + (f" ({workflow})" if workflow else "")
        elif bad:
            state, reason = "slow", f"the last run on main was {bad['conclusion'].replace('_', ' ')}" + (f" ({workflow})" if workflow else "")
        else:
            state, reason = "ok", ""
        row.update(state=state, word=WORDS[state], reason=reason, numbers=numbers)
        return row


TEAM_EVERY_S = 30.0  # teammates' files change at most this often (team.TICK_S)
TEAM_OFF = ("Your teammates' computers show here once the team view is on (Settings → Team). Each one shares only how "
            "many rows on its Dashboard are down or slow.")
TEAM_NOBODY = "No teammate heard from in the last half hour. A teammate's computer shows here while their Lunete is on."


class TeamLane:
    """The Team lane. `members` is team.Team.members (it takes `now`); the folder may be a slow synced drive, so it is
    read in the background every TEAM_EVERY_S and the lane shows the last answer."""

    def __init__(self, members: Callable[[float], dict], *, clock: Callable[[], float] = time.time,
                 every: float = TEAM_EVERY_S, background: bool = True):
        self._clock = clock
        self._later = Later(lambda: members(self._clock()), every, background=background)
        self._last_ok: dict[str, float] = {}

    def read(self, now: float) -> tuple[list[dict], str]:
        """(rows worst first, what the lane says when there are none)."""
        got, err = self._later.get(now)
        if err:
            return [], f"Couldn't read the team folder ({redact(err, 160)}). Settings → Team shows where it should be."
        if not isinstance(got, dict):
            return [], "Reading the team folder…"
        if not got.get("configured"):
            return [], TEAM_OFF
        rows = [self._row(m, now) for m in got["members"]]
        rows.sort(key=lambda r: (_WORST.index(r["state"]), r["name"].lower()))
        return rows, TEAM_NOBODY

    def _row(self, m: dict, now: float) -> dict:
        rid, b, who = "team:" + m["member"], m.get("board"), _clean(m["name"]) or "a teammate"
        numbers = [_number("down", b["down"]), _number("slow", b["slow"])] if b else []
        numbers.append(_number("last heard", round(max(0.0, now - m["updated"]) / 60), "min ago"))
        if b:
            numbers.append(_number("rows on their board", b["rows"]))
        state = b["worst"] if b else "nodata"
        if state == "ok":
            self._last_ok[rid] = max(self._last_ok.get(rid, 0.0), m["updated"])
        if not b:
            reason = "their Lunete doesn't share its Dashboard"
        elif state == "down":
            reason = f"{b['down']} of {b['rows']} rows down" + (f", {b['slow']} slow" if b["slow"] else "")
        elif state == "slow":
            reason = f"{b['slow']} of {b['rows']} rows slow"
        elif state == "nodata":
            reason = "nothing on their board has answered yet"
        else:
            reason = ""
        return {"id": rid, "name": who, "state": state, "word": WORDS[state], "reason": reason,
                "role": f"{who}'s computer, through the team folder: how many rows on their Dashboard are down or "
                        "slow. Nothing else of theirs is shown here.",
                "last_ok": self._last_ok.get(rid),
                "never": "not OK in their files since this Lunete started" if b else "an older Lunete, or one that has just started",
                "numbers": numbers, "open": None}


class Board:
    """Samples the machine every INTERVAL_S and keeps an hour of each number. Everything outside is injected."""

    def __init__(self, nodes: Nodes, metrics: Callable[[], Path | None] = lambda: None, *,
                 clock: Callable[[], float] = time.time, interval: float = INTERVAL_S, cores: int | None = None,
                 tools: AgentTools | None = None, outside: Outside | None = None, team: TeamLane | None = None):
        self.nodes = nodes
        self.team = team  # None: no team file to read (tests, or a Lunete started without one)
        self.outside = outside  # None: no watched folder, so no Claude transcripts or Settings to read them with
        self.tools = tools  # None: Claude Code's transcripts aren't read here (switched off, or no watched folder)
        self._metrics, self._clock, self.interval = metrics, clock, interval
        self._cores = cores or os.cpu_count() or 1  # CPU is shown as a share of the whole machine, never over 100 %
        self._lock = threading.Lock()
        self._sampling = threading.RLock()  # one sample at a time: readers that arrive together share it
        self._rings: dict[tuple, Ring] = {}  # (row, whose figure, label, unit, which of that name) -> its hour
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
        with self._sampling:
            return self._sample()

    def _sample(self) -> dict:
        t0 = time.perf_counter()
        st = self.nodes.state(force=True)
        took_ms = (time.perf_counter() - t0) * 1000
        now = self._clock()
        calls = self._trioditis_calls(now)
        team_rows, team_empty = self.team.read(now) if self.team else ([], TEAM_OFF)  # outside the lock: Team has its own
        with self._lock:
            rows = [self._row(n, now, took_ms, calls) for n in st["nodes"] if not n["outside"]]
            rows.sort(key=lambda r: r["id"] == "lunete")  # the page you are reading goes last
            tool_rows, tool_err = self._lane("tools", self.tools.rows if self.tools else None, "Agents' tools", now)
            outside_rows, outside_err = self._lane("outside", self.outside.rows if self.outside else None, "Outside services", now)
            team_rows = [self._trended("team/" + r["id"], {**r, "more": r["numbers"][SHOWN:], "numbers": r["numbers"][:SHOWN]}, now)
                         for r in team_rows]
            self._last = {"read_at": now, "interval": self.interval, "window": POINTS * self.interval,
                          "note": st.get("systemd_note", ""),
                          "lanes": [{"id": "computer", "title": "On this computer", "rows": rows,
                                     "empty": "No programs found yet: Lunete looks for Trioditis, Ninshubur, Euboulia and Ollama."},
                                    {"id": "tools", "title": "Agents' tools", "rows": tool_rows, "empty": tool_err or (
                                        "No tool calls in the last hour. Claude Code's tools and each MCP server get a row "
                                        "once an agent here uses them." if self.tools else
                                        "Lunete reads agents' tool calls while it watches a folder (lunete watch) with "
                                        "Claude Code on in Settings → Watching → Sources.")},
                                    {"id": "outside", "title": "Outside services", "rows": outside_rows, "empty": outside_err or (
                                        "Nothing outside yet. Model providers show once Trioditis has sent them a call, the Claude "
                                        "plan once Claude Code has run here, and GitHub Actions for the repo folders listed in "
                                        "runs.remote_repos." if self.outside else
                                        "Lunete reads outside services while it watches a folder (lunete watch).")},
                                    {"id": "team", "title": "Team", "rows": team_rows, "empty": team_empty}]}
            self._at, self.error = now, ""
            return self._last

    def state(self) -> dict:
        out, fresh = self._fresh()
        if not fresh:
            with self._sampling:  # twelve tabs asking at once take one sample between them, not twelve
                out, fresh = self._fresh()
                if not fresh:
                    out = self.sample()
        with self._lock:  # age: the page asks again just after the next sample is due
            return {**out, "age": round(max(0.0, self._clock() - self._at), 1), "error": self.error}

    def _fresh(self) -> tuple[dict | None, bool]:
        with self._lock:
            return self._last, self._last is not None and 0 <= self._clock() - self._at < self.interval

    def summary(self) -> dict | None:
        """This computer's count for its team file: the worst state and how many rows are down, slow and in all, over
        every lane but Team (a teammate's trouble isn't counted again as yours). None before the first sample or when
        the last one is three beats old, so a stopped sampler never passes on an old count."""
        with self._lock:
            last, at = self._last, self._at
        if last is None or self._clock() - at > 3 * self.interval:
            return None
        states = [r["state"] for lane in last["lanes"] if lane["id"] != "team" for r in lane["rows"]]
        return {"worst": next((w for w in _WORST if w in states), "nodata"), "down": states.count("down"),
                "slow": states.count("slow"), "rows": len(states)}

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

    def _lane(self, lane: str, rows: Callable[[float], list[dict]] | None, title: str, now: float) -> tuple[list[dict], str]:
        """One lane's rows with their trends. A source that raises costs its own lane, not the whole Dashboard: the lane
        says so and the others stay readable."""
        if rows is None:
            return [], ""
        try:
            # `series`: whose trend line it is, when the id alone doesn't say (a repo's id depends on the others listed)
            return [self._trended(f"{lane}/" + r.pop("series", r["id"]), {**r, "open": None, "more": r["numbers"][SHOWN:],
                                                         "numbers": r["numbers"][:SHOWN]}, now) for r in rows(now)], ""
        except Exception as e:  # noqa: BLE001 - see above
            return [], f"Couldn't read {title} ({type(e).__name__}: {redact(str(e), 120)}). Lunete tries again on the next beat."

    def _trended(self, key: str, row: dict, now: float) -> dict:
        """Adds this sample of each of the row's numbers to its hour, and the hour of the first one as the row's trend."""
        if "last_ok" in row:  # a time, never in the future (a clock that stepped back, a wrong stamp) and never text
            last = _num(row["last_ok"])
            row["last_ok"] = None if last is None else min(last, now)
        numbers = row["numbers"] + row["more"]
        rings: list[Ring] = []
        seen: Counter[tuple] = Counter()
        for x in numbers:
            # a tool may name a figure "memory" as Lunete does, or two of its own alike: each has a line of its own
            series = (key, x.pop("own", False), x["label"], x["unit"])
            rings.append(self._rings.setdefault((*series, seen[series]), Ring()))
            rings[-1].add(now, x["value"])
            seen[series] += 1
        first = numbers[0] if numbers else None
        row["trend"] = first and {"label": first["label"], "unit": first["unit"], "points": rings[0].points()}
        return row

    def _numbers(self, node: dict, now: float, took_ms: float, calls: tuple[int, int] | None) -> list[dict]:
        out = []
        if node["id"] == "lunete":
            out.append(_number("read time", round(took_ms), "ms"))
        if node["id"] == "trioditis" and calls is not None:
            out += [_number("requests, last hour", calls[0]), _number("errors, last hour", calls[1])]
        out += [{**_number(x["label"], x["n"], x.get("unit", "")), "own": True} for x in node["numbers"] if "n" in x]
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
