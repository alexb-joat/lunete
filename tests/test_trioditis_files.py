# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""What Lunete reads from Trioditis, pinned file by file.

Trioditis is a separate program that sits in front of AI models. Lunete never calls it; it only
reads the files Trioditis writes. Each test below builds one made-up file in the shape Trioditis
writes today, reads it through Lunete's own reader, and checks the event or number that comes out.
Each reader also gets the missing-file case: the documented empty answer, and no error.

The shapes were copied from Trioditis's writers at its commit 97d7439 (25 Nov 2026):

  decisions.jsonl   trioditis/app.py, DecisionLog.write (the record is built in `log()`)
  security.jsonl    trioditis/app.py, SecurityLog.write (keys: ts, method, path, client, reason)
  metrics.db        trioditis_metrics/db.py, SCHEMA and MIGRATIONS (table calls, provider_limits)
  accounts.json     trioditis/app.py, refresh_accounts ({"providers": {...}, "generated_at": t})
  hardware.json     trioditis/app.py, publish_hardware (the report of trioditis/hardware.py
                    build_report, plus "generated_at")

If Trioditis changes one of these formats, the shape in this file is what to update, and it shows
what Lunete has to keep reading.
"""

import json
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete.alerts import Alerter, TrioditisSecurityWatcher
from lunete.sources import TrioditisWatcher
from lunete.usage import TRIODITIS_FILES, accounts, budget, hardware, shown_path, trioditis_home

TRIODITIS_COMMIT = "97d7439"
REPO = Path(__file__).resolve().parent.parent


def scratch(test: unittest.TestCase) -> Path:
    d = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, d, ignore_errors=True)
    return d


def decision(**over) -> dict:
    """One decisions.jsonl line the way Trioditis builds it (trioditis/app.py `log()`)."""
    rec = {
        "ts": "2026-11-25T09:30:00+0100",
        "route": "code",
        "model": "big-cloud",
        "status": 200,
        "failed_attempts": [],
        "latency_ms": 840,
        "reasons": ["keywords matched route code (score 3)"],
        "sensitive": [],
        "prompt_fp": "0123456789abcdef",
        "prompt_chars": 4210,
        "session_fp": "fedcba9876543210",
        "client": "ninshubur",
        "local": False,
        "usage": {"prompt_tokens": 1000, "completion_tokens": 100},
    }
    rec.update(over)
    return rec


class DecisionLogTest(unittest.TestCase):
    """decisions.jsonl -> `ai_call` events (lunete/sources.py TrioditisWatcher)."""

    def setUp(self):
        self.log = scratch(self) / "decisions.jsonl"
        self.log.write_text("", encoding="utf-8")  # Tail reads only what is added after it opened the file

    def append(self, *recs):
        with self.log.open("a", encoding="utf-8") as f:
            for r in recs:
                f.write((r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)) + "\n")

    def test_a_cloud_call_becomes_an_event_with_its_price(self):
        w = TrioditisWatcher(self.log, {"big-cloud": {"input": 3, "output": 15}})
        self.append(decision())
        (ev,) = w.poll()
        self.assertEqual(ev["type"], "ai_call")
        self.assertEqual((ev["route"], ev["model"], ev["local"], ev["status"]), ("code", "big-cloud", False, 200))
        self.assertEqual((ev["tokens_in"], ev["tokens_out"], ev["latency_ms"]), (1000, 100, 840))
        self.assertEqual(ev["cost"], 0.0045)  # 1000 * 3 + 100 * 15, per million tokens
        self.assertEqual(ev["client"], "ninshubur")
        self.assertEqual(ev["reasons"], ["keywords matched route code (score 3)"])  # trioditis/router.py:572
        self.assertEqual((ev["fallbacks"], ev["attempts"], ev["error"]), (0, [], None))

    def test_a_local_call_costs_nothing_and_keeps_what_was_sensitive(self):
        w = TrioditisWatcher(self.log, {})
        self.append(decision(route="private", model="local-coder", local=True, sensitive=["email", "iban"],
                             usage={"prompt_tokens": 50, "completion_tokens": 5}))
        (ev,) = w.poll()
        self.assertEqual((ev["local"], ev["cost"]), (True, 0.0))
        self.assertEqual(ev["sensitive"], ["email", "iban"])  # the kinds, never the text

    def test_a_call_no_model_answered_shows_why_and_what_was_tried(self):
        w = TrioditisWatcher(self.log, {})
        self.append(decision(model=None, status=429, local=None, usage=None, error="rate_limited",
                             failed_attempts=[{"model": "big-cloud", "status": 429, "error": "rate limited", "retry_after": 20},
                                              {"model": "small-cloud", "reason": "over the daily cap"}]))
        (ev,) = w.poll()
        self.assertEqual((ev["model"], ev["status"], ev["error"]), ("none", 429, "rate_limited"))
        self.assertEqual(ev["fallbacks"], 2)
        self.assertEqual(ev["attempts"], [{"model": "big-cloud", "error": "rate limited", "status": 429, "retry_after": 20},
                                          {"model": "small-cloud", "reason": "over the daily cap"}])
        self.assertEqual((ev["tokens_in"], ev["tokens_out"], ev["cost"]), (None, None, None))

    def test_a_refusal_and_a_broken_stream_keep_their_reason(self):
        # Trioditis after 0.9.2: the router's own refusal (no model asked) and an answer that broke off halfway.
        w = TrioditisWatcher(self.log, {})
        self.append(decision(route=None, model=None, status=413, local=None, usage=None, error="refused",
                             reasons=["request too large: 2,000,000 characters, the limit is 1,000,000"]))
        self.append(decision(model="big-cloud", status=502, local=False, error="stream_broken", cancelled=False))
        refused, broken = w.poll()
        self.assertEqual((refused["route"], refused["model"], refused["status"], refused["error"]), ("?", "none", 413, "refused"))
        self.assertEqual(refused["reasons"], ["request too large: 2,000,000 characters, the limit is 1,000,000"])
        self.assertEqual((broken["model"], broken["status"], broken["error"]), ("big-cloud", 502, "stream_broken"))

    def test_no_prompt_text_reaches_the_event(self):
        # Trioditis writes the prompt only when its log_prompts option is on (rec["prompt"]). Lunete drops it.
        w = TrioditisWatcher(self.log, {})
        self.append(decision(prompt="please rewrite my cover letter for ACME", session_fp="abc", prompt_fp="def"))
        (ev,) = w.poll()
        self.assertNotIn("cover letter", json.dumps(ev))
        self.assertNotIn("prompt", ev)
        self.assertNotIn("session_fp", ev)

    def test_lines_that_are_not_records_are_skipped_and_the_rest_still_read(self):
        w = TrioditisWatcher(self.log, {})
        self.append("not json", "[1, 2]", "", decision(route="quick"))
        self.assertEqual([e["route"] for e in w.poll()], ["quick"])

    def test_a_missing_file_gives_no_events_and_no_error(self):
        gone = self.log.with_name("not-there.jsonl")
        self.assertEqual(TrioditisWatcher(gone, {}).poll(), [])
        self.assertEqual(TrioditisWatcher(None, {}).poll(), [])  # no log set at all

    def test_a_log_that_appears_later_is_read_from_its_start(self):
        gone = self.log.with_name("later.jsonl")
        w = TrioditisWatcher(gone, {})
        self.assertEqual(w.poll(), [])
        gone.write_text(json.dumps(decision(route="quick")) + "\n", encoding="utf-8")
        self.assertEqual([e["route"] for e in w.poll()], ["quick"])


class SecurityLogTest(unittest.TestCase):
    """security.jsonl -> `refused_access` alerts (lunete/alerts.py TrioditisSecurityWatcher)."""

    def setUp(self):
        self.dir = scratch(self)
        self.got = []
        self.alerter = Alerter(self.got.append, None, self.dir / "alerts.jsonl")
        self.log = self.dir / "security.jsonl"
        self.log.write_text("", encoding="utf-8")

    def refusal(self, **over) -> dict:
        """One security.jsonl line the way Trioditis's SecurityLog.write builds it."""
        rec = {"ts": "2026-11-25T09:30:00+0100", "method": "POST", "path": "/v1/chat/completions",
               "client": "192.168.1.5", "reason": "invalid or missing API key"}
        rec.update(over)
        return rec

    def append(self, *recs):
        with self.log.open("a", encoding="utf-8") as f:
            for r in recs:
                f.write((r if isinstance(r, str) else json.dumps(r)) + "\n")

    def test_a_refusal_from_another_machine_is_a_high_alert_with_what_was_asked(self):
        w = TrioditisSecurityWatcher(self.log, self.alerter)
        self.append(self.refusal())
        w.poll()
        (a,) = self.got
        self.assertEqual((a["type"], a["source"], a["severity"]), ("alert", "refused_access", "high"))
        self.assertEqual(a["title"], "Trioditis refused a request (invalid or missing API key)")
        self.assertEqual(a["detail"], "POST /v1/chat/completions from 192.168.1.5")
        self.assertEqual(a["data"], {"client": "192.168.1.5"})

    def test_a_refusal_from_this_computer_is_only_medium(self):
        w = TrioditisSecurityWatcher(self.log, self.alerter)
        self.append(self.refusal(client="127.0.0.1", reason="foreign host 'evil.example'"),
                    self.refusal(client="172.17.0.4", reason="content type 'text/plain'"))
        w.poll()
        self.assertEqual([a["severity"] for a in self.got], ["medium", "medium"])
        self.assertEqual(self.got[0]["title"], "Trioditis refused a request (foreign host 'evil.example')")

    def test_a_record_with_missing_keys_still_raises_one_alert(self):
        w = TrioditisSecurityWatcher(self.log, self.alerter)
        self.append({"ts": "2026-11-25T09:30:00+0100", "client": None}, "not json", "[]")
        w.poll()
        (a,) = self.got
        self.assertEqual(a["title"], "Trioditis refused a request (refused)")
        self.assertEqual(a["severity"], "high")  # an unknown client is not trusted as local

    def test_a_missing_file_gives_no_alerts_and_no_error(self):
        gone = self.dir / "not-there.jsonl"
        for path in (gone, None):
            self.assertEqual(TrioditisSecurityWatcher(path, self.alerter).poll(), [])
        self.assertEqual(self.got, [])

    def test_lunete_looks_for_security_jsonl_beside_the_decision_log(self):
        # Trioditis: Path(decisions_path).with_name("security.jsonl"). Lunete must look in the same folder.
        src = (REPO / "lunete" / "__main__.py").read_text(encoding="utf-8")
        self.assertIn('sb_path.parent / "security.jsonl"', src,
                      "Trioditis writes security.jsonl next to decisions.jsonl; Lunete's wiring in __main__.py changed")


# trioditis_metrics/db.py SCHEMA (calls, provider_limits) plus MIGRATIONS, as a database that has them all.
METRICS_SCHEMA = """
CREATE TABLE calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, route TEXT NOT NULL, model TEXT NOT NULL,
    local INTEGER NOT NULL, status INTEGER, latency_ms INTEGER, tokens_in INTEGER, tokens_out INTEGER,
    cost REAL, fallbacks INTEGER NOT NULL DEFAULT 0, sensitive TEXT NOT NULL DEFAULT '[]',
    provider TEXT, unpriced INTEGER NOT NULL DEFAULT 0,
    session_fp TEXT, client TEXT, finish_reason TEXT, error TEXT, prompt_fp TEXT, cached_tokens INTEGER
);
CREATE TABLE provider_limits (
    provider TEXT NOT NULL, name TEXT NOT NULL, lim INTEGER, remaining INTEGER, reset_at REAL,
    seen REAL NOT NULL, PRIMARY KEY (provider, name)
);
CREATE TABLE plan_usage (id TEXT PRIMARY KEY, at REAL NOT NULL, source TEXT NOT NULL, model TEXT NOT NULL);
"""


class MetricsDbTest(unittest.TestCase):
    """metrics.db -> spend, calls by tool and provider limits (lunete/usage.py budget)."""

    def setUp(self):
        self.home = scratch(self)
        self.now = time.time()

    def make_db(self, calls=(), limits=()):
        con = sqlite3.connect(self.home / "metrics.db")
        try:
            con.executescript(METRICS_SCHEMA)
            con.executemany(
                "INSERT INTO calls (ts, route, model, local, status, cost, provider, unpriced, client, error) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", calls)
            con.executemany("INSERT INTO provider_limits VALUES (?, ?, ?, ?, ?, ?)", limits)
            con.commit()
        finally:
            con.close()

    def test_the_current_schema_gives_spend_by_provider_and_by_tool(self):
        n = self.now
        self.make_db(
            calls=[
                (n, "code", "big-cloud", 0, 200, 0.30, "cloudco", 0, "ninshubur", None),
                (n, "code", "big-cloud", 0, 200, 0.20, "cloudco", 0, "ninshubur", None),
                (n, "quick", "tiny-cloud", 0, 200, None, "cloudco", 1, "ai-sdk", None),        # cloud, no price known
                (n, "private", "local-coder", 1, 200, 0.0, None, 0, "ai-sdk", None),           # local
                (n, "code", "big-cloud", 0, 429, None, "cloudco", 0, "ai-sdk", "rate_limited"),  # nobody answered
                (n - 40 * 86400, "code", "big-cloud", 0, 200, 9.0, "cloudco", 0, "ninshubur", None),  # last season
            ],
            limits=[("cloudco", "requests", 1000, 998, n + 3600, n)])
        (self.home / "budget.json").write_text(json.dumps({"daily_usd": 2, "providers": {"cloudco": {"daily_usd": 1}}}),
                                               encoding="utf-8")
        b = budget(self.home, n)
        self.assertTrue(b["available"])
        self.assertEqual((round(b["today"], 2), round(b["month"], 2)), (0.5, 0.5))
        self.assertEqual(b["caps"], {"daily_usd": 2.0, "monthly_usd": 15.0})
        self.assertEqual(b["calls_today"], {"total": 5, "local": 1})
        self.assertEqual((b["unpriced_today"], b["unpriced_models"]), (1, ["tiny-cloud"]))  # the 429 is not "unpriced"
        cloudco = b["providers"]["cloudco"]
        self.assertEqual((round(cloudco["today"], 2), round(cloudco["month"], 2), cloudco["caps"]), (0.5, 0.5, {"daily_usd": 1.0}))
        self.assertEqual([(r["client"], r["calls_today"]) for r in b["by_client"]], [("ninshubur", 2), ("ai-sdk", 3)])
        self.assertEqual(round(b["by_client"][0]["today"], 2), 0.5)
        self.assertEqual(b["limits"], [{"provider": "cloudco", "name": "requests", "limit": 1000,
                                        "remaining": 998, "reset_at": n + 3600, "seen": n}])

    def test_reading_never_changes_the_file(self):
        self.make_db(calls=[(self.now, "code", "big-cloud", 0, 200, 0.1, "cloudco", 0, "ninshubur", None)])
        before = (self.home / "metrics.db").read_bytes()
        budget(self.home, self.now)
        self.assertEqual((self.home / "metrics.db").read_bytes(), before)

    def test_an_empty_database_reads_as_zero_not_as_missing(self):
        self.make_db()
        b = budget(self.home, self.now)
        self.assertTrue(b["available"])
        self.assertEqual((b["today"], b["month"], b["calls_today"]), (0.0, 0.0, {"total": 0, "local": 0}))
        self.assertEqual((b["providers"], b["by_client"], b["limits"]), ({}, [], []))

    def test_a_missing_database_says_not_available_and_gives_the_caps(self):
        b = budget(self.home, self.now)
        self.assertEqual(b, {"available": False, "caps": {"daily_usd": 1.0, "monthly_usd": 15.0}, "caps_file": False})

    def test_a_file_that_is_not_a_database_says_not_available_and_says_why(self):
        (self.home / "metrics.db").write_text("this is not sqlite", encoding="utf-8")
        b = budget(self.home, self.now)
        self.assertFalse(b["available"])
        self.assertIn("error", b)


class AccountsFileTest(unittest.TestCase):
    """accounts.json -> what each provider reports about the account (lunete/usage.py accounts)."""

    def setUp(self):
        self.home = scratch(self)

    def test_the_file_trioditis_writes_is_read_as_it_is(self):
        # Per provider, trioditis/accounts.py documents: kind, label, used, limit, remaining, currency, period,
        # resets_at, source, checked_at; or {"error": ...} when the provider could not be asked.
        providers = {
            "cloudco": {"kind": "credits", "label": "Credits", "used": 3.5, "limit": 10.0, "remaining": 6.5,
                        "currency": "USD", "period": "prepaid", "resets_at": None,
                        "source": "https://api.cloudco.example/credits", "checked_at": 1790000000.0},
            "otherco": {"error": "401 from /api/v1/credits: only a management/admin key can read this"},
        }
        (self.home / "accounts.json").write_text(json.dumps({"providers": providers, "generated_at": 1790000001.5}),
                                                 encoding="utf-8")
        self.assertEqual(accounts(self.home), {"available": True, "generated_at": 1790000001.5, "providers": providers})

    def test_no_file_an_unreadable_file_or_the_wrong_shape_all_read_as_not_available(self):
        empty = {"available": False, "providers": {}}
        self.assertEqual(accounts(self.home), empty)  # nothing written yet
        for text in ("", "{not json", "[]", '"text"', json.dumps({"providers": []}), json.dumps({"generated_at": 1})):
            with self.subTest(text=text):
                (self.home / "accounts.json").write_text(text, encoding="utf-8")
                self.assertEqual(accounts(self.home), empty)

    def test_the_first_file_before_any_provider_answered_is_available_and_empty(self):
        # trioditis/app.py starts with {"providers": {}, "generated_at": 0.0}
        (self.home / "accounts.json").write_text(json.dumps({"providers": {}, "generated_at": 0.0}), encoding="utf-8")
        self.assertEqual(accounts(self.home), {"available": True, "generated_at": 0.0, "providers": {}})


class HardwareFileTest(unittest.TestCase):
    """hardware.json -> the local-model report on the Details view (lunete/usage.py hardware)."""

    # The keys of trioditis/hardware.py build_report, with made-up values, plus the "generated_at" that
    # publish_hardware adds. The Details view (lunete/static/app.js) reads hardware, budget.gb, budget.rule,
    # installed[].name/size_gb/need_gb/fits and suggestions[].route/action/model_tag/reasons.
    REPORT = {
        "hardware": {"os": "Linux", "arch": "x86_64", "cpu": "Sample CPU", "cores": 8, "ram_total": 17179869184,
                     "ram_available": 8589934592, "gpus": [{"name": "Sample GPU", "vram_bytes": 8589934592, "shared": False,
                                                            "vram_gb": 8.0}],
                     "unified_memory": False, "notes": [], "ram_total_gb": 16.0, "ram_available_gb": 8.0},
        "budget": {"bytes": 7516192768, "gb": 7.0, "rule": "VRAM minus a margin", "context": 8192, "shared_memory": False},
        "installed": [{"provider": "ollama", "name": "sample-coder:7b", "size_bytes": 4700000000, "parameter_size": "7B",
                       "quantization": "Q4_K_M", "family": "sample", "capabilities": ["completion"], "size_gb": 4.4,
                       "kinds": ["code"], "need_gb": 5.3, "fits": True}],
        "installed_errors": {},
        "configured_local": [{"model": "local-coder", "tag": "sample-coder:7b", "provider": "ollama", "installed": True,
                              "size_gb": 4.4, "size_source": "installed", "need_gb": 5.3, "fits": True}],
        "suggestions": [{"route": "private", "kind": "chat", "action": "pull", "model_tag": "sample-chat:3b",
                         "reasons": ["fits in 7.0 GB"], "est_savings": None, "yaml": "", "commands": ["ollama pull sample-chat:3b"],
                         "alternative": None}],
        "notes": ["Nothing here was sent anywhere; config.yaml was not changed."],
    }

    def setUp(self):
        self.home = scratch(self)

    def test_the_file_trioditis_writes_is_passed_on_with_available_added(self):
        report = {**self.REPORT, "generated_at": 1790000002.25}
        (self.home / "hardware.json").write_text(json.dumps(report), encoding="utf-8")
        got = hardware(self.home)
        self.assertEqual(got, {"available": True, **report})
        # the keys the Details view dereferences without a guard
        self.assertEqual(got["budget"]["gb"], 7.0)
        self.assertEqual(got["installed"][0]["name"], "sample-coder:7b")
        self.assertEqual(got["suggestions"][0]["action"], "pull")

    def test_no_file_an_unreadable_file_or_a_non_object_all_read_as_not_available(self):
        self.assertEqual(hardware(self.home), {"available": False})  # nothing written yet
        for text in ("", "{not json", "[]", "3"):
            with self.subTest(text=text):
                (self.home / "hardware.json").write_text(text, encoding="utf-8")
                self.assertEqual(hardware(self.home), {"available": False})


def fake_home(test: unittest.TestCase, **env: str) -> Path:
    """A scratch home folder for the rest of the test: HOME (USERPROFILE on Windows) points at it,
    and $TRIODITIS_HOME is unset unless given."""
    home = scratch(test)
    values = {"HOME": str(home), "USERPROFILE": str(home), **env}
    patcher = mock.patch.dict(os.environ, values)
    patcher.start()
    test.addCleanup(patcher.stop)
    if "TRIODITIS_HOME" not in env:
        os.environ.pop("TRIODITIS_HOME", None)
    return home


class TrioditisHomeTest(unittest.TestCase):
    """Where Lunete looks for Trioditis's files (lunete/usage.py trioditis_home), the same order as
    Trioditis 0.9.1's trioditis_metrics/home.py."""

    def setUp(self):
        self.home = fake_home(self)
        self.lunete = self.home / ".lunete"
        self.lunete.mkdir()

    def test_trioditis_home_set_wins_over_everything(self):
        chosen = scratch(self) / "elsewhere"
        (self.home / ".trioditis").mkdir()
        (self.lunete / "metrics.db").write_bytes(b"")
        with mock.patch.dict(os.environ, {"TRIODITIS_HOME": str(chosen)}):
            self.assertEqual(trioditis_home(self.lunete), chosen)

    def test_an_existing_dot_trioditis_wins_over_the_old_shared_folder(self):
        (self.home / ".trioditis").mkdir()
        (self.lunete / "budget.json").write_text("{}", encoding="utf-8")  # an old copy left behind
        self.assertEqual(trioditis_home(self.lunete), self.home / ".trioditis")

    def test_an_install_that_hasnt_migrated_is_read_from_lunetes_folder(self):
        for name in TRIODITIS_FILES:
            with self.subTest(name=name):
                (self.lunete / name).write_text("{}", encoding="utf-8")
                self.assertEqual(trioditis_home(self.lunete), self.lunete)
                (self.lunete / name).unlink()

    def test_lunetes_own_files_alone_dont_count_as_the_old_layout(self):
        for name in ("settings.json", "commands.log", "alerts.jsonl", "owner.key"):
            (self.lunete / name).write_text("", encoding="utf-8")
        (self.lunete / "sessions").mkdir()
        self.assertEqual(trioditis_home(self.lunete), self.home / ".trioditis")

    def test_neither_folder_points_where_a_new_trioditis_writes_and_creates_nothing(self):
        self.assertEqual(trioditis_home(self.lunete), self.home / ".trioditis")
        self.assertFalse((self.home / ".trioditis").exists())
        self.assertEqual(list(self.lunete.iterdir()), [])

    def test_the_path_is_shown_from_the_home_folder(self):
        self.assertEqual(shown_path(self.home / ".trioditis"), str(Path("~") / ".trioditis"))
        self.assertEqual(shown_path(self.home), "~")
        outside = Path(self.home.anchor) / "srv" / "trioditis"
        self.assertEqual(shown_path(outside), str(outside))


class TrioditisOwnFolderTest(unittest.TestCase):
    """Trioditis 0.9.1 and later keep their files in ~/.trioditis. With all five there and none in
    ~/.lunete, every reader still finds them: the three endpoints, `status`, cost alerts and prices."""

    def setUp(self):
        self.home = fake_home(self)
        self.lunete = self.home / ".lunete"
        self.lunete.mkdir()
        tri = self.home / ".trioditis"
        tri.mkdir()
        self.now = time.time()
        con = sqlite3.connect(tri / "metrics.db")
        try:
            con.executescript(METRICS_SCHEMA)
            con.execute("INSERT INTO calls (ts, route, model, local, status, cost, provider, client) "
                        "VALUES (?, 'code', 'big-cloud', 0, 200, 0.9, 'cloudco', 'ninshubur')", (self.now,))
            con.commit()
        finally:
            con.close()
        (tri / "budget.json").write_text(json.dumps({"daily_usd": 1.0, "monthly_usd": 20.0}), encoding="utf-8")
        (tri / "prices.json").write_text(json.dumps({"big-cloud": {"input": 3, "output": 15}}), encoding="utf-8")
        (tri / "hardware.json").write_text(json.dumps({"budget": {"gb": 7.0}, "generated_at": 1790000002.25}), encoding="utf-8")
        (tri / "accounts.json").write_text(json.dumps({"providers": {"cloudco": {"label": "Credits", "used": 3.5, "limit": 10.0}},
                                                       "generated_at": 1790000000.0}), encoding="utf-8")

    def get(self, port: int, path: str) -> dict:
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            c.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
            r = c.getresponse()
            self.assertEqual(r.status, 200, path)
            return json.loads(r.read())
        finally:
            c.close()

    def test_the_budget_accounts_and_hardware_endpoints_read_dot_trioditis(self):
        import socket
        import threading

        from lunete.server import Hub, UsageContext, serve
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        httpd = serve(Hub("demo", [], None, {}), self.lunete, port, usage=UsageContext(self.lunete, None))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        b = self.get(port, "/api/budget")
        self.assertTrue(b["available"] and b["caps_file"])
        self.assertEqual((round(b["today"], 2), b["caps"]), (0.9, {"daily_usd": 1.0, "monthly_usd": 20.0}))
        self.assertEqual(b["by_client"][0]["client"], "ninshubur")
        self.assertEqual(self.get(port, "/api/accounts")["providers"]["cloudco"]["used"], 3.5)
        hw = self.get(port, "/api/hardware")
        self.assertEqual((hw["available"], hw["budget"]), (True, {"gb": 7.0}))
        self.assertFalse(any((self.lunete / name).exists() for name in TRIODITIS_FILES))  # nothing copied or made

    def test_the_price_lookup_reads_dot_trioditis(self):
        from lunete.__main__ import trioditis_prices
        prices = trioditis_prices(self.lunete)
        self.assertEqual(prices, {"big-cloud": {"input": 3, "output": 15}})
        log = scratch(self) / "decisions.jsonl"
        log.write_text("", encoding="utf-8")
        w = TrioditisWatcher(log, prices)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(decision()) + "\n")
        (ev,) = w.poll()
        self.assertAlmostEqual(ev["cost"], 1000 * 3 / 1e6 + 100 * 15 / 1e6)

    def test_status_and_cost_alerts_read_dot_trioditis(self):
        from lunete.__main__ import status_text
        from lunete.cost_alerts import CostWatcher
        with mock.patch("lunete.autostart.status", return_value={"services": []}):
            text = status_text(self.lunete)
        self.assertIn("Trioditis spend", text)
        self.assertIn("cloudco: Credits", text)
        got = []
        CostWatcher(self.lunete, Alerter(got.append), every_s=0).poll()
        self.assertTrue(any(e["title"].startswith("Daily cap: 90%") for e in got), [e["title"] for e in got])

    def test_cost_alerts_name_the_folder_the_files_are_in(self):
        from lunete.cost_alerts import CostWatcher
        (self.home / ".trioditis" / "budget.json").write_text(json.dumps({"daily_usd": 0.5}), encoding="utf-8")
        got = []
        CostWatcher(self.lunete, Alerter(got.append), every_s=0).poll()
        (full,) = [e for e in got if e["title"].startswith("Daily cap reached")]
        self.assertIn(f"Raise the cap in {Path('~', '.trioditis', 'budget.json')} ", full["detail"])
        # an install that hasn't migrated is told about the file it really has
        shutil.rmtree(self.home / ".trioditis")
        (self.lunete / "budget.json").write_text(json.dumps({"daily_usd": 0.5}), encoding="utf-8")
        con = sqlite3.connect(self.lunete / "metrics.db")
        try:
            con.executescript(METRICS_SCHEMA)
            con.execute("INSERT INTO calls (ts, route, model, local, status, cost) VALUES (?, 'code', 'big-cloud', 0, 200, NULL)", (self.now,))
            con.commit()
        finally:
            con.close()
        got.clear()
        CostWatcher(self.lunete, Alerter(got.append), every_s=0).poll()
        (unpriced,) = [e for e in got if "without a price" in e["title"]]
        self.assertIn(f"aren't in {Path('~', '.lunete', 'prices.json')},", unpriced["detail"])


if __name__ == "__main__":
    unittest.main()
