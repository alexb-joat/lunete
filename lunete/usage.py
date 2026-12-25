# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Cost and usage, for the Details view. All read-only, metadata only.

Trioditis's files are in its own folder, found by trioditis_home(): ~/.trioditis
(or $TRIODITIS_HOME) since Trioditis 0.9.1, Lunete's ~/.lunete before that.

- budget(): today's and this month's cloud spend against the caps, per provider
  and (Trioditis 0.4+) per calling tool, from Trioditis's metrics.db (opened
  read-only) and budget.json.
- hardware(): Trioditis's local-model report, hardware.json.
- claude_usage(): per Claude Code session for this project: turns, tokens
  in / cached / out, the biggest context of any one turn, models, and how
  many shell commands the AI ran. Never prompt or response text.
- ClaudeUsage.windows(): usage in the same rolling windows Claude Code's own
  plan meter uses (a 5-hour window that starts with your first message and a
  7-day one), estimated from the transcripts. Anthropic doesn't publish how
  the caps are counted, so this is usage, not a percentage of the cap.
- accounts(): what each provider reports about your account, written by
  Trioditis to accounts.json (see trioditis/accounts.py).
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

DEFAULT_CAPS = {"daily_usd": 1.0, "monthly_usd": 15.0}  # Trioditis's defaults (trioditis_metrics/guard.py)

#: The files of Trioditis's that Lunete reads. Trioditis owns them; Lunete only opens them.
TRIODITIS_FILES = ("metrics.db", "budget.json", "prices.json", "hardware.json", "accounts.json")


def trioditis_home(lunete_home: Path) -> Path:
    """The folder that holds Trioditis's files, found the way Trioditis 0.9.1 finds it
    (trioditis_metrics/home.py), without creating anything:

    1. $TRIODITIS_HOME, if set;
    2. else ~/.trioditis, if it exists;
    3. else `lunete_home` (Lunete's own folder), if it holds any of TRIODITIS_FILES: the shared
       layout from before Trioditis 0.9.1, kept by an install that hasn't run `trioditis migrate`;
    4. else ~/.trioditis, where a fresh Trioditis 0.9.1 or later writes them.

    $HLIDSKJALV_HOME is not read here: in Lunete it names Lunete's own folder, which
    `lunete_home` already is. A missing file is still each reader's "not available"."""
    given = os.environ.get("TRIODITIS_HOME")
    if given:
        return Path(given)
    own = Path.home() / ".trioditis"
    if own.exists():
        return own
    if any(os.path.lexists(lunete_home / name) for name in TRIODITIS_FILES):
        return lunete_home
    return own


def shown_path(path: Path) -> str:
    """`path` the way a person types it: ~/... under the home folder, else unchanged."""
    home, name = str(Path.home()), str(path)
    return "~" + name[len(home):] if name == home or name.startswith(home + os.sep) else name


def _start_of_day(now: float) -> float:
    t = time.localtime(now)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def _start_of_month(now: float) -> float:
    t = time.localtime(now)
    return time.mktime((t.tm_year, t.tm_mon, 1, 0, 0, 0, 0, 0, -1))


def _epoch(ts: str) -> float | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _family(model: str) -> str:
    m = model.lower()
    for name in ("fable", "mythos", "opus", "sonnet", "haiku"):
        if name in m:
            return name
    return "other"


CAP_KEYS = ("daily_usd", "monthly_usd")


def _read_object(path: Path) -> tuple[dict | None, str | None]:
    """A JSON file people edit by hand, read the way Trioditis reads it (trioditis_metrics/home.py): (its object,
    None), (None, None) when there is no such file, or (None, why) when Trioditis can't use it."""
    try:
        text = path.read_text(encoding="utf-8-sig")  # Windows PowerShell writes a byte order mark
    except FileNotFoundError:
        return None, None
    except UnicodeDecodeError:
        return None, "it isn't UTF-8 text"
    except OSError as e:
        return None, e.strerror or type(e).__name__
    if not text.strip():
        return None, "it is empty"
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        return None, f"line {e.lineno}, column {e.colno}: {e.msg}"
    except ValueError:  # a number of thousands of digits
        return None, "it holds a number too long to read"
    except RecursionError:
        return None, "it is nested too deep"
    return (data, None) if isinstance(data, dict) else (None, "it must be one {...} object")


def _budget_mistake(data: dict) -> str | None:
    """Why Trioditis refuses a budget.json that parses (trioditis_metrics/guard.py, BudgetCaps.load), or None."""
    providers = data.get("providers")
    if providers is not None and not isinstance(providers, dict):
        return "providers is not a {...} object"
    parts = [("", data, CAP_KEYS, False), ("", data, ("assume_unpriced_usd", "assume_output_tokens"), True)]
    for name, caps in (providers or {}).items():
        if not isinstance(caps, dict):
            return f"providers.{name} is not a {{...}} object"
        parts.append((f"providers.{name}.", caps, CAP_KEYS, False))
    for where, part, keys, amount in parts:
        for k in keys:
            v = part.get(k)
            if v is None:
                continue
            # A cap may be negative or endless; an amount that is multiplied may be neither. v != v: NaN.
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or (amount and not 0 <= v < math.inf):
                shown = json.dumps(v, ensure_ascii=False)
                shown = shown if len(shown) <= 40 else shown[:37] + "..."
                return f"{where}{k} is {shown}, not {'an amount' if amount else 'a number'}"
    return None


def _caps(d: dict) -> dict:
    """The caps in one part of budget.json, which people edit by hand. None for NaN, Infinity or a number too big to
    be a float: Trioditis never holds a call against those, so they mean no cap."""
    out = {}
    for k in CAP_KEYS:
        v = d.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            try:
                out[k] = float(v) if math.isfinite(v) else (0.0 if v == -math.inf else None)  # -Infinity stops every call
            except OverflowError:  # an int of 400 digits
                out[k] = None
    return out


def budget(home: Path, now: float | None = None) -> dict:
    now = now or time.time()
    caps = dict(DEFAULT_CAPS)
    caps_per: dict = {}
    data, why = _read_object(home / "budget.json")
    why = why or (_budget_mistake(data) if data is not None else None)
    problem, assume = None, 0.0  # assume: what Trioditis counts for a cloud call that had no price
    if why:  # Trioditis holds every cloud call: no call passes, whatever caps the file meant
        problem, data, caps = f"budget.json can't be used ({why})", None, dict.fromkeys(CAP_KEYS, 0.0)
    if data is not None:
        caps.update(_caps(data))
        try:
            assume = float(data.get("assume_unpriced_usd") or 0)
        except OverflowError:  # an int of 400 digits
            pass
        for name, c in (data.get("providers") or {}).items():
            caps_per[str(name)] = {k: v for k, v in _caps(c).items() if v is not None}
    _, why = _read_object(home / "prices.json")
    if why:  # Trioditis looks at its price list first: with no prices, no spend can be counted
        problem = f"prices.json can't be used ({why})"
    db = home / "metrics.db"
    out = {"available": db.exists(), "caps": caps, "caps_file": (home / "budget.json").exists()}
    if problem:
        out["problem"] = problem
    if not db.exists():
        return out
    try:
        # Quoted: a "#" or "?" in a folder's name would end the path there, open another file and lose mode=ro.
        con = sqlite3.connect(f"file:{quote(os.fsencode(db), safe='/:' + os.sep)}?mode=ro", uri=True, timeout=2)
        try:
            def q(sql, *args):
                return con.execute(sql, args).fetchone()
            day, month = _start_of_day(now), _start_of_month(now)
            cols = {r[1] for r in con.execute("PRAGMA table_info(calls)")}
            # What each call weighs against a cap, as in trioditis_metrics/guard.py: its cost, plus the assumed one if
            # Trioditis marked it unpriced. An older database has no mark; the calls without a cost that answered then.
            unpriced = "unpriced=1" if "unpriced" in cols else "cost IS NULL AND status<400"
            spent = f"(COALESCE(cost,0) + CASE WHEN {unpriced} THEN {assume!r} ELSE 0 END)" if assume else "cost"
            out.update(
                today=float(q(f"SELECT COALESCE(SUM({spent}),0) FROM calls WHERE ts>=? AND local=0", day)[0]),  # noqa: S608 (constants and a float)
                month=float(q(f"SELECT COALESCE(SUM({spent}),0) FROM calls WHERE ts>=? AND local=0", month)[0]),  # noqa: S608 (constants and a float)
                calls_today=q("SELECT COUNT(*), COALESCE(SUM(local),0) FROM calls WHERE ts>=?", day),
                unpriced_today=int(q("SELECT COUNT(*) FROM calls WHERE ts>=? AND local=0 AND cost IS NULL AND status<400", day)[0]),
                unpriced_models=[r[0] for r in con.execute(
                    "SELECT DISTINCT model FROM calls WHERE ts>=? AND local=0 AND cost IS NULL AND status<400", (month,))][:20],
            )
            total, local = out.pop("calls_today")
            out["calls_today"] = {"total": int(total), "local": int(local or 0)}
            providers: dict = {}
            if "provider" in cols:  # Trioditis 0.3+
                for name, t, m_, n in con.execute(
                        f"SELECT provider, COALESCE(SUM(CASE WHEN ts>=? THEN {spent} END),0), COALESCE(SUM({spent}),0), COUNT(*) "  # noqa: S608 (constants and a float)
                        "FROM calls WHERE ts>=? AND local=0 AND provider IS NOT NULL GROUP BY provider", (day, month)):
                    providers[name] = {"today": float(t), "month": float(m_), "calls_month": int(n), "caps": caps_per.get(name, {})}
            for name, c in caps_per.items():
                providers.setdefault(name, {"today": 0.0, "month": 0.0, "calls_month": 0, "caps": c})
            out["providers"] = providers
            if "client" in cols:  # Trioditis 0.4+: the program that sent each call
                out["by_client"] = [
                    {"client": name, "today": float(t), "month": float(m_), "calls_today": int(nt), "calls_month": int(n)}
                    for name, t, m_, nt, n in con.execute(
                        f"SELECT client, COALESCE(SUM(CASE WHEN ts>=? AND local=0 THEN {spent} END),0), "  # noqa: S608 (constants and a float)
                        f"COALESCE(SUM(CASE WHEN local=0 THEN {spent} END),0), SUM(CASE WHEN ts>=? THEN 1 ELSE 0 END), COUNT(*) "
                        "FROM calls WHERE ts>=? AND client IS NOT NULL GROUP BY client "
                        "ORDER BY 3 DESC, 5 DESC, client LIMIT 12", (day, day, month))]
            try:
                out["limits"] = [dict(zip(("provider", "name", "limit", "remaining", "reset_at", "seen"), r, strict=True))
                                 for r in con.execute("SELECT provider, name, lim, remaining, reset_at, seen FROM provider_limits")]
            except sqlite3.Error:
                out["limits"] = []
        finally:
            con.close()
    except sqlite3.Error as e:
        out.update(available=False, error=str(e)[:200])
    return out


def accounts(home: Path) -> dict:
    try:
        data = json.loads((home / "accounts.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"available": False, "providers": {}}
    if not isinstance(data, dict) or not isinstance(data.get("providers"), dict):
        return {"available": False, "providers": {}}
    return {"available": True, "generated_at": data.get("generated_at"), "providers": data["providers"]}


def hardware(home: Path) -> dict:
    try:
        data = json.loads((home / "hardware.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"available": False}
    if not isinstance(data, dict):
        return {"available": False}
    return {"available": True, **data}


def _count(usage, key: str) -> int:
    """A token count from a transcript line's usage; 0 when it isn't a plain count."""
    n = usage.get(key) if isinstance(usage, dict) else None
    return n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else 0


class ClaudeUsage:
    """Per-session token use from Claude Code's transcripts, re-parsed only when a file changes."""

    def __init__(self, watcher_dir: Path, all_projects: bool = False, worktrees=None):
        self.dir = watcher_dir
        # Plan windows are per account, not per project: for them, read every project's transcripts.
        self.scope = watcher_dir.parent if all_projects else watcher_dir
        # Per project only: a callable giving {worktree name: its transcript folder} for the project's
        # worktrees on disk (ClaudeCodeWatcher.worktrees). Account-wide, every folder is read already.
        self.worktrees = None if all_projects else worktrees
        self._cache: dict[Path, tuple[tuple[int, int], dict]] = {}

    def _parse(self, p: Path) -> dict:
        s = {"turns": 0, "in": 0, "cached": 0, "out": 0, "peak": 0, "models": Counter(), "commands": 0,
             "first": None, "last": None, "turn_list": []}
        seen: dict[str, dict] = {}  # message id -> its counts, model and time
        tools = set()
        with p.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"assistant"' not in line:
                    continue
                try:
                    r = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(r, dict) or r.get("type") != "assistant":
                    continue
                msg = r.get("message")
                if not isinstance(msg, dict):
                    continue
                for b in msg["content"] if isinstance(msg.get("content"), list) else ():
                    if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Bash" and str(b.get("id")) not in tools:
                        tools.add(str(b.get("id")))
                        s["commands"] += 1
                mid, model = msg.get("id"), msg.get("model")
                if not isinstance(mid, str) or not mid or not isinstance(model, str) or model.startswith("<"):
                    continue
                counts = [_count(msg.get("usage"), k) for k in (
                    "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")]
                if mid in seen:  # one answer over several lines: where their counts differ, the highest is the whole
                    seen[mid]["counts"] = [max(pair) for pair in zip(seen[mid]["counts"], counts, strict=True)]
                    continue
                seen[mid] = {"counts": counts, "model": model[:60], "ts": r.get("timestamp")}
        for mid, m in seen.items():
            (tin, written, cached, tout), ts = m["counts"], m["ts"]
            s["turns"] += 1
            s["in"] += tin + written + cached
            s["cached"] += cached
            s["out"] += tout
            s["peak"] = max(s["peak"], tin + written + cached)
            s["models"][m["model"]] += 1
            if isinstance(ts, str):
                s["first"] = s["first"] or ts
                s["last"] = ts
                epoch = _epoch(ts)
                if epoch:
                    s["turn_list"].append((epoch, m["model"], tin + written + cached, cached, tout, mid))
        return s

    def _folders(self) -> list[tuple[Path, str | None]]:
        """Each transcript folder in scope, with its worktree name (None: the project itself)."""
        found = [(self.scope, None)]
        if self.worktrees is not None:
            found += [(d, name) for name, d in self.worktrees().items()]
        return [(d, name) for d, name in found if d.is_dir()]

    def _parts(self) -> list[tuple[Path, dict]]:
        """(file, parsed) for every transcript, parsing only files that changed."""
        return [(p, part) for p, part, _ in self._sources()]

    def _sources(self) -> list[tuple[Path, dict, str | None]]:
        """(file, parsed, worktree) for every transcript, parsing only files that changed."""
        out = []
        pats = ("*.jsonl", "*/subagents/*.jsonl") if self.scope == self.dir else ("*/*.jsonl", "*/*/subagents/*.jsonl")
        for p, worktree in ((q, name) for d, name in self._folders() for pat in pats for q in d.glob(pat)):
            try:
                st = p.stat()
            except OSError:
                continue
            key = (st.st_mtime_ns, st.st_size)
            hit = self._cache.get(p)
            if not hit or hit[0] != key:
                try:
                    hit = (key, self._parse(p))
                except OSError:
                    continue
                self._cache[p] = hit
            out.append((p, hit[1], worktree))
        return out

    def windows(self, now: float | None = None, session_h: float = 5.0, week_d: float = 7.0,
                week_anchor: float | None = None) -> dict:
        """Usage in Claude Code's plan windows. Each window starts with the first turn after the
        previous one ended (what "Resets in …" counts down to) and ends session_h / week_d later.
        `week_anchor`: a known reset time for the weekly window (from the official panel); the
        window is then anchored to it instead of derived from the transcripts."""
        now = now if now is not None else time.time()
        # A resumed or forked session's transcript holds copies of earlier lines: one answer, one message id, counted once.
        by_id: dict[str, tuple] = {}
        for t in sorted(t for _, part in self._parts() for t in part["turn_list"]):
            by_id.setdefault(t[5], t)
        turns = [t for t in by_id.values() if t[0] <= now]  # a stamp from a clock that ran ahead would open a window out there
        out = {"available": self.scope.is_dir(), "now": now, "scope": "all projects" if self.scope != self.dir else "this project",
               "week_anchored": week_anchor is not None}
        for key, length in (("session", session_h * 3600), ("week", week_d * 86400)):
            start = None
            if key == "week" and week_anchor is not None:
                end = week_anchor
                while end <= now:  # roll the known reset forward week by week
                    end += length
                while end - length > now:  # and back, from a reset typed more than a week ahead
                    end -= length
                start = end - length
            else:
                for t in turns:
                    if start is None or t[0] >= start + length:
                        start = t[0]
            active = start is not None and now < start + length
            inside = [t for t in turns if start is not None and start <= t[0] < start + length] if active else []
            fam: Counter = Counter()
            for _, model, tin, _cached, tout, _id in inside:
                fam[_family(model)] += tin + tout
            out[key] = {"active": active, "started_at": start if active else None,
                        "resets_at": start + length if active else None, "length_s": length,
                        "turns": len(inside), "in": sum(t[2] for t in inside), "cached": sum(t[3] for t in inside),
                        "out": sum(t[4] for t in inside), "by_family": dict(fam.most_common())}
        return out

    def report(self) -> dict:
        if not self._folders():
            return {"available": False, "sessions": []}
        sessions: dict[tuple[str | None, str], dict] = {}
        for p, part, worktree in self._sources():
            sub = p.parent.name == "subagents"
            sid = (p.parent.parent.name if sub else p.stem)[:80]
            s = sessions.get((worktree, sid))
            if s is None:
                s = sessions[(worktree, sid)] = {"id": sid, "turns": 0, "in": 0, "cached": 0, "out": 0, "peak": 0, "models": Counter(),
                                                 "commands": 0, "subagent_turns": 0, "first": None, "last": None}
                if worktree:
                    s["worktree"] = worktree[:60]
            for k in ("turns", "in", "cached", "out", "commands"):
                s[k] += part[k]
            s["peak"] = max(s["peak"], part["peak"])
            s["models"].update(part["models"])
            if sub:
                s["subagent_turns"] += part["turns"]
            for k, pick in (("first", min), ("last", max)):
                vals = [v for v in (s[k], part[k]) if v]
                s[k] = pick(vals) if vals else None
        out = []
        for s in sessions.values():
            if not s["turns"]:
                continue
            s["models"] = dict(s["models"].most_common(5))
            out.append(s)
        out.sort(key=lambda s: s["last"] or "", reverse=True)
        return {"available": True, "sessions": out[:200],
                "windows": (getattr(self, "plan", None) or ClaudeUsage(self.dir, all_projects=True)).windows(
                    week_anchor=getattr(self, "week_anchor", None))}
