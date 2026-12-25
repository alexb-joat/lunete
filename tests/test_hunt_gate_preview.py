# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, gate round 1 (16 Dec 2026): the preview of what an `rm` would delete.

The rule: the preview names what the shell would pass to rm, or it names nothing at all. A preview that shows a
different place from the one the command deletes is worse than none, because the person decides by it. The command is
only parsed here, never run; the folders are temporary.
"""
from __future__ import annotations

import glob
import os
import random
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate_preview as gp


class Tree(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp(prefix="lunete-preview-")).resolve()
        self.addCleanup(shutil.rmtree, d, True)
        self.cwd = d / "work"
        (self.cwd / "sub" / "deep").mkdir(parents=True)
        (self.cwd / "other").mkdir()
        (self.cwd / "x").write_text("x")
        (self.cwd / "y").write_text("y")
        (self.cwd / "sub" / "x").write_text("sub x")
        (self.cwd / "sub" / "deep" / "f").write_text("f")
        (self.cwd / "other" / "z").write_text("z")
        (d / "elsewhere").mkdir()
        (d / "elsewhere" / "inner").mkdir()
        (d / "elsewhere" / "x").write_text("elsewhere x")
        self.root = d

    def paths(self, command: str) -> list[str] | None:
        """Absolute paths the preview would measure, relative to the work folder, or None when it names nothing."""
        try:
            found = gp.operands(command, str(self.cwd))
        except gp.Unknown:
            return None
        return [os.path.relpath(p, self.cwd).replace(os.sep, "/") for p in found]  # one spelling on every system


class WhatTheShellPassesTest(Tree):
    def test_plain_lists_and_separators_name_every_rm(self):
        for command, want in (("rm -rf x y", ["x", "y"]), ("rm -rf x; rm -rf y", ["x", "y"]), ("rm -rf x && rm -rf y", ["x", "y"]),
                              ("true || rm -rf x", ["x"]), ("echo | rm -rf x", ["x"]), ("rm -rf x & rm -rf y", ["x", "y"]),
                              ("rm -rf x y x", ["x", "y"]), ("sudo rm -rf x", ["x"]), ("env A=1 rm -rf x", ["x"]), ("A=1 B=2 rm -rf x", ["x"]),
                              ("command rm -rf x", ["x"]), ("nohup rm -rf x", ["x"]), ("/bin/rm -rf x", ["x"]), ("\\rm -rf x", ["x"]),
                              ("rm -rf -- -x y", ["-x", "y"]), ("rm -rf x -- -y", ["x", "-y"]), ("rm x -rf", ["x"]), ("rm -r -f x", ["x"]),
                              ("rm -rf a\\ b", ["a b"]), ("rm -rf 'a b' \"c d\"", ["a b", "c d"]), ("rm -rf x # y", ["x"]), ("rm -rf x#y", ["x#y"]),
                              ("rm -rf sub/../x", ["x"]), ("rm -rf ./x", ["x"]), ("rm -rf x/", ["x"]), ("rm -rf sub/deep/..", ["sub"])):
            self.assertEqual(self.paths(command), want, command)

    def test_cd_moves_the_folder_for_what_follows(self):
        for command, want in (("cd sub && rm -rf x", ["sub/x"]), ("cd sub; rm -rf x", ["sub/x"]), ("cd sub && cd deep && rm -rf f", ["sub/deep/f"]),
                              ("cd sub && cd .. && rm -rf x", ["x"]), ("cd other; rm -rf z; cd ..; rm -rf y", ["other/z", "y"]),
                              ("cd " + "/x" * 0 + "sub && rm -rf x y", ["sub/x", "sub/y"])):
            self.assertEqual(self.paths(command), want, command)

    def test_what_the_shell_decides_later_is_never_guessed(self):
        for command in ("rm -rf $X", "rm -rf ${X}", "rm -rf $HOMEX", "rm -rf $(echo x)", "rm -rf `echo x`", "rm -rf x\nrm -rf y", "rm -rf x > log",
                        "rm -rf x 2>&1", "(rm -rf x)", "{ rm -rf x; }", "if true; then rm -rf x; fi", "for i in 1; do rm -rf x; done",
                        "! rm -rf x", "rm -rf {x,y}", "rm -rf '*'", 'rm -rf "x*"', "rm -rf ~root", "rm -rf ~+", "cd -; rm -rf x", "cd; rm -rf x",
                        "cd sub || rm -rf x", "cd sub | rm -rf x", "cd sub & rm -rf x", "pushd sub; rm -rf x", "cd *; rm -rf x", "cd a b; rm -rf x",
                        "rm -rf x\\", "rm -rf 'x", 'rm -rf "x', "HOME=/tmp rm -rf ~", "rm -rf x <<EOF", "rm -rf $'x'", "rm -rf \\$HOME"):
            if command == "rm -rf \\$HOME":
                continue  # an escaped dollar is the text $HOME: a path of that name, which is known
            self.assertIsNone(self.paths(command), command)

    def test_a_cd_into_a_folder_that_isnt_there_is_never_guessed(self):
        # `cd nope; rm -rf x` runs the rm in the folder it started in, because the `;` doesn't care that cd failed
        self.assertIsNone(self.paths("cd nope; rm -rf x"))
        self.assertIsNone(self.paths("cd nope && rm -rf x"))
        self.assertIsNone(self.paths("mkdir made && cd made && rm -rf x"))

    def test_dot_dot_after_a_link_goes_where_the_system_goes_not_where_the_text_says(self):
        os.symlink(self.root / "elsewhere" / "inner", self.cwd / "link")
        # the system resolves link/.. to elsewhere, not to the work folder
        self.assertIsNone(self.paths("rm -rf link/../x"))
        self.assertIsNone(self.paths("cd link && rm -rf ../x"))
        self.assertIsNone(self.paths("cd link/.. && rm -rf x"))
        self.assertIsNone(self.paths("cd link; cd ..; rm -rf x"))
        self.assertEqual(self.paths("rm -rf link"), ["link"])  # the link itself, which is what rm removes
        self.assertEqual(self.paths("rm -rf sub/../x"), ["x"])  # a real folder: the text is right

    def test_home_is_only_the_variable_and_tilde_forms_it_knows(self):
        home = os.path.expanduser("~")
        want = [home]
        for command in ("rm -rf ~", "rm -rf $HOME", "rm -rf ${HOME}", 'rm -rf "$HOME"', 'rm -rf "${HOME}"'):
            self.assertEqual(gp.operands(command, str(self.cwd)), want, command)
        self.assertEqual(gp.operands("rm -rf ~/x", str(self.cwd)), [os.path.join(home, "x")])


class TheFolderIsNotSureTest(Tree):
    """Bug hunt, 25 Dec 2026: the card named `sub/x` while the shell deleted `x`."""

    def test_a_cd_that_may_not_have_run_names_no_folder_after_a_semicolon(self):
        for command in ("test -d nothing && cd sub; rm -rf x", "false && cd sub ; rm -rf x", "test -d sub && cd sub && ls; rm -rf x",
                        "cd sub && test -f nothing && cd deep; rm -rf f", "true && test -d a && cd sub; rm -rf *",
                        "test -d a && command cd sub; rm -rf x", "sudo cd sub; rm -rf x", "command cd sub || rm -rf x"):
            self.assertIsNone(self.paths(command), command)

    def test_what_runs_only_after_the_cd_is_still_named(self):
        for command, want in (("test -d sub && cd sub && rm -rf x", ["sub/x"]), ("test -d sub && cd sub && ls && rm -rf x; ls", ["sub/x"]),
                              ("cd sub && cd deep; rm -rf f", ["sub/deep/f"]), ("cd sub && ls; rm -rf x", ["sub/x"]),
                              ("echo start && cd sub; rm -rf x", ["sub/x"]), ("true && cd sub; rm -rf x", ["sub/x"]),
                              ("export A=1 && cd sub; rm -rf x", ["sub/x"]), ("test -d a; cd sub; rm -rf x", ["sub/x"]),
                              ("command cd sub; rm -rf x", ["sub/x"])):
            self.assertEqual(self.paths(command), want, command)

    def test_an_absolute_name_needs_no_folder(self):
        x, work = (self.root / "elsewhere" / "x").as_posix(), self.cwd.as_posix()
        for command in (f"test -d a && cd sub; rm -rf {x}", f"source env.sh && rm -rf {x}", f"test -d a && cd sub; cd {work}; rm -rf {x}"):
            self.assertEqual(gp.operands(command, str(self.cwd)), [os.path.normpath(x)], command)

    def test_a_cd_after_the_delete_takes_no_name_away(self):
        for command in ("rm -rf x; source env.sh && cd ..", "rm -rf x; test -d sub && cd sub; cd ..", "rm -rf x; ls && cd sub; cd deep && ls"):
            self.assertEqual(self.paths(command), ["x"], command)
        for command in ("rm -rf x; source env.sh && cd ..; rm -rf y", "test -d sub && cd sub; cd ..; rm -rf x"):
            self.assertIsNone(self.paths(command), command)

    def test_eval_and_source_can_move_the_folder_so_no_name_in_it_is_shown(self):
        for command in ("eval 'cd sub'; rm -rf x", "source env.sh && rm -rf x", ". ./env.sh; rm -rf x", "source env.sh; rm -rf ~/x",
                        "source env.sh; rm -rf *", "source env.sh; cd sub; rm -rf x"):
            self.assertIsNone(self.paths(command), command)

    def test_a_home_the_command_changes_names_nothing_in_it(self):
        for command in ("export HOME=$HOME/play/sub; rm -rf $HOME/data", "export HOME=/tmp; rm -rf ~/data", 'declare HOME=/tmp; rm -rf "${HOME}/data"',
                        "unset HOME; rm -rf ~/data", "export HOME=/tmp; cd ~; rm -rf x", "read HOME; rm -rf ~", "HOME+=/x; rm -rf ~/data"):
            self.assertIsNone(self.paths(command), command)
        self.assertEqual(self.paths("export HOME=/tmp; rm -rf x"), ["x"])  # not in the home folder: still known
        self.assertEqual(gp.operands("export HOMEBREW=1; rm -rf ~/x", str(self.cwd)), [os.path.join(os.path.expanduser("~"), "x")])


class NotEverythingIsListedTest(Tree):
    """Bug hunt, 25 Dec 2026: `rm -rf x && nice -n 5 rm -rf y` listed x alone, as if that were all."""

    def unseen(self, command: str) -> bool:
        out = gp.preview(command, str(self.cwd))
        self.assertIsNotNone(out, command)
        self.assertEqual(out["names"], ["x"], command)  # what can be measured is still measured
        return out["unseen"]

    def test_a_delete_the_card_does_not_list_is_said(self):
        for other in ("nice -n 5 rm -rf y", "timeout 5 rm -rf y", "env -i rm -rf y", "sudo -n rm -rf y", "ls | xargs -I@ rm -rf @",
                      "find . -name y -exec rm -rf {} +", "find . -name y -delete", "bash -c 'rm -rf y'", "sh -c \"cd sub; r''m -rf x\"",
                      "eval 'rm -rf y'", "echo 'rm -rf y' | sh", "/usr/bin/env -i /bin/rm -rf y", "rmdir sub", "sudo unlink y", "git clean -fd",
                      "git -C sub clean -fd", "git rm -rf y"):
            self.assertTrue(self.unseen(f"rm -rf x && {other}"), other)

    def test_a_complete_list_carries_no_warning(self):
        for command in ("rm -rf x", "sudo rm -rf x", "rm -rf x; ls", "rm -rf x && make clean", "rm -rf x && echo 'rm is done'", "rm -rf x && grep -rn rm sub",
                        "rm -rf x && git commit -m 'rm the old build'", "rm -rf x && docker run --rm image", "rm -rf x && cat rm.txt no-rm",
                        "cd sub && cd .. && rm -rf x", "rm -rf x # then rm -rf y"):
            self.assertFalse(self.unseen(command), command)

    def test_a_delete_it_can_only_partly_read_names_nothing_when_nothing_was_read(self):
        self.assertIsNone(gp.preview("nice -n 5 rm -rf y", str(self.cwd)))

    def test_shopt_can_make_a_pattern_take_more(self):
        self.assertIsNone(self.paths("shopt -s dotglob; rm -rf *"))
        self.assertEqual(self.paths("shopt -s dotglob; rm -rf x"), ["x"])


class GlobsTest(Tree):
    def test_a_pattern_is_expanded_in_the_folder_the_cd_led_to(self):
        self.assertEqual(self.paths("rm -rf *"), ["other", "sub", "x", "y"])
        self.assertEqual(self.paths("cd sub && rm -rf *"), ["sub/deep", "sub/x"])
        self.assertEqual(self.paths("rm -rf [xy]"), ["x", "y"])
        self.assertEqual(self.paths("rm -rf ?"), ["x", "y"])

    def test_a_pattern_that_matches_nothing_is_passed_as_it_is(self):
        self.assertEqual(self.paths("rm -rf nomatch*"), ["nomatch*"])

    def test_a_dot_pattern_names_no_dot_and_dot_dot(self):
        (self.cwd / ".hidden").write_text("h")
        got = self.paths("rm -rf .*")
        self.assertNotIn(".", got)
        self.assertNotIn("..", got)

    def test_a_huge_number_of_matches_is_cut_by_the_budget_and_says_so(self):
        big = self.cwd / "many"
        big.mkdir()
        for i in range(300):
            (big / f"f{i}").write_text("")
        out = gp.preview("rm -rf many/*", str(self.cwd), entries=100)
        self.assertIsNotNone(out)
        self.assertTrue(out["partial"])
        self.assertLessEqual(len(out["names"]), gp.MAX_NAMES)


class MeasureTest(Tree):
    def test_counts_and_sizes_are_what_is_on_the_disk(self):
        out = gp.preview("rm -rf sub", str(self.cwd))
        self.assertEqual(out["names"], ["sub/"])
        self.assertEqual((out["items"], out["bytes"], out["partial"], out["missing"]), (4, len("sub x") + 1, False, []))

    def test_a_missing_path_is_said_not_counted(self):
        out = gp.preview("rm -rf x nope", str(self.cwd))
        self.assertEqual((out["names"], out["missing"], out["items"]), (["x"], ["nope"], 1))

    def test_only_missing_paths_still_say_so(self):
        out = gp.preview("rm -rf nope", str(self.cwd))
        self.assertEqual((out["names"], out["missing"], out["items"]), ([], ["nope"], 0))

    def test_a_link_is_counted_once_and_never_followed(self):
        (self.cwd / "loop").symlink_to(self.cwd)  # a loop back to the folder itself
        (self.cwd / "far").symlink_to(self.root / "elsewhere")
        out = gp.preview("rm -rf loop far", str(self.cwd))
        self.assertEqual((out["items"], out["partial"]), (2, False))

    def test_a_loop_of_folders_that_the_disk_cannot_make_is_not_a_hang(self):
        start = time.monotonic()
        out = gp.preview("rm -rf /", str(self.cwd), seconds=0.3)
        self.assertLess(time.monotonic() - start, 3)
        self.assertTrue(out is None or out["partial"])

    def test_secrets_in_names_are_masked_in_what_is_shown(self):
        key = "sk-ant-api03-" + "A1b2C3d4" * 6
        (self.cwd / key).write_text("")
        out = gp.preview(f"rm -rf {key}", str(self.cwd))
        self.assertNotIn(key, " ".join(out["names"]))

    def test_odd_working_folders_give_nothing_not_an_error(self):
        for cwd in ("", "relative/dir", None, "/does/not/exist", "x" * 5000):
            try:
                out = gp.preview("rm -rf x", cwd)  # type: ignore[arg-type]
            except Exception as e:  # noqa: BLE001
                self.fail(f"{cwd!r}: {type(e).__name__}: {e}")
            self.assertTrue(out is None or isinstance(out, dict))


class LongFolderTest(Tree):
    @unittest.skipIf(os.name == "nt", "a path this long needs a setting on Windows")
    def test_a_working_folder_that_had_to_be_cut_is_not_measured(self):
        """25 Dec 2026: Lunete keeps 500 characters of the folder. Cut at the end of a name, it can be another folder
        that exists too, and the card measured the `build` in there."""
        from lunete.gate import Request
        base = self.root
        while len(str(base)) < 380:
            base = base / ("d" * 60)
        short = base / ("e" * (499 - len(str(base))))
        self.assertEqual(len(str(short)), 500)
        real = Path(str(short) + "-real")
        for folder, size in ((short, 99), (real, 1)):
            (folder / "build").mkdir(parents=True)
            (folder / "build" / "f").write_text("x" * size)
        asked = Request({"command": "rm -rf build", "cwd": str(real)}, 60)
        self.assertIsNone(asked.preview)
        self.assertTrue(asked.unmeasured)  # the card says that it can't tell
        self.assertEqual(Request({"command": "rm -rf build", "cwd": str(short)}, 60).preview["bytes"], 99)


class NoiseTest(Tree):
    def test_seeded_noise_never_raises_and_never_runs_anything(self):
        rng = random.Random(1615)  # noqa: S311
        pieces = ["rm", "-rf", "x", "y", "sub", "*", "?", "[", "]", "{", "}", "'", '"', "\\", "$", "$HOME", "~", ";", "&&", "||", "|", "&", "cd",
                  " ", " ", " ", "\n", "(", ")", "`", "<", ">", "#", "--", "..", ".", "/", "sudo", "env", "A=1", "\u00e9", "\u200b", "\0"]
        for _ in range(400):
            command = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 30)))
            try:
                self.paths(command)
                gp.preview(command, str(self.cwd), join=2)
            except Exception as e:  # noqa: BLE001
                self.fail(f"{command!r}: {type(e).__name__}: {e}")
        self.assertTrue((self.cwd / "x").exists())  # nothing was removed


class PatternsTest(Tree):
    """25 Dec 2026: patterns that the shell and Python's glob read differently."""
    def test_brackets_in_the_working_folders_own_name_are_not_a_pattern(self):
        """Folders called `[id]` are ordinary in web projects; the shell expands only the words of the command."""
        for f in ("app/[id]/old/f", "app/[id]/page", "app/i/other", "app/d/other"):
            (self.cwd / f).parent.mkdir(parents=True, exist_ok=True)
            (self.cwd / f).write_text("x")
        p = gp.preview("rm -rf *", str(self.cwd / "app" / "[id]"))
        self.assertEqual((p["names"], p["items"], p["missing"]), (["old/", "page"], 3, []))

    def test_a_set_that_starts_with_a_caret_means_every_other_character(self):
        self.assertEqual(self.paths("rm -rf [^x]"), ["y"])
        self.assertEqual(self.paths("rm -rf [!x]"), ["y"])
        self.assertEqual(self.paths("rm -rf [^x]*"), ["other", "sub", "y"])

    def test_a_pattern_read_differently_here_or_by_another_shell_names_nothing(self):
        for command in ("rm -rf [[:alpha:]]", "rm -rf [[.x.]]", "rm -rf **/x", "rm -rf sub/**", "rm -rf s*/../x"):
            self.assertIsNone(gp.preview(command, str(self.cwd)), command)

    def test_a_pattern_that_ends_in_a_slash_takes_only_folders(self):
        self.assertEqual(self.paths("rm -rf */"), ["other", "sub"])

    def test_a_count_cut_before_the_first_match_is_not_nothing_there(self):
        """`*/` pays for every file it passes over. Stopped before it met a folder, it has seen nothing, which is not the
        same as nothing being there, however many other names in the command are missing."""
        many = self.cwd / "many"
        (many / "folder").mkdir(parents=True)
        for n in range(20):
            (many / f"f{n}").write_text("x")
        found = glob.iglob  # in the order that is worst here: "folder" last
        with mock.patch.object(gp.glob, "iglob", lambda pattern: sorted(found(pattern), key=lambda m: m.endswith("folder"))):
            for command in ("rm -rf dist */", "rm -rf */ dist"):
                self.assertIsNone(gp.preview(command, str(many), entries=10), command)
                self.assertEqual(gp.preview(command, str(many))["names"], ["folder/"], command)
        self.assertEqual(gp.preview("rm -rf dist", str(many), entries=10)["missing"], ["dist"])

    @unittest.skipIf(os.name == "nt", "links need a right on Windows")
    def test_a_link_with_a_slash_after_it_names_nothing(self):
        """What `link/` means to rm depends on the system: the link, the folder behind it, or an error."""
        (self.cwd / "link").symlink_to(self.root / "elsewhere", target_is_directory=True)
        for command in ("rm -rf link/", "rm -rf */"):
            self.assertIsNone(gp.preview(command, str(self.cwd)), command)
        self.assertEqual(self.paths("rm -rf link"), ["link"])


@unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs a folder this account can't open")
class LockedTest(Tree):
    """With sudo a command can delete what Lunete, without it, can't look at. That is not the same as nothing being there."""
    def lock(self, folder: Path) -> None:
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o700)

    def test_a_path_that_cant_be_looked_at_is_not_called_missing(self):
        self.lock(self.cwd / "sub")
        self.assertIsNone(gp.preview("sudo rm -rf sub/deep", str(self.cwd)))
        p = gp.preview("sudo rm -rf x sub/deep", str(self.cwd))
        self.assertEqual((p["names"], p["missing"], p["unseen"]), (["x"], [], True))
        self.assertEqual(gp.preview("sudo rm -rf nothing", str(self.cwd))["missing"], ["nothing"])

    def test_a_missing_name_beside_one_that_cant_be_looked_at_is_not_nothing_there(self):
        self.lock(self.cwd / "sub")
        for command in ("sudo rm -rf nothing sub/deep", "sudo rm -rf sub/deep nothing"):
            self.assertIsNone(gp.preview(command, str(self.cwd)), command)
        p = gp.preview("sudo rm -rf x nothing sub/deep", str(self.cwd))
        self.assertEqual((p["names"], p["missing"], p["unseen"]), (["x"], ["nothing"], True))

    def test_a_folder_that_cant_be_opened_makes_the_count_at_least(self):
        self.lock(self.cwd / "sub" / "deep")
        p = gp.preview("sudo rm -rf sub other", str(self.cwd))
        self.assertEqual((p["names"], p["items"], p["partial"]), (["sub/", "other/"], 5, True))


if __name__ == "__main__":
    unittest.main()
