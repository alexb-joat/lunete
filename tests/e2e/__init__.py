# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Browser tests. On Linux they are the first to go when memory runs out, however they were started (scripts/check.py
adds a memory limit): the browsers inherit this process's score, and an editor's windows would be killed before them."""

import contextlib
import os
from pathlib import Path

if os.environ.get("LUNETE_E2E"):
    with contextlib.suppress(OSError):  # no such file outside Linux
        Path("/proc/self/oom_score_adj").write_text("1000", encoding="ascii")
