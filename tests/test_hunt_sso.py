# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Sign in with a provider, 24 Dec 2026 hunt: the CLI beside the server, sign-ins cut halfway, damaged files, odd answers."""
import http.client
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import sso as S


class Provider:
    """Stands in for `_call`: a device code, then a token, then who signed in."""

    def __init__(self, **answers):
        self.answers = {"device": {"device_code": "d", "user_code": "U", "verification_uri": "https://example.test/d"},
                        "token": {"access_token": "t"}, "identity": {"id": 42, "login": "sam"}, **answers}

    def __call__(self, url, form=None, token=None):
        which = "device" if "device" in url and "token" not in url else "identity" if token else "token"
        answer = self.answers[which]
        return answer() if callable(answer) else answer


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = Path(t.name)
        env = mock.patch.dict(os.environ, {"LUNETE_SSO_FAKE": "http://fake.test"})
        env.start()
        self.addCleanup(env.stop)
        fast = mock.patch.object(S, "POLL_MIN_S", 0.001)
        fast.start()
        self.addCleanup(fast.stop)

    def provider(self, **answers):
        answers.setdefault("device", {"device_code": "d", "user_code": "U", "verification_uri": "https://example.test/d", "interval": 0})
        p = mock.patch.object(S, "_call", Provider(**answers))
        p.start()
        self.addCleanup(p.stop)

    def done(self, sso, flow_id):
        for _ in range(500):
            st = sso.poll(flow_id)
            if st["status"] != "pending":
                return st
            time.sleep(0.01)
        self.fail("the sign-in stayed pending")

    def linked(self):
        """A server's Sso with a GitHub account linked."""
        self.provider()
        sso = S.Sso(self.home)
        sso.configure("github", "cid")
        self.assertEqual(self.done(sso, sso.start("github", "link")["id"])["status"], "ok")
        return sso


class Coverage(Base):
    def test_a_code_left_until_it_expires_ends_the_sign_in(self):
        self.provider(device={"device_code": "d", "interval": 0, "expires_in": 0}, token={"error": "authorization_pending"})
        sso = S.Sso(self.home)
        sso.configure("github", "cid")
        st = self.done(sso, sso.start("github", "link")["id"])
        self.assertEqual((st["status"], sso.linked("github")), ("expired", None))

    def test_a_sign_in_to_link_never_pairs(self):
        sso = self.linked()
        flow = sso.start("github", "link")["id"]
        self.done(sso, flow)
        self.assertIsNone(sso.consume(flow))
        for odd in (None, 1, [], {}, "", "nope"):
            self.assertIsNone(sso.poll(odd))
            self.assertIsNone(sso.consume(odd))


class BesideTheServer(Base):
    """`lunete sso link` and `unlink` run in their own process while the server is up."""

    def test_unlinking_from_the_command_line_stops_the_running_server_pairing(self):
        server = self.linked()
        S.Sso(self.home).unlink("github")
        self.assertIsNone(server.linked("github"))
        self.assertFalse(server.available()["github"]["available"])
        with self.assertRaises(S.SsoError):
            server.start("github", "pair")

    def test_the_server_does_not_write_an_unlinked_account_back(self):
        server = self.linked()
        S.Sso(self.home).unlink("github")
        server.configure("github", "cid-2")
        self.assertIsNone(S.Sso(self.home).linked("github"))

    def test_an_account_linked_from_the_command_line_is_seen_by_the_running_server(self):
        self.provider()
        server = S.Sso(self.home)
        cli = S.Sso(self.home)
        cli.configure("github", "cid")
        self.done(cli, cli.start("github", "link")["id"])
        self.assertEqual(server.linked("github"), {"id": "42", "name": "sam"})


class CutHalfway(Base):
    def test_unlinking_cancels_a_sign_in_that_was_confirmed_but_not_collected(self):
        sso = self.linked()
        flow = sso.start("github", "pair")["id"]
        self.assertEqual(self.done(sso, flow)["status"], "ok")
        sso.unlink("github")
        self.assertIsNone(sso.consume(flow))


class AtOnce(Base):
    def test_sign_ins_started_together_stay_under_the_cap(self):
        sso = self.linked()

        def slow():
            time.sleep(0.2)
            return {"device_code": "d", "interval": 0.5}
        self.provider(device=slow, token={"error": "authorization_pending"})
        started = []

        def go():
            try:
                started.append(sso.start("github", "pair"))
            except S.SsoError:
                pass
        threads = [threading.Thread(target=go) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(started), S.MAX_PENDING)
        for f in sso.flows.values():
            f["status"] = "stopped"  # let the polling threads go

    def test_a_sign_in_that_could_not_start_takes_no_place(self):
        sso = self.linked()
        self.provider(device={"error": "nope"})
        for _ in range(S.MAX_PENDING + 2):
            with self.assertRaisesRegex(S.SsoError, "nope"):
                sso.start("github", "pair")


class UnlinkedBeforeCollected(Base):
    def test_the_page_is_told_it_was_refused_not_that_it_paired(self):
        self.provider()
        sso = self.linked()
        flow = sso.start("github", "pair")["id"]
        self.assertEqual(self.done(sso, flow)["status"], "ok")
        S.Sso(self.home).unlink("github")  # from the command line, before the page collects
        said = sso.poll(flow)
        self.assertEqual(said["status"], "refused")
        self.assertIn("unlinked", said["why"])
        self.assertIsNone(sso.consume(flow))


class OddSettings(Base):
    def test_a_client_id_or_secret_that_is_not_text_is_refused_not_an_error(self):
        sso = S.Sso(self.home)
        for cid, secret in ((5, None), (["x"], None), ({"a": 1}, None), ("cid", 5), ("cid", ["x"])):
            with self.subTest((cid, secret)), self.assertRaises(S.SsoError):
                sso.configure("google", cid, secret)


class DamagedFile(Base):
    def test_a_damaged_file_means_nothing_is_set_up(self):
        f = self.home / "sso.json"
        for damaged in ("", "{", "[]", "5", '{"github": []}', '{"github": "x"}', '{"github": {"client_id": 5, "id": "1"}}', "[" * 100_000):
            with self.subTest(damaged[:40]):
                f.write_text(damaged)
                sso = S.Sso(self.home)
                self.assertFalse(sso.available()["github"]["available"])
                self.assertIsNone(sso.status()["github"]["linked"])
                sso.unlink("github")
                sso.configure("github", "cid")
                self.assertTrue(S.Sso(self.home).configured("github"))


class CutConnection(Base):
    def answer(self, body=b"", fails=None):
        class Reply:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                if isinstance(fails, http.client.IncompleteRead):
                    raise fails
                return body

        def urlopen(*a, **kw):
            if isinstance(fails, http.client.BadStatusLine):
                raise fails
            return Reply()
        return mock.patch.object(S.request, "urlopen", urlopen)

    def test_an_answer_cut_off_or_of_the_wrong_shape_is_an_error_with_words(self):
        cases = [dict(fails=http.client.IncompleteRead(b"{")), dict(fails=http.client.BadStatusLine("x")),
                 dict(body=b"[]"), dict(body=b'"x"'), dict(body=b"[" * 100_000)]
        for case in cases:
            with self.subTest(str(case)[:60]), self.answer(**case), self.assertRaises(S.SsoError):
                S._call("https://example.test/token", {"a": "b"})


class ThreadThatFails(Base):
    def test_a_link_that_cannot_be_saved_ends_with_an_error(self):
        self.provider()
        sso = S.Sso(self.home)
        sso.configure("github", "cid")
        with mock.patch.object(S, "write_private", side_effect=OSError(28, "No space left on device")):
            st = self.done(sso, sso.start("github", "link")["id"])
        self.assertEqual(st["status"], "error")
        self.assertIsNone(sso.linked("github"))


if __name__ == "__main__":
    unittest.main()
