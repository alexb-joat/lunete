# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Alerts from the cost layer: caps nearly or fully reached, rate limits exhausted.

Polled every CHECK_EVERY_S from the same read-only sources the Details view
uses (usage.budget). Each condition alerts once: per day or month, so a cap
that resets alerts again next period, and again after its cap is changed or a
broken file was repaired. What was raised is kept in cost-alerts.json in
Lunete's folder, so a restart repeats nothing.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from . import usage as u
from .auth import write_private

CHECK_EVERY_S = 60
RETRY_S = 10  # sooner, after a check that couldn't read the spend
WARN_AT = 0.75
REFILL_GRACE_S = 300  # a limit that refills in under a minute can do so between two checks and be used up at each


class CostWatcher:
    """`home` is Lunete's own folder; Trioditis's folder is looked up on each poll (usage.trioditis_home)."""

    def __init__(self, home: Path, alerter, every_s: float = CHECK_EVERY_S):
        self.home, self.alerter, self.every = home, alerter, every_s
        self._next = 0.0
        self._error: str | None = None  # why spend couldn't be read; raised until it can, so the page shows the source as stalled
        self._file = home / "cost-alerts.json"
        try:
            state = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            state = None
        # Keys name a condition; the values say what was last raised for it. Lost or damaged, each is raised once more.
        self._state: dict = state if isinstance(state, dict) else {}
        self._saved = json.dumps(self._state, sort_keys=True)
        self._where = "~/.trioditis"

    def poll(self) -> list[dict]:
        if not self.alerter.enabled("cost"):
            return []
        if time.monotonic() < self._next:
            if self._error:
                raise RuntimeError(self._error)
            return []
        self._next = time.monotonic() + self.every
        folder = u.trioditis_home(self.home)
        self._where = u.shown_path(folder)  # what the messages name: where the files really are
        now = time.time()  # one moment for the sums and for the day they belong to, or midnight falls between them
        b = u.budget(folder, now)
        problem = b.get("problem")
        held = self._slot(f"held|{folder}")
        if problem != held.get("problem"):
            if not problem:  # repaired: the same mistake made again is news
                held.update(problem=None, n=_next(held))
            else:
                name = problem.split(" ", 1)[0]
                # n keeps the Alerter from folding this into the alert before the repair.
                if self._raise("high", f"Cloud calls are held: {name} can't be used",
                               f"{Path(self._where, name)}{problem[len(name):]}. Trioditis skips cloud calls until the file is corrected.",
                               f"held-{problem}-{held.get('n', 0)}"):
                    held["problem"] = problem
        if b.get("available"):
            self._spend(folder, b, now)
        self._save()
        self._error = f"metrics.db can't be read: {b['error']}" if b.get("error") else None
        if self._error:
            self._next = time.monotonic() + min(self.every, RETRY_S)
            raise RuntimeError(self._error)
        return []

    def _spend(self, folder: Path, b: dict, now: float) -> None:
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        month = day[:7]
        # With budget.json broken the caps are unknown: that is no change of cap, so what was raised stays.
        if not str(b.get("problem")).startswith("budget.json"):
            self._cap(folder, "Daily cap", b.get("today", 0.0), b["caps"].get("daily_usd"), "day", day)
            self._cap(folder, "Monthly cap", b.get("month", 0.0), b["caps"].get("monthly_usd"), "month", month)
            for name, p in (b.get("providers") or {}).items():
                caps = p.get("caps") or {}
                self._cap(folder, f"{name}: daily cap", p.get("today", 0.0), caps.get("daily_usd"), "day", day, name)
                self._cap(folder, f"{name}: monthly cap", p.get("month", 0.0), caps.get("monthly_usd"), "month", month, name)
        n = int(b.get("unpriced_today") or 0)
        unpriced = self._slot(f"unpriced|{folder}")
        if n and unpriced.get("day") != day and self._raise(
                "info", f"{n} cloud call{'s' if n != 1 else ''} today without a price",
                f"Those models aren't in {Path(self._where, 'prices.json')}, so they count as $0 toward the caps (unless "
                "assume_unpriced_usd is set in budget.json). Add their prices to see real spend.",
                f"unpriced-{day}", expected=True):
            unpriced["day"] = day
        limits = self._slot(f"limits|{folder}")  # fingerprint -> when it refills
        for fp in [fp for fp, until in limits.items() if not isinstance(until, (int, float)) or until + REFILL_GRACE_S <= now]:
            del limits[fp]
        for lim in b.get("limits") or []:
            # The refill time is not part of the name: many providers send "in 59.8 s", which moves with every call.
            fp = f"ratelimit-{lim['provider']}-{lim['name']}"
            if lim.get("remaining"):  # some is back: used up again is news
                limits.pop(fp, None)
            if lim.get("remaining") == 0 and lim.get("reset_at") and lim["reset_at"] > now:
                # Past its refill time a note still counts for a limit that refills quickly; a long one used up again is news.
                told = fp in limits and (limits[fp] > now or lim["reset_at"] - now <= REFILL_GRACE_S)
                if told or self._raise(
                        "medium", f"{lim['provider']}: {str(lim['name']).replace('_', ' ')} limit used up",
                        f"The provider reported 0 left; it refills at {time.strftime('%H:%M:%S', time.localtime(lim['reset_at']))}. "
                        "Requests until then get 429s and fall through to the next model.", fp):
                    limits[fp] = lim["reset_at"]

    def _slot(self, key: str) -> dict:
        slot = self._state.get(key)
        if not isinstance(slot, dict):
            slot = self._state[key] = {}
        return slot

    def _raise(self, severity: str, title: str, detail: str, fingerprint: str, **more) -> bool:
        """True once the alert is out: only then is it remembered, so one that was folded or failed is tried again."""
        return self.alerter.raise_(severity, "cost", title, detail, fingerprint=fingerprint, **more) is not None

    def _save(self) -> None:
        now = json.dumps(self._state, sort_keys=True)
        if now != self._saved:
            try:
                write_private(self._file, now)
                self._saved = now
            except OSError:
                pass  # still remembered while Lunete runs

    def _cap(self, folder: Path, label: str, spent: float, cap, period: str, stamp: str, provider: str | None = None) -> None:
        slot = self._slot(f"cap|{folder}|{label}")
        if "cap" not in slot or slot["cap"] != cap or slot.get("stamp") != stamp:
            # A new period or a changed cap: nothing is raised for it yet. n tells the Alerter this is not a repeat.
            slot.update(cap=cap, stamp=stamp, n=_next(slot), full=False, warn=False)
        if not cap or cap <= 0:
            return
        share = spent / cap
        data = {"spent": spent, "cap": cap, "provider": provider}
        if share >= 1:
            if not slot.get("full") and self._raise(
                    "high", f"{label} reached ({u_money(spent)} of {u_money(cap)})",
                    (f"Cloud calls through {provider} are skipped until the {period} ends; " if provider
                     else f"Cloud calls are skipped until the {period} ends; ")
                    + f"local models answer instead. Raise the cap in {Path(self._where, 'budget.json')} if that's not what you want.",
                    f"cap-{label}-{stamp}-full-{slot.get('n')}", data=data):
                slot["full"] = True
        elif share >= WARN_AT and not slot.get("warn") and self._raise(
                "medium", f"{label}: {int(share * 100)}% used ({u_money(spent)} of {u_money(cap)})",
                f"At 100% cloud calls{' through ' + provider if provider else ''} stop for the rest of the {period} "
                "and local models take over.", f"cap-{label}-{stamp}-warn-{slot.get('n')}", data=data):
            slot["warn"] = True


def _next(slot: dict) -> int:
    n = slot.get("n")
    return n + 1 if isinstance(n, int) else 1


def u_money(v: float) -> str:
    return f"${v:.4f}" if 0 < v < 0.01 else f"${v:.2f}"
