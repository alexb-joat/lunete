# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Alerts from the cost layer: caps nearly or fully reached, rate limits exhausted.

Polled every CHECK_EVERY_S from the same read-only sources the Details view
uses (usage.budget). Each condition alerts once: the fingerprint includes the
day or month, so a cap that resets alerts again next period, and the cap, so a
changed cap alerts when it is reached too. What was raised is kept in memory:
after a restart it is raised once more.
"""

from __future__ import annotations

import time
from pathlib import Path

from . import usage as u

CHECK_EVERY_S = 60
WARN_AT = 0.75


class CostWatcher:
    """`home` is Lunete's own folder; Trioditis's folder is looked up on each poll (usage.trioditis_home)."""

    def __init__(self, home: Path, alerter, every_s: float = CHECK_EVERY_S):
        self.home, self.alerter, self.every = home, alerter, every_s
        self._next = 0.0
        self._raised: set[str] = set()
        self._where = "~/.trioditis"

    def poll(self) -> list[dict]:
        if time.monotonic() < self._next or not self.alerter.enabled("cost"):
            return []
        self._next = time.monotonic() + self.every
        folder = u.trioditis_home(self.home)
        self._where = u.shown_path(folder)  # what the messages name: where the files really are
        b = u.budget(folder)
        problem = b.get("problem")
        if not problem:
            self._raised = {f for f in self._raised if not f.startswith("held-")}  # broken again later: say so again
        else:
            name = problem.split(" ", 1)[0]
            self._once("high", f"Cloud calls are held: {name} can't be used",
                       f"{Path(self._where, name)}{problem[len(name):]}. Trioditis skips cloud calls until the file is corrected.",
                       fingerprint=f"held-{problem}")
        if not b.get("available"):
            return []
        day = time.strftime("%Y-%m-%d")
        month = day[:7]
        self._cap("Daily cap", b.get("today", 0.0), b["caps"].get("daily_usd"), "day", day)
        self._cap("Monthly cap", b.get("month", 0.0), b["caps"].get("monthly_usd"), "month", month)
        for name, p in (b.get("providers") or {}).items():
            caps = p.get("caps") or {}
            self._cap(f"{name}: daily cap", p.get("today", 0.0), caps.get("daily_usd"), "day", day, name)
            self._cap(f"{name}: monthly cap", p.get("month", 0.0), caps.get("monthly_usd"), "month", month, name)
        n = int(b.get("unpriced_today") or 0)
        if n and getattr(self, "_unpriced_day", None) != day:
            self._unpriced_day = day
            self.alerter.raise_("info", "cost", f"{n} cloud call{'s' if n != 1 else ''} today without a price",
                                f"Those models aren't in {Path(self._where, 'prices.json')}, so they count as $0 toward the caps (unless "
                                "assume_unpriced_usd is set in budget.json). Add their prices to see real spend.",
                                fingerprint=f"unpriced-{day}", expected=True)
        for lim in b.get("limits") or []:
            if lim.get("remaining") == 0 and lim.get("reset_at") and lim["reset_at"] > time.time():
                self._once("medium", f"{lim['provider']}: {str(lim['name']).replace('_', ' ')} limit used up",
                                    f"The provider reported 0 left; it refills at {time.strftime('%H:%M:%S', time.localtime(lim['reset_at']))}. "
                                    "Requests until then get 429s and fall through to the next model.",
                                    fingerprint=f"ratelimit-{lim['provider']}-{lim['name']}-{int(lim['reset_at'])}")
        return []

    def _once(self, severity: str, title: str, detail: str, fingerprint: str, data: dict | None = None) -> None:
        """Raise each fingerprint once while Lunete runs. The Alerter alone folds only five minutes of repeats, and a
        reached cap is still reached at every poll after that."""
        if fingerprint not in self._raised:
            self._raised.add(fingerprint)
            self.alerter.raise_(severity, "cost", title, detail, fingerprint=fingerprint, data=data)

    def _cap(self, label: str, spent: float, cap, period: str, stamp: str, provider: str | None = None) -> None:
        if not cap or cap <= 0:
            return
        share = spent / cap
        if share >= 1:
            self._once("high", f"{label} reached ({u_money(spent)} of {u_money(cap)})",
                                (f"Cloud calls through {provider} are skipped until the {period} ends; " if provider
                                 else f"Cloud calls are skipped until the {period} ends; ")
                                + f"local models answer instead. Raise the cap in {Path(self._where, 'budget.json')} if that's not what you want.",
                                fingerprint=f"cap-{label}-{stamp}-full-{cap}", data={"spent": spent, "cap": cap, "provider": provider})
        elif share >= WARN_AT:
            self._once("medium", f"{label}: {int(share * 100)}% used ({u_money(spent)} of {u_money(cap)})",
                                f"At 100% cloud calls{' through ' + provider if provider else ''} stop for the rest of the {period} "
                                "and local models take over.",
                                fingerprint=f"cap-{label}-{stamp}-warn-{cap}", data={"spent": spent, "cap": cap, "provider": provider})


def u_money(v: float) -> str:
    return f"${v:.4f}" if 0 < v < 0.01 else f"${v:.2f}"
