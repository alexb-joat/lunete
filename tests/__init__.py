# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Shared test setup: every temp folder a run makes lands in one run folder, removed when the run ends.

Tests call tempfile.mkdtemp() freely and most never clean up: each run left about 480 folders, and on a computer
whose /tmp is a RAM disk they filled it. Pointing tempfile, and through TMPDIR, TEMP and TMP every program a test
starts (Lunete itself, the browsers), at one folder keeps them together. That folder goes at exit; one a killed run
left goes when a later run starts a day on (a run may still be using a newer one).

The terminal tests open real shells, and those load the shell setup of whoever runs them: with Lunete's own hook
in it, each run wrote its test commands into that person's ~/.lunete/commands.log and ~/.bash_history. LUNETE_HOME
and HISTFILE point both into the run folder.
"""
from __future__ import annotations

import atexit
import os
import shutil
import socketserver
import tempfile
import time
from pathlib import Path

_PREFIX = "lunete-tests-"


def _run_folder() -> str:
    for old in Path(tempfile.gettempdir()).glob(_PREFIX + "*"):
        try:
            if time.time() - old.stat().st_mtime > 86400:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
    # Resolved, as Lunete prints it: macOS spells its temporary folder through a link, Windows sometimes in short form
    run = os.path.realpath(tempfile.mkdtemp(prefix=_PREFIX))
    atexit.register(shutil.rmtree, run, True)
    tempfile.tempdir = run
    for name in ("TMPDIR", "TEMP", "TMP"):
        os.environ[name] = run
    os.environ["LUNETE_HOME"] = os.path.join(run, "lunete-home")
    os.environ["HISTFILE"] = os.path.join(run, "shell-history")
    return run


RUN_FOLDER = _run_folder()

# serve_forever() looks for shutdown() every 0.5 s, so each test server took up to that long to stop. Tests only:
# the product's own servers keep the standard library's default.
_serve_forever = socketserver.BaseServer.serve_forever
socketserver.BaseServer.serve_forever = lambda self, poll_interval=0.01: _serve_forever(self, poll_interval)

# `gate install` asks the `claude` on the PATH for its version. A test run must neither depend on nor start it.
from lunete import gate_install  # noqa: E402  (after the folders above are set)

gate_install._claude_path = lambda: None
