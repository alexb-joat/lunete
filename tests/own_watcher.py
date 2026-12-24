# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A persistence watcher for tests, which sees only files the test wrote."""
from pathlib import Path
from unittest import mock

from lunete import alerts


def own_watcher(within: Path, root: Path, alerter, **kw) -> alerts.PersistenceWatcher:
    """Leaves out this computer's own crontab, services, registry and scheduled tasks: they can change while a test
    runs (Windows Defender updated itself and its tasks during one)."""
    every = alerts.persistence_targets

    def own(*args):
        return [t for t in every(*args) if t.path and t.path.is_relative_to(within)]
    with mock.patch.object(alerts, "persistence_targets", own):
        return alerts.PersistenceWatcher(root, alerter, every_s=0, **kw)
