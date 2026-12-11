# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""Bug hunt on the sources area: the Git watcher in odd repository states.

Temporary folders only, no network. Each test says what a user would see if it failed.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lunete.sources import (
    GitWatcher,
)


class GitOddStatesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name).resolve()
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "Me", "GIT_AUTHOR_EMAIL": "me@example.com",
                    "GIT_COMMITTER_NAME": "Me", "GIT_COMMITTER_EMAIL": "me@example.com"}
        self.git("init", "-q", "-b", "main")
        self.git("config", "commit.gpgsign", "false")
        self.n = 0

    def git(self, *args, check=True):
        return subprocess.run(["git", "-C", str(self.root), *args], check=check, capture_output=True, text=True,
                              env=self.env).stdout.strip()

    def commit(self, msg="c", *extra):
        self.n += 1
        (self.root / f"f{self.n}.txt").write_text(f"{self.n}\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg, *extra)

    def watcher(self):
        w = GitWatcher(self.root)
        w.prime()
        return w

    def poll(self, w):
        w.next_check = 0
        with mock.patch.dict(os.environ, self.env):
            return w.poll()

    def test_a_repository_with_no_commits_is_quiet(self):
        w = self.watcher()
        self.assertEqual(self.poll(w), [])
        self.assertEqual(self.poll(w), [])

    def test_an_empty_commit_message_and_an_empty_commit_do_not_break_the_event(self):
        self.commit("a")
        w = self.watcher()
        self.git("commit", "-q", "--allow-empty", "--allow-empty-message", "-m", "")
        [ev] = self.poll(w)
        self.assertEqual((ev["type"], ev["message"], ev["files_changed"]), ("commit", "", 0))

    def test_a_tag_named_like_the_branch_does_not_look_like_a_branch_switch(self):
        self.commit("a")
        w = self.watcher()
        self.git("tag", "main")  # `rev-parse --abbrev-ref HEAD` now says heads/main
        self.assertEqual(self.poll(w), [])
        self.assertEqual(self.poll(w), [])

    def test_the_branch_label_of_a_tag_named_like_the_branch(self):
        self.commit("a")
        self.git("tag", "main")
        self.git("checkout", "-q", "-b", "feature")
        w = self.watcher()
        self.git("checkout", "-q", "main")
        [ev] = self.poll(w)
        self.assertEqual((ev["type"], ev["branch"], ev["previous"]), ("branch", "main", "feature"))

    def test_a_rebase_stopped_on_a_conflict_does_not_raise(self):
        self.commit("base")
        (self.root / "same.txt").write_text("1\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "one")
        self.git("checkout", "-q", "-b", "other", "HEAD~1")
        (self.root / "same.txt").write_text("2\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "two")
        w = self.watcher()
        self.git("rebase", "main", check=False)  # stops with a conflict: HEAD detached mid-rebase
        evs = self.poll(w)
        self.assertTrue(all(isinstance(e, dict) and "type" in e for e in evs))
        self.git("rebase", "--abort")
        evs = self.poll(w)
        self.assertTrue(all("type" in e for e in evs))
        self.assertEqual(self.poll(w), [])

    def test_a_merge_in_progress_does_not_raise_and_the_merge_commit_is_one_commit(self):
        self.commit("base")
        self.git("checkout", "-q", "-b", "side")
        self.commit("side work")
        self.git("checkout", "-q", "main")
        self.commit("main work")
        w = self.watcher()
        self.git("merge", "-q", "--no-ff", "-m", "merge side", "side")
        evs = self.poll(w)
        self.assertEqual([e["type"] for e in evs], ["commit"] * 2)  # the side commit and the merge came in
        self.assertEqual(evs[-1]["message"], "merge side")

    def test_a_worktree_checkout_with_a_git_file_is_watched(self):
        self.commit("a")
        wt = self.root.parent / (self.root.name + "-wt")
        self.git("worktree", "add", "-q", "-b", "wt", str(wt))
        self.addCleanup(lambda: __import__("shutil").rmtree(wt, True))
        w = GitWatcher(wt)
        self.assertTrue(w.available())
        w.prime()
        subprocess.run(["git", "-C", str(wt), "commit", "-q", "--allow-empty", "-m", "in worktree"], check=True,
                       env=self.env, capture_output=True)
        w.next_check = 0
        with mock.patch.dict(os.environ, self.env):
            [ev] = w.poll()
        self.assertEqual(ev["message"], "in worktree")

    def test_a_broken_dot_git_file_is_quiet(self):
        (self.root / ".git").unlink() if (self.root / ".git").is_file() else __import__("shutil").rmtree(self.root / ".git")
        (self.root / ".git").write_text("gitdir: /nonexistent/place\n")
        w = self.watcher()
        self.assertEqual(self.poll(w), [])

    def test_a_missing_git_program_is_quiet(self):
        w = GitWatcher(self.root)
        w.git = None
        w.prime()
        self.assertFalse(w.available())
        self.assertEqual(w.poll(), [])

    def test_a_hung_git_is_given_up_on_and_nothing_is_reported(self):
        self.commit("a")
        w = self.watcher()
        self.commit("b")
        with mock.patch("lunete.sources.subprocess.run", side_effect=subprocess.TimeoutExpired("git", 5)):
            self.assertEqual(self.poll(w), [])
        [ev] = self.poll(w)  # and the commit made meanwhile shows up once git answers
        self.assertEqual(ev["type"], "commit")

    def test_a_failed_first_look_is_not_reported_as_the_first_commit_ever(self):
        self.commit("a")
        self.commit("b")
        with mock.patch("lunete.sources.subprocess.run", side_effect=subprocess.TimeoutExpired("git", 5)):
            w = self.watcher()  # prime timed out: head and branch unknown
        evs = self.poll(w)
        self.assertEqual([e for e in evs if e.get("first")], [])

    def test_a_commit_message_that_is_not_utf8_is_still_reported(self):
        self.commit("a")
        w = self.watcher()
        msg = self.root / "msg.txt"
        msg.write_bytes(b"caf\xe9 au lait\n")  # Latin-1: Git keeps the bytes as they were written
        (self.root / "g.txt").write_text("g\n")
        self.git("add", "g.txt")
        self.git("commit", "-q", "-F", str(msg))
        [ev] = self.poll(w)
        self.assertEqual(ev["type"], "commit")
        self.assertTrue(ev["message"].startswith("caf"))
        self.assertEqual(self.poll(w), [])  # and it is reported once, not on every look

    def test_a_branch_with_no_commits_yet_that_gets_its_first_commit(self):
        self.commit("a")
        self.git("checkout", "-q", "--orphan", "fresh")
        w = self.watcher()
        self.git("rm", "-rqf", ".")
        (self.root / "n.txt").write_text("n\n")
        self.git("add", "n.txt")
        self.git("commit", "-q", "-m", "orphan start")
        evs = self.poll(w)
        self.assertEqual([e["message"] for e in evs if e["type"] == "commit"], ["orphan start"])

    def test_a_commit_message_with_a_secret_is_masked(self):
        self.commit("a")
        w = self.watcher()
        self.commit("deploy with sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789")
        [ev] = self.poll(w)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz0123456789", ev["message"])

    def test_a_folder_inside_a_repository_is_still_watched(self):
        # A project that is a subfolder of a repository (a monorepo package) sees the repository's commits.
        self.commit("a")
        sub = self.root / "pkg"
        sub.mkdir()
        w = GitWatcher(sub)
        w.prime()
        self.commit("b")
        self.assertEqual([e["type"] for e in self.poll(w)], ["commit"])

    def sub_commit(self, msg):
        self.n += 1
        (self.root / "pkg").mkdir(exist_ok=True)
        (self.root / "pkg" / f"p{self.n}.txt").write_text(f"{self.n}\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)

    def test_folder_only_lists_just_the_commits_that_change_the_folder(self):
        self.sub_commit("start")
        w = GitWatcher(self.root / "pkg", folder_only=True)
        w.prime()
        self.commit("elsewhere")
        self.assertEqual(self.poll(w), [])
        self.sub_commit("here")
        self.commit("elsewhere again")
        self.assertEqual([(e["type"], e["message"]) for e in self.poll(w)], [("commit", "here")])

    def test_folder_only_counts_only_its_own_commits_after_a_big_pull(self):
        self.sub_commit("start")
        w = GitWatcher(self.root / "pkg", folder_only=True)
        w.prime()
        for i in range(GitWatcher.MAX_NEW + 3):
            self.sub_commit(f"here {i}")
            self.commit(f"elsewhere {i}")
        evs = self.poll(w)
        self.assertEqual(len(evs), GitWatcher.MAX_NEW)
        self.assertEqual(evs[0]["skipped"], 3)
        self.assertTrue(all(e["message"].startswith("here") for e in evs))

    def test_folder_only_at_the_top_of_the_repository_changes_nothing(self):
        self.commit("a")
        w = GitWatcher(self.root, folder_only=True)
        w.prime()
        self.git("commit", "-q", "--allow-empty", "-m", "empty")
        self.assertEqual([e["message"] for e in self.poll(w)], ["empty"])

if __name__ == "__main__":
    unittest.main()
