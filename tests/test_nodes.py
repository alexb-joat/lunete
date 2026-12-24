# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Nodes: detection, links, switches. Everything outside the machine is faked: no systemd, no network."""

import json
import unittest
from pathlib import Path

from lunete import nodes
from lunete.nodes import NodeError, Nodes, parse_show, unit_state

ROOT = Path(__file__).resolve().parent.parent

ACTIVE = {"LoadState": "loaded", "ActiveState": "active", "SubState": "running", "UnitFileState": "enabled", "Result": "success"}
TIMER = {"LoadState": "loaded", "ActiveState": "active", "SubState": "waiting", "UnitFileState": "enabled", "Result": "success",
         "NextElapseUSecRealtime": "Fri 2026-11-27 08:07:02 CET", "LastTriggerUSec": "Thu 2026-11-26 08:03:11 CET"}
STOPPED = {"LoadState": "loaded", "ActiveState": "inactive", "SubState": "dead", "UnitFileState": "enabled", "Result": "success"}
FAILED = {"LoadState": "loaded", "ActiveState": "failed", "SubState": "failed", "UnitFileState": "enabled", "Result": "exit-code"}
ABSENT = {"LoadState": "not-found", "ActiveState": "inactive", "SubState": "dead", "UnitFileState": "", "Result": "success"}


class FakeSystem:
    """A stand-in for systemctl: `units` maps a unit name to its `show` properties."""

    def __init__(self, units=None, user_systemd=True):
        self.units = dict(units or {})
        self.user_systemd = user_systemd
        self.calls: list[list[str]] = []

    def __call__(self, args):
        self.calls.append(list(args))
        if args[:1] == ["--user"] and not self.user_systemd:
            return 1, ""
        if args[-2:] == ["-p", "Version"]:
            return 0, "Version=255\n"
        if "show" in args:
            unit = args[args.index("show") + 1]
            props = self.units.get(unit, ABSENT)
            return 0, "".join(f"{k}={v}\n" for k, v in props.items())
        if args[-2] in ("start", "stop"):
            unit = args[-1]
            if unit in self.units:
                self.units[unit] = dict(ACTIVE if args[-2] == "start" else STOPPED)
                return 0, ""
            return 5, ""
        return 1, ""

    def changes(self):
        return [c for c in self.calls if "start" in c or "stop" in c]


class FakeHttp:
    def __init__(self, answers=None):
        self.answers = dict(answers or {})
        self.urls: list[str] = []

    def __call__(self, url, timeout=1.0):
        self.urls.append(url)
        return self.answers.get(url)


def make(units=None, http=None, *, system="Linux", user_systemd=True, ninshubur_url=lambda: None, log=None, clock=None):
    sysctl = FakeSystem(units, user_systemd)
    h = FakeHttp(http)
    kw = {"clock": clock} if clock else {}
    n = Nodes(8788, ninshubur_url, systemctl=sysctl, http_get=h, system=system, log=log, **kw)
    return n, sysctl, h


def by_id(state, node_id):
    return next((n for n in state["nodes"] if n["id"] == node_id), None)


def service(state, node_id, service_id):
    return next(s for s in by_id(state, node_id)["services"] if s["id"] == service_id)


class ParseTests(unittest.TestCase):
    def test_parse_show_reads_key_value_lines(self):
        self.assertEqual(parse_show("ActiveState=active\nSubState=running\nnoise\n"), {"ActiveState": "active", "SubState": "running"})

    def test_active_service_is_on(self):
        self.assertEqual(unit_state(ACTIVE)["state"], "on")

    def test_waiting_timer_is_on_and_has_next_run(self):
        u = unit_state(TIMER)
        self.assertEqual(u["state"], "on")
        self.assertEqual(u["detail"], "waiting for its next run")
        self.assertIsNotNone(u["next"])
        self.assertLess(u["last"], u["next"])

    def test_inactive_is_stopped_and_says_whether_it_starts_at_login(self):
        u = unit_state(STOPPED)
        self.assertEqual(u["state"], "stopped")
        self.assertIn("starts at login", u["detail"])

    def test_failed_needs_a_look(self):
        u = unit_state(FAILED)
        self.assertEqual(u["state"], "attention")
        self.assertIn("exit-code", u["detail"])

    def test_missing_unit_is_none(self):
        self.assertIsNone(unit_state(ABSENT))
        self.assertIsNone(unit_state({}))

    def test_rollup_prefers_a_problem_then_on(self):
        self.assertEqual(nodes.rollup(["on", "attention", "stopped"]), "attention")
        self.assertEqual(nodes.rollup(["stopped", "on"]), "on")
        self.assertEqual(nodes.rollup(["stopped"]), "stopped")
        self.assertEqual(nodes.rollup([]), "unknown")

    def test_clean_url_accepts_only_loopback_http_with_a_port(self):
        self.assertEqual(nodes.clean_url("http://127.0.0.1:8790/"), "http://127.0.0.1:8790/")
        self.assertEqual(nodes.clean_url("http://localhost:9000"), "http://localhost:9000/")
        for bad in ("https://127.0.0.1:8790/", "http://example.com:8790/", "http://127.0.0.1/", "http://u:p@127.0.0.1:8790/",
                    "http://127.0.0.1:8790/?a=1", "javascript:alert(1)", "", None, "http://127.0.0.1:99999/"):
            self.assertIsNone(nodes.clean_url(bad), bad)


class DetectionTests(unittest.TestCase):
    def test_lunete_always_appears_even_with_nothing_else(self):
        n, _, _ = make()
        s = n.state()
        self.assertEqual([x["id"] for x in s["nodes"]], ["lunete"])
        self.assertEqual(s["links"], [])

    def test_a_node_appears_when_its_unit_exists(self):
        n, _, _ = make({"trioditis.service": ACTIVE})
        s = n.state()
        self.assertIsNotNone(by_id(s, "trioditis"))
        self.assertIsNone(by_id(s, "ninshubur"))
        self.assertIsNone(by_id(s, "euboulia"))

    def test_a_stopped_unit_still_counts_as_there(self):
        n, _, _ = make({"ninshubur.service": STOPPED})
        node = by_id(n.state(), "ninshubur")
        self.assertEqual(node["state"], "stopped")

    def test_a_node_appears_by_its_port_only_when_http_returns_data(self):
        n, _, _ = make(http={"http://127.0.0.1:11434/api/tags": (200, b'{"models": []}')})
        self.assertIsNotNone(by_id(n.state(), "ollama"))
        # a reply with no body, or an error status, is not evidence
        for answer in ((200, b""), (500, b"oops"), (404, b"no"), None):
            n, _, _ = make(http={"http://127.0.0.1:11434/api/tags": answer})
            self.assertIsNone(by_id(n.state(), "ollama"), answer)

    def test_no_bare_tcp_connect_is_used(self):
        # the only network reader is the HTTP one, so a connect-only check cannot sneak in
        src = (ROOT / "lunete" / "nodes.py").read_text(encoding="utf-8")
        self.assertNotIn("create_connection", src)
        self.assertNotIn("connect_ex", src)
        self.assertNotIn("socket.socket", src)

    def test_unit_running_but_port_silent_needs_a_look(self):
        n, _, _ = make({"trioditis.service": ACTIVE})
        svc = service(n.state(), "trioditis", "trioditis-service")
        self.assertEqual(svc["state"], "attention")
        self.assertIn(":8787", svc["detail"])

    def test_unit_running_and_port_answering_is_on(self):
        n, _, _ = make({"trioditis.service": ACTIVE}, {"http://127.0.0.1:8787/health": (200, b'{"status": "ok"}')})
        self.assertEqual(service(n.state(), "trioditis", "trioditis-service")["state"], "on")

    def test_node_state_rolls_up_from_its_services(self):
        n, _, _ = make({"trioditis.service": ACTIVE, "trioditis-refit.timer": FAILED},
                       {"http://127.0.0.1:8787/health": (200, b"{}")})
        self.assertEqual(by_id(n.state(), "trioditis")["state"], "attention")

    def test_a_waiting_timer_whose_last_run_failed_needs_attention(self):
        # 16 Dec: euboulia-catalog.service had failed (exit-code) while Nodes and the Dashboard showed Euboulia ok, because
        # only the timer was read and the timer itself was waiting
        timer = {**TIMER, "Triggers": "euboulia-catalog.service"}
        n, sysctl, _ = make({"euboulia-catalog.timer": timer, "euboulia-catalog.service": FAILED})
        s = n.state()
        catalog = service(s, "euboulia", "euboulia-catalog")
        self.assertEqual(catalog["state"], "attention")
        self.assertIn("last run failed (exit-code)", catalog["detail"])
        self.assertIn("waiting for its next run", catalog["detail"])
        self.assertIsNotNone(catalog["next"])
        self.assertEqual(by_id(s, "euboulia")["state"], "attention")
        self.assertIn(["--user", "show", "euboulia-catalog.service", "-p", "ActiveState,Result"], sysctl.calls)

    def test_a_waiting_timer_whose_last_run_succeeded_stays_on(self):
        timer = {**TIMER, "Triggers": "euboulia-catalog.service"}
        done = {**STOPPED, "UnitFileState": "static"}
        for ran in (done, ABSENT):  # finished cleanly, or never ran since boot
            n, _, _ = make({"euboulia-catalog.timer": timer, "euboulia-catalog.service": ran})
            catalog = service(n.state(), "euboulia", "euboulia-catalog")
            self.assertEqual((catalog["state"], catalog["detail"]), ("on", "waiting for its next run"))

    def test_a_timer_reads_its_service_once_per_read_and_a_service_none(self):
        n, sysctl, _ = make({"euboulia-catalog.timer": {**TIMER, "Triggers": "euboulia-catalog.service"},
                             "trioditis.service": {**ACTIVE, "Triggers": "something-else.service"}})
        n.state()
        shown = [c[c.index("show") + 1] for c in sysctl.calls if "show" in c and c[-1] != "Version"]
        self.assertEqual(shown.count("euboulia-catalog.service"), 1)
        self.assertNotIn("something-else.service", shown)

    def test_outside_boxes_show_with_the_node_they_hang_off(self):
        n, _, _ = make({"trioditis.service": ACTIVE})
        s = n.state()
        self.assertTrue(by_id(s, "claude-code")["outside"])
        self.assertTrue(by_id(s, "cloud")["outside"])
        self.assertIsNone(by_id(s, "web"))  # hangs off Ninshubur, which isn't here
        n, _, _ = make({"ninshubur.service": ACTIVE})
        self.assertIsNotNone(by_id(n.state(), "web"))

    def test_euboulia_extension_is_shown_as_not_visible_from_here(self):
        n, _, _ = make({"euboulia-catalog.timer": TIMER})
        ext = service(n.state(), "euboulia", "euboulia-extension")
        self.assertEqual(ext["state"], "unknown")
        self.assertFalse(ext["switch"])
        self.assertIn("not visible", ext["locked"])

    def test_without_user_systemd_services_are_not_read_and_have_no_switches(self):
        n, sysctl, _ = make({"trioditis.service": ACTIVE}, {"http://127.0.0.1:8787/health": (200, b"{}")}, user_systemd=False)
        s = n.state()
        self.assertEqual(s["systemd"], "no-user-systemd")
        self.assertIn("can't see services on this system", s["systemd_note"])
        svc = service(s, "trioditis", "trioditis-service")
        self.assertFalse(svc["switch"])
        self.assertEqual(svc["state"], "on")  # still found by its port
        self.assertFalse([c for c in sysctl.calls if "show" in c and "trioditis.service" in c])

    def test_off_linux_says_so_and_reads_no_units(self):
        n, sysctl, _ = make({"trioditis.service": ACTIVE}, {"http://127.0.0.1:11434/api/tags": (200, b"{}")}, system="Windows")
        s = n.state()
        self.assertEqual(s["systemd"], "not-linux")
        self.assertIn("can't see services on this system", s["systemd_note"])
        self.assertEqual(sysctl.calls, [])
        self.assertIsNone(by_id(s, "trioditis"))
        self.assertIsNotNone(by_id(s, "ollama"))
        self.assertFalse(any(sv["switch"] for node in s["nodes"] for sv in node["services"]))

    def test_lunete_itself_is_always_there_and_locked(self):
        n, _, _ = make({nodes.LUNETE_UNIT: ACTIVE})
        s = n.state()
        unit = service(s, "lunete", "lunete-unit")
        self.assertFalse(unit["switch"])
        self.assertEqual(unit["locked"], "off closes this page")
        n, _, _ = make()  # run by hand, no unit installed: the node and its page are still there, no unit row
        s = n.state()
        self.assertEqual([x["id"] for x in by_id(s, "lunete")["services"]], ["lunete-page"])

    def test_ollama_is_a_system_unit_read_without_user_and_locked(self):
        n, sysctl, _ = make({"ollama.service": ACTIVE})
        svc = service(n.state(), "ollama", "ollama-service")
        self.assertEqual(svc["locked"], "system service, needs sudo")
        self.assertFalse(svc["switch"])
        shows = [c for c in sysctl.calls if "ollama.service" in c]
        self.assertTrue(shows)
        self.assertTrue(all("--user" not in c for c in shows))


class LinkTests(unittest.TestCase):
    def test_a_link_appears_only_when_both_ends_do(self):
        n, _, _ = make({"trioditis.service": ACTIVE})
        ids = {k["id"] for k in n.state()["links"]}
        self.assertIn("trioditis-lunete", ids)
        self.assertIn("claude-code-trioditis", ids)
        self.assertNotIn("ninshubur-trioditis", ids)
        self.assertNotIn("euboulia-trioditis", ids)
        n, _, _ = make({"trioditis.service": ACTIVE, "euboulia-catalog.timer": TIMER, "ninshubur.service": ACTIVE})
        ids = {k["id"] for k in n.state()["links"]}
        self.assertTrue({"ninshubur-trioditis", "euboulia-trioditis", "ninshubur-euboulia", "web-ninshubur"} <= ids)

    def test_every_link_has_a_found_in_without_a_private_path(self):
        self.assertEqual(len(nodes.LINKS), 9)
        for k in nodes.LINKS:
            self.assertTrue(k.found_in.strip(), k.id)
            self.assertNotIn("/home/", k.found_in, k.id)
            self.assertNotIn("~", k.found_in, k.id)
            self.assertRegex(k.found_in, r"^\w+: ", k.id)

    def test_links_name_only_known_nodes_and_known_styles(self):
        ids = {n.id for n in nodes.REGISTRY_NODES} | {"lunete"}
        for k in nodes.LINKS:
            self.assertIn(k.src, ids, k.id)
            self.assertIn(k.dst, ids, k.id)
            self.assertIn(k.style, ("auto", "hand", "both"), k.id)

    def test_by_hand_links_are_the_ones_mockup_draws_dashed(self):
        self.assertEqual({k.id for k in nodes.LINKS if k.style == "hand"}, {"ninshubur-trioditis"})

    def test_no_private_path_in_the_module(self):
        self.assertNotIn("/home/", (ROOT / "lunete" / "nodes.py").read_text(encoding="utf-8"))

    def test_the_nightly_fit_is_not_claimed_for_a_link_lunete_does_not_read(self):
        k = next(x for x in nodes.LINKS if x.id == "trioditis-lunete")
        self.assertNotIn("fit", k.label)


class NinshuburTests(unittest.TestCase):
    URL = "http://127.0.0.1:8790"

    def test_numbers_come_from_the_two_fields_only(self):
        http = {self.URL + "/healthz": (200, b'{"ok": true, "name": "ninshubur"}'),
                self.URL + "/api/state": (200, json.dumps({"totals": {"suggestions": {"new": 3, "held": 9}, "items_held": 4},
                                                            "budgets": {"bytes": {"used": 12_500_000, "cap": 50_000_000},
                                                                        "llm_usd": {"used": 1, "cap": 2}}, "secret": "x"}).encode())}
        n, _, _ = make({"ninshubur.service": ACTIVE}, http)
        s = n.state()
        nums = {x["label"]: x["value"] for x in by_id(s, "ninshubur")["numbers"]}
        self.assertEqual(nums, {"new suggestions": "3", "fetched in the last 24 hours": "12.5 of 50 MB"})
        self.assertNotIn("secret", json.dumps(s))
        self.assertTrue(s["ninshubur"]["up"])

    def test_missing_fields_show_nothing(self):
        http = {self.URL + "/healthz": (200, b'{"ok": true}'), self.URL + "/api/state": (200, b'{"other": 1}')}
        n, _, _ = make({"ninshubur.service": ACTIVE}, http)
        self.assertEqual(by_id(n.state(), "ninshubur")["numbers"], [])

    def test_bad_values_show_nothing(self):
        bad = b'{"totals": {"suggestions": {"new": "many"}}, "budgets": {"bytes": {"used": -4, "cap": true}}}'
        http = {self.URL + "/healthz": (200, b"{}"), self.URL + "/api/state": (200, bad)}
        n, _, _ = make({"ninshubur.service": ACTIVE}, http)
        self.assertEqual(by_id(n.state(), "ninshubur")["numbers"], [])

    def test_a_database_that_could_not_be_read_shows_nothing(self):  # the real page sends null for totals and budgets then
        http = {self.URL + "/healthz": (200, b"{}"), self.URL + "/api/state": (200, b'{"totals": null, "budgets": null, "sources": null}')}
        n, _, _ = make({"ninshubur.service": ACTIVE}, http)
        self.assertEqual(by_id(n.state(), "ninshubur")["numbers"], [])

    def test_a_cap_that_is_not_set_leaves_just_the_amount(self):
        http = {self.URL + "/healthz": (200, b"{}"), self.URL + "/api/state": (200, b'{"budgets": {"bytes": {"used": 3000000, "cap": null}}}')}
        n, _, _ = make({"ninshubur.service": ACTIVE}, http)
        self.assertEqual({x["label"]: x["value"] for x in by_id(n.state(), "ninshubur")["numbers"]}, {"fetched in the last 24 hours": "3.0 MB"})

    def test_state_is_not_read_when_the_page_is_down(self):
        n, _, h = make({"ninshubur.service": ACTIVE})
        s = n.state()
        self.assertEqual(by_id(s, "ninshubur")["numbers"], [])
        self.assertFalse(s["ninshubur"]["up"])
        self.assertEqual(service(s, "ninshubur", "ninshubur-page")["state"], "stopped")

    def test_the_address_setting_is_used_when_valid_and_ignored_when_not(self):
        n, _, h = make({"ninshubur.service": ACTIVE}, {"http://127.0.0.1:9911/healthz": (200, b"{}")},
                       ninshubur_url=lambda: "http://127.0.0.1:9911/")
        s = n.state()
        self.assertTrue(s["ninshubur"]["up"])
        self.assertEqual(s["ninshubur"]["origin"], "http://127.0.0.1:9911")
        n, _, h = make({"ninshubur.service": ACTIVE}, ninshubur_url=lambda: "http://evil.example:80/")
        s = n.state()
        self.assertEqual(s["ninshubur"]["origin"], "http://127.0.0.1:8790")
        self.assertFalse(any("evil.example" in u for u in h.urls))

    def test_a_reply_nested_past_the_parser_or_with_an_endless_number_costs_only_its_figures(self):
        # Until 22 Dec 2026 either one raised out of the whole read, so the Nodes page and the Dashboard showed nothing.
        for name, bad in (("nested", b"[" * nodes.MAX_BODY), ("Infinity", b'{"totals": {"suggestions": {"new": Infinity}}}')):
            with self.subTest(name):
                n, _, _ = make({"ninshubur.service": ACTIVE}, {self.URL + "/healthz": (200, bad), self.URL + "/api/state": (200, bad)})
                node = by_id(n.state(), "ninshubur")
                self.assertEqual(node["numbers"], [])
                self.assertEqual(service(n.state(), "ninshubur", "ninshubur-page")["state"], "on")

    def test_real_http_get_refuses_anything_not_loopback(self):
        for url in ("http://example.com:80/", "https://127.0.0.1:8790/", "http://10.0.0.1:80/", "file:///etc/passwd"):
            self.assertIsNone(nodes.real_http_get(url), url)


class CacheTests(unittest.TestCase):
    def test_reads_are_reused_inside_the_cache_time(self):
        now = [1000.0]
        n, sysctl, _ = make({"trioditis.service": ACTIVE}, clock=lambda: now[0])
        n.state()
        calls = len(sysctl.calls)
        now[0] += 2
        n.state()
        self.assertEqual(len(sysctl.calls), calls)

    def test_force_reads_again(self):
        n, sysctl, _ = make({"trioditis.service": ACTIVE})
        n.state()
        calls = len(sysctl.calls)
        n.state(force=True)
        self.assertGreater(len(sysctl.calls), calls)

    def test_a_stale_read_is_returned_at_once_and_marked_stale(self):
        now = [1000.0]
        n, sysctl, _ = make({"trioditis.service": ACTIVE}, clock=lambda: now[0])
        first = n.state()
        self.assertFalse(first["stale"])
        now[0] += 60
        sysctl.units["trioditis.service"] = dict(STOPPED)
        second = n.state()
        self.assertTrue(second["stale"])
        self.assertEqual(service(second, "trioditis", "trioditis-service")["state"], "attention")  # the old read, not blocked on a new one
        # the background refresh lands; poll for it briefly
        for _ in range(100):
            with n._lock:
                busy = n._busy
            if not busy:
                break
            import time
            time.sleep(0.02)
        self.assertEqual(service(n.state(), "trioditis", "trioditis-service")["state"], "stopped")


class SwitchTests(unittest.TestCase):
    def setUp(self):
        self.logged = []
        self.n, self.sysctl, _ = make({"trioditis.service": ACTIVE, "trioditis-refit.timer": TIMER, "ninshubur.service": ACTIVE,
                                       "ollama.service": ACTIVE},
                                      {"http://127.0.0.1:8787/health": (200, b"{}")},
                                      log=lambda *a: self.logged.append(a))

    def test_preview_changes_nothing_and_says_what_else_it_touches(self):
        p = self.n.preview("trioditis", "trioditis-service", "stop")
        self.assertEqual(self.sysctl.changes(), [])
        self.assertIn("Off stops `trioditis.service`.", p["text"])
        self.assertIn("Chats that route through :8787 fail until it is back.", p["text"])
        self.assertTrue(p["touches"])
        self.assertTrue(any("chats via the gate" in t for t in p["touches"]))
        self.assertEqual((p["keep"], p["confirm"]), ("Keep on", "Turn off"))

    def test_confirmed_stop_runs_exactly_systemctl_user_stop_that_unit(self):
        p = self.n.preview("trioditis", "trioditis-service", "stop")
        r = self.n.switch("trioditis", "trioditis-service", "stop", p["token"])
        self.assertEqual(self.sysctl.changes(), [["--user", "stop", "trioditis.service"]])
        self.assertTrue(r["ok"])
        self.assertEqual(r["state"], "stopped")  # read back from systemctl
        self.assertEqual(service(self.n.state(), "trioditis", "trioditis-service")["state"], "stopped")
        self.assertEqual(len(self.logged), 1)
        self.assertIn("trioditis.service", self.logged[0][1])

    def test_confirmed_start_runs_exactly_systemctl_user_start_that_unit(self):
        self.sysctl.units["ninshubur.service"] = dict(STOPPED)
        self.n.state(force=True)
        p = self.n.preview("ninshubur", "ninshubur-service", "start")
        r = self.n.switch("ninshubur", "ninshubur-service", "start", p["token"])
        self.assertEqual(self.sysctl.changes(), [["--user", "start", "ninshubur.service"]])
        self.assertTrue(r["ok"])

    def test_the_result_is_read_back_not_assumed(self):
        p = self.n.preview("trioditis", "trioditis-service", "stop")
        orig = self.sysctl.__call__

        def stubborn(args):  # systemctl says yes, the unit stays up
            if args[-2] == "stop":
                self.sysctl.calls.append(list(args))
                return 0, ""
            return orig(args)
        self.n._systemctl = stubborn
        r = self.n.switch("trioditis", "trioditis-service", "stop", p["token"])
        self.assertFalse(r["ok"])
        self.assertEqual(self.logged[-1][0], "medium")

    def answers(self, rc, after):
        """systemctl start/stop returns `rc`, and the unit then reads `after`. No real systemctl is called."""
        orig = self.sysctl.__call__

        def fake(args):
            if args[-2] in ("start", "stop"):
                self.sysctl.calls.append(list(args))
                self.sysctl.units[args[-1]] = dict(after)
                return rc, ""
            return orig(args)
        self.n._systemctl = fake

    def turn(self, action, rc, after):
        p = self.n.preview("ninshubur", "ninshubur-service", action)
        self.answers(rc, after)
        return self.n.switch("ninshubur", "ninshubur-service", action, p["token"])

    def test_a_stop_that_takes_longer_than_the_wait_is_still_stopping(self):
        r = self.turn("stop", 126, {**ACTIVE, "ActiveState": "deactivating", "SubState": "stop-sigterm"})  # 126: the wait ran out
        self.assertEqual((r["ok"], r["message"]), (True, "ninshubur.service is stopping."))
        self.assertEqual(self.logged[-1][0], "info")
        self.assertNotIn("turned off", self.logged[-1][1])  # it isn't off yet

    def test_a_service_that_stopped_with_an_error_has_stopped(self):
        for after, why in ((FAILED, "exit-code"), ({**FAILED, "ActiveState": "inactive", "SubState": "dead"}, "exit-code"),
                           ({**FAILED, "Result": "timeout"}, "timeout")):
            with self.subTest(after=after):
                self.sysctl.units["ninshubur.service"] = dict(ACTIVE)
                self.n._systemctl = self.sysctl
                self.n.state(force=True)
                r = self.turn("stop", 0, after)
                self.assertEqual((r["ok"], r["message"]), (True, f"ninshubur.service stopped, but ended with an error ({why})."))
                self.assertEqual(self.logged[-1][0], "info")

    def test_a_service_that_stopped_just_after_the_wait_ran_out_has_stopped(self):
        r = self.turn("stop", 126, STOPPED)
        self.assertEqual((r["ok"], r["message"]), (True, "ninshubur.service is off."))

    def test_a_service_that_starts_again_or_stays_up_has_not_stopped(self):
        for rc, after in ((0, {**ACTIVE, "ActiveState": "activating", "SubState": "auto-restart"}), (1, ACTIVE), (0, ABSENT)):
            with self.subTest(rc=rc, after=after):
                self.sysctl.units["ninshubur.service"] = dict(ACTIVE)
                self.n._systemctl = self.sysctl
                self.n.state(force=True)
                r = self.turn("stop", rc, after)
                self.assertFalse(r["ok"])
                self.assertIn("systemctl couldn't stop ninshubur.service", r["message"])
                self.assertEqual(self.logged[-1][0], "medium")

    def test_a_start_that_ends_in_failure_is_not_a_success(self):
        for rc in (0, 1):
            self.sysctl.units["ninshubur.service"] = dict(STOPPED)
            self.n._systemctl = self.sysctl
            r = self.turn("start", rc, FAILED)
            self.assertFalse(r["ok"])
            self.assertIn("systemctl couldn't start ninshubur.service", r["message"])

    def test_switch_without_a_preview_is_refused_and_runs_nothing(self):
        for token in ("", "nope", None, 5):
            with self.assertRaises(NodeError) as c:
                self.n.switch("trioditis", "trioditis-service", "stop", token)
            self.assertEqual(c.exception.status, 409)
        self.assertEqual(self.sysctl.changes(), [])

    def test_a_preview_token_works_once(self):
        p = self.n.preview("trioditis", "trioditis-service", "stop")
        self.n.switch("trioditis", "trioditis-service", "stop", p["token"])
        with self.assertRaises(NodeError):
            self.n.switch("trioditis", "trioditis-service", "stop", p["token"])
        self.assertEqual(len(self.sysctl.changes()), 1)

    def test_a_preview_token_does_not_confirm_a_different_switch(self):
        p = self.n.preview("trioditis", "trioditis-service", "stop")
        with self.assertRaises(NodeError):
            self.n.switch("ninshubur", "ninshubur-service", "stop", p["token"])
        with self.assertRaises(NodeError):
            self.n.switch("trioditis", "trioditis-refit", "stop", p["token"])
        with self.assertRaises(NodeError):
            self.n.switch("trioditis", "trioditis-service", "start", p["token"])
        self.assertEqual(self.sysctl.changes(), [])

    def test_a_preview_runs_out(self):
        now = [1000.0]
        n, sysctl, _ = make({"trioditis.service": ACTIVE}, clock=lambda: now[0])
        p = n.preview("trioditis", "trioditis-service", "stop")
        now[0] += nodes.PREVIEW_S + 1
        with self.assertRaises(NodeError):
            n.switch("trioditis", "trioditis-service", "stop", p["token"])
        self.assertEqual(sysctl.changes(), [])

    def test_unknown_ids_and_actions_are_refused(self):
        for args in (("nope", "trioditis-service", "stop"), ("trioditis", "nope", "stop"), ("trioditis", "trioditis-service", "restart"),
                     ("trioditis", "trioditis-service", "stop; reboot")):
            with self.assertRaises(NodeError):
                self.n.preview(*args)
        self.assertEqual(self.sysctl.changes(), [])

    def test_a_unit_name_is_never_taken_from_the_request(self):
        for bad in ("sshd.service", "trioditis.service", "--user"):
            with self.assertRaises(NodeError):
                self.n.preview("trioditis", bad, "stop")
            with self.assertRaises(NodeError):
                self.n.switch("trioditis", bad, "stop", "x")
        self.assertEqual(self.sysctl.changes(), [])

    def test_locked_units_are_refused(self):
        for node, svc in (("lunete", "lunete-unit"), ("ollama", "ollama-service"), ("euboulia", "euboulia-extension"),
                          ("ninshubur", "ninshubur-page"), ("lunete", "lunete-page")):
            with self.assertRaises(NodeError) as c:
                self.n.preview(node, svc, "stop")
            self.assertEqual(c.exception.status, 409, (node, svc))
            with self.assertRaises(NodeError):
                self.n.switch(node, svc, "stop", "x")
        self.assertEqual(self.sysctl.changes(), [])

    def test_no_switches_without_user_systemd(self):
        n, sysctl, _ = make({"trioditis.service": ACTIVE}, user_systemd=False)
        with self.assertRaises(NodeError):
            n.preview("trioditis", "trioditis-service", "stop")
        self.assertEqual(sysctl.changes(), [])

    def test_a_unit_not_installed_here_is_refused(self):
        with self.assertRaises(NodeError):
            self.n.preview("euboulia", "euboulia-catalog", "stop")


if __name__ == "__main__":
    unittest.main()
