# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A watched repository's own settings must not make Lunete's git commands start a program or reach another computer.

Temporary folders and 127.0.0.1 only. The "program" is a marker script that notes it was started.
"""

import os
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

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
        return subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True, text=True,
                              input=stdin).stdout.strip()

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


if __name__ == "__main__":
    unittest.main()
