# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""With two-factor on, changing an alert switch, the session length or the in-page terminal asks for a fresh code."""
from __future__ import annotations

import http.client
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete.auth import Owner, totp_code
from lunete.server import Hub, serve
from lunete.settings import Settings, defaults
from tests.test_lunete import free_port

SWITCHES = ("ai_commands", "stalls", "refused_access", "persistence", "system_log", "cost")
CHANGES = [{"features": {"terminal": True}}, {"security": {"session_minutes": 10080}},
           {"approvals": {"wait_seconds": 10}}, {"approvals": {"other_gates": ["some-plugin"]}},
           *({"alerts": {name: False}} for name in SWITCHES)]


class FreshCodeForSecurityChoices(unittest.TestCase):
    def setUp(self):
        home = Path(tempfile.mkdtemp())
        self.port, self.owner, self.settings = free_port(), Owner(home), Settings(home / "settings.json")
        self.httpd = serve(Hub("demo", [], None, {}), home, self.port, None, self.owner, self.settings)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def two_factor_on(self):
        secret = self.owner.totp_begin("t")["secret"]
        self.assertTrue(self.owner.totp_confirm(totp_code(secret, int(time.time() // 30))))

    def save(self, token, body) -> tuple[int, dict]:
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("POST", "/api/settings", body=json.dumps(body).encode(), headers={
            "Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json", "X-Lunete-Key": token})
        r = c.getresponse()
        out = r.status, json.loads(r.read())
        c.close()
        return out

    def test_an_old_code_is_not_enough(self):
        self.two_factor_on()
        token = self.owner.start_session()  # paired, but no code proved lately
        for change in CHANGES:
            with self.subTest(change=change):
                status, body = self.save(token, {"change": change})
                self.assertEqual((status, body.get("step_up")), (403, True))
                self.assertEqual(self.settings.data, defaults())

    def test_switching_back_asks_too_and_so_does_a_reset_that_would(self):
        self.settings.update({"features": {"terminal": True}})
        self.two_factor_on()
        token = self.owner.start_session()
        for body in ({"change": {"features": {"terminal": False}}}, {"reset": True}):
            with self.subTest(body=body):
                self.assertEqual(self.save(token, body)[0], 403)
                self.assertTrue(self.settings.data["features"]["terminal"])

    def test_a_fresh_code_allows_them(self):
        self.two_factor_on()
        token = self.owner.start_session(second_factor=True)
        for change in CHANGES:
            with self.subTest(change=change):
                self.assertEqual(self.save(token, {"change": change})[0], 200)

    def test_without_two_factor_no_code_is_asked(self):
        token = self.owner.start_session()
        for change in CHANGES:
            with self.subTest(change=change):
                self.assertEqual(self.save(token, {"change": change})[0], 200)

    def test_other_settings_and_values_that_stay_need_no_code(self):
        self.two_factor_on()
        token = self.owner.start_session()
        same = {k: v for k, v in defaults().items() if k in ("alerts", "security", "features")}
        same["features"].pop("terminal_root")  # naming root asks for a code whatever its value, as before
        for body in ({"change": same}, {"change": {"alerts": {"view": "compact", "sound": True}}},
                     {"change": {"look": {"font_size": 18}}}, {"reset": True}):
            with self.subTest(body=body):
                self.assertEqual(self.save(token, body)[0], 200)

    def test_a_change_made_between_the_look_and_the_save_is_not_undone(self):
        self.two_factor_on()
        token = self.owner.start_session()  # no code proved: it may only send values that stay as they are
        owner = threading.Thread(target=self.settings.update, args=({"alerts": {"cost": False}},))
        look = self.settings.would_change

        def look_then_let_the_owner_save(*args):
            found = look(*args)
            owner.start()
            owner.join(0.5)  # it gets in here unless the look and the save are one step
            return found

        with mock.patch.object(self.settings, "would_change", look_then_let_the_owner_save):
            status, _ = self.save(token, {"change": {"alerts": {"cost": True}}})
        owner.join(5)
        self.assertEqual(status, 200)
        self.assertFalse(self.settings.data["alerts"]["cost"], "the owner's switch-off was undone without a code")

    def test_a_value_the_settings_refuse_is_still_told_apart(self):
        self.two_factor_on()
        token = self.owner.start_session()
        status, body = self.save(token, {"change": {"security": {"session_minutes": 1}}})
        self.assertEqual(status, 400)
        self.assertIn("session_minutes", body["error"])


if __name__ == "__main__":
    unittest.main()
