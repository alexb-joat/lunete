# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Settings in ~/.lunete/settings.json: one schema, validated on every write.

The page reads them with GET /api/settings and changes them with POST
/api/settings (owner key required, see auth.py). A POST carries only the
fields that change; they are merged onto the current settings, checked
against SCHEMA, and written atomically. Unknown keys and bad values are
refused with a message saying which one and why, nothing is half-applied.
"""

from __future__ import annotations

import contextlib
import copy
import json
import math
import re
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

from .auth import write_private

VERSION = 2  # 2: look.brightness is the Dawn-Dusk slider (0-100); in older files it meant -40..40 and is dropped
NAME = re.compile(r"^[^/\\\0]{1,100}$")  # one folder name, not a path
# The page shows live as Activity and alerts as Review; the ids stay, so a saved file keeps meaning the same tabs.
# nodes: new in 0.7; log: the change log; dashboard: last, so it takes key 8 and no older key moves
VIEWS = ["live", "replay", "details", "terminal", "alerts", "nodes", "log", "dashboard"]
# Learn and Study left the product: a saved file or a synced copy that still names them loads without them.
RETIRED_VIEWS = ("learn", "study")
SEVERITIES = ["info", "medium", "high", "critical"]
# One Dawn-Dusk pair (Alex, 17 Dec 2026): look.theme (the six themes' family) left the schema, as palette,
# accent, surface, text, font, radius and background.* did with the six fixed themes; a saved file or a synced copy
# that still has them loads, and those keys are dropped. brightness came back as the Dawn-Dusk slider (0-100), so an
# older file's brightness, which meant -40..40, is dropped too (Settings._load, sync._merge_settings).
RETIRED_LOOK = ("theme", "palette", "accent", "surface", "text", "font", "radius", "background")
# alerts.colors (a colour per severity) left too: alerts wear the theme's status colours. Dropped the same way.
RETIRED_ALERTS = ("colors",)
# features.xp (levels and XP in the top bar) left the product too. Dropped the same way.
RETIRED_FEATURES = ("xp",)

# The departments the first visit asks about, in the order it shows them. The page holds their names and which tabs
# each one starts with (DEPARTMENTS in static/app.js); a test keeps the two lists the same.
DEPARTMENTS = ["engineering", "data", "security", "operations", "finance", "legal", "learning", "product", "design",
               "research", "sales", "marketing", "support", "people", "leadership", "other"]

# Leaf specs: (kind, default, *args). Dicts nest.
SCHEMA: dict = {
    "setup_done": ("bool", False),
    # Picked on the first visit or in Settings > Appearance. Only a label: the tabs it started with are in layout.
    "profile": {"department": ("enum", None, [None, *DEPARTMENTS])},
    "look": {
        # light and dark are shown as Dawn and Dusk; sun switches at sunrise and sunset at look.place
        "mode": ("enum", "system", ["system", "light", "dark", "sun"]),
        "brightness": ("int", 50, 0, 100),  # Dawn and Dusk's background, panels, wells and lines; 50 is standard
        # For Follow the sun: a city from the page's list, or typed coordinates (city empty). Worked out on this computer.
        "place": {"city": ("place_name", None), "lat": ("coord", None, -90, 90), "lon": ("coord", None, -180, 180)},
        "contrast": ("bool", False),  # higher contrast: muted text and control borders pushed further from the background
        "font_size": ("int", 16, 12, 20),  # text in px; code is set at 14/16 of it
        "density": ("enum", "comfortable", ["compact", "comfortable", "spacious"]),
        "animations": ("bool", True),
    },
    "layout": {
        "nav_position": ("enum", "top", ["top", "bottom", "left", "right"]),
        "nav_labels": ("bool", False),
        "single_keys": ("bool", True),  # 1-9, ? and / act from anywhere on the page, A and D on a focused card (WCAG 2.1.4 needs a way off)
        "views": ("views", list(VIEWS)),
        "hidden": ("viewset", []),
        "default_view": ("enum", "live", VIEWS),
    },
    "features": {
        "terminal": ("bool", False),
        # Linux: the Terminal tab's shell may use sudo. Off: the shell gets the no-new-privileges flag.
        # On, under the login service: the shell is started through the user service manager instead,
        # so the service itself keeps its sandbox. Needs a pairing password; refused if sudo is passwordless.
        "terminal_root": ("bool", False),
    },
    "alerts": {
        "ai_commands": ("bool", True),
        "stalls": ("bool", True),
        "refused_access": ("bool", True),
        "persistence": ("bool", True),
        "system_log": ("bool", True),
        "cost": ("bool", True),
        "view": ("enum", "grouped", ["grouped", "timeline", "compact"]),
        "toast_min": ("enum", "high", SEVERITIES),
        "notify": ("bool", False),
        "sound": ("bool", False),
    },
    "sources": {
        "trioditis_log": ("path", None),
        "claude_code": ("bool", True),
        "codex": ("bool", True),
        # Folder names (anywhere in the tree) the file watcher leaves out, on top of its built-in list
        # (.git, node_modules, .venv, build…). For projects with more than 5,000 files.
        "skip_dirs": ("names", [], 50),
        # In a folder inside a bigger repository: list only the commits that change this folder (off: every commit).
        "git_folder_only": ("bool", False),
    },
    "nodes": {
        # Where `ninshubur serve` listens, if not on this default (http://127.0.0.1:8790/). This computer only.
        "ninshubur_url": ("local_url", None),
    },
    "runs": {
        # GitHub Actions runs: local repo folders whose last runs show on the Dashboard, read with `gh run list` (a network
        # call to GitHub through the GitHub CLI). Empty: off, and gh is never run.
        "remote_repos": ("paths", [], 10),
    },
    "security": {
        # A paired browser stays paired this long after its last request (sliding).
        "session_minutes": ("int", 240, 5, 10080),
    },
    "approvals": {
        # How long a risky command waits for a person's Allow or Deny (see gate.py) before the hook falls back.
        # `gate install` sets the hook's own timeout in Claude Code's settings from this: install again after changing it.
        "wait_seconds": ("int", 300, 10, 1800),
        # Plugin names (the part before `@`) of other tools that also hold risky commands. When one of them is on in
        # Claude Code's settings, `gate install`, `gate status` and the page say both will ask. Empty: no such line.
        "other_gates": ("names", [], 20),
    },
    "usage": {
        "fresh_threshold": ("int", 150_000, 10_000, 1_000_000),
        # When your Claude plan's weekly window resets, copied once from the official usage panel.
        # Other apps and machines share that window but leave no transcripts here, so it can't be derived.
        "week_anchor": ("datetime", None),
    },
}

# Changing these only takes effect after a restart (POST /api/restart).
RESTART_KEYS = {("features", "terminal"), ("sources", "trioditis_log"), ("sources", "claude_code"), ("sources", "codex"),
                ("sources", "skip_dirs"), ("sources", "git_folder_only")}


class SettingsError(ValueError):
    pass


def defaults(schema: dict = SCHEMA) -> dict:
    return {k: defaults(v) if isinstance(v, dict) else copy.deepcopy(v[1]) for k, v in schema.items()}


def _leaf(spec: tuple, value, where: str):
    kind = spec[0]
    if kind == "bool":
        if isinstance(value, bool):
            return value
    elif kind == "enum":
        if value in spec[2]:
            return value
        raise SettingsError(f"{where}: must be one of {', '.join(str(v) for v in spec[2] if v is not None)}"
                            + (", or empty" if None in spec[2] else ""))
    elif kind == "int":
        if isinstance(value, int) and not isinstance(value, bool) and spec[2] <= value <= spec[3]:
            return value
        raise SettingsError(f"{where}: must be a whole number from {spec[2]} to {spec[3]}")
    elif kind == "float":
        if isinstance(value, (int, float)) and not isinstance(value, bool) and spec[2] <= value <= spec[3]:
            return float(value)
        raise SettingsError(f"{where}: must be a number from {spec[2]} to {spec[3]}")
    elif kind == "coord":
        if value is None or (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and spec[2] <= value <= spec[3]):
            return None if value is None else float(value)
        raise SettingsError(f"{where}: must be a number from {spec[2]} to {spec[3]}, or empty")
    elif kind == "place_name":
        if value is None or (isinstance(value, str) and 0 < len(value) <= 100 and value.strip() == value
                             and not any(ord(c) < 32 or ord(c) == 127 for c in value)):
            return value
        raise SettingsError(f"{where}: must be a place name of up to 100 characters, or empty")
    elif kind == "views":
        if isinstance(value, list) and sorted(value) == sorted(VIEWS):
            return list(value)
        raise SettingsError(f"{where}: must list every view exactly once: {', '.join(VIEWS)}")
    elif kind == "viewset":
        if isinstance(value, list) and len(set(value)) == len(value) and all(v in VIEWS for v in value) and len(value) < len(VIEWS):
            return list(value)
        raise SettingsError(f"{where}: must be a list of views to hide, leaving at least one")
    elif kind == "datetime":
        if value is None:
            return None
        if isinstance(value, str) and len(value) <= 40:
            try:
                datetime.fromisoformat(value.replace("Z", "+00:00"))
                return value
            except ValueError:
                pass
        raise SettingsError(f"{where}: must be a date and time like 2026-10-16T09:00, or null")
    elif kind == "names":
        if isinstance(value, list) and len(value) <= spec[2] and all(isinstance(v, str) and NAME.match(v) and v not in (".", "..") for v in value):
            return list(dict.fromkeys(value))
        raise SettingsError(f"{where}: must be a list of up to {spec[2]} names (no slashes)")
    elif kind == "local_url":
        from .nodes import clean_url
        if value is None or value == "" or (isinstance(value, str) and clean_url(value)):
            return clean_url(value) if value else None
        raise SettingsError(f"{where}: must be an address on this computer like http://127.0.0.1:8790/, or empty")
    elif kind == "paths":
        if isinstance(value, list) and len(value) <= spec[2] and all(isinstance(v, str) and 0 < len(v.strip()) <= 1000 and "\0" not in v for v in value):
            return list(dict.fromkeys(v.strip() for v in value))
        raise SettingsError(f"{where}: must be a list of up to {spec[2]} folder paths")
    elif kind == "path":
        if value is None or (isinstance(value, str) and 0 < len(value) <= 1000 and "\0" not in value):
            return value
        raise SettingsError(f"{where}: must be a file path, or null")
    raise SettingsError(f"{where}: wrong type")


def upgrade_layout(lay) -> None:
    """A layout saved by another version, made to fit this one, in place: views it doesn't know (Learn, Study) leave the
    order, the hidden list and the view it opens on; views added since go in their default place."""
    if not isinstance(lay, dict):
        return
    if isinstance(lay.get("views"), list):
        saved = [v for v in lay["views"] if v in VIEWS]
        for i, v in enumerate(VIEWS):
            if v not in saved:  # right after the view that comes before it by default, wherever the owner moved that
                before = next((saved.index(b) + 1 for b in reversed(VIEWS[:i]) if b in saved), 0)
                saved.insert(before, v)
        lay["views"] = saved
    if isinstance(lay.get("hidden"), list):
        lay["hidden"] = [v for v in lay["hidden"] if v not in RETIRED_VIEWS]
    if lay.get("default_view") in RETIRED_VIEWS:
        lay.pop("default_view")  # it opens where this version opens


# What this computer watches for, how long it trusts a paired browser, whether it offers a shell and how it holds risky
# commands: each computer's own.
# Sync neither sends nor takes these (sync.MACHINE_ONLY), and with two-factor on a change asks for a fresh code.
SECURITY_CHOICES = (("features", "terminal"), ("security", "session_minutes"),
                    ("approvals", "wait_seconds"), ("approvals", "other_gates"),
                    *(("alerts", name) for name, spec in SCHEMA["alerts"].items() if spec[0] == "bool" and name not in ("notify", "sound")))


def merge(current: dict, change: dict, schema: dict = SCHEMA, where: str = "") -> dict:
    """current + change, validated. Raises SettingsError on the first problem."""
    if not isinstance(change, dict):
        raise SettingsError(f"{where or 'settings'}: must be an object")
    out = copy.deepcopy(current)
    for k, v in change.items():
        path = f"{where}.{k}" if where else k
        if k not in schema:
            raise SettingsError(f"{path}: unknown setting")
        spec = schema[k]
        out[k] = merge(out.get(k, defaults(spec)), v, spec, path) if isinstance(spec, dict) else _leaf(spec, v, path)
    return out


def _restart_needed(before: dict, after: dict) -> bool:
    return any(before[a][b] != after[a][b] for a, b in RESTART_KEYS)


class Settings:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()
        self.trouble: str | None = None  # what in the file can't be used, in words; sync sends nothing while it stands
        self.data = self._load(defaults())

    def _load(self, held: dict) -> dict:
        """Saved settings over defaults. What can't be used stays as in `held`: one value, or everything when the file
        can't be read at all. `trouble` says so."""
        self.trouble = None
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("it isn't a JSON object")
        except FileNotFoundError:  # nothing saved yet
            return held
        except (OSError, ValueError, RecursionError) as e:
            why = "it isn't UTF-8 text" if isinstance(e, UnicodeDecodeError) else getattr(e, "strerror", None) or str(e)
            self.trouble = f"settings.json can't be read ({why})"
            return held
        version = raw.pop("version", 1)
        if not (isinstance(version, int) and version >= 2) and isinstance(raw.get("look"), dict):
            raw["look"].pop("brightness", None)  # before 2 it meant -40..40, not the Dawn-Dusk slider
        src = raw.get("sources")
        if isinstance(src, dict) and "switchboard_log" in src and "trioditis_log" not in src:
            src["trioditis_log"] = src.pop("switchboard_log")  # renamed in 0.3
        upgrade_layout(raw.get("layout"))
        unusable = []

        def keep(cur, change, schema, last, where=""):
            for k, v in change.items():
                if k not in schema:
                    continue
                if isinstance(schema[k], dict):
                    if isinstance(v, dict):
                        keep(cur[k], v, schema[k], last[k], f"{where}{k}.")
                    else:
                        cur[k] = copy.deepcopy(last[k])
                        unusable.append(where + k)
                    continue
                try:
                    cur[k] = _leaf(schema[k], v, k)
                except SettingsError:
                    cur[k] = copy.deepcopy(last[k])
                    unusable.append(where + k)
        base = defaults()
        keep(base, raw, SCHEMA, held)
        if unusable:
            self.trouble = f"settings.json holds a value that can't be used: {', '.join(unusable)}"
        return base

    def stand_in(self, last: dict) -> bool:
        """At the start, when the file can't be used or is gone: `last` (the settings as last synced) instead of the defaults.
        False when `last` can't be used either: it is from another version, which knew other settings."""
        with self.lock:
            try:
                self.data = self._load(merge(defaults(), last))
            except SettingsError:
                return False
            if not self.path.exists():
                with contextlib.suppress(OSError):  # a full disk: they stand in until the next start
                    self.update({})
        return True

    def _keep_unusable(self) -> None:
        """What can't be used is about to be written over: keep the file as the person left it. A copy that can't be made
        fails the save, so nothing is lost."""
        if self.trouble and self.path.exists():
            shutil.copy2(self.path, self.path.with_name(f"{self.path.name}.unreadable-{time.strftime('%Y%m%d-%H%M%S')}"))

    def update(self, change: dict) -> tuple[dict, bool]:
        """Apply and save a change. Returns (settings, whether a restart is needed).
        The file is read again first, so a key someone edited by hand while Lunete ran (approvals.other_gates has no
        switch on the page) survives a save from the page. If the file can't be read, the copy in memory is used."""
        with self.lock:
            after = merge(self._load(self.data), change)
            restart = _restart_needed(self.data, after)
            self._keep_unusable()
            write_private(self.path, json.dumps({"version": VERSION, **after}, indent=2))
            self.data, self.trouble = after, None
        return after, restart

    def would_change(self, change: dict | None, paths) -> bool:
        """Whether saving `change` (None: a reset) would alter any of these settings. Raises SettingsError as update does."""
        with self.lock:
            before = self._load(self.data)
            after = defaults() if change is None else merge(before, change)
        return any(before[a][b] != after[a][b] for a, b in paths)

    def refresh(self) -> bool:
        """Take up what another process saved (a second Lunete, `sync now`). True when something changed."""
        with self.lock:
            before, self.data = self.data, self._load(self.data)
            return self.data != before

    def reset(self) -> dict:
        with self.lock:
            self._load(self.data)  # says whether the file there now can be used
            self._keep_unusable()
            self.data = defaults()
            write_private(self.path, json.dumps({"version": VERSION, **self.data}, indent=2))
            self.trouble = None
        return self.data
