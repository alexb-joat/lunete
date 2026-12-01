"""End-to-end: "Waiting on you" in Review, in real Firefox and WebKit, with a fake hook standing in for Claude Code.

Off by default, like test_e2e.py (same harness, same requirements):

    LUNETE_E2E=1 python -m unittest tests.e2e.test_gate_e2e -v

The Lunete is the real `lunete watch` with the gate switched on. The fake hook is what `python3 -m lunete gate check` does
after it has judged a command risky: a POST to /api/gate with the gate token from the data folder, held until someone
answers. It runs on a thread, so the page can be driven meanwhile. No real Claude Code, no real settings file.
"""

from __future__ import annotations

import http.client
import json
import threading
import time
import unittest

from tests.e2e.test_e2e import Dashboard
from tests.e2e.test_start_e2e import harness

RM = "rm -rf build"


class FakeHook:
    """One held request, as the hook makes it. `.answer` is Lunete's reply once a person (or the wait) has answered."""

    def __init__(self, test, command=RM, session="sess-a", mode="default", cwd="/work/shop"):
        self.answer, self.status, self.error = None, None, None
        port = int(test.url.rstrip("/").rsplit(":", 1)[1])
        token = (test.data / "gate-token").read_text().strip()
        body = {"session_id": session, "cwd": cwd, "permission_mode": mode, "tool_use_id": f"toolu_{session}_{time.time_ns()}",
                "command": command}

        def post():
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
            try:
                conn.request("POST", "/api/gate", json.dumps(body), {"Content-Type": "application/json", "X-Lunete-Gate": token})
                resp = conn.getresponse()
                self.status, self.answer = resp.status, json.loads(resp.read() or b"{}")
            except Exception as e:  # noqa: BLE001 -- reported by the test that waits for the answer
                self.error = e
            finally:
                conn.close()
        self.thread = threading.Thread(target=post, daemon=True)
        self.thread.start()
        test.addCleanup(self.thread.join, 0)

    def wait(self, seconds: float = 20):
        self.thread.join(seconds)
        if self.thread.is_alive():
            raise AssertionError("the fake hook was never answered")
        if self.error:
            raise self.error
        return self.answer


PENDING = "fetch('/api/gate', {headers: {'X-Lunete-Key': OWNER.key}}).then(r => r.json()).then(j => j.pending)"
ACTIVITY_ROWS ="[...document.querySelectorAll('#world-slot .entries .entry')].map(e => e.querySelector('.t')?.textContent.trim() ?? '')"


@harness
class GateActivity(Dashboard):
    """Step 3: an approval event is not a row in Activity, and nothing there is untitled."""

    def test_a_gate_request_adds_no_row_to_activity(self):
        self.pair()
        before = self.page.evaluate(ACTIVITY_ROWS)
        hook = FakeHook(self)
        self.page.wait_for_function(f"() => {PENDING}.then(p => p.length === 1)", timeout=15000)
        time.sleep(1)  # the event has reached the page by now
        rows = self.page.evaluate(ACTIVITY_ROWS)
        self.assertEqual(rows, before)
        self.assertNotIn("", rows)  # no untitled row, now or ever
        pending = self.page.evaluate(f"() => {PENDING}")
        self.page.evaluate("async id => OWNER.post('/api/gate/decide', {id, decision: 'deny'})", pending[0]["id"])
        self.assertEqual(hook.wait()["decision"], "deny")


class FirefoxGateActivityTest(GateActivity, unittest.TestCase):
    engine = "firefox"


class WebKitGateActivityTest(GateActivity, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
