"""What a destructive rm would delete, measured without running anything (lunete/gate_preview.py)."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate, gate_preview


class PreviewTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="lunete-preview-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.cwd = self.dir / "shop"
        (self.cwd / "build" / "deep").mkdir(parents=True)
        (self.cwd / "build" / "a.txt").write_bytes(b"x" * 100)
        (self.cwd / "build" / "deep" / "b.txt").write_bytes(b"y" * 50)
        (self.cwd / "keep.txt").write_text("keep")

    def test_a_folder_is_named_and_everything_inside_it_counted(self):
        p = gate_preview.preview("rm -rf build", str(self.cwd))
        self.assertEqual(p["names"], ["build/"])
        self.assertEqual((p["more"], p["partial"]), (0, False))
        self.assertEqual(p["items"], 4)  # build, deep, a.txt, b.txt
        self.assertGreaterEqual(p["bytes"], 150)
        self.assertTrue((self.cwd / "build" / "a.txt").exists())  # nothing was deleted

    def test_it_follows_cd_tilde_globs_and_quotes_the_way_the_shell_does(self):
        p = gate_preview.preview(f"cd {self.cwd} && rm -rf 'build' ./keep.*", str(self.dir))  # named from where the request came
        self.assertEqual(sorted(p["names"]), ["shop/build/", "shop/keep.txt"])
        with mock.patch.dict(os.environ, {"HOME": str(self.dir)}):
            for cmd in ("rm -rf ~/shop/build", "rm -rf $HOME/shop/build", "rm -rf ${HOME}/shop/build"):
                q = gate_preview.preview(cmd, "/elsewhere")
                self.assertEqual(q["names"], ["~/shop/build/"], cmd)
        self.assertEqual(gate_preview.preview("rm -rf build/*", str(self.cwd))["names"], ["build/a.txt", "build/deep/"])

    def test_wrappers_flags_and_double_dash(self):
        self.assertEqual(gate_preview.preview("sudo rm -rf -- build", str(self.cwd))["names"], ["build/"])
        self.assertEqual(gate_preview.preview("rm -r -f build; ls", str(self.cwd))["names"], ["build/"])

    def test_a_missing_path_is_said_so_and_nothing_to_measure_is_still_a_preview(self):
        p = gate_preview.preview("rm -rf nothing-here", str(self.cwd))
        self.assertEqual((p["names"], p["items"], p["missing"]), ([], 0, ["nothing-here"]))

    def test_what_cannot_be_told_without_running_something_gives_no_preview(self):
        for cmd in ("rm -rf $(cat list)", "rm -rf `pwd`", "rm -rf $TARGET", "rm -rf {a,b}", "cd - && rm -rf build", "rm -rf 'unclosed"):
            self.assertIsNone(gate_preview.preview(cmd, str(self.cwd)), cmd)
        self.assertIsNone(gate_preview.preview("ls build", str(self.cwd)))  # no rm at all

    def test_symlinks_are_counted_and_never_followed(self):
        outside = self.dir / "outside"
        outside.mkdir()
        for i in range(30):
            (outside / f"f{i}").write_text("data")
        (self.cwd / "build" / "link").symlink_to(outside, target_is_directory=True)
        p = gate_preview.preview("rm -rf build", str(self.cwd))
        self.assertEqual(p["items"], 5)  # the link is one entry; the 30 files behind it are not counted
        self.assertEqual(gate_preview.preview("rm -rf build/link", str(self.cwd))["items"], 1)  # rm removes the link itself

    def test_it_stops_at_the_entry_cap_and_says_at_least(self):
        big = self.cwd / "big"
        big.mkdir()
        for i in range(40):
            (big / f"f{i}").write_text("x")
        p = gate_preview.measure([str(big)], str(self.cwd), entries=10)
        self.assertTrue(p["partial"])
        self.assertLessEqual(p["items"], 10)

    def test_it_stops_at_the_time_cap(self):
        ticks = iter([0.0, 0.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0])
        with mock.patch.object(gate_preview.time, "monotonic", lambda: next(ticks, 9.0)):
            p = gate_preview.measure([str(self.cwd / "build")], str(self.cwd), seconds=1.0)
        self.assertTrue(p["partial"])

    def test_more_than_ten_things_names_ten_and_counts_the_rest(self):
        for i in range(14):
            (self.cwd / f"t{i:02}.tmp").write_text("x")
        p = gate_preview.preview("rm -rf *.tmp", str(self.cwd))
        self.assertEqual((len(p["names"]), p["more"], p["items"]), (10, 4, 14))

    def test_a_secret_in_a_file_name_is_masked(self):
        secret = "sk-ant-api03-SUPERSECRETVALUE1234567890abcdef"
        (self.cwd / f"{secret}.txt").write_text("x")
        p = gate_preview.preview(f"rm -rf {secret}.txt", str(self.cwd))
        self.assertNotIn("SUPERSECRETVALUE", str(p))

    def test_only_the_rm_rule_gets_a_preview_in_a_request(self):
        rm = gate.Request({"command": "rm -rf build", "cwd": str(self.cwd), "session_id": "s"}, 5)
        self.assertEqual(rm.view(True)["preview"]["names"], ["build/"])
        self.assertIsNone(gate.Request({"command": "sudo ls build", "cwd": str(self.cwd), "session_id": "s"}, 5).view(True)["preview"])
        self.assertIsNone(gate.Request({"command": "rm -rf $(cat x)", "cwd": str(self.cwd), "session_id": "s"}, 5).view(True)["preview"])
        with mock.patch.object(gate, "preview", side_effect=RuntimeError("bug")):  # a bug in the measuring never blocks the request
            self.assertIsNone(gate.Request({"command": "rm -rf build", "cwd": str(self.cwd), "session_id": "s"}, 5).view(True)["preview"])


if __name__ == "__main__":
    unittest.main()
