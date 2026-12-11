# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""The 0.5 rename (Hlidskjalv -> Lunete): env var order, the one-time state-folder move, the alias.

Every test runs in a temp HOME; the real ~/.hlidskjalv is never touched."""
import contextlib
import gc
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import lunete
from lunete import ENV_NAMES, env
from lunete import __main__ as M

ROOT = Path(__file__).resolve().parent.parent
ALL_NAMES = [n for names in ENV_NAMES.values() for n in names]
OLD_NAMES = [(what, old, names[0]) for what, names in ENV_NAMES.items() for old in names[1:]]


def fresh_warnings(test):
    """Each test starts as a new run (no name warned yet) and keeps what goes to stderr in test.err."""
    p = mock.patch.object(lunete, "_warned", set())
    p.start()
    test.addCleanup(p.stop)
    gc.collect()  # an object another test left unclosed warns as it is reaped: let that happen before stderr is caught
    test.err = io.StringIO()
    r = contextlib.redirect_stderr(test.err)
    r.__enter__()
    test.addCleanup(r.__exit__, None, None, None)


class EnvTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {n: "" for n in ALL_NAMES})
        p.start()
        self.addCleanup(p.stop)
        fresh_warnings(self)

    def test_newest_name_wins(self):
        os.environ.update(LUNETE_PORT="1", HLIDSKJALV_PORT="2", ARCADE_PORT="3")
        self.assertEqual(env("PORT"), "1")

    def test_old_names_still_work_in_order(self):
        os.environ.update(HLIDSKJALV_HOME="/h", ARCADE_HOME="/a")
        self.assertEqual(env("HOME"), "/h")
        os.environ["HLIDSKJALV_HOME"] = ""
        self.assertEqual(env("HOME"), "/a")

    def test_unset_and_empty_are_none(self):
        self.assertIsNone(env("TRIODITIS_LOG"))

    def test_trioditis_log_keeps_its_oldest_name(self):
        os.environ["ARCADE_SWITCHBOARD_LOG"] = "/old.jsonl"
        self.assertEqual(env("TRIODITIS_LOG"), "/old.jsonl")


class DeprecationTest(unittest.TestCase):
    """The old names still work for one release, and say so once, worded like Trioditis 0.9.1's warning."""

    def setUp(self):
        p = mock.patch.dict(os.environ, {n: "" for n in ALL_NAMES})
        p.start()
        self.addCleanup(p.stop)

    def test_each_old_env_name_warns_once(self):
        for what, old, new in OLD_NAMES:
            with self.subTest(old):
                fresh_warnings(self)
                os.environ[old] = "/x"
                self.assertEqual((env(what), env(what)), ("/x", "/x"))
                os.environ[old] = ""
                self.assertEqual(self.err.getvalue().splitlines(),
                                 [f"lunete: warning: {old} is deprecated and will be removed; rename it to {new} (same value)"])

    def test_new_env_names_never_warn(self):
        fresh_warnings(self)
        os.environ.update({names[0]: "/new" for names in ENV_NAMES.values()})
        os.environ.update({old: "/old" for _, old, _ in OLD_NAMES})  # set too, but not read: the new name wins
        for what in ENV_NAMES:
            self.assertEqual(env(what), "/new")
        self.assertEqual(self.err.getvalue(), "")

    def test_the_hlidskjalv_command_warns_once_and_lunete_never(self):
        for argv0, lines in (("/usr/bin/hlidskjalv", 1), ("C:\\Py\\Scripts\\hlidskjalv.exe", 1), ("/usr/bin/lunete", 0)):
            with self.subTest(argv0):
                fresh_warnings(self)
                with mock.patch.object(sys, "argv", [argv0, "--version"]), contextlib.redirect_stdout(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        M.main()
                want = ["lunete: warning: the `hlidskjalv` command is deprecated and will be removed; rename it to `lunete` (same arguments)"]
                self.assertEqual(self.err.getvalue().splitlines(), want[:lines])

    def run_module(self, module, **env_vars):
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("LUNETE_", "HLIDSKJALV_", "ARCADE_"))}
        r = subprocess.run([sys.executable, "-m", module, "--version"], env={**clean, "PYTHONPATH": str(ROOT), **env_vars},
                           capture_output=True, text=True, timeout=60, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stderr.splitlines()

    def test_python_m_hlidskjalv_warns_once_and_python_m_lunete_never(self):
        self.assertEqual(self.run_module("hlidskjalv"), ["lunete: warning: `python -m hlidskjalv` is deprecated and will be removed; "
                                                         "rename it to `python -m lunete` (same arguments)"])
        self.assertEqual(self.run_module("lunete"), [])
        self.assertEqual(self.run_module("lunete", LUNETE_PORT="9000"), [])

    def test_a_real_run_with_an_old_env_name_warns_once(self):
        self.assertEqual(self.run_module("lunete", HLIDSKJALV_PORT="9000"),
                         ["lunete: warning: HLIDSKJALV_PORT is deprecated and will be removed; rename it to LUNETE_PORT (same value)"])


class DataHomeTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.home, ignore_errors=True))
        for p in (mock.patch.dict(os.environ, {n: "" for n in ALL_NAMES}), mock.patch.object(Path, "home", return_value=self.home)):
            p.start()
            self.addCleanup(p.stop)

    def old(self, name, content="kept"):
        d = self.home / name
        d.mkdir()
        (d / "settings.json").write_text(content, encoding="utf-8")
        return d

    def test_fresh_install_uses_dot_lunete(self):
        self.assertEqual(M.data_home(), self.home / ".lunete")
        self.assertTrue((self.home / ".lunete" / "sessions").is_dir())

    def test_env_folder_is_used_as_given(self):
        given = self.home / "elsewhere"
        os.environ["LUNETE_HOME"] = str(given)
        self.assertEqual(M.data_home(), given)
        self.assertFalse((self.home / ".lunete").exists())

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_hlidskjalv_folder_moves_once_and_leaves_a_link(self):
        self.old(".hlidskjalv")
        home = M.data_home()
        self.assertEqual(home, self.home / ".lunete")
        self.assertTrue((self.home / ".hlidskjalv").is_symlink())
        self.assertEqual((self.home / ".hlidskjalv" / "settings.json").read_text(encoding="utf-8"), "kept")
        self.assertEqual(M.data_home(), home)  # second start: nothing moves again

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_arcade_link_to_hlidskjalv_still_resolves(self):
        """The layout a 0.3/0.4 user has: ~/.arcade -> ~/.hlidskjalv (a real folder)."""
        self.old(".hlidskjalv")
        os.symlink(self.home / ".hlidskjalv", self.home / ".arcade", target_is_directory=True)
        M.data_home()
        self.assertEqual((self.home / ".arcade" / "settings.json").read_text(encoding="utf-8"), "kept")

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_arcade_folder_alone_moves_too(self):
        self.old(".arcade")
        self.assertEqual(M.data_home(), self.home / ".lunete")
        self.assertTrue((self.home / ".arcade").is_symlink())

    def test_no_link_means_no_move(self):
        self.old(".hlidskjalv")
        with mock.patch.object(M.os, "symlink", side_effect=OSError("no symlink rights")):
            home = M.data_home()
        self.assertEqual(home, self.home / ".hlidskjalv")
        self.assertFalse((self.home / ".hlidskjalv").is_symlink())
        self.assertFalse((self.home / ".lunete").exists())

    def test_existing_lunete_wins_and_old_stays(self):
        self.old(".hlidskjalv", "old")
        self.old(".lunete", "new")
        self.assertEqual(M.data_home(), self.home / ".lunete")
        self.assertFalse((self.home / ".hlidskjalv").is_symlink())


class NameTest(unittest.TestCase):
    def test_both_commands_start_the_same_program(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        scripts = dict(re.findall(r'^(\w+) = "([\w.:]+)"', text.split("[project.scripts]")[1].split("[")[0], re.M))
        self.assertEqual(scripts, {"lunete": "lunete.__main__:main", "hlidskjalv": "lunete.__main__:main"})

    def test_shell_hooks_read_the_new_name_first(self):
        for shell in ("bash", "zsh"):
            self.assertIn("${LUNETE_HOME:-${HLIDSKJALV_HOME:-${ARCADE_HOME:-$HOME/.lunete}}}", M.HOOKS[shell])
        self.assertIn("$env:LUNETE_HOME", M.HOOKS["powershell"])

    def test_kept_wire_ids(self):
        """The session header, the browser's keys, the sync file and the login item moved, each with a
        fallback for one release: an installed 0.5 login item is found and moved by `autostart enable`."""
        from lunete import autostart, sync
        self.assertEqual(sync.OLD_BLOB_NAME, "hlidskjalv-sync.json")
        self.assertEqual((autostart.UNIT, autostart.LABEL, autostart.TASK), ("lunete.service", "io.github.lunete.watch", "Lunete"))
        self.assertEqual((autostart.OLD_UNIT, autostart.OLD_LABEL, autostart.OLD_TASK),
                         ("hlidskjalv.service", "io.github.hlidskjalv.watch", "Hlidskjalv"))

    def test_the_page_sends_the_new_session_header_only(self):
        """The server takes the old header for one release (WriteApiTest); the page itself moved on."""
        self.assertIn('"X-Lunete-Key"', (ROOT / "lunete" / "static" / "app.js").read_text(encoding="utf-8"))
        for path in sorted((ROOT / "lunete" / "static").rglob("*.js")):
            self.assertNotIn("X-Hlidskjalv-Key", path.read_text(encoding="utf-8"), path.name)


    def test_old_local_address_still_allowed(self):
        from lunete import server
        self.assertEqual(server.NICE_HOST, "lunete.localhost")
        policy = server.csp(8788)
        self.assertIn("ws://lunete.localhost:8788", policy)
        self.assertIn("ws://hlidskjalv.localhost:8788", policy)

    def test_links_point_at_the_renamed_repo(self):
        """GitHub redirects the old repo URL only until someone takes the name; link the new one."""
        import subprocess
        out = subprocess.run(["git", "grep", "-n", "-I", "alexb-joat/" + "hlidskjalv"], cwd=ROOT,
                             capture_output=True, text=True)
        if out.returncode == 128:
            self.skipTest("not a git checkout")
        self.assertEqual(out.stdout, "", "old repo URL still linked:\n" + out.stdout)


if __name__ == "__main__":
    unittest.main()


class OldModuleName(unittest.TestCase):
    """0.4 login items and services run `python -m hlidskjalv`; they must keep starting on 0.5."""

    def test_python_m_hlidskjalv_runs_lunete(self):
        import subprocess
        import sys
        root = Path(__file__).resolve().parent.parent
        out = subprocess.run([sys.executable, "-m", "hlidskjalv", "--help"], cwd=root, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("lunete", out.stdout.lower())
        self.assertIn("python -m lunete", out.stderr)
