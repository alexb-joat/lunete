# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Build Lunete's .deb: the window, a Python of its own, and Lunete.

    python3 app/package.py            # app/bundle/lunete_<version>_amd64.deb
    python3 app/package.py --dry-run  # say what it would download and write, and stop

Needs Rust, dpkg-dev and the WebKitGTK headers (app/README.md). One download, 30 MB, checked against the hash below and
kept in app/bundle. Installs nothing: `sudo apt install ./app/bundle/lunete_<version>_amd64.deb` does that.

The Python is a real interpreter in a fixed place, not a frozen file or an AppImage, because Lunete starts itself again and
writes the interpreter's path into the login item and the approvals hook.
"""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent
ROOT = APP.parent
OUT = APP / "bundle"
PLACE = "usr/lib/lunete"  # on the installed system

RELEASE, PYTHON = "20261215", "3.13.18"
NAME = f"cpython-{PYTHON}+{RELEASE}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
URL = f"https://github.com/astral-sh/python-build-standalone/releases/download/{RELEASE}/{NAME.replace('+', '%2B')}"
SHA256 = "ff74eb4cbfedf13968cb04545b4626bbcd1c05bf976f7dbaa625cb5143ef44b7"
# Lunete uses the standard library only: no installer, no Tk, no headers, no test suite.
UNUSED = ("include", "share", "lib/tcl*", "lib/tk*", "lib/itcl*", "lib/thread*", "lib/pkgconfig", "lib/libtcl*", "lib/libtk*",
          "lib/python3.*/test", "lib/python3.*/idlelib", "lib/python3.*/tkinter", "lib/python3.*/turtledemo", "lib/python3.*/ensurepip",
          "lib/python3.*/site-packages/*", "lib/python3.*/lib-dynload/_tkinter*", "bin/pip*", "bin/idle*", "bin/pydoc*", "bin/*-config")

# Named after the program: a Wayland desktop finds the window's icon by that name.
DESKTOP = """[Desktop Entry]
Type=Application
Name=Lunete
Comment=A live view of your coding workflow
Exec=lunete-app
Icon=lunete
Terminal=false
Categories=Development;
StartupWMClass=lunete-app
"""


def version() -> str:
    return re.search(r'__version__ = "([^"]+)"', (ROOT / "lunete/__init__.py").read_text(encoding="utf-8"))[1]


def build_env(env: dict[str, str], home: Path) -> dict[str, str]:
    """The environment for the compiler. It writes the paths of its sources into the program, for crash messages, and those
    are in the builder's home folder: everyone who installs the package would get that name."""
    env = dict(env)
    flags = env.pop("RUSTFLAGS", "").split()
    if "CARGO_ENCODED_RUSTFLAGS" in env:  # Cargo reads this one first, and then not RUSTFLAGS
        flags = env["CARGO_ENCODED_RUSTFLAGS"].split("\x1f")
    env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join([*filter(None, flags), f"--remap-path-prefix={home}=/build"])
    return env


def check_no_home(tree: Path, home: Path) -> None:
    named = [p for p in sorted(tree.rglob("*")) if p.is_file() and not p.is_symlink() and f"{home}/".encode() in p.read_bytes()]
    if named:
        sys.exit(f"{named[0].relative_to(tree)} names {home}, the home folder it was built in, so nothing is packaged."
                 f" Files that do: {len(named)}.")


def python_archive() -> Path:
    file = OUT / NAME
    if not file.exists():
        print(f"downloading {URL} (30 MB)")
        part = file.with_suffix(".part")
        with urllib.request.urlopen(URL, timeout=60) as r, part.open("wb") as f:  # noqa: S310  (https, fixed above)
            shutil.copyfileobj(r, f)
        part.rename(file)
    with file.open("rb") as f:
        got = hashlib.file_digest(f, "sha256").hexdigest()
    if got != SHA256:
        file.unlink()
        sys.exit(f"{NAME} doesn't match its hash, so it was deleted.\n  expected {SHA256}\n  got      {got}")
    return file


def seal(py: Path) -> None:
    """Make the bundled Python look for code in its own folders only, however it is started (the window, a restart, the hook,
    the login item): a `lunete` in ~/.local or on PYTHONPATH would otherwise run instead of the one it came with. A `._pth`
    file beside the program does that; it ignores PYTHONPATH, PYTHONHOME and every other PYTHON* variable."""
    name = next(py.glob("lib/python3.*")).name
    (py / "bin" / f"{name}._pth").write_text("".join(f"../lib/{name}{sub}\n" for sub in ("", "/lib-dynload", "/site-packages")),
                                            encoding="utf-8")


def compile_library(python: Path, lib: Path, where: Path) -> None:
    """Compiled now: the installed folder belongs to root, so Python couldn't keep its compiled files there later. Each one
    holds the path of its source: the installed one, not the one here. -B and -f, because Python also keeps compiled files
    of what it imports to do this, with the path here, and compileall would leave those as they are."""
    subprocess.run([python, "-B", "-m", "compileall", "-f", "-q", "-j", "2", "--invalidation-mode", "unchecked-hash",
                    "-s", where, "-p", f"/{PLACE}", lib], check=True, cwd=where)


def put_python(where: Path) -> None:
    with tarfile.open(python_archive()) as t:
        t.extractall(where, filter="data")  # makes python/
    py = where / "python"
    for pattern in UNUSED:
        for p in py.glob(pattern):
            shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
    site = next(py.glob("lib/python3.*/site-packages"))
    shutil.copytree(ROOT / "lunete", site / "lunete", ignore=shutil.ignore_patterns("__pycache__"))
    seal(py)
    compile_library(py / "bin/python3", py / "lib", where)


def depends(binary: Path, tmp: Path) -> str:
    """The system libraries the window is linked to, as Debian packages, and xdg-open for links."""
    (tmp / "debian").mkdir()
    (tmp / "debian/control").touch()
    out = subprocess.run(["dpkg-shlibdeps", "-O", f"-e{binary}"], cwd=tmp, check=True, capture_output=True, text=True).stdout  # noqa: S607
    return out.strip().removeprefix("shlibs:Depends=") + ", xdg-utils"


def main() -> None:
    ap = argparse.ArgumentParser(description="Build Lunete's .deb.")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--jobs", default="2", help="compiler jobs at once (each can take over 1 GB of memory; default 2)")
    args = ap.parse_args()
    deb = OUT / f"lunete_{version()}_amd64.deb"
    if args.dry_run:
        python = f"use      {OUT / NAME}" if (OUT / NAME).exists() else f"download {URL}"
        print(f"Dry run: nothing is changed.\n1. build    {APP}/target/release/lunete-app\n2. {python}\n3. write    {deb}")
        return
    subprocess.run(["cargo", "build", "--release", "--locked", "-j", args.jobs], cwd=APP, check=True,  # noqa: S607
                   env=build_env(dict(os.environ), Path.home()))
    OUT.mkdir(exist_ok=True)
    tree = OUT / "tree"
    shutil.rmtree(tree, ignore_errors=True)
    place = tree / PLACE
    place.mkdir(parents=True)
    shutil.copy2(APP / "target/release/lunete-app", place)
    put_python(place)
    for folder in ("usr/bin", "usr/share/applications", "usr/share/icons/hicolor/scalable/apps", "usr/share/doc/lunete", "DEBIAN"):
        (tree / folder).mkdir(parents=True)
    (tree / "usr/bin/lunete-app").symlink_to(f"/{PLACE}/lunete-app")
    (tree / "usr/share/applications/lunete-app.desktop").write_text(DESKTOP, encoding="utf-8")
    shutil.copy(ROOT / "lunete/static/brand/icon.svg", tree / "usr/share/icons/hicolor/scalable/apps/lunete.svg")
    shutil.copy(ROOT / "LICENSE", tree / "usr/share/doc/lunete/copyright")
    check_no_home(tree, Path.home())
    size = sum(p.lstat().st_size for p in tree.rglob("*") if not p.is_dir()) // 1024
    scratch = OUT / "deps"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir()
    needs = depends(place / "lunete-app", scratch)
    shutil.rmtree(scratch)
    (tree / "DEBIAN/control").write_text(f"""Package: lunete
Version: {version()}
Architecture: amd64
Maintainer: Alex Bubnov <200742557+alexb-joat@users.noreply.github.com>
Installed-Size: {size}
Depends: {needs}
Section: devel
Priority: optional
Homepage: https://github.com/alexb-joat/lunete
Description: A live view of your coding workflow
 Lunete in its own window: files, commands, Git and AI steps, on this computer only.
""", encoding="utf-8")
    subprocess.run(["chmod", "-R", "u=rwX,go=rX", tree], check=True)  # noqa: S607  (whatever the umask here was)
    subprocess.run(["dpkg-deb", "--root-owner-group", "--build", tree, deb], check=True)  # noqa: S607
    shutil.rmtree(tree)
    print(f"{deb}  {deb.stat().st_size / 1e6:.0f} MB, {size // 1024} MB installed")


if __name__ == "__main__":
    main()
