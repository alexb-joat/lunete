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


if __name__ == "__main__":
    unittest.main()
