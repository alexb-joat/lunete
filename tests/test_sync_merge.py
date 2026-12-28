# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Which change wins when two computers changed their settings (25 Dec 2026 hunt): a change made here and not sent yet is
never replaced by an older one, and what arrives is not sent straight back."""
import base64
import json
import time
import unittest
from unittest import mock

from lunete import settings as C
from lunete import sync as S
from lunete.alerts import Alerter
from lunete.settings import Settings
from tests.test_hunt_sync_round2 import PASS, Alerts, Base

DAY = 86400


class Merge(Base):
    def setUp(self):
        super().setUp()
        self.now = time.time()

    def pair(self):
        self.desk, self.laptop = self.computer("desk", "desk"), self.computer("laptop", "laptop")
        self.run_for(30, self.desk, self.laptop)
        return self.desk, self.laptop

    def run_for(self, seconds, *computers):
        for _ in range(int(seconds // S.TICK_S)):
            self.now += S.TICK_S
            for s in computers:
                self.tick(s, self.now)

    def set(self, s, **look):
        s.settings.update({"look": look})

    def get(self, s, *names):
        return tuple(s.settings.data["look"][n] for n in names)

    def copy(self):
        return S.peek(self.desk.backend.read())

    def test_the_open_page_is_told_of_every_arrival_however_close(self):
        desk, laptop = self.pair()
        told = []
        laptop.alerter = Alerter(told.append)
        for size in (18, 20, 18):  # back to an earlier value too
            self.set(desk, font_size=size)
            self.run_for(30, desk)
            before = len(told)
            with self.at(self.now):
                laptop.pull()
            self.assertEqual(self.get(laptop, "font_size"), (size,))
            self.assertEqual([e["data"] for e in told[before:]], [{"reload": True}], size)

    # ----- the same setting on both
    def test_a_change_made_while_the_folder_was_away_wins_over_an_older_one(self):
        desk, laptop = self.pair()
        away = self.folder.with_name("away")
        self.set(desk, font_size=18)
        self.run_for(30, desk)
        self.folder.rename(away)
        self.now += DAY
        self.set(laptop, font_size=14)
        self.run_for(30, laptop)
        self.now += DAY
        laptop = self.computer("laptop", "laptop", setup=False)  # and restarted meanwhile
        self.run_for(30, laptop)
        away.rename(self.folder)
        self.run_for(700, laptop, desk)
        self.assertEqual((self.get(laptop, "font_size"), self.get(desk, "font_size")), ((14,), (14,)))

    def test_a_change_that_waited_does_not_replace_a_later_one(self):
        desk, laptop = self.pair()
        away = self.folder.with_name("away")
        self.folder.rename(away)
        self.set(laptop, font_size=14)
        self.run_for(30, laptop)
        self.now += DAY
        away.rename(self.folder)
        self.set(desk, font_size=18)
        self.run_for(30, desk)
        self.now += DAY
        self.run_for(700, laptop, desk)
        self.assertEqual((self.get(laptop, "font_size"), self.get(desk, "font_size")), ((18,), (18,)))

    def offline_change(self, meanwhile):
        """The laptop, without the folder, switches the single-key shortcuts off and shortens the approval wait; `meanwhile` happens a day later."""
        desk, laptop = self.pair()
        desk.settings.update({"layout": {"single_keys": True}, "usage": {"fresh_threshold": 900000}})
        self.run_for(700, desk, laptop)
        away = self.folder.with_name("away")
        self.folder.rename(away)
        laptop.settings.update({"layout": {"single_keys": False}, "usage": {"fresh_threshold": 15000}})
        self.run_for(30, laptop)
        away.rename(self.folder)
        self.now += DAY
        meanwhile(desk)
        self.now += DAY
        self.run_for(700, laptop, desk)
        return [(s.settings.data["layout"]["single_keys"], s.settings.data["usage"]["fresh_threshold"], *self.get(s, "density"))
                for s in (desk, laptop)]

    def test_an_offline_change_is_not_undone_by_a_change_to_another_setting(self):
        def density(desk):
            self.set(desk, density="compact")
            self.run_for(30, desk)
        self.assertEqual(self.offline_change(density), [(False, 15000, "compact")] * 2)

    def test_an_offline_change_is_not_undone_when_a_third_computer_switches_sync_off(self):
        def third(desk):
            with self.at(self.now):
                self.computer("tablet", "tablet").disconnect()
        self.assertEqual(self.offline_change(third), [(False, 15000, "comfortable")] * 2)

    def test_of_an_offline_changes_settings_only_the_one_changed_later_elsewhere_gives_way(self):
        def session(desk):
            desk.settings.update({"usage": {"fresh_threshold": 30000}})
            self.run_for(30, desk)
        self.assertEqual(self.offline_change(session), [(False, 30000, "comfortable")] * 2)

    def test_a_change_made_just_before_the_five_minute_look_stays(self):
        desk, laptop = self.pair()
        self.set(laptop, font_size=18)
        self.run_for(30, laptop)
        self.set(desk, font_size=20)
        self.now += S.PULL_EVERY_S
        self.run_for(700, desk, laptop)
        self.assertEqual((self.get(laptop, "font_size"), self.get(desk, "font_size")), ((20,), (20,)))

    def test_what_arrives_is_not_sent_straight_back(self):
        desk, laptop = self.pair()
        self.set(desk, font_size=18)
        self.run_for(700, desk, laptop)
        self.assertEqual((self.get(laptop, "font_size"), self.copy()["device"]), ((18,), "desk"))

    def test_two_different_settings_changed_within_five_minutes_both_stay(self):
        desk, laptop = self.pair()
        self.set(desk, font_size=18)
        self.run_for(30, desk)
        self.set(laptop, density="compact")
        self.run_for(30, laptop)
        self.assertEqual(self.get(laptop, "font_size", "density"), (18, "compact"))
        self.assertIn("Settings arrived from 'desk'", laptop.alerter.titles)
        self.run_for(700, desk, laptop)
        self.assertEqual([self.get(s, "font_size", "density") for s in (desk, laptop)], [(18, "compact")] * 2)

    def test_a_city_moves_as_a_whole(self):
        desk, laptop = self.pair()
        self.set(desk, place={"city": "Oslo", "lat": 59.9, "lon": 10.7})
        self.run_for(30, desk)
        self.set(laptop, place={"city": None, "lat": 45.3, "lon": 10.7})
        self.now += S.PULL_EVERY_S
        self.run_for(700, laptop, desk)
        self.assertEqual(self.get(laptop, "place"), self.get(desk, "place"))
        self.assertEqual(self.get(desk, "place")[0], {"city": None, "lat": 45.3, "lon": 10.7})

    # ----- who may write over the copy, and what it says about computers
    def test_a_computer_with_the_old_passphrase_does_not_write_over_the_new_copy(self):
        desk, laptop = self.pair()
        for f in self.folder.iterdir():
            f.unlink()
        desk.disconnect()
        desk.setup("folder", "another passphrase", path=str(self.folder))
        new = desk.backend.read()
        self.set(laptop, font_size=14)
        self.run_for(30, laptop)
        self.assertEqual(desk.backend.read(), new)
        self.assertIn("passphrase", laptop.status()["last_error"] or "")
        self.assertIn("Sync isn't working", laptop.alerter.titles)

    def test_the_ninshubur_address_stays_on_its_computer(self):
        desk, laptop = self.pair()
        desk.settings.update({"nodes": {"ninshubur_url": "http://127.0.0.1:9911/"}})
        laptop.settings.update({"nodes": {"ninshubur_url": "http://127.0.0.1:9922/"}, "look": {"font_size": 18}})
        self.run_for(700, laptop, desk)
        self.assertEqual([s.settings.data["nodes"]["ninshubur_url"] for s in (desk, laptop)],
                         ["http://127.0.0.1:9911/", "http://127.0.0.1:9922/"])
        old = json.loads(json.dumps(desk._payload()))  # 0.8.4 still sends its own
        old["settings"]["nodes"] = {"ninshubur_url": "http://127.0.0.1:9933/"}
        desk.backend.write(S.seal(base64.b64decode(desk.cfg["key"]), base64.b64decode(desk.cfg["salt"]), "old", old, after=self.now + 1,
                                  writer="0" * 16))
        self.assertTrue(desk.pull())
        self.assertEqual(desk.settings.data["nodes"]["ninshubur_url"], "http://127.0.0.1:9911/")

    def test_a_renamed_computer_is_listed_once_and_one_that_disconnected_not_at_all(self):
        desk, laptop = self.pair()
        laptop.setup("folder", PASS, device="travel", path=str(self.folder))
        self.run_for(700, desk)
        self.assertEqual(list(desk.status()["devices"]), ["travel"])
        laptop.disconnect()
        self.run_for(700, desk)
        self.assertEqual(list(desk.status()["devices"]), [])

    def test_joining_a_copy_from_a_newer_version_is_refused_and_leaves_it_alone(self):
        desk = self.computer("desk", "desk")
        payload = json.loads(json.dumps(desk._payload()))
        payload["settings"]["look"]["font_size"] = 20
        payload["settings"]["layout"]["hidden"] = ["a-view-of-the-future"]
        desk.backend.write(S.seal(base64.b64decode(desk.cfg["key"]), base64.b64decode(desk.cfg["salt"]), "new", payload,
                                  after=time.time() + 1, writer="0" * 16))
        held = desk.backend.read()
        laptop = self.computer("laptop", "laptop", setup=False)
        with self.assertRaisesRegex(S.SyncError, "newer Lunete"):
            laptop.setup("folder", PASS, path=str(self.folder))
        self.assertEqual((laptop.configured, laptop.backend, desk.backend.read()), (False, None, held))

    def newer_copy(self, s, **look):
        """A Lunete of a later version, with a view this one doesn't know, writes the copy `s` syncs with."""
        with self.at(self.now):
            payload = json.loads(json.dumps(s._payload()))
        payload["settings"]["look"].update(look)
        payload["settings"]["layout"]["hidden"] = ["a-view-of-the-future"]
        s.backend.write(S.seal(base64.b64decode(s.cfg["key"]), base64.b64decode(s.cfg["salt"]), "new", payload,
                               after=self.now, writer="0" * 16))
        return s.backend.read()

    def test_a_joined_computer_does_not_send_over_a_copy_from_a_newer_version(self):
        desk, laptop = self.pair()
        self.now += 60
        held = self.newer_copy(desk, font_size=20)
        self.set(desk, density="compact")
        self.run_for(1000, desk)
        self.assertEqual(desk.backend.read(), held)
        self.assertIn("newer Lunete", desk.cfg["last_error"])
        self.assertEqual(desk.alerter.titles.count("Settings from another computer couldn't be applied"), 1)
        self.assertEqual(desk.alerter.titles.count("Sync isn't working"), 1)
        desk = self.computer("desk", "desk", setup=False)  # still so after a restart
        self.run_for(700, desk)
        self.assertEqual(desk.backend.read(), held)

    def test_switching_sync_off_and_on_again_does_not_send_over_a_copy_from_a_newer_version(self):
        desk, laptop = self.pair()
        self.now += 60
        self.newer_copy(desk, font_size=20)
        self.run_for(400, laptop)
        with self.at(self.now + 60):
            laptop.disconnect()
            with self.assertRaisesRegex(S.SyncError, "newer Lunete"):
                laptop.setup("folder", PASS, path=str(self.folder))
        sent = S.open_blob(base64.b64decode(desk.cfg["key"]), desk.backend.read())
        self.assertEqual((sent["settings"]["look"]["font_size"], sent["settings"]["layout"]["hidden"]), (20, ["a-view-of-the-future"]))
        self.assertEqual((self.copy()["device"], self.copy()["id"], list(sent["devices"])), ("new", "0" * 16, ["desk"]))

    def test_switching_sync_off_and_on_again_takes_up_what_changed_since_the_last_look(self):
        desk, laptop = self.pair()
        self.set(desk, font_size=18)
        self.run_for(30, desk)
        with self.at(self.now + 1):
            laptop.disconnect()
            laptop.setup("folder", PASS, path=str(self.folder))
        self.run_for(700, desk, laptop)
        self.assertEqual((self.get(laptop, "font_size"), self.get(desk, "font_size")), ((18,), (18,)))

    def test_the_sync_pane_says_that_a_copy_is_refused_and_what_to_do(self):
        desk, laptop = self.pair()
        self.now += 60
        self.newer_copy(desk, font_size=20)
        self.run_for(700, laptop)  # nothing was changed here, so nothing is sent and no push fails
        said = laptop.status()["last_error"]
        self.assertIn("hidden", said)
        self.assertIn("update Lunete here", said)
        laptop.disconnect()
        self.assertIsNone(laptop.status()["last_error"])

    def full_disk(self, s):
        """Lunete can't save the settings of `s`."""
        return mock.patch.object(C, "write_private", side_effect=OSError(28, "No space left on device"))

    def test_a_copy_that_could_not_be_saved_is_taken_at_the_next_try(self):
        desk, laptop = self.pair()
        self.set(desk, font_size=18)
        self.set(laptop, density="compact")
        self.run_for(30, desk)
        with self.full_disk(laptop):
            self.run_for(400, laptop)
            self.assertIn("No space left on device", laptop.status()["last_error"])
            self.assertNotIn("newer Lunete", laptop.status()["last_error"])
            self.assertEqual(laptop.alerter.titles.count("Sync isn't working"), 1)
            self.assertEqual(self.in_the_copy_of(desk), (18, "comfortable"))  # nothing was sent over it
        self.run_for(30, laptop)
        self.assertEqual((self.get(laptop, "font_size", "density"), laptop.status()["last_error"]), ((18, "compact"), None))
        self.assertEqual(self.in_the_copy_of(desk), (18, "compact"))

    def test_joining_with_a_full_disk_says_so_and_sends_nothing(self):
        desk = self.computer("desk", "desk")
        held = desk.backend.read()
        laptop = self.computer("laptop", "laptop", setup=False)
        with self.full_disk(laptop), self.assertRaisesRegex(S.SyncError, "No space left on device"):
            laptop.setup("folder", PASS, path=str(self.folder))
        self.assertEqual((laptop.configured, desk.backend.read()), (False, held))

    def in_the_copy_of(self, s):
        look = S.open_blob(base64.b64decode(s.cfg["key"]), s.backend.read())["settings"]["look"]
        return look["font_size"], look["density"]

    def test_after_its_update_that_computer_takes_the_copy_up_and_sends_its_change(self):
        desk, laptop = self.pair()
        self.now += 60
        self.newer_copy(desk, font_size=20)
        self.set(desk, density="compact")
        self.run_for(400, desk)
        views = (*C.VIEWS, "a-view-of-the-future")
        with mock.patch.object(S, "__version__", "99.0"), mock.patch.object(C, "VIEWS", views):
            desk = self.computer("desk", "desk", setup=False)
            self.run_for(400, desk)
            self.assertEqual(self.get(desk, "font_size", "density"), (20, "compact"))
            self.assertEqual(desk.settings.data["layout"]["hidden"], ["a-view-of-the-future"])
            sent = S.open_blob(base64.b64decode(desk.cfg["key"]), desk.backend.read())["settings"]
        self.assertEqual((sent["look"]["density"], sent["layout"]["hidden"]), ("compact", ["a-view-of-the-future"]))
        self.assertIsNone(desk.cfg["last_error"])

    # ----- 0.8.4 on either side
    def old_sync_json(self, s):
        """sync.json as 0.8.4 leaves it: only a fingerprint of what was sent, which counted the Ninshubur address too."""
        cfg = {k: v for k, v in json.loads(s.file.read_text()).items() if k not in ("base", "changed")}
        sent = S._strip(s.settings.data)
        sent["nodes"]["ninshubur_url"] = s.settings.data["nodes"]["ninshubur_url"]
        cfg["pushed_fp"] = S._fp(sent)
        cfg["sent"] = [S.__version__, cfg["pushed_fp"]]
        s.file.write_text(json.dumps(cfg))

    def test_after_an_upgrade_from_084_a_change_is_kept_too(self):
        desk, laptop = self.pair()
        self.old_sync_json(laptop)
        laptop = S.Syncer(laptop.home, Settings(laptop.home / "settings.json"), Alerts(), device="laptop")
        self.run_for(30, laptop)
        self.set(desk, font_size=18)
        self.run_for(30, desk)
        self.set(laptop, density="compact")
        self.now += S.PULL_EVERY_S
        self.run_for(700, laptop, desk)
        self.assertEqual([self.get(s, "font_size", "density") for s in (desk, laptop)], [(18, "compact")] * 2)

    def test_an_upgrade_from_084_does_not_send_over_a_newer_copy(self):
        desk, laptop = self.pair()
        self.old_sync_json(laptop)
        self.set(desk, font_size=18)
        self.run_for(30, desk)  # the laptop hasn't looked since
        laptop = S.Syncer(laptop.home, Settings(laptop.home / "settings.json"), Alerts(), device="laptop")
        self.run_for(700, laptop, desk)
        self.assertEqual([self.get(s, "font_size") for s in (desk, laptop)], [(18,)] * 2)

    def test_a_copy_written_by_084_is_read_and_the_change_here_stays(self):
        desk, _ = self.pair()
        self.set(desk, density="compact")
        old = json.loads(json.dumps(desk._payload()))
        old["settings"]["look"].update(font_size=18, density="comfortable")
        text = S.seal(base64.b64decode(desk.cfg["key"]), base64.b64decode(desk.cfg["salt"]), "old", old, after=self.now, writer="0" * 16)
        desk.backend.write(text)
        self.now += S.PULL_EVERY_S
        self.run_for(30, desk)
        self.assertEqual(self.get(desk, "font_size", "density"), (18, "compact"))

    def test_the_copy_keeps_the_shape_084_reads(self):
        desk, laptop = self.pair()
        self.set(desk, font_size=18)
        self.run_for(700, desk, laptop)
        self.set(laptop, density="compact")
        self.run_for(700, desk, laptop)
        text = desk.backend.read()
        payload = S.open_blob(S.derive_key(PASS, S.peek(text)["salt"]), text)
        self.assertEqual(set(payload), {"settings", "later_settings", "devices"})
        self.assertEqual(set(json.loads(text)["aad"]), {"v", "device", "updated", "id"})
        self.assertEqual((payload["settings"]["look"]["font_size"], payload["settings"]["look"]["density"]), (18, "compact"))


if __name__ == "__main__":
    unittest.main()
