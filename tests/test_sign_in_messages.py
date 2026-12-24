# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""What sign-in says when it refuses: the real state and the next step, and nothing more than a stranger may know."""
import http.client
import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import auth as A
from lunete import me
from lunete import sso as S
from lunete.alerts import Acks, Alerter
from lunete.server import AlertsContext, Hub, serve
from lunete.settings import Settings
from tests.test_lunete import free_port

PASSWORD = "the right one"


class Served(unittest.TestCase):
    """A real server on a free port, in a temporary data folder, with a provider that never hears from its person."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        self.owner = A.Owner(self.home)
        settings, hub = Settings(self.home / "settings.json"), Hub("demo", [], None, {})
        alerter = Alerter(hub.publish, settings, self.home / "alerts.jsonl")
        alerts = AlertsContext(alerter, self.home / "alerts.jsonl", Acks(self.home / "ack.json"))
        self.token_answer = {"error": "authorization_pending"}
        for p in (mock.patch.object(S, "POLL_MIN_S", 0.01), mock.patch.object(S, "_call", self.provider)):
            p.start()
            self.addCleanup(p.stop)
        (self.home / "sso.json").write_text(json.dumps({"github": {"client_id": "cid", "id": "42", "name": "sam"}}))
        self.sso = S.Sso(self.home, alerter)
        self.addCleanup(self.stop_polling)
        self.port = free_port()
        httpd = serve(hub, self.home / "sessions", self.port, owner=self.owner, settings=settings, alerts=alerts, sso=self.sso)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)

    def provider(self, url, form=None, token=None):
        if token:
            return {"id": 42, "login": "sam"}
        if url.endswith("/device/code"):
            return {"device_code": "d", "user_code": "U", "verification_uri": "https://example.test/d", "interval": 0, "expires_in": 900}
        return self.token_answer

    def stop_polling(self):
        for f in self.sso.flows.values():
            f["status"] = "stopped"

    def ask(self, method, path, body=None, key=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        headers = {"Host": f"127.0.0.1:{self.port}", "Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"}
        c.request(method, path, body=json.dumps(body or {}), headers={**headers, "X-Lunete-Key": key} if key else headers)
        r = c.getresponse()
        return r.status, json.loads(r.read())

    def post(self, path, body=None, key=None):
        return self.ask("POST", path, body, key)

    def alerts(self):
        """What any page on this computer can read, paired or not."""
        return self.ask("GET", "/api/alerts")[1]["alerts"]

    def two_factor(self):
        """Switches it on with the previous step's code, so the current one is still unused."""
        secret = self.owner.totp_begin("me")["secret"]
        self.assertTrue(self.owner.totp_confirm(self.code(secret, -1)))
        return secret

    def code(self, secret, step=0):
        return A.totp_code(secret, int(time.time() // A.TOTP_STEP_S) + step)


class AbandonedSignIns(Served):
    def start(self):
        return self.post("/api/sso/start", {"provider": "github", "purpose": "pair"})

    def test_the_page_is_told_the_real_waiting_time(self):
        started = [self.start() for _ in range(S.MAX_PENDING)]
        self.assertEqual({status for status, _ in started}, {200})
        for left, said in ((900, "15 minutes"), (601, "11 minutes"), (45, "1 minute")):
            with self.subTest(left):
                for f in self.sso.flows.values():
                    f["expires_at"] = time.time() + 900
                self.sso.flows[started[2][1]["id"]]["expires_at"] = time.time() + left - 0.5  # the first place to come free
                status, d = self.start()
                self.assertEqual(status, 400)
                self.assertRegex(d["error"], rf"\b{said}\b")
                self.assertNotIn("wait a minute", d["error"])
                self.assertIn(f"{me()} pair --open", d["error"])  # the way in that doesn't wait

    def test_a_second_browser_does_not_push_out_the_first(self):
        first = [self.start()[1]["id"] for _ in range(S.MAX_PENDING)]
        for _ in range(S.MAX_PENDING):
            self.assertEqual(self.start()[0], 400)
        self.assertEqual([self.sso.poll(f)["status"] for f in first], ["pending"] * S.MAX_PENDING)
        self.token_answer = {"access_token": "t"}  # the person at the first browser confirms after all
        for _ in range(500):
            status, d = self.ask("GET", f"/api/sso/poll?id={first[0]}")
            if d["status"] != "pending":
                break
            time.sleep(0.01)
        self.assertEqual((status, d["status"]), (200, "ok"))
        self.assertTrue(self.owner.check(d["token"]))


if __name__ == "__main__":
    unittest.main()
