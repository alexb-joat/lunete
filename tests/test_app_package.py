# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The Python inside the desktop app's package (app/package.py) runs the Lunete it came with, whatever else is on the
computer, and the app's README says what the app does."""
import importlib.util
import os
import py_compile
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def package():
    spec = importlib.util.spec_from_file_location("app_package", ROOT / "app/package.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fake_lunete(site: Path, says: str) -> None:
    (site / "lunete").mkdir(parents=True)
    (site / "lunete/__init__.py").write_text("", encoding="utf-8")
    (site / "lunete/__main__.py").write_text(f"print({says!r})", encoding="utf-8")


# The package is for Linux; the file that seals it is read from Python 3.11.
@unittest.skipUnless(sys.platform == "linux" and sys.version_info >= (3, 11), "the package is Linux, Python 3.13")
class BundledPython(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.version = f"python{sys.version_info[0]}.{sys.version_info[1]}"
        self.py = self.tmp / "python"
        lib = self.py / "lib" / self.version
        lib.mkdir(parents=True)
        for entry in Path(sysconfig.get_path("stdlib")).iterdir():  # this interpreter's library, laid out like the package's
            if entry.name != "site-packages":
                (lib / entry.name).symlink_to(entry)
        (self.py / "bin").mkdir()
        shutil.copy2(os.path.realpath(sys.executable), self.py / "bin" / self.version)
        (self.py / "bin/python3").symlink_to(self.version)
        fake_lunete(lib / "site-packages", "bundled")

    def run_lunete(self, name: str, **env: str) -> str:
        base = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        base.update(HOME=str(self.tmp / "home"), **env)
        if libdir := sysconfig.get_config_var("LIBDIR"):  # a copied shared-library interpreter still finds its library
            base["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [libdir, base.get("LD_LIBRARY_PATH")]))
        r = subprocess.run([self.py / "bin" / name, "-m", "lunete"], env=base, cwd=self.tmp, capture_output=True, text=True, timeout=60)
        return r.stdout.strip() or r.stderr[-300:]

    def test_no_other_lunete_replaces_its_own(self):
        fake_lunete(self.tmp / "home/.local/lib" / self.version / "site-packages", "the user's own")
        fake_lunete(self.tmp / "elsewhere", "from PYTHONPATH")
        package().seal(self.py)
        for name in ("python3", self.version):
            for env in ({}, {"PYTHONPATH": str(self.tmp / "elsewhere")}, {"PYTHONHOME": str(self.tmp / "elsewhere")}):
                with self.subTest(name=name, env=env):
                    self.assertEqual(self.run_lunete(name, **env), "bundled")


@unittest.skipIf(sys.platform == "win32", "the package is built on Linux")
class BuildersFolders(unittest.TestCase):
    """Compilers write source paths into what they make, for crash messages: not the name of whoever built it."""

    def test_the_compiler_is_told_to_leave_the_home_folder_out(self):
        env = package().build_env({"PATH": "/bin", "RUSTFLAGS": "-C debuginfo=0"}, Path("/home/mira"))
        self.assertEqual(env, {"PATH": "/bin", "CARGO_ENCODED_RUSTFLAGS": "-C\x1fdebuginfo=0\x1f--remap-path-prefix=/home/mira=/build"})

    def test_compiled_python_names_the_installed_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            where = Path(tmp).resolve()
            lib = where / "python/lib"
            lib.mkdir(parents=True)
            (lib / "till.py").write_text("price = 1", encoding="utf-8")
            py_compile.compile(lib / "till.py")  # Python did this itself to the modules it needed before the compiling began
            package().compile_library(Path(sys.executable), lib, where)
            compiled = next(lib.rglob("*.pyc")).read_bytes()
        self.assertIn(f"/{package().PLACE}/python/lib/till.py".encode(), compiled)
        self.assertNotIn(str(where).encode(), compiled)

    def test_a_package_that_names_the_home_folder_is_not_made(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp, "usr/lunete-app")
            program.parent.mkdir()
            program.write_bytes(b"\x7fELF /build/.cargo/registry/src/tao/event_loop.rs")
            package().check_no_home(Path(tmp), Path("/home/mira"))
            program.write_bytes(b"\x7fELF /home/mira/.cargo/registry/src/tao/event_loop.rs")
            with self.assertRaisesRegex(SystemExit, "lunete-app names /home/mira"):
                package().check_no_home(Path(tmp), Path("/home/mira"))


class Readme(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "app/README.md").read_text(encoding="utf-8")

    def test_start_at_login_is_a_command_for_the_apps_own_python(self):
        self.assertNotIn("switch on", self.text)
        self.assertIn(f"/{package().PLACE}/python/bin/python3 -m lunete autostart enable", self.text)

    def test_it_takes_a_second_stop_within_a_minute_to_close_the_app(self):
        self.assertIn("twice within a minute", self.text)  # keeps_stopping() in app/core/src/lib.rs


if __name__ == "__main__":
    unittest.main()
