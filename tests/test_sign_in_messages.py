# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""What sign-in says when it refuses: the real state and the next step, and nothing more than a stranger may know."""
import contextlib
import hmac
import http.client
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from importlib import resources
from pathlib import Path
from unittest import mock

from lunete import __main__ as cli
from lunete import auth as A
from lunete import me, server
from lunete import sso as S
from lunete.alerts import Acks, Alerter
from lunete.server import AlertsContext, Hub, serve
from lunete.settings import Settings
from tests.test_lunete import free_port

PASSWORD = "the right one"
NODE = shutil.which("node")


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
        for left, said in ((900, "16 minutes"), (600, "11 minutes"), (45, "2 minutes")):  # a minute on top, see KEEP_S
            with self.subTest(left):
                for f in self.sso.flows.values():
                    f["expires_at"] = time.time() + 900
                self.sso.flows[started[2][1]["id"]]["expires_at"] = time.time() + left - 0.5  # the first place to come free
                status, d = self.start()
                self.assertEqual(status, 400)
                self.assertRegex(d["error"], rf"\b{said}\b")
                self.assertNotIn("wait a minute", d["error"])
                self.assertIn(f"{me()} pair --open", d["error"])  # the way in that doesn't wait

    def test_the_time_it_names_is_true_when_the_last_question_hangs(self):
        """The provider stops answering, so no sign-in ends by itself: the place must be free by the minute the page named."""
        clock = mock.Mock(wraps=time)
        with mock.patch.object(S, "time", clock), mock.patch.object(S.threading, "Thread"):  # no answer ever comes
            for left in (-10, 1, 20, 45, 58, 100, 601, 899):
                with self.subTest(seconds_left=left):
                    now = time.time()
                    clock.time.return_value = now
                    self.sso.flows.clear()
                    for _ in range(S.MAX_PENDING):
                        self.sso.start("github", "pair")
                    for f in self.sso.flows.values():
                        f["expires_at"] = now + left
                    with self.assertRaises(S.SsoError) as refused:
                        self.sso.start("github", "pair")
                    minutes = int(re.search(r"start in (1 minute|\d+ minutes) at the latest", str(refused.exception))[1].split()[0])
                    self.assertLess(minutes * 60, left + 120)  # and not much too late either
                    clock.time.return_value = now + minutes * 60
                    self.assertTrue(self.sso.start("github", "pair")["id"])

    def test_the_time_it_names_is_true_when_the_first_question_hangs(self):
        now = time.time()
        clock = mock.Mock(wraps=time)
        clock.time.return_value = now

        def slow(url, form=None, token=None):  # the code comes after 19 s, and is good for 15 minutes more
            if url.endswith("/device/code"):  # not for the last question of a thread the test before this one left behind
                clock.time.return_value = now + 19
            return self.provider(url, form, token)
        with mock.patch.object(S, "time", clock), mock.patch.object(S.threading, "Thread"), mock.patch.object(S, "_call", slow):
            self.sso.start("github", "pair")
        flow, = self.sso.flows.values()
        self.assertLessEqual(flow["expires_at"], now + S.FLOW_MAX_S)  # what a sign-in refused in those 19 s was told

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


class AlreadyOn(Served):
    def test_setting_up_while_it_is_on_says_so_and_how_to_turn_it_off(self):
        secret, key = self.two_factor(), self.owner.start_session()
        new = self.owner.totp_begin("another app")["secret"]  # begun in another tab
        for path, body in (("/api/2fa/begin", {}), ("/api/2fa/confirm", {"code": self.code(new)})):
            with self.subTest(path):
                status, d = self.post(path, body, key)
                self.assertRegex(d.get("error", "no error"), "already on")
                self.assertEqual((status, d["totp"]), (409, True))
                self.assertRegex(d["error"], "[Tt]urn it off")
                self.assertIn(f"{me()} 2fa off", d["error"])
                self.assertNotIn("match", d["error"])
                self.assertNotIn("secret", d)
        self.assertEqual({a["title"] for a in self.alerts()}, {"Setting up two-factor was refused: it is already on"})
        self.assertTrue(self.owner.totp_verify(self.code(secret)))  # the old app still counts

    def test_turning_it_off_when_it_is_off_already_is_no_wrong_code(self):
        """From a tab opened while it was still on."""
        key = self.owner.start_session()
        self.assertEqual(self.post("/api/2fa/disable", {"code": "123456"}, key), (200, {"totp": False}))
        self.assertEqual(self.alerts(), [])

    def test_a_browser_that_is_not_paired_learns_nothing_new(self):
        before = [self.post(p, {"code": "123456"}) for p in ("/api/2fa/begin", "/api/2fa/confirm")]
        self.two_factor()
        after = [self.post(p, {"code": "123456"}) for p in ("/api/2fa/begin", "/api/2fa/confirm")]
        self.assertEqual(before, after)
        self.assertEqual(before, [(401, {"error": "this browser isn't paired, or its session ended"})] * 2)

    def test_a_wrong_code_while_setting_up_still_says_it_did_not_match(self):
        key = self.owner.start_session()
        self.assertEqual(self.post("/api/2fa/begin", {}, key)[0], 200)
        status, d = self.post("/api/2fa/confirm", {"code": "000"}, key)
        self.assertEqual(status, 403)
        self.assertIn("didn't match", d["error"])


class DamagedFile(Served):
    def setUp(self):
        super().setUp()
        self.owner.set_password(PASSWORD)
        self.secret = self.two_factor()
        self.file = self.home / "totp.json"
        self.whole = self.file.read_text()

    @staticmethod
    def code_of_no_secret(step):
        """RFC 6238 with an empty key, written out because Lunete's own totp_code may refuse one."""
        mac = hmac.new(b"", struct.pack(">Q", int(time.time() // A.TOTP_STEP_S) + step), "sha1").digest()
        at = mac[-1] & 15
        return f"{(int.from_bytes(mac[at:at + 4], 'big') & 0x7FFFFFFF) % 10 ** 6:06d}"

    def tries(self, password, n=7):
        """Status and answer of n tries in a row, the seconds left on the lock taken out."""
        self.owner._fails.clear()
        with contextlib.redirect_stderr(io.StringIO()):
            said = [self.post("/api/pair", {"password": password, "code": self.code(self.secret)}) for _ in range(n)]
        return json.loads(re.sub(r"\b\d\d\b", "N", json.dumps(said)).replace(": N", ': "N"'))

    def test_the_page_does_not_tell_whether_the_password_was_right(self):
        self.file.write_text(self.whole[:20])
        right, wrong = self.tries(PASSWORD), self.tries("a wrong one")
        self.assertEqual(right, wrong)
        self.assertEqual(right[0][0], 403)

    def test_the_page_does_not_tell_a_stranger_that_the_file_is_damaged(self):
        whole = self.tries("a wrong one", 1)
        self.file.write_text("{")
        self.assertEqual(self.tries("a wrong one", 1), whole)
        self.assertNotIn("totp.json", json.dumps([whole, self.alerts()]))

    def test_the_page_says_where_the_reason_is(self):
        self.file.write_text("{")
        self.assertIn(f"{me()} 2fa status", self.tries(PASSWORD, 1)[0][1]["error"])

    def test_the_terminal_lunete_runs_in_names_the_file_and_the_way_out(self):
        self.file.write_text("{")
        for password in (PASSWORD, "a wrong one"):
            with self.subTest(password), mock.patch.object(server, "DAMAGE_LOG_EVERY_S", 0), contextlib.redirect_stderr(io.StringIO()) as log:
                self.assertEqual(self.post("/api/pair", {"password": password, "code": "123456"})[0], 403)
                self.assertIn(str(self.file), log.getvalue())
                self.assertIn(f"{me()} 2fa off", log.getvalue())
                self.assertNotIn(password, log.getvalue())

    def test_many_tries_write_one_line_in_ten_minutes(self):
        self.file.write_text("{")
        clock = mock.Mock(wraps=time)
        with mock.patch.object(server, "time", clock), contextlib.redirect_stderr(io.StringIO()) as log:
            start = time.monotonic()
            for minutes, lines in ((0, 1), (9.9, 1), (10.1, 2), (20, 2), (20.3, 3)):
                clock.monotonic.side_effect = lambda m=minutes: start + m * 60
                for password in (PASSWORD, "a wrong one") * 10:  # locked after the fifth, and that is a try too
                    self.assertEqual(self.post("/api/pair", {"password": password, "code": "123456"})[0], 403)
                with self.subTest(minutes=minutes):
                    self.assertEqual(log.getvalue().count("two-factor is on"), lines, log.getvalue())  # Python's own warnings can stand there too

    def test_tries_at_the_same_moment_write_one_line_too(self):
        self.file.write_text("{")
        with contextlib.redirect_stderr(io.StringIO()) as log:
            threads = [threading.Thread(target=self.post, args=("/api/pair", {"password": "a wrong one", "code": "123456"})) for _ in range(20)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(log.getvalue().count("two-factor is on"), 1, log.getvalue())

    def test_an_empty_secret_is_damaged_and_its_code_is_refused(self):
        """Anyone can compute the code of an empty secret."""
        self.file.write_text('{"secret": ""}')
        self.assertIsNotNone(self.owner.totp_damage())
        for step in (-1, 0, 1):
            code = self.code_of_no_secret(step)
            with self.subTest(step=step), contextlib.redirect_stderr(io.StringIO()):
                self.assertFalse(self.owner.totp_verify(code))
                self.assertEqual(self.post("/api/pair", {"password": PASSWORD, "code": code})[0], 403)

    def test_a_secret_of_zeros_only_is_refused_like_an_empty_one(self):
        """HMAC pads a key with zeros, so its codes are those of an empty secret."""
        for zeros in ("AA", "A" * 16):
            with self.subTest(zeros):
                self.file.write_text(json.dumps({"secret": zeros}))
                self.assertIsNotNone(self.owner.totp_damage())
                self.assertFalse(self.owner.totp_verify(self.code_of_no_secret(0)))

    def test_an_empty_secret_leaves_the_recovery_codes_working(self):
        """As any other damaged secret does: what the terminal says is only that no code from the app matches."""
        self.file.write_text(json.dumps({**json.loads(self.whole), "secret": "", "recovery": [A._recovery_hash("aaaa-bbbb")]}))
        self.assertEqual(self.post("/api/pair", {"password": PASSWORD, "code": "aaaa-bbbb"})[0], 200)

    def test_the_alert_does_not_say_which_of_the_two_was_wrong(self):
        self.file.write_text("{")
        self.tries(PASSWORD, 1)
        self.tries("a wrong one", 1)
        self.assertEqual({a["title"] for a in self.alerts()}, {"A wrong password or code was entered"})

    def test_a_paired_page_that_needs_a_code_is_told_where_to_look_too(self):
        self.file.write_text("{")
        key = self.owner.start_session()  # paired with the link, which asks for no code
        for path in ("/api/2fa/disable", "/api/2fa/verify"):
            with self.subTest(path), mock.patch.object(server, "DAMAGE_LOG_EVERY_S", 0), contextlib.redirect_stderr(io.StringIO()) as log:
                status, d = self.post(path, {"code": self.code(self.secret)}, key)
                self.assertEqual(status, 403)
                self.assertIn(f"{me()} 2fa status", d["error"])
                self.assertNotIn("totp.json", d["error"])
                self.assertIn(str(self.file), log.getvalue())

    def test_a_wrong_code_with_a_whole_file_logs_nothing(self):
        with contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(self.post("/api/pair", {"password": PASSWORD, "code": "000000"})[0], 403)
        self.assertEqual(log.getvalue(), "")


# The page's own setupTwoFactor, with stand-ins for the page and the server. The first confirm is right; every later one
# is told that two-factor is on. Argument 2: which of two answers arrives first.
DOUBLE_PRESS = """
const src = require("fs").readFileSync(process.argv[1], "utf8"), successFirst = process.argv[2] === "success";
const from = src.indexOf("function setupTwoFactor("), to = src.indexOf("\\nfunction syncWhen(", from);
const wait = ms => new Promise(r => setTimeout(r, ms));
let form, open = false, shown = "", asked = 0;
const h = (tag, attrs, ...kids) => { const el = { tag, attrs, kids, value: "123456", focus() {}, closest: () => ({ addEventListener() {} }) };
  if (tag === "form") form = el; return el; };
const OWNER = { async post(path) {
  if (path.endsWith("begin")) return { secret: "S", uri: "u" };
  const first = ++asked === 1; await wait(first === successFirst ? 10 : 40);
  if (first) return { recovery: ["aaaa-bbbb"] };
  throw Object.assign(new Error("two-factor is already on"), { totp: true }); } };
const page = { h, OWNER, fill: (box, ...kids) => { shown = JSON.stringify(kids); }, toast() {},
  openModal: () => { open = true; return { close() { open = false; } }; },
  window: { qrcode: () => ({ addData() {}, make() {}, createSvgTag: () => "" }) }, URL: { createObjectURL: () => "" }, Blob: class {} };
new Function(...Object.keys(page), src.slice(from, to) + "; return setupTwoFactor;")(...Object.values(page))(() => {});
(async () => { await wait(5); const press = { preventDefault() {} }; form.attrs.onsubmit(press); form.attrs.onsubmit(press); await wait(80);
  console.log(JSON.stringify({ open, codes: shown.includes("aaaa-bbbb"), asked })); })();
"""


@unittest.skipIf(not NODE and not os.environ.get("CI"), "Node is not installed here, so app.js can't run (CI has it)")
class RecoveryCodes(unittest.TestCase):
    """Shown once. The same in Firefox and WebKit, clicks included: tests/e2e/test_two_factor_e2e.py."""

    def test_confirm_pressed_twice_leaves_them_on_the_screen(self):
        app = resources.files("lunete").joinpath("static/app.js")
        for first in ("success", "refusal"):
            with self.subTest(answer_that_comes_first=first):
                r = subprocess.run([NODE, "-e", DOUBLE_PRESS, str(app), first], capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(json.loads(r.stdout), {"open": True, "codes": True, "asked": 1})


class Notices(unittest.TestCase):
    def test_a_notice_is_in_front_of_the_dialog_it_speaks_of(self):
        css = resources.files("lunete").joinpath("static/index.html").read_text(encoding="utf-8")
        layer = {name: int(re.search(rf"^\.{name} {{[^}}]*z-index: (\d+)", css, re.M)[1]) for name in ("modal-back", "toasts", "tour-layer")}
        self.assertLess(layer["modal-back"], layer["toasts"])
        self.assertLess(layer["toasts"], layer["tour-layer"])


class InTheTerminal(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        env = mock.patch.dict(os.environ, {"LUNETE_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        self.owner, self.file = A.Owner(self.home), self.home / "totp.json"

    def two_factor(self, action):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                cli.two_factor(mock.Mock(action=action))
            except SystemExit as e:
                return f"{out.getvalue()}{e}"
        return out.getvalue()

    def test_status_and_setup_name_a_damaged_file_and_the_way_out(self):
        for damaged in ("", "{", "[]", '{"secret": 5}', '{"secret": ""}', '{"secret": "not base32!"}'):
            self.file.write_text(damaged)
            for action in ("status", "setup"):
                with self.subTest((damaged, action)):
                    said = self.two_factor(action)
                    self.assertIn(str(self.file), said)
                    self.assertIn(f"{me()} 2fa off", said)
        self.two_factor("off")
        self.assertEqual(self.two_factor("status"), "two-factor: off\n")

    def test_off_does_not_say_off_while_the_file_is_still_there(self):
        self.file.mkdir()  # a folder in its place, as a stand-in for any file that can't be removed
        said = self.two_factor("off")
        self.assertNotIn("is off", said)
        self.assertIn(str(self.file), said)
        self.assertIn("still on", said)

    def test_lunete_says_so_when_it_starts(self):
        project = self.home / "project"
        project.mkdir()
        self.file.write_text("{")
        env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}
        r = subprocess.run([sys.executable, "-m", "lunete", "watch", str(project), "--no-open", "--port", str(free_port()), "--until-stdin-closes"],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, env=env, cwd=self.home)
        self.assertRegex(r.stdout, r"note: two-factor is on, but .*totp\.json is damaged.*2fa off")

    def test_status_of_a_whole_file_is_as_before(self):
        self.assertEqual(self.two_factor("status"), "two-factor: off\n")
        secret = self.owner.totp_begin("me")["secret"]
        self.assertTrue(self.owner.totp_confirm(A.totp_code(secret, int(time.time() // A.TOTP_STEP_S))))
        self.assertEqual(self.two_factor("status"), "two-factor: ON (authenticator app)\n")


if __name__ == "__main__":
    unittest.main()
