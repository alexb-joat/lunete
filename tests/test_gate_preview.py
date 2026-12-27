# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""What a destructive rm would delete, measured without running anything (lunete/gate_preview.py)."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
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
        p = gate_preview.preview(f"cd {self.cwd.as_posix()} && rm -rf 'build' ./keep.*", str(self.dir))  # named from where the request came
        self.assertEqual(sorted(p["names"]), ["shop/build/", "shop/keep.txt"])
        with mock.patch.dict(os.environ, {"HOME": str(self.dir), "USERPROFILE": str(self.dir)}):  # Windows' home is USERPROFILE
            for cmd in ("rm -rf ~/shop/build", "rm -rf $HOME/shop/build", "rm -rf ${HOME}/shop/build"):
                q = gate_preview.preview(cmd, str(self.dir / "elsewhere"))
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


NODE = shutil.which("node")


@unittest.skipIf(not NODE and not os.environ.get("CI"), "Node is not installed here, so the page's card can't run (CI has it)")
class CardWordsTest(unittest.TestCase):
    """`gatePreview` in app.js, cut out of the file and run in Node with a stand-in that keeps only the text."""

    def said(self, view: dict) -> str:
        app = (Path(gate.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
        found = re.search(r"^function gatePreview\(.*?^}$", app, re.M | re.S)
        self.assertIsNotNone(found, "gatePreview is in app.js")
        order = re.findall(r"^const (?:RTL_RUN|inOrder) = .*$", app, re.M)
        self.assertEqual(len(order), 2, "the two lines that keep names in order are in app.js")
        script = ("const h = (t, a, ...kids) => [(a || {}).text || '', ...kids.flat(9)].filter(Boolean).join('');"
                  "const sizeText = n => n + ' B'; const logWhen = at => 'clock ' + at;\n"
                  + "\n".join([*order, found.group(0)]) + f"\nprocess.stdout.write([gatePreview({json.dumps(view)})].flat(9).filter(Boolean).join(' '));")
        out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout

    def card(self, command: str) -> str:
        folder = Path(tempfile.mkdtemp(prefix="lunete-preview-"))
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "build").mkdir()
        (folder / "keep").mkdir()
        return self.said(gate.Request({"command": command, "cwd": str(folder), "session_id": "s"}, 5).view(True))

    def test_a_delete_that_cant_be_measured_says_so(self):
        for command in ("rm -rf $TARGET", "test -d nothing && cd build; rm -rf keep", "source env.sh; rm -rf build"):
            self.assertIn("Lunete can't tell what this would delete", self.card(command), command)

    def test_a_command_of_another_rule_says_nothing_about_deleting(self):
        self.assertEqual(self.card("sudo ls build"), "")

    def test_a_list_that_may_be_incomplete_says_so(self):
        warning = "This command may delete more than is listed here"
        for command in ("rm -rf build && nice -n 5 rm -rf keep", "rm -rf nothing-here; bash -c 'rm -rf keep'"):
            self.assertIn(warning, self.card(command), command)
        self.assertNotIn(warning, self.card("rm -rf build keep"))

    def test_it_says_when_it_was_measured(self):
        view = {"created": 1000.5, "preview": {"names": ["build/"], "more": 0, "items": 1, "bytes": 0, "partial": False, "missing": []}}
        said = self.said(view)
        self.assertIn("measured at clock 1000500, when it was asked", said)  # the card can wait for half an hour
        self.assertNotIn("now", said)

    def test_a_measured_one_names_it(self):
        said = self.card("rm -rf build")
        self.assertIn("It would delete", said)
        self.assertIn("build/", said)
        self.assertNotIn("can't", said)


class ShellMeaningTest(unittest.TestCase):
    """Finding 5: the preview names what the shell would pass to rm, or nothing. Never a guess."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="lunete-preview-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.cwd = self.dir / "shop"
        (self.cwd / "build").mkdir(parents=True)
        (self.cwd / "build" / "a.txt").write_text("x")
        (self.cwd / "other").mkdir()
        (self.cwd / "a-star").mkdir()
        (self.dir / "tmp").mkdir()
        # A home that is above none of these folders, wherever the temp folder is: under home they'd be shown as ~/…
        home = str(self.dir / "home")
        patch = mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home})  # Windows' home is USERPROFILE
        patch.start()
        self.addCleanup(patch.stop)

    def names(self, command, cwd=None):
        p = gate_preview.preview(command, str(self.cwd) if cwd is None else cwd)
        return None if p is None else p["names"] + p["missing"]

    def test_a_redirect_gives_no_preview_rather_than_the_target_of_the_redirect(self):
        self.assertEqual(self.names("rm -rf build"), ["build/"])  # the plain command still previews
        for cmd in ("rm -rf build 2>/dev/null", "rm -rf build > /dev/null", "rm -rf build >> log.txt", "rm -rf build &> out",
                    "rm -rf build 2>&1", "rm -rf build < input", "rm -rf build <<EOF", "rm -rf build 1>/dev/null 2>&1"):
            self.assertIsNone(self.names(cmd), cmd)

    def test_a_setting_that_changes_where_cd_goes_or_what_a_pattern_means_gives_no_preview(self):
        self.assertEqual(self.names("set -e; rm -rf build"), ["build/"])
        for cmd in (f"export CDPATH={self.dir}; cd other && rm -rf x", f"CDPATH={self.dir}; cd other && rm -rf x",
                    f"CDPATH={self.dir} cd other && rm -rf x", "set -f; rm -rf *", "set -ef; rm -rf *", "set -o noglob; rm -rf *"):
            self.assertIsNone(self.names(cmd), cmd)

    def test_a_newline_gives_no_preview_because_the_shell_runs_each_line_in_turn(self):
        for cmd in (f"rm -rf build\ncd {self.dir / 'tmp'}\nrm -rf *", "rm -rf build\n", "rm -rf build\r\nls", "ls\nrm -rf build"):
            self.assertIsNone(self.names(cmd), repr(cmd))

    def test_a_subshell_or_backticks_give_no_preview(self):
        for cmd in (f"(cd {self.dir / 'tmp'} && true); rm -rf x", "(rm -rf build)", "rm -rf $(echo build)", "rm -rf `echo build`",
                    "echo `date`; rm -rf build", "rm -rf build; (ls)", "f() { rm -rf build; }; f", "{ cd /tmp; rm -rf x; }"):
            self.assertIsNone(self.names(cmd), cmd)

    def test_no_working_folder_gives_no_preview_rather_than_a_folder_called_build_at_the_root(self):
        for cwd in ("", "build", "relative/dir"):
            self.assertIsNone(self.names("rm -rf build", cwd), repr(cwd))
        self.assertIsNone(gate_preview.preview("rm -rf build", None))

    def test_a_variable_other_than_exactly_home_gives_no_preview(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.dir), "USERPROFILE": str(self.dir)}):
            for cmd in ("rm -rf $HOMEX/z", "rm -rf ${HOMEX}/z", "rm -rf $HOME_X/z", "rm -rf $HOME2", "rm -rf $USER", "rm -rf ${HOME:-x}/z",
                        "rm -rf $HOME$X", "HOME=/tmp rm -rf ~/x", "rm -rf $'build'", "rm -rf $1"):
                self.assertIsNone(self.names(cmd), cmd)
            self.assertEqual(self.names("rm -rf '$HOME/shop/build'"), ["$HOME/shop/build"])  # single quotes: a literal name, not the home folder
            self.assertEqual(self.names("rm -rf $HOME/shop/build", str(self.dir / "elsewhere")), ["~/shop/build/"])  # exactly $HOME, and ${HOME}, still do
            self.assertEqual(self.names('rm -rf "${HOME}/shop/build"', str(self.dir / "elsewhere")), ["~/shop/build/"])

    def test_a_quoted_glob_gives_no_preview_and_is_never_globbed(self):
        for cmd in ("rm -rf 'a*'", 'rm -rf "a*"', r"rm -rf a\*", "rm -rf 'a?' b", "rm -rf '[ab]'"):
            self.assertIsNone(self.names(cmd), cmd)
        self.assertEqual(self.names("rm -rf a-*"), ["a-star/"])  # an unquoted one is the shell's to expand

    def test_a_cd_that_may_not_reach_the_rm_gives_no_preview(self):
        tmp = (self.dir / "tmp").as_posix()  # the command is bash's, so its paths use "/" on Windows too
        for cmd in (f"cd {tmp} || rm -rf x", f"cd {tmp} | rm -rf x", f"cd {tmp} & rm -rf x", f"pushd {tmp} && rm -rf x"):
            self.assertIsNone(self.names(cmd), cmd)
        (self.dir / "tmp" / "x").mkdir()
        self.assertEqual(self.names(f"cd {tmp} && rm -rf x"), [f"{tmp}/x/"])  # a cd that does reach the rm still counts
        self.assertEqual(self.names(f"cd {tmp}; rm -rf x"), [f"{tmp}/x/"])

    def test_a_long_path_is_named_in_full_not_taken_for_a_key(self):
        deep = self.dir / "a-folder-with-a-longish-name" / "and-another-one-inside-it" / "x"  # over 40 letters, dashes and slashes
        deep.mkdir(parents=True)
        shown = self.names(f"rm -rf {deep.as_posix()}")
        self.assertEqual(shown, [deep.as_posix() + "/"])
        self.assertNotIn("•••", str(shown))

    def test_a_comment_ends_the_command(self):
        self.assertEqual(self.names("rm -rf build # and then *"), ["build/"])


class BudgetTest(unittest.TestCase):
    """Finding 6: one time and entry budget for the whole preview, glob expansion included, on a thread that can be left behind."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="lunete-preview-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        for a in range(12):
            for b in range(12):
                (self.dir / f"d{a:02}" / f"e{b:02}").mkdir(parents=True)

    def test_a_glob_over_a_big_tree_stops_at_the_entry_cap_and_says_at_least(self):
        seen = []
        real = gate_preview.glob.iglob

        def counting(pattern, **kw):
            for m in real(pattern, **kw):
                seen.append(m)
                yield m
        with mock.patch.object(gate_preview.glob, "iglob", counting):
            p = gate_preview.preview("rm -rf d*/e*", str(self.dir), entries=20)
        self.assertTrue(p["partial"])  # the card says "at least"
        self.assertLessEqual(p["items"], 20)
        self.assertLessEqual(len(seen), 25)  # the expansion itself stopped, it didn't list all 144 first
        self.assertLessEqual(len(p["names"]), 10)

    def test_the_expansion_stops_at_the_time_cap_too(self):
        ticks = iter([0.0, 0.0, 0.0, 5.0])
        with mock.patch.object(gate_preview.time, "monotonic", lambda: next(ticks, 9.0)):
            p = gate_preview.preview("rm -rf d*/e*", str(self.dir), seconds=1.0)
        self.assertTrue(p is None or p["partial"])

    def test_a_hung_mount_gives_no_preview_and_the_request_is_not_held_up(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def hangs(*a, **kw):
            release.wait(20)
            return []
        with mock.patch.object(gate_preview, "operands", hangs):
            t = time.time()
            self.assertIsNone(gate_preview.preview("rm -rf build", str(self.dir), join=0.3))
            self.assertLess(time.time() - t, 2)
        with mock.patch.object(gate_preview, "operands", hangs), mock.patch.object(gate_preview, "JOIN_SECONDS", 0.3):
            t = time.time()
            request = gate.Request({"command": "rm -rf build", "cwd": str(self.dir), "session_id": "s"}, 5)
            self.assertLess(time.time() - t, 2)  # a hold starts on time
            self.assertIsNone(request.preview)

    def test_the_request_does_not_rest_on_a_timed_thread_join(self):
        """CPython 3.13 and early 3.14 can turn Thread.join(timeout) into an endless wait (python/cpython#161712)."""
        release = threading.Event()
        self.addCleanup(release.set)

        def hangs(*a, **kw):
            release.wait(5)
            return []
        join = threading.Thread.join
        with mock.patch.object(gate_preview, "operands", hangs), \
                mock.patch.object(threading.Thread, "join", lambda thread, timeout=None: join(thread)):
            t = time.time()
            self.assertIsNone(gate_preview.preview("rm -rf build", str(self.dir), join=0.3))
            self.assertLess(time.time() - t, 2)


if __name__ == "__main__":
    unittest.main()
