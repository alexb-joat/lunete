# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The Nodes API over real HTTP: reading, the switch guard, the frame-src the page needs. systemctl is faked."""

import http.client
import json
import re
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from lunete.alerts import Acks, Alerter
from lunete.auth import Owner
from lunete.nodes import Nodes
from lunete.server import AlertsContext, Hub, serve
from lunete.settings import VIEWS, Settings, SettingsError, merge
from tests.test_lunete import free_port
from tests.test_nodes import ACTIVE, TIMER, FakeHttp, FakeSystem


class NodesApiTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        self.port = free_port()
        self.owner = Owner(self.home)
        self.settings = Settings(self.home / "settings.json")
        self.sysctl = FakeSystem({"trioditis.service": ACTIVE, "trioditis-refit.timer": TIMER, "ninshubur.service": ACTIVE,
                                  "ollama.service": ACTIVE})
        self.http = FakeHttp({"http://127.0.0.1:8787/health": (200, b'{"status": "ok"}')})
        self.nodes = Nodes(self.port, lambda: self.settings.data["nodes"]["ninshubur_url"],
                           systemctl=self.sysctl, http_get=self.http, system="Linux")
        hub = Hub("demo", [], None, {})
        self.alerter = Alerter(hub.publish, self.settings, self.home / "alerts.jsonl")
        ctx = AlertsContext(self.alerter, self.home / "alerts.jsonl", Acks(self.home / "acks.json"))
        self.httpd = serve(hub, self.home, self.port, None, self.owner, self.settings, None, ctx, nodes=self.nodes)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.key = self.owner.start_session()

    def request(self, method, path, body=None, key=None, origin=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Host": f"127.0.0.1:{self.port}"}
        data = None
        if method == "POST":
            data = json.dumps(body or {}).encode()
            headers.update({"Content-Type": "application/json", "Content-Length": str(len(data))})
            if origin:
                headers["Origin"] = origin if isinstance(origin, str) else f"http://127.0.0.1:{self.port}"
        if key:
            headers["X-Lunete-Key"] = key
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse()
        raw = r.read()
        out = (r.status, json.loads(raw or b"{}"), r.getheader("Content-Security-Policy"))
        c.close()
        return out

    def switch(self, body, key="paired", **kw):
        return self.request("POST", "/api/nodes/switch", body, key=self.key if key == "paired" else key, **kw)

    STOP = {"node": "trioditis", "service": "trioditis-service", "action": "stop"}

    # -- reading

    def test_get_nodes_reports_what_is_detected(self):
        status, body, _ = self.request("GET", "/api/nodes")
        self.assertEqual(status, 200)
        ids = {n["id"] for n in body["nodes"]}
        self.assertTrue({"lunete", "trioditis", "ninshubur", "ollama"} <= ids)
        self.assertEqual(body["systemd"], "ok")
        self.assertTrue(body["links"])
        self.assertTrue(all(k["found_in"] for k in body["links"]))

    def test_the_state_never_carries_a_private_path(self):
        raw = json.dumps(self.request("GET", "/api/nodes")[1])
        self.assertNotIn("/home/", raw)

    # -- the frame-src

    def test_csp_allows_framing_only_the_configured_ninshubur_origin(self):
        csp = self.request("GET", "/api/nodes")[2]
        self.assertIn("frame-src http://127.0.0.1:8790;", csp)
        self.assertEqual(len(re.findall(r"frame-src", csp)), 1)
        self.assertIn("frame-ancestors 'none'", csp)  # Lunete itself still can't be framed
        self.assertIn("default-src 'none'", csp)
        status, _, _ = self.request("POST", "/api/settings", {"change": {"nodes": {"ninshubur_url": "http://localhost:9911/x"}}}, key=self.key)
        self.assertEqual(status, 200)
        csp = self.request("GET", "/api/nodes")[2]
        self.assertIn("frame-src http://localhost:9911;", csp)
        self.assertNotIn("8790", csp)

    # -- the switch guard

    def test_unauthenticated_switch_is_refused_and_changes_nothing(self):
        for key in (None, "not-a-session"):
            status, _, _ = self.switch(self.STOP, key=key)
            self.assertEqual(status, 401)
        self.assertEqual(self.sysctl.changes(), [])

    def test_a_foreign_origin_or_no_origin_is_refused(self):
        self.assertEqual(self.switch(self.STOP, origin="https://evil.example")[0], 403)
        self.assertEqual(self.switch(self.STOP, origin=False)[0], 403)
        self.assertEqual(self.sysctl.changes(), [])

    def test_switch_is_not_reachable_with_get(self):
        self.assertEqual(self.request("GET", "/api/nodes/switch", key=self.key)[0], 404)

    def test_unknown_ids_are_refused(self):
        for bad in ({"node": "nope", "service": "x", "action": "stop"}, {**self.STOP, "service": "nope"},
                    {**self.STOP, "action": "restart"}, {"node": 1, "service": 2, "action": 3}, {}):
            status, body, _ = self.switch(bad)
            self.assertIn(status, (400, 404), bad)
            self.assertIn("error", body)
        self.assertEqual(self.sysctl.changes(), [])

    def test_locked_units_are_refused(self):
        for node, svc in (("lunete", "lunete-unit"), ("ollama", "ollama-service")):
            status, body, _ = self.switch({"node": node, "service": svc, "action": "stop"})
            self.assertEqual(status, 409, node)
            self.assertIn("locked", body["error"])
        self.assertEqual(self.sysctl.changes(), [])

    def test_preview_then_confirm_runs_exactly_that_one_command(self):
        status, p, _ = self.switch(self.STOP)
        self.assertEqual(status, 200)
        self.assertEqual(self.sysctl.changes(), [])  # a preview changes nothing
        self.assertIn("Chats that route through :8787 fail until it is back.", p["text"])
        status, r, _ = self.switch({**self.STOP, "token": p["token"]})
        self.assertEqual(status, 200)
        self.assertTrue(r["ok"])
        self.assertEqual(self.sysctl.changes(), [["--user", "stop", "trioditis.service"]])
        self.assertEqual(r["state"], "stopped")

    def test_a_unit_name_in_the_body_is_never_used(self):
        status, p, _ = self.switch({**self.STOP, "unit": "sshd.service"})
        self.assertEqual(p["unit"], "trioditis.service")
        self.switch({**self.STOP, "unit": "sshd.service", "token": p["token"]})
        self.assertEqual(self.sysctl.changes(), [["--user", "stop", "trioditis.service"]])

    def test_confirm_without_a_preview_is_refused(self):
        status, body, _ = self.switch({**self.STOP, "token": "made-up"})
        self.assertEqual(status, 409)
        self.assertEqual(self.sysctl.changes(), [])

    def test_confirm_needs_a_fresh_second_factor_when_one_is_set(self):
        status, p, _ = self.switch(self.STOP)
        self.assertEqual(status, 200)  # the preview changes nothing, so it needs only the pairing
        with mock.patch.object(Owner, "fresh_factor", lambda self, given: False):
            status, body, _ = self.switch({**self.STOP, "token": p["token"]})
        self.assertEqual((status, body.get("step_up")), (403, True))
        self.assertEqual(self.sysctl.changes(), [])  # refused means not run
        status, r, _ = self.switch({**self.STOP, "token": p["token"]})  # the preview is still good once the code is proved
        self.assertEqual(status, 200)
        self.assertEqual(len(self.sysctl.changes()), 1)

    def test_a_switch_leaves_a_line_in_the_alerts_log(self):
        _, p, _ = self.switch(self.STOP)
        self.switch({**self.STOP, "token": p["token"]})
        lines = [json.loads(x) for x in (self.home / "alerts.jsonl").read_text().splitlines()]
        mine = [x for x in lines if "trioditis.service" in x["title"]]
        self.assertEqual(len(mine), 1)
        self.assertEqual((mine[0]["source"], mine[0]["expected"]), ("security", True))
        self.assertEqual(mine[0]["data"]["actor"], {"kind": "person", "name": "You"})  # Review marks it as done by a person
        # a second switch within the repeat window still gets its own line
        _, p, _ = self.switch({**self.STOP, "action": "start"})
        self.switch({**self.STOP, "action": "start", "token": p["token"]})
        lines = [json.loads(x) for x in (self.home / "alerts.jsonl").read_text().splitlines()]
        self.assertEqual(len([x for x in lines if "trioditis.service" in x["title"]]), 2)


class NodesSettingsTest(unittest.TestCase):
    def test_nodes_is_a_view_and_comes_just_before_the_log_then_the_dashboard(self):
        self.assertEqual(VIEWS[-3:], ["nodes", "log", "dashboard"])  # the Dashboard takes key 8, so no older key moves

    def test_a_saved_views_list_without_nodes_gets_it_added(self):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, True)
        old = [v for v in VIEWS if v != "nodes"][::-1]
        (home / "settings.json").write_text(json.dumps({"version": 1, "layout": {"views": old}}))
        got = Settings(home / "settings.json").data["layout"]["views"]
        self.assertEqual(sorted(got), sorted(VIEWS))
        self.assertEqual(got.index("nodes"), got.index("alerts") + 1)  # right after the view before it by default
        self.assertEqual([v for v in got if v != "nodes"], old)  # nothing else moved

    def test_the_ninshubur_address_must_be_on_this_computer(self):
        base = Settings(Path(tempfile.mkdtemp()) / "s.json").data
        self.assertEqual(base["nodes"]["ninshubur_url"], None)
        self.assertEqual(merge(base, {"nodes": {"ninshubur_url": "http://127.0.0.1:9000"}})["nodes"]["ninshubur_url"], "http://127.0.0.1:9000/")
        self.assertIsNone(merge(base, {"nodes": {"ninshubur_url": ""}})["nodes"]["ninshubur_url"])
        for bad in ("https://127.0.0.1:9000/", "http://example.com:9000/", "http://127.0.0.1/", "javascript:1", 5):
            with self.assertRaises(SettingsError, msg=bad):
                merge(base, {"nodes": {"ninshubur_url": bad}})


if __name__ == "__main__":
    unittest.main()
