# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Shared test setup: every temp folder a run makes lands in one run folder, removed when the run ends.

Tests call tempfile.mkdtemp() freely and most never clean up: each run left about 480 folders, and on a computer
whose /tmp is a RAM disk they filled it. Pointing tempfile, and through TMPDIR, TEMP and TMP every program a test
starts (Lunete itself, the browsers), at one folder keeps them together. That folder goes at exit; one a killed run
left goes when a later run starts a day on (a run may still be using a newer one).
"""
from __future__ import annotations

import atexit
import os
import shutil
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
    run = tempfile.mkdtemp(prefix=_PREFIX)
    atexit.register(shutil.rmtree, run, True)
    tempfile.tempdir = run
    for name in ("TMPDIR", "TEMP", "TMP"):
        os.environ[name] = run
    return run


RUN_FOLDER = _run_folder()
