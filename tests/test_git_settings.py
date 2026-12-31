# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A watched repository's own settings must not make Lunete's git commands start a program or reach another computer.

Temporary folders and 127.0.0.1 only. The "program" is a marker script that notes it was started.
"""

import ntpath
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from lunete import board, conpty
from lunete.programs import SYSTEM_PATH
from lunete.sources import GitWatcher

NEEDS_SH = unittest.skipIf(os.name == "nt", "the marker program is a shell script; the connection test covers Windows")


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class GitSettingsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        base = Path(self.dir.name).resolve()
        self.root, self.ran, self.marker = base / "repo", base / "ran.log", base / "marker.sh"
        self.root.mkdir()
        self.marker.write_text(f"#!/bin/sh\necho ran >> '{self.ran.as_posix()}'\nexit 1\n")
        self.marker.chmod(0o755)
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_AUTHOR_NAME": "Me", "GIT_AUTHOR_EMAIL": "me@example.com",
               "GIT_COMMITTER_NAME": "Me", "GIT_COMMITTER_EMAIL": "me@example.com"}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        self.git("init", "-q", "-b", "main")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args, stdin=None):
        # bytes in: as text, Windows would end the lines with \r\n, and git takes no commit written that way
        return subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True,
                              input=stdin and stdin.encode()).stdout.decode().strip()

    def commit(self, text):
        (self.root / "d").mkdir(exist_ok=True)
        (self.root / "d" / "f.txt").write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", text.strip())

    def signed_commit(self, kind):
        """A commit that carries a (made-up) signature, which is what makes git look for a program to check it."""
        (self.root / "d" / "f.txt").write_text("signed\n")
        self.git("add", "-A")
        body = (f"tree {self.git('write-tree')}\nparent {self.git('rev-parse', 'HEAD')}\n"
                "author Me <me@example.com> 1700000000 +0000\ncommitter Me <me@example.com> 1700000000 +0000\n"
                f"gpgsig -----BEGIN {kind}-----\n \n aaaa\n -----END {kind}-----\n\nsigned\n")
        self.git("update-ref", "HEAD", self.git("hash-object", "-t", "commit", "-w", "--stdin", stdin=body))

    def watcher(self):
        w = GitWatcher(self.root)
        w.prime()
        return w

    def poll(self, w):
        w.next_check = 0
        return w.poll()

    def remove_object(self, name):
        oid = self.git("rev-parse", name)
        path = self.root / ".git" / "objects" / oid[:2] / oid[2:]
        path.chmod(0o644)  # git writes objects read-only, and Windows won't delete those
        path.unlink()

    def promise(self, url, **settings):
        """Tell git that missing objects can be fetched from `url` (what a partial clone records)."""
        for key, value in {"core.repositoryFormatVersion": "1", "extensions.partialClone": "origin",
                           "remote.origin.promisor": "true", "remote.origin.url": url, **settings}.items():
            self.git("config", key, value)

    @NEEDS_SH
    def test_checking_a_signature_is_never_asked_for(self):
        self.commit("one\n")
        self.git("config", "log.showSignature", "true")
        self.git("config", "gpg.ssh.allowedSignersFile", str(self.marker))
        for key, kind in (("gpg.program", "PGP SIGNATURE"), ("gpg.x509.program", "SIGNED MESSAGE"),
                          ("gpg.ssh.program", "SSH SIGNATURE")):
            with self.subTest(key):
                self.git("config", key, str(self.marker))
                w = self.watcher()
                self.signed_commit(kind)
                events = self.poll(w)
                self.assertFalse(self.ran.exists(), f"{key} from the repository was started")
                self.assertEqual([(e["message"], e["files_changed"]) for e in events], [("signed", 1)])
                self.git("reset", "-q", "--hard", "HEAD~1")

    @NEEDS_SH
    def test_a_missing_object_starts_no_program(self):
        for n, missing in enumerate(("HEAD~1:d/f.txt", "HEAD~1^{tree}", "HEAD")):
            for folder_only in (False, True):
                with self.subTest(missing=missing, folder_only=folder_only):
                    self.root = self.root.parent / f"r{n}{folder_only}"
                    self.root.mkdir()
                    self.git("init", "-q", "-b", "main")
                    self.commit("one\n")
                    w = GitWatcher(self.root / "d" if folder_only else self.root, folder_only=folder_only)
                    w.prime()
                    self.commit("two\n")
                    self.commit("three\n")
                    self.remove_object(missing)
                    self.promise(str(self.root.parent), **{"remote.origin.uploadpack": str(self.marker)})
                    self.poll(w)
                    self.assertFalse(self.ran.exists(), "the repository's upload-pack program was started")

    @NEEDS_SH
    def test_a_bundle_address_starts_no_program_on_older_git(self):
        self.commit("one\n")
        w = self.watcher()
        self.commit("two\n")
        self.commit("three\n")
        self.remove_object("HEAD~1:d/f.txt")
        # Asking a proxy for a password is what would start the repository's credential helper.
        self.promise(str(self.root.parent), **{"fetch.bundleURI": "http://127.0.0.1:9/bundle",
                                               "http.proxy": "http://me@127.0.0.1:9", "credential.helper": f"!'{self.marker.as_posix()}'"})
        older = {k: v for k, v in GitWatcher.SAFE_ENV.items() if k != "GIT_NO_LAZY_FETCH"}
        with mock.patch.object(GitWatcher, "SAFE_ENV", older):
            self.poll(w)
        self.assertFalse(self.ran.exists(), "the repository's credential helper was started")

    def test_a_missing_object_makes_no_connection(self):
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)
        calls = []

        def accept():
            while True:
                try:
                    peer = server.accept()[0]
                except OSError:
                    return
                calls.append(1)
                peer.close()

        threading.Thread(target=accept, daemon=True).start()
        self.commit("one\n")
        w = self.watcher()
        self.commit("two\n")
        self.commit("three\n")
        self.remove_object("HEAD~1:d/f.txt")
        self.promise(f"http://127.0.0.1:{server.getsockname()[1]}/r", **{"protocol.http.allow": "always"})
        self.poll(w)
        # A bundle address is downloaded before git looks at which transports the remote may use.
        self.git("config", "fetch.bundleURI", f"http://127.0.0.1:{server.getsockname()[1]}/bundle")
        # Older git doesn't know GIT_NO_LAZY_FETCH: the list of allowed protocols has to be enough there.
        older = {k: v for k, v in getattr(GitWatcher, "SAFE_ENV", {}).items() if k != "GIT_NO_LAZY_FETCH"}
        with mock.patch.object(GitWatcher, "SAFE_ENV", older, create=True):
            w.head = self.git("rev-parse", "HEAD~2")
            self.poll(w)
        self.assertEqual(calls, [])

    def test_commits_in_a_clone_without_old_file_contents_keep_their_file_count(self):
        self.commit("one\n")
        w = self.watcher()
        self.commit("two\n")
        self.commit("three\n")
        self.remove_object("HEAD~1:d/f.txt")  # a blob:none clone doesn't have it
        self.promise(str(self.root.parent))
        events = self.poll(w)
        self.assertEqual([(e["message"], e["files_changed"]) for e in events],
                         [("two", 1), ("three", 1)])

    def test_a_merge_in_a_clone_without_old_file_contents_keeps_its_file_count(self):
        def save(msg, *files):
            for name in files:
                (self.root / name).write_text(f"{name} {msg}\n")
            self.git("add", "-A")
            self.git("commit", "-q", "-m", msg)

        save("base", "a", "b", "c", "e")
        self.git("checkout", "-q", "-b", "side")
        save("side", "a", "b", "c", "e")
        self.git("checkout", "-q", "main")
        save("main", "other")
        w = self.watcher()
        self.git("merge", "-q", "--no-ff", "-m", "merge", "side")
        self.remove_object("HEAD^1:a")
        self.promise(str(self.root.parent))
        counts = {e["message"]: e["files_changed"] for e in self.poll(w)}
        self.assertEqual(counts["merge"], 4)  # what the side branch brought

    @NEEDS_SH
    def test_a_conflicted_merge_never_starts_the_merge_driver(self):
        def save(text, *files):
            for name in files:
                (self.root / name).write_text(f"{name} {text}\n")
            self.git("add", "-A")
            self.git("commit", "-q", "-m", text)

        save("base", "a", "b", "c")
        self.git("checkout", "-q", "-b", "side")
        save("side", "a", "b", "c")
        self.git("checkout", "-q", "main")
        save("main", "a")
        w = self.watcher()
        with self.assertRaises(subprocess.CalledProcessError):  # a conflict in "a"
            self.git("merge", "-q", "--no-ff", "side")
        save("merge", "a")
        # "remerge" tells git to redo a merge when it shows one, with the drivers the repository names.
        self.git("config", "log.diffMerges", "remerge")
        self.git("config", "merge.x.driver", f"'{self.marker.as_posix()}'")
        (self.root / ".git" / "info").mkdir(exist_ok=True)
        (self.root / ".git" / "info" / "attributes").write_text("* merge=x\n")
        with self.subTest("a -m in any later command"):
            w._run("show", "-m", "--name-only", "--format=", "HEAD")
            self.assertFalse(self.ran.exists(), "the repository's merge driver was started")
        self.ran.unlink(missing_ok=True)
        self.remove_object("HEAD^1:b")
        self.promise(str(self.root.parent))
        with self.subTest("the file count without old contents"):
            counts = {e["message"]: e["files_changed"] for e in self.poll(w)}
            self.assertFalse(self.ran.exists(), "the repository's merge driver was started")
            self.assertEqual(counts["merge"], 3)  # what differs from the first parent

    def test_commits_in_a_clone_without_old_folders_keep_their_message(self):
        self.commit("one\n")
        w = self.watcher()
        self.commit("two\n")
        self.commit("three\n")
        self.remove_object("HEAD~1^{tree}")  # a tree:0 clone doesn't have it
        self.promise(str(self.root.parent))
        self.assertEqual([e["message"] for e in self.poll(w)], ["two", "three"])

    def test_no_setting_that_names_a_program_starts_it(self):
        """Every setting in git's documentation that names a program, in the repository and its submodule."""
        inner = self.root / "sub"
        inner.mkdir()
        for args in (["init", "-q", "-b", "main"], ["config", "commit.gpgsign", "false"]):
            subprocess.run(["git", "-C", str(inner), *args], check=True)

        def save_inner(text):
            (inner / "s.txt").write_text(text)
            for args in (["add", "-A"], ["commit", "-q", "-m", "inner"]):
                subprocess.run(["git", "-C", str(inner), *args], check=True)

        (self.root / ".gitattributes").write_text("* diff=x filter=x merge=x\n")
        save_inner("one\n")
        self.commit("one\n")
        w = self.watcher()
        save_inner("two\n")
        self.commit("two\n")  # moves the submodule too
        self.signed_commit("PGP SIGNATURE")
        self.signed_commit("SSH SIGNATURE")
        marker = self.marker.as_posix()
        names = ["gpg.program", "gpg.ssh.program", "gpg.x509.program", "gpg.ssh.defaultKeyCommand", "core.fsmonitor",
                 "diff.external", "diff.x.command", "diff.x.textconv", "filter.x.clean", "filter.x.smudge",
                 "filter.x.process", "merge.x.driver", "core.pager", "pager.log", "pager.show", "core.sshCommand",
                 "core.askPass", "credential.helper", "core.editor", "core.alternateRefsCommand", "core.gitProxy"]
        settings = {**dict.fromkeys(names, marker), "log.showSignature": "true", "diff.submodule": "diff",
                    "core.hooksPath": (self.root.parent / "hooks").as_posix()}
        events = ["post-index-change", "reference-transaction", "pre-auto-gc", "post-checkout"]
        for i, event in enumerate(events):  # hooks named in the settings: git 2.54 and newer
            settings[f"hook.n{i}.command"], settings[f"hook.n{i}.event"] = marker, event
        for folder in (self.root.parent / "hooks", self.root / ".git" / "hooks"):
            folder.mkdir(exist_ok=True)
            for event in events:
                shutil.copy(self.marker, folder / event)
        for repo in (self.root, inner):
            for key, value in settings.items():
                subprocess.run(["git", "config", "--file", str(repo / ".git" / "config"), key, value], check=True)
        self.ran.unlink(missing_ok=True)
        self.assertEqual([e["files_changed"] for e in self.poll(w)], [2, 1, 0])
        self.assertFalse(self.ran.exists(), "a setting of the repository started its program")

    def test_a_worktree_is_read_and_so_are_your_own_settings(self):
        self.commit("one\n")
        linked = self.root.parent / "linked"
        self.git("worktree", "add", "-q", "-b", "side", str(linked))
        home = self.root.parent / "home"
        home.mkdir()
        (home / ".gitconfig").write_text("[user]\n\temail = me@example.com\n")
        with mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}):
            del os.environ["GIT_CONFIG_GLOBAL"]  # git before 2.32 doesn't know it: your settings come from your home
            w = GitWatcher(linked)
            w.prime()
            (linked / "big.txt").write_text("line\n" * 200_000)
            for args in (["add", "-A"], ["commit", "-q", "-m", "big"]):
                subprocess.run(["git", "-C", str(linked), *args], check=True)
            [event] = self.poll(w)
        self.assertEqual((event["message"], event["insertions"], event["mine"]), ("big", 200_000, True))

    def test_git_variables_of_the_environment_do_not_turn_it_to_another_repository(self):
        other = self.root.parent / "other"
        for args in (["init", "-q", str(other)], ["-C", str(other), "commit", "-q", "--allow-empty", "-m", "other"]):
            subprocess.run(["git", *args], check=True)
        self.commit("one\n")
        with mock.patch.dict(os.environ, {"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other)}):
            w = self.watcher()
        self.assertEqual(w.head, self.git("rev-parse", "HEAD"))

    def test_git_gets_a_small_environment_and_searches_only_system_folders(self):
        w = self.watcher()
        with mock.patch.dict(os.environ, {"PATH": "." + os.pathsep + os.environ["PATH"], "GIT_EXTERNAL_DIFF": "x",
                                          "GIT_EXEC_PATH": "x", "GIT_TRACE": "x", "INVENTED_TOKEN": "x",
                                          "LANGUAGE": "de"}), mock.patch("lunete.sources.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "", "")
            w._run("rev-parse", "HEAD")
        env = run.call_args.kwargs["env"]
        self.assertEqual((env["PATH"], env["LC_ALL"]), (SYSTEM_PATH, "C"))
        self.assertEqual(set(env) & {"GIT_EXTERNAL_DIFF", "GIT_EXEC_PATH", "GIT_TRACE", "INVENTED_TOKEN", "LANGUAGE"}, set())


class OtherProgramsTest(unittest.TestCase):
    """The other programs Lunete starts while its folder may be a watched project."""

    def test_the_windows_shell_is_never_one_found_in_the_current_folder(self):
        # Windows searches the current folder first, so shutil.which answers with a relative path for a file there.
        with mock.patch("shutil.which", lambda name, *a, **kw: os.path.join(".", name)), \
             mock.patch.dict(os.environ, {"COMSPEC": "cmd.exe"}):
            shell = conpty.default_shell()[0]
        self.assertTrue(ntpath.isabs(shell), shell)

    def test_the_git_that_gh_starts_comes_from_the_system_folders(self):
        with mock.patch.dict(os.environ, {"PATH": ".", "GIT_DIR": "x"}), \
             mock.patch.object(board.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "[]", "")
            board.real_gh("gh", ".")
        env = run.call_args.kwargs["env"]
        self.assertEqual(env["PATH"], SYSTEM_PATH)
        self.assertNotIn("GIT_DIR", env)


if __name__ == "__main__":
    unittest.main()
