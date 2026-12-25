# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Your team's stopped agents, through a folder the team already shares.

No server and no accounts: each computer writes one file, `lunete-team-<member id>.json`, into a folder that Syncthing,
Drive, Dropbox or Nextcloud already carries between the team, and reads everyone else's. Each file is sealed with the
team passphrase the way settings sync seals its copy (sync.py: ChaCha20-Poly1305, key from scrypt); its clear header names
only a random member id and the time, so the carrier sees no names and no projects.

What travels, for each of this project's agents that has been stopped for ten minutes (a usage limit, an API error, a
permission prompt): a short id, the kind of stop, its fixed reason words, the project folder's name (or nothing, when
hidden), when it stopped, the reset time, and the owner's "I know, no help needed". Plus the person's name, the stops
they offered to help with, and four counts from their Dashboard for its Team lane (the worst state, how many rows are
down, how many slow, how many in all), never which rows. What never travels: prompts, paths, session ids, error text,
commands, cost or activity.
Nobody can answer a prompt or restart a session from another computer.

Known limit: anyone with the passphrase can write a file under any name; a team server with sign-in would fix that.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import math
import os
import re
import secrets
import threading
import time
from pathlib import Path

from .redact import redact_path
from .sync import SharedConfig, derive_key, open_blob, peek, read_shared, seal, write_fresh

SHARE_AFTER_S = 600  # a stop answered within ten minutes never reaches the team
STALE_AFTER_S = 1800  # a computer not heard from for half an hour (its Lunete is off): its stops aren't shown
WINDOW_S = 660  # another Lunete here writes its stops at least every HEARTBEAT_S: after two it is taken for closed
WINDOW_KEPT_S = 86400  # but its "I know" marks are kept for a day: the computer may have slept
HELP_KEPT_S = 86400
HEARTBEAT_S = 300  # written at least this often while Lunete runs, so a long stop stays fresh
CLOCK_SKEW_S = 300  # how far a teammate's clock may run ahead of ours, or a stop of theirs ahead of its own file
MOVE_S = 60  # an old-looking file has moved when its time is this much later than the last one counted
MOVED_WITHIN_S = 900  # it counts as still moving for three heartbeats after its last move
NEARLY_STALE_S = STALE_AFTER_S - 2 * HEARTBEAT_S  # from here a file is watched for a clock that runs behind
TICK_S = 30
MAX_FILE = 64 * 1024
MAX_NAME = 40
MAX_STOPS = 20
MAX_HELPING = 50
KINDS = ("limit", "error", "permission")
BOARD_STATES = ("ok", "slow", "down", "nodata")  # board.WORDS's keys: a Dashboard row's state
MAX_ROWS = 999
PERMISSION_REASON = "waiting on a permission answer"
_FILE = re.compile(r"lunete-team-([0-9a-f]{16})\.json")
_ID = re.compile(r"[0-9a-f]{16}")


class TeamError(Exception):
    pass


class NameTaken(TeamError):
    pass


def _gone(folder: Path) -> TeamError:
    return TeamError(f"{folder} is not a folder any more: bring it back, or leave the team and join again with the right one")


def stop_id(session: str, at: float) -> str:
    """A stop's id on the team: stable for one stop, and it names no session."""
    return hashlib.sha256(f"{session}|{float(at):.3f}".encode()).hexdigest()[:16]


def _project(cwd: str) -> str | None:
    name = re.split(r"[\\/]+", str(cwd or "").rstrip("\\/"))[-1]
    return name[:80] or None


# Characters that move or hide text on the page: a teammate's name must not reorder what follows it or break a line.
_BIDI = dict.fromkeys(map(ord, "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"))
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


def _text(v, n: int) -> str | None:
    """Words from a person or a file: no control or direction-changing characters, one line, cut to n."""
    if not isinstance(v, str):
        return None
    v = _CONTROL.sub(" ", v.translate(_BIDI)).strip()[:n].strip()
    return v or None


def _num(v) -> float | None:
    """A finite number, or None: NaN and Infinity aren't JSON, and the page parses what this sends it."""
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return None
    try:
        v = float(v)
    except OverflowError:  # an integer too big for a float
        return None
    return v if math.isfinite(v) else None


def _board(v) -> dict | None:
    """A Dashboard count as it may travel: the worst state and three whole numbers, else nothing."""
    if not isinstance(v, dict) or v.get("worst") not in BOARD_STATES:
        return None
    n = {k: v.get(k) for k in ("down", "slow", "rows")}
    if not all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= MAX_ROWS for x in n.values()):
        return None
    # counts that contradict each other were never counted by a Lunete: show nothing rather than a made-up row
    trouble = "down" if n["down"] else "slow" if n["slow"] else None  # what the worst state must be, if any row is in trouble
    if n["down"] + n["slow"] > n["rows"] or (trouble and v["worst"] != trouble) or (not trouble and v["worst"] in ("down", "slow")):
        return None
    return {"worst": v["worst"], **n}


class Team(SharedConfig):
    """Holds team.json, writes this computer's file, reads the others'. `stalls` and `permissions` are the watcher's
    waiting_stalls and waiting_permissions (each takes `now=`); `board` gives this computer's Dashboard count
    (board.Board.summary), set once the Dashboard exists. `folder` is the watched one: with a second Lunete on another
    project, each keeps its stops in team.json under its own folder, and either writes them all to the team."""

    def __init__(self, home: Path, stalls=None, permissions=None, alerter=None, board=None, folder: Path | None = None):
        self.home, self.stalls, self.permissions, self.alerter, self.board = home, stalls, permissions, alerter, board
        self.file = home / "team.json"
        self.lock = threading.RLock()
        self.cfg: dict = {}
        self._window = hashlib.sha256(str(folder).encode("utf-8", "replace")).hexdigest()[:16] if folder else secrets.token_hex(8)
        self.folder = folder
        self._written_sig: str | None = None
        self._written_at: float | None = None  # by this Lunete; last_write may be another's
        self._old_files: dict[str, tuple[float, int, float]] = {}  # member -> (its time, moves seen, when the last one was)
        self._behind: set[str] = set()  # members judged to have a clock that runs behind, until their file looks new again
        self._reload()

    # ----- configuration
    def _load(self, text: str | None) -> None:
        self.cfg = {}
        try:
            cfg = json.loads(text) if text else None
            if isinstance(cfg, dict) and cfg.get("path") and _ID.fullmatch(str(cfg.get("member"))) and cfg.get("key") and cfg.get("salt"):
                self.cfg = cfg
        except (ValueError, RecursionError):
            pass

    @property
    def configured(self) -> bool:
        self._glance()
        return bool(self.cfg)

    def key(self) -> bytes:
        return base64.b64decode(self.cfg["key"])

    def salt(self) -> bytes:
        return base64.b64decode(self.cfg["salt"])

    def _dir(self) -> Path:
        return Path(self.cfg["path"]).expanduser()

    def _mine(self) -> Path:
        return self._dir() / f"lunete-team-{self.cfg['member']}.json"

    def _alert(self, severity: str, title: str, detail: str = "", fp: str | None = None, expected: bool = True) -> None:
        if self.alerter:
            self.alerter.raise_(severity, "sync", title, detail, fingerprint=fp, expected=expected)

    def status(self, now: float | None = None) -> dict:
        self._glance()
        c = self.cfg
        if not c:
            return {"configured": False}
        now = time.time() if now is None else now
        error = c.get("last_error")
        ahead: list[str] = []  # teammates left out because their file is dated in our future
        behind: list[str] = []  # teammates whose file looks old although it keeps changing
        try:
            teammates = len(self._others(now, ahead=ahead, behind=behind))
        except TeamError as e:  # the page may ask before the worker has looked
            teammates, error = 0, str(e)
        return {"configured": True, "where": str(self._dir()), "name": c.get("name"), "hide_project": bool(c.get("hide_project")),
                "last_write": c.get("last_write"), "last_error": error, "teammates": teammates, "clock_ahead": ahead,
                "clock_behind": behind,
                "share_after_s": SHARE_AFTER_S}

    def setup(self, path: str, passphrase: str, name: str, hide_project: bool = False, now: float | None = None,
              new_team: bool = False) -> dict:
        """Join the team whose files are in `path` (the passphrase must open them), or start one there. Starting one needs
        `new_team`: without it, a folder with no readable team file is left alone and the answer says so ("needs": "new_team",
        and "unreadable": how many team files are there but can't be read)."""
        if not isinstance(passphrase, str) or len(passphrase) < 8:
            raise TeamError("the team passphrase needs at least 8 characters")
        name = _text(name, MAX_NAME)
        if not name:
            raise TeamError("give the name your team will see")
        if not path or not isinstance(path, str):
            raise TeamError("which folder does your team share?")
        try:
            folder = Path(os.path.abspath(Path(path).expanduser()))  # the next start may be from another folder
        except RuntimeError as e:  # ~someone, and there is no such user here
            raise TeamError(f"{path} is not a folder") from e
        if not folder.is_dir():
            raise TeamError(f"{folder} is not a folder")
        files = sorted(folder.glob("lunete-team-*.json"))
        if not files and not new_team:  # a teammate's file may not have synced yet, or this isn't the shared folder
            return {"configured": bool(self.cfg), "needs": "new_team"}
        headers = []
        for f in files:
            text = self._read(f)
            h = peek(text) if text else None
            if h:
                headers.append((h["updated"], h["salt"], text))
        if files and not headers and not new_team:  # still arriving, or damaged: the team they belong to mustn't be doubled
            return {"configured": bool(self.cfg), "needs": "new_team", "unreadable": len(files)}
        key = salt = None
        for _, s, text in sorted(headers, key=lambda x: x[0]):  # the team's salt: whichever copy the passphrase opens
            k = derive_key(passphrase, s)
            if open_blob(k, text) is not None:
                key, salt = k, s
                break
        if headers and key is None:
            raise TeamError("wrong passphrase for the team files in that folder")
        if key is None:
            salt = os.urandom(16)
            key = derive_key(passphrase, salt)
        self._glance()
        mine = self.cfg.get("member")  # this computer joining again may keep its name
        for f in files:
            m = _FILE.fullmatch(f.name)
            text = self._read(f) if m and m.group(1) != mine else None
            p = open_blob(key, text) if text else None
            taken = _text(p.get("name"), MAX_NAME) if isinstance(p, dict) else None
            if taken and taken.casefold() == name.casefold():
                h = peek(text)
                old = h and (time.time() if now is None else now) - h["updated"] > STALE_AFTER_S
                raise NameTaken(f"A teammate already uses the name '{taken}'. Choose another, for example with your surname initial."
                                + (f" If that was you on an earlier setup, delete {f.name} from the folder and join again." if old else ""))
        with self._turn():
            before, sig = self.cfg, self._written_sig
            old_file = self._mine() if before else None
            self.cfg = {"path": str(folder), "member": secrets.token_hex(8), "name": name, "hide_project": bool(hide_project),
                        "salt": base64.b64encode(salt).decode(), "key": base64.b64encode(key).decode(),
                        "known": {}, "helping": {}, "last_write": None, "last_error": None}
            self._written_sig = None
            try:
                self.write(now=now)
            except BaseException as e:  # nothing was joined: what was in force stays, here and in the folder
                with contextlib.suppress(OSError):
                    self._mine().unlink()
                self.cfg, self._written_sig = before, sig
                if isinstance(e, OSError):
                    raise TeamError(f"can't save the team settings: {e.strerror or e}") from e
                raise
            if old_file:  # only now that the new one is written
                with contextlib.suppress(OSError):
                    old_file.unlink()
        self._alert("info", f"Team view on: {folder}",
                    f"Your team sees you as '{name}'. Only stops that last ten minutes travel, sealed with the team passphrase.", "team-on")
        return self.status(now)

    def leave(self) -> None:
        with self._turn():
            if not self.cfg:
                return
            removed = self._remove_mine()
            self.cfg = {}
            try:
                self.file.unlink()
            except OSError:
                pass
        self._alert("info", "You left the team view",
                    "This computer's file was removed from the team folder; the others stay." if removed else
                    "The team folder couldn't be reached, so this computer's file couldn't be removed. Teammates stop seeing it "
                    "within half an hour; delete it by hand if it stays.", "team-off")

    def _remove_mine(self) -> bool:
        """True when this computer's file is no longer in the team folder."""
        try:
            self._mine().unlink()
        except FileNotFoundError:
            return self._dir().is_dir()  # a folder that is away may still hold it
        except OSError:
            return False
        return True

    def set_hide(self, hide: bool, now: float | None = None) -> dict:
        with self._turn():
            if not self.cfg:
                raise TeamError("the team view isn't set up here")
            self.cfg["hide_project"] = bool(hide)
            self._save()  # first: the choice holds for every Lunete here, also when the team folder is away
            self.write(now=now)
        return self.status(now)

    # ----- this computer's stops
    def _own(self, now: float) -> list[dict]:
        out = []
        for s in (self.stalls(now=now) if self.stalls else []):
            kind = "limit" if s.get("kind") == "usage_limit_reached" else "error"
            out.append({"id": stop_id(s["session"], s["at"]), "kind": kind, "reason": _text(s.get("reason"), 60) or "an API error",
                        "cwd": s.get("cwd"), "since": float(s["at"]), "resets": _text(s.get("resets"), 60) if kind == "limit" else None})
        for p in (self.permissions(now=now) if self.permissions else []):
            out.append({"id": stop_id(p["session"], p["at"]), "kind": "permission", "reason": PERMISSION_REASON,
                        "cwd": p.get("cwd"), "since": float(p["at"]), "resets": None})
        return out

    def _name(self, cwd: str) -> str | None:
        """The watched folder's name, as the docs promise: a worktree or a subfolder can name a branch or a client."""
        return _project(redact_path(str(self.folder), 500)) if self.folder else _project(cwd)

    def _payload(self, now: float, others: list[dict]) -> dict:
        own = [{**{k: v for k, v in s.items() if k != "cwd"}, "project": self._name(s["cwd"])} for s in self._own(now)]
        windows = self.cfg.get("windows") if isinstance(self.cfg.get("windows"), dict) else {}
        windows = {k: w for k, w in windows.items() if k != self._window and 0 <= now - w["at"] < WINDOW_KEPT_S}
        mine = list(own)
        ids = {s["id"] for s in own}.union(*({s["id"] for s in w["stops"]} for w in windows.values()))
        for w in windows.values():  # what another Lunete on this computer shares; a stop both see is listed once
            if now - w["at"] < WINDOW_S:
                own += [s for s in w["stops"] if s["id"] not in {o["id"] for o in own}]
        self.cfg["windows"] = {**windows, self._window: {"at": now, "stops": mine}}
        self.cfg["known"] = {k: v for k, v in (self.cfg.get("known") or {}).items() if k in ids}
        live = {f"{m['member']}:{s['id']}" for m in others for s in m["stops"]}
        heard = {m["member"] for m in others}  # who isn't may be asleep: an offer to them waits for a day
        self.cfg["helping"] = {k: now if k in live else v for k, v in (self.cfg.get("helping") or {}).items()
                               if k in live or (k.split(":")[0] not in heard and now - v < HELP_KEPT_S)}
        hide = bool(self.cfg.get("hide_project"))
        stops = [{"id": s["id"], "kind": s["kind"], "reason": s["reason"], "project": None if hide else s["project"],
                  "since": s["since"], "resets": s["resets"], "known": s["id"] in self.cfg["known"]}
                 for s in sorted(own, key=lambda s: s["since"]) if now - s["since"] >= SHARE_AFTER_S][:MAX_STOPS]
        out = {"name": self.cfg["name"], "stops": stops, "helping": sorted(self.cfg["helping"])[:MAX_HELPING]}
        try:
            board = _board(self.board()) if self.board else None
        except Exception:  # noqa: BLE001 - a Dashboard that can't count must not keep the stops from travelling
            board = None
        if board:
            out["board"] = board
        return out

    def write(self, now: float | None = None, others: list[dict] | None = None) -> bool:
        """Seal and write this computer's file. True when it was written."""
        now = time.time() if now is None else now
        with self._turn():
            if not self.cfg:
                return False
            if others is None:
                others = self._others(now)
            payload = self._payload(now, others)
            text = seal(self.key(), self.salt(), self.cfg["member"], payload, after=now - 0.001)
            folder = self._dir()
            if not folder.is_dir():
                raise _gone(folder)
            tmp = folder / f".lunete-team-{self.cfg['member']}.json.tmp"
            try:
                write_fresh(tmp, text)
                os.replace(tmp, self._mine())  # replaced whole: a teammate never reads half a file
            except OSError as e:
                with contextlib.suppress(OSError):
                    tmp.unlink()
                raise TeamError(f"can't write into {folder}: {e.strerror or e}") from e
            self._written_sig = json.dumps(payload, sort_keys=True)
            self.cfg["last_write"] = self._written_at = now
            self.cfg["last_error"] = None
            self._save()
            return True

    # ----- the others
    @staticmethod
    def _read(f: Path) -> str | None:
        """A teammate's file, or None when it can't be read, is too long, isn't text or isn't a regular file."""
        try:
            return read_shared(f, MAX_FILE).decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    def _keeps_moving(self, member: str, updated: float, now: float) -> bool:
        """For a file that looks too old to show. An absent teammate's stops changing; one written by a computer that is on
        moves every HEARTBEAT_S, so then a clock is wrong, ours or theirs. One move may be a late arrival: it takes two,
        no further apart than MOVED_WITHIN_S."""
        last, moves, at = self._old_files.get(member, (updated, 0, now))
        if updated - last >= MOVE_S:
            last, moves, at = updated, (moves if now - at <= MOVED_WITHIN_S else 0) + 1, now
        self._old_files[member] = (last, moves, at)
        return moves >= 2 and now - at <= MOVED_WITHIN_S

    def _others(self, now: float, ahead: list[str] | None = None, behind: list[str] | None = None) -> list[dict]:
        """Every other member heard from in the last half hour, checked and cut: {member, name, updated, stops, helping}.
        `ahead` collects the names of members left out because their file is dated further ahead than a clock may run; only
        files the team key opens count. An old file may just be an absent teammate, so `behind` collects only those whose old
        file keeps changing; they are listed all the same."""
        folder = self._dir()
        try:
            files = sorted(folder.iterdir())
        except OSError as e:
            raise _gone(folder) from e
        out = []
        key = self.key()
        for f in files:
            m = _FILE.fullmatch(f.name)
            if not m or m.group(1) == self.cfg["member"]:
                continue
            text = self._read(f)
            h = peek(text) if text else None
            if not h or h["device"] != m.group(1):
                continue
            age, member = now - h["updated"], m.group(1)
            # Watched from well before the half hour: a clock 28 minutes behind goes over it and back at every heartbeat.
            moving = age > NEARLY_STALE_S and self._keeps_moving(member, h["updated"], now)
            if moving and age > STALE_AFTER_S:
                self._behind.add(member)
            elif not moving:
                self._behind.discard(member)
            if age > STALE_AFTER_S or member in self._behind:
                if moving and behind is not None:
                    p = open_blob(key, text)
                    if isinstance(p, dict):
                        behind.append(_text(p.get("name"), MAX_NAME) or "a teammate")
                if not moving:
                    continue  # a computer that is off; one whose file moves is on, and what waits there is still shown
            if age <= NEARLY_STALE_S:
                self._old_files.pop(member, None)
            if now - h["updated"] < -CLOCK_SKEW_S:
                p = open_blob(key, text) if ahead is not None else None
                if isinstance(p, dict):
                    ahead.append(_text(p.get("name"), MAX_NAME) or "a teammate")
                continue
            p = open_blob(key, text)
            if not isinstance(p, dict):
                continue
            stops, seen = [], set()
            for s in (p.get("stops") if isinstance(p.get("stops"), list) else [])[:MAX_STOPS]:
                if not isinstance(s, dict) or not isinstance(s.get("id"), str) or not _ID.fullmatch(s["id"]) or s["id"] in seen:
                    continue
                since = _num(s.get("since"))
                # a stop began before its file was written (their clock's time, as the header's): not at the epoch, not later
                if s.get("kind") not in KINDS or since is None or not 0 < since <= h["updated"] + CLOCK_SKEW_S:
                    continue
                seen.add(s["id"])
                stops.append({"id": s["id"], "kind": s["kind"], "reason": _text(s.get("reason"), 60) or "",
                              "project": _text(s.get("project"), 80), "since": since,
                              "resets": _text(s.get("resets"), 60), "known": s.get("known") is True})
            helping = [x for x in (p.get("helping") if isinstance(p.get("helping"), list) else [])[:MAX_HELPING]
                       if isinstance(x, str) and re.fullmatch(r"[0-9a-f]{16}:[0-9a-f]{16}", x)]
            out.append({"member": m.group(1), "name": _text(p.get("name"), MAX_NAME) or "a teammate", "updated": h["updated"],
                        "stops": stops, "helping": helping, "board": _board(p.get("board"))})
        return out

    def members(self, now: float | None = None) -> dict:
        """For the Dashboard's Team lane: each teammate heard from in the last half hour, with their Dashboard count
        (None from a Lunete that doesn't send one). Raises TeamError when the folder can't be read."""
        now = time.time() if now is None else now
        self._glance()
        with self.lock:
            if not self.cfg:
                return {"configured": False, "members": []}
            return {"configured": True, "members": [{k: m[k] for k in ("member", "name", "updated", "board")}
                                                    for m in self._others(now)]}

    def view(self, now: float | None = None) -> dict:
        """What the page shows: the teammates' stops, oldest first, each with who offered help, and a note on each of
        this computer's own stops (does the team see it yet, from when, "I know", who offered help)."""
        now = time.time() if now is None else now
        self._glance()
        with self.lock:
            if not self.cfg:
                return {"stops": [], "mine": {}}
            others = self._others(now)
            me = self.cfg["member"]
            helpers: dict[str, list[str]] = {}
            for m in others:
                for target in m["helping"]:
                    helpers.setdefault(target, []).append(m["name"])
            mine_helping = set(self.cfg.get("helping") or {})
            stops = []
            for m in others:
                for s in m["stops"]:
                    target = f"{m['member']}:{s['id']}"
                    stops.append({**s, "member": m["member"], "name": m["name"], "helping": target in mine_helping,
                                  "helpers": [n for n in helpers.get(target, [])]})
            known, works = self.cfg.get("known") or {}, not self.cfg.get("last_error")
            mine = {s["id"]: {"shared": works and now - s["since"] >= SHARE_AFTER_S, "from": s["since"] + SHARE_AFTER_S,
                              "known": s["id"] in known, "helpers": helpers.get(f"{me}:{s['id']}", [])}
                    for s in self._own(now)}
            return {"stops": sorted(stops, key=lambda s: (s["since"], s["name"])), "mine": mine}

    def annotate(self, items: list[dict], mine: dict) -> list[dict]:
        """Own stops as /api/gate lists them, each with its team note."""
        out = []
        for x in items:
            sid = stop_id(x["session"], x["at"])
            out.append({**x, "team": {**mine[sid], "id": sid} if sid in mine else None})
        return out

    # ----- actions
    def help(self, member: str, stop: str, on: bool, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        with self._turn():
            if not self.cfg:
                raise TeamError("the team view isn't set up here")
            target = f"{member}:{stop}"
            others = self._others(now)
            if on and not any(m["member"] == member and any(s["id"] == stop for s in m["stops"]) for m in others):
                raise TeamError("that stop is no longer waiting")
            helping = self.cfg.setdefault("helping", {})
            if on:
                helping[target] = now
            else:
                helping.pop(target, None)
            self.write(now=now, others=others)
        return self.view(now)

    def know(self, stop: str, on: bool, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        with self._turn():
            if not self.cfg:
                raise TeamError("the team view isn't set up here")
            if on and stop not in {s["id"] for s in self._own(now)}:
                raise TeamError("that stop is no longer waiting")
            known = self.cfg.setdefault("known", {})
            if on:
                known[stop] = now
            else:
                known.pop(stop, None)
            self.write(now=now)
        return self.view(now)

    # ----- the worker
    def tick(self, now: float | None = None) -> None:
        """Write this computer's file when what it shares changed, and every few minutes anyway."""
        now = time.time() if now is None else now
        if not self.cfg and not self.file.exists():
            return
        with self._turn():
            if not self.cfg:
                return
            try:
                others = self._others(now)
                sig = json.dumps(self._payload(now, others), sort_keys=True)
                since_write = now - (self._written_at or 0)
                # a clock stepped back makes the last write look like it is in the future: then it is due, not never
                if sig != self._written_sig or self.cfg.get("last_error") or not 0 <= since_write < HEARTBEAT_S:
                    self.write(now=now, others=others)
            except TeamError as e:
                if self.cfg.get("last_error") != str(e):
                    self.cfg["last_error"] = str(e)
                    with contextlib.suppress(OSError):  # a full disk: the error is still shown, and the worker lives
                        self._save()
                    self._alert("medium", "Team view isn't working", f"{e}. Your team doesn't see your stops until it works again.",
                                "team-error", expected=False)
            except Exception as e:  # never let the worker die
                self.cfg["last_error"] = f"{type(e).__name__}: {e}"


def start_worker(team: Team) -> threading.Thread:
    def loop():
        while True:
            team.tick()
            time.sleep(TICK_S)
    t = threading.Thread(target=loop, daemon=True, name="lunete-team")
    t.start()
    return t
