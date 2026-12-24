# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Sync, 24 Dec 2026 hunt: a restart, computers whose clocks disagree, a carrier that keeps failing, odd input."""
import base64
import http.client
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import sync as S
from lunete.auth import Owner
from lunete.settings import Settings

PASS = "a long passphrase"


class Alerts:
    def __init__(self):
        self.titles = []

    def raise_(self, severity, source, title, detail="", **kw):
        self.titles.append(title)


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.folder = self.root / "shared"
        self.folder.mkdir()

    def computer(self, home, name, setup=True):
        h = self.root / home
        h.mkdir(exist_ok=True)
        Owner(h)
        s = S.Syncer(h, Settings(h / "settings.json"), Alerts(), device=name)
        if setup:
            s.setup("folder", PASS, path=str(self.folder))
        return s

    def brightness(self, s, value=None):
        if value is not None:
            s.settings.update({"look": {**s.settings.data["look"], "brightness": value}})
        return s.settings.data["look"]["brightness"]

    def at(self, when):
        return mock.patch.object(S.time, "time", return_value=when)

    def tick(self, s, at):
        with self.at(at):
            s.tick()

    def in_the_copy(self, s):
        text = s.backend.read()
        return S.open_blob(base64.b64decode(s.cfg["key"]), text)["settings"]["look"]["brightness"]


class Coverage(Base):
    def test_a_change_made_just_before_a_restart_is_still_sent(self):
        a = self.computer("a", "A")
        self.brightness(a, 17)
        again = self.computer("a", "A", setup=False)
        t = again.cfg["last_push"]
        self.tick(again, t + 20)
        self.tick(again, t + 35)
        self.assertEqual(self.in_the_copy(again), 17)


if __name__ == "__main__":
    unittest.main()
