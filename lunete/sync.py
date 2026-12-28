# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Settings on more than one computer, through a place you own.

No account server: the copy lives in a folder that Dropbox, Drive, Nextcloud or Syncthing already
carry, or in a private GitHub Gist. It is encrypted on this computer with a passphrase before it
leaves (ChaCha20-Poly1305, RFC 8439, key from scrypt), so the carrier can't read it; only
the writing computer's name, the time and its id (writer_id) stay readable beside it.
What travels: settings (minus machine-specific ones), when each computer last synced and its id. What an
older Lunete put in the copy (its XP, its finished Learn levels) is carried back as it is, unread,
so a computer still running that version loses nothing. What never travels: pairing, passwords,
second-factor secrets, sessions, alerts, sessions' activity, tokens. The sync configuration itself
(where, the token, the derived key) stays in ~/.lunete/sync.json, readable only by you, and is
never part of what is synced.

Merge rule: a setting changed here and not sent yet stays; every other one follows the newest copy (an alert says so).
When both computers changed the same one, the last to send wins, not the last to change: a change up to five minutes old
goes out over the copy, whatever the clocks say. One that waited longer (the folder was away) wins only over a copy
written before it.
"""

from __future__ import annotations

import base64
import contextlib
import errno
import hashlib
import json
import os
import re
import secrets
import socket
import stat
import struct
import threading
import time
from http import client
from pathlib import Path
from urllib import error, request

from . import __version__
from .auth import write_private
from .settings import RETIRED_ALERTS, RETIRED_FEATURES, RETIRED_LOOK, SECURITY_CHOICES, SettingsError, _restart_needed, defaults, merge, upgrade_layout

# ---------------------------------------------------------------- ChaCha20-Poly1305 (RFC 8439)

_M32 = 0xFFFFFFFF


def _rotl(v: int, n: int) -> int:
    return ((v << n) | (v >> (32 - n))) & _M32


def _quarter(s: list[int], a: int, b: int, c: int, d: int) -> None:
    # Two operations per line, as RFC 8439 section 2.1 writes the quarter round.
    s[a] = (s[a] + s[b]) & _M32; s[d] = _rotl(s[d] ^ s[a], 16)  # noqa: E702
    s[c] = (s[c] + s[d]) & _M32; s[b] = _rotl(s[b] ^ s[c], 12)  # noqa: E702
    s[a] = (s[a] + s[b]) & _M32; s[d] = _rotl(s[d] ^ s[a], 8)  # noqa: E702
    s[c] = (s[c] + s[d]) & _M32; s[b] = _rotl(s[b] ^ s[c], 7)  # noqa: E702


def chacha20_block(key: bytes, counter: int, nonce: bytes) -> bytes:
    state = [0x61707865, 0x3320646E, 0x79622D32, 0x6B206574, *struct.unpack("<8L", key), counter & _M32, *struct.unpack("<3L", nonce)]
    w = list(state)
    for _ in range(10):
        # a column round, then a diagonal round (RFC 8439 section 2.3)
        _quarter(w, 0, 4, 8, 12); _quarter(w, 1, 5, 9, 13); _quarter(w, 2, 6, 10, 14); _quarter(w, 3, 7, 11, 15)  # noqa: E702
        _quarter(w, 0, 5, 10, 15); _quarter(w, 1, 6, 11, 12); _quarter(w, 2, 7, 8, 13); _quarter(w, 3, 4, 9, 14)  # noqa: E702
    return struct.pack("<16L", *((w[i] + state[i]) & _M32 for i in range(16)))


def chacha20_xor(key: bytes, counter: int, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    for i in range(0, len(data), 64):
        block = chacha20_block(key, counter + i // 64, nonce)
        chunk = data[i:i + 64]
        out[i:i + len(chunk)] = bytes(a ^ b for a, b in zip(chunk, block, strict=False))  # the last chunk is shorter
    return bytes(out)


def poly1305_mac(key: bytes, msg: bytes) -> bytes:
    r = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(key[16:], "little")
    p = (1 << 130) - 5
    acc = 0
    for i in range(0, len(msg), 16):
        chunk = msg[i:i + 16]
        acc = ((acc + int.from_bytes(chunk + b"\x01", "little")) * r) % p
    return ((acc + s) & ((1 << 128) - 1)).to_bytes(16, "little")


def _pad16(b: bytes) -> bytes:
    return b"\x00" * (-len(b) % 16)


def aead_encrypt(key: bytes, nonce: bytes, aad: bytes, plaintext: bytes) -> bytes:
    """ciphertext || 16-byte tag"""
    otk = chacha20_block(key, 0, nonce)[:32]
    ct = chacha20_xor(key, 1, nonce, plaintext)
    mac_data = aad + _pad16(aad) + ct + _pad16(ct) + struct.pack("<QQ", len(aad), len(ct))
    return ct + poly1305_mac(otk, mac_data)


def aead_decrypt(key: bytes, nonce: bytes, aad: bytes, data: bytes) -> bytes | None:
    """The plaintext, or None when the tag doesn't match (wrong key, or tampered)."""
    if len(data) < 16:
        return None
    ct, tag = data[:-16], data[-16:]
    otk = chacha20_block(key, 0, nonce)[:32]
    mac_data = aad + _pad16(aad) + ct + _pad16(ct) + struct.pack("<QQ", len(aad), len(ct))
    import hmac
    if not hmac.compare_digest(poly1305_mac(otk, mac_data), tag):
        return None
    return chacha20_xor(key, 1, nonce, ct)


def derive_key(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)  # like the password hash: ~16 MB, tens of ms


# ---------------------------------------------------------------- the blob

BLOB_NAME = "lunete-sync.json"
# What Lunete 0.5 and older read and write. Every push writes the same copy under both names for one
# release, so a computer not yet upgraded keeps syncing; a later release stops writing it.
OLD_BLOB_NAME = "hlidskjalv-sync.json"
FORMAT = 1


def seal(key: bytes, salt: bytes, device: str, payload: dict, after: float = 0.0, writer: str | None = None) -> str:
    nonce = os.urandom(12)
    # `after`: the newest copy this computer has seen. A pull only takes a copy that is newer than what it
    # has seen, and a coarse clock (Windows ticks every ~15 ms) could stamp two quick pushes the same.
    aad = {"v": FORMAT, "device": device[:60], "updated": round(max(time.time(), after + 0.001), 3)}
    if writer:  # which computer wrote it: two can share a name. An older Lunete reads past it and writes none.
        aad["id"] = writer
    aad_bytes = json.dumps(aad, sort_keys=True, separators=(",", ":")).encode()
    ct = aead_encrypt(key, nonce, aad_bytes, json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode())
    return json.dumps({"v": FORMAT, "salt": base64.b64encode(salt).decode(), "nonce": base64.b64encode(nonce).decode(),
                       "aad": aad, "ct": base64.b64encode(ct).decode()}, indent=1)


def peek(text: str) -> dict | None:
    """The blob's unencrypted header (salt, device, updated, and the writer's id if it gave one), or None if it isn't one."""
    try:
        d = json.loads(text)
        if not isinstance(d, dict) or d.get("v") != FORMAT or not isinstance(d.get("aad"), dict):
            return None
        updated = float(d["aad"].get("updated", 0))
        if updated != updated or updated in (float("inf"), float("-inf")):  # a time that is no time
            return None
        return {"salt": base64.b64decode(d["salt"]), "device": str(d["aad"].get("device", "?")), "updated": updated,
                "id": d["aad"].get("id")}
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return None


def newest(new: str | None, old: str | None) -> str | None:
    """Of the copies under the new and the old name, the one written last. A computer still on 0.5 writes
    only the old name, so reading the new name alone would miss its changes. A tie goes to the new name;
    when neither is a sync copy, the new name's text is returned so the caller can say what's wrong."""
    copies = [(h["updated"], rank, t) for rank, t in ((1, new), (0, old)) if t and (h := peek(t))]
    if copies:
        return max(copies, key=lambda c: c[:2])[2]
    return new or old


def open_blob(key: bytes, text: str) -> dict | None:
    try:
        d = json.loads(text)
        aad_bytes = json.dumps(d["aad"], sort_keys=True, separators=(",", ":")).encode()
        nonce = base64.b64decode(d["nonce"])
        if len(nonce) != 12:  # the cipher takes exactly 12 bytes
            return None
        pt = aead_decrypt(key, nonce, aad_bytes, base64.b64decode(d["ct"]))
        return json.loads(pt) if pt is not None else None
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):  # a file of any other shape is not a blob
        return None


# ---------------------------------------------------------------- what travels, and how it merges

MACHINE_ONLY = (("sources", "trioditis_log"), ("features", "terminal_root"), ("setup_done",),  # never synced
                ("runs", "remote_repos"),  # folder paths of this computer
                ("nodes", "ninshubur_url"),  # an address, with a port, on this computer
                ("sources", "claude_code"), ("sources", "codex"),  # which programs are watched: a shared copy could switch that off
                *SECURITY_CHOICES)  # a shared copy never changes what another computer watches for or lets in
# Settings added after 0.8.3, which refuses a whole copy over one key it doesn't know. They travel beside `settings`, in
# "later_settings", which every version since 0.5 carries back unread. A new synced setting goes on this list.
LATER = (("layout", "single_keys"),)
JOINED = "joined-"  # starts the id of a copy a joining computer wrote: the settings and the name are the last writer's
PULL_EVERY_S = 300
PUSH_AFTER_S = 10  # quiet time after a local change before it is pushed
TICK_S = 5
GIST_RETRY_S = 60  # after a failure
MAX_COPY = 8 * 1024 * 1024  # far above any real copy: settings are small and bounded


class SyncError(Exception):
    pass


def _strip(settings: dict) -> dict:
    out = json.loads(json.dumps(settings))
    out.pop("version", None)
    for path in MACHINE_ONLY:
        d = out
        for k in path[:-1]:
            d = d.get(k, {}) if isinstance(d, dict) else {}
        if isinstance(d, dict):
            d.pop(path[-1], None)
    return out


def _take(d, path: tuple) -> tuple[bool, object]:
    """Remove the value at `path`: (whether there was one, the value)."""
    for k in path[:-1]:
        d = d.get(k) if isinstance(d, dict) else None
    if isinstance(d, dict) and path[-1] in d:
        return True, d.pop(path[-1])
    return False, None


def _put(d: dict, path: tuple, value) -> None:
    """Set the value at `path`. A section that is something else is left as it is, for the settings check to refuse."""
    for k in path[:-1]:
        d = d.setdefault(k, {})
        if not isinstance(d, dict):
            return
    d[path[-1]] = value


TOGETHER = (("look", "place"),)  # one choice in several keys: it changes as a whole


def _leaves(d: dict, at: tuple = ()):
    """Every setting in `d`: (path, value)."""
    for k, v in d.items():
        path = (*at, k)
        if isinstance(v, dict) and path not in TOGETHER:
            yield from _leaves(v, path)
        else:
            yield path, v


def _fp(stripped: dict) -> str:
    return hashlib.sha256(json.dumps({"settings": stripped}, sort_keys=True).encode()).hexdigest()


def _merge_settings(local: dict, remote: dict) -> dict:
    """The remote copy wins (it is newer), except for the machine-only values, which stay local."""
    out = json.loads(json.dumps(remote))
    for path in MACHINE_ONLY:
        src, dst = local, out
        for k in path[:-1]:
            src = src.get(k, {}) if isinstance(src, dict) else {}
            dst = dst.setdefault(k, {}) if isinstance(dst, dict) else {}
        if isinstance(src, dict) and path[-1] in src and isinstance(dst, dict):
            dst[path[-1]] = src[path[-1]]
    out.pop("version", None)
    look = out.get("look")
    if isinstance(look, dict):  # an older Lunete still sends the look keys the fixed themes and Dawn-Dusk replaced
        if any(k in look for k in RETIRED_LOOK):
            look.pop("brightness", None)  # a copy that old meant -40..40 by it, not the Dawn-Dusk slider
        for k in RETIRED_LOOK:
            look.pop(k, None)
    alerts = out.get("alerts")
    if isinstance(alerts, dict):  # and the colour per severity, which alerts no longer take
        for k in RETIRED_ALERTS:
            alerts.pop(k, None)
    features = out.get("features")
    if isinstance(features, dict):  # and the levels-and-XP switch
        for k in RETIRED_FEATURES:
            features.pop(k, None)
    upgrade_layout(out.get("layout"))  # and Learn and Study among the views
    return out


# ---------------------------------------------------------------- carriers


def write_fresh(file: Path, text: str) -> None:
    """Write a new file. Whatever is under that name goes first, so a link left in a shared folder is never written through."""
    file.unlink(missing_ok=True)
    with file.open("x", encoding="utf-8") as f:
        f.write(text)


def read_shared(file: Path, limit: int) -> bytes:
    """What a file in a shared folder holds; OSError when it can't be read, isn't a regular file or is over `limit` bytes.
    Whoever can write to the folder can leave a pipe or a link to a device under the name we read: opening the one, or
    reading the other to its end, would never return. So it is looked at before it is opened and again once open, and
    never read past the limit."""
    odd = OSError(errno.EINVAL, "it isn't a regular file")
    if not stat.S_ISREG(file.stat().st_mode):
        raise odd
    fd = os.open(file, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):  # swapped in between
            raise odd
        data = f.read(limit + 1)
    if len(data) > limit:
        raise OSError(errno.EFBIG, "it is too large")
    return data


class FolderBackend:
    kind = "folder"

    def __init__(self, path: str):
        try:
            self.dir = Path(os.path.abspath(Path(path).expanduser()))  # the next start may be from another folder
        except (RuntimeError, TypeError) as e:  # ~name of nobody here, or not text
            raise SyncError(f"{path} is not a folder") from e
        self.file = self.dir / BLOB_NAME
        self.old_file = self.dir / OLD_BLOB_NAME

    def where(self) -> str:
        return str(self.file)

    @staticmethod
    def _read(file: Path) -> str | None:
        try:
            return read_shared(file, MAX_COPY).decode("utf-8", errors="replace")  # bytes that aren't text: not a copy, says peek
        except FileNotFoundError:
            return None
        except OSError as e:
            raise SyncError(f"can't read {file}: {e.strerror or e}") from e

    def read(self) -> str | None:
        if not self.dir.is_dir():  # an unplugged drive or a cloud folder that isn't mounted is not an empty one
            raise SyncError(f"{self.dir} is not a folder")
        return newest(self._read(self.file), self._read(self.old_file))

    def write(self, text: str) -> None:
        if not self.dir.is_dir():
            raise SyncError(f"{self.dir} is not a folder")
        for file in (self.file, self.old_file):  # each file is replaced whole: a reader never sees half a copy
            try:
                tmp = file.with_name(file.name + ".tmp")
                write_fresh(tmp, text)
                os.replace(tmp, file)
            except OSError as e:
                raise SyncError(f"can't write {file}: {e.strerror or e}") from e


class GistBackend:
    kind = "gist"
    API = "https://api.github.com"

    def __init__(self, token: str, gist_id: str | None = None):
        # The id becomes part of an API path carrying your token: only what a gist id looks like is accepted.
        if gist_id is not None and not re.fullmatch(r"[0-9a-fA-F]{8,64}", gist_id):
            raise SyncError("that doesn't look like a gist id (letters a-f and digits, as in the end of the gist's address)")
        # A header can't carry a line break, and the error that says so would repeat the token.
        if not isinstance(token, str) or not re.fullmatch(r"[!-~]+", token):
            raise SyncError("that doesn't look like a GitHub token (no spaces or line breaks in it)")
        self.token, self.gist_id = token, gist_id

    def where(self) -> str:
        return f"private GitHub Gist {self.gist_id}" if self.gist_id else "a new private GitHub Gist"

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = request.Request(self.API + path, data=data, method=method, headers={  # noqa: S310 -- fixed https:// API
            "Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
            "User-Agent": "Lunete", "X-GitHub-Api-Version": "2022-11-28",
            **({"Content-Type": "application/json"} if data else {})})
        try:
            with request.urlopen(req, timeout=20) as r:  # noqa: S310 -- self.API is a fixed https:// constant
                d = json.loads(r.read().decode("utf-8") or "{}")
            if not isinstance(d, dict):
                raise ValueError("an answer that makes no sense")
            return d
        except error.HTTPError as e:
            why = {401: "GitHub refused the token", 403: "GitHub refused (rate limit or missing gist scope)",
                   404: "that gist doesn't exist, or the token can't see it"}.get(e.code, f"GitHub answered {e.code}")
            raise SyncError(why) from e
        except (error.URLError, OSError, ValueError, RecursionError, client.HTTPException) as e:  # HTTPException: cut off
            raise SyncError(f"couldn't reach GitHub: {getattr(e, 'reason', e)}") from e

    def read(self) -> str | None:
        if not self.gist_id:
            return None
        files = self._call("GET", f"/gists/{self.gist_id}").get("files") or {}
        return newest(self._content(files.get(BLOB_NAME)), self._content(files.get(OLD_BLOB_NAME)))

    @staticmethod
    def _content(f: dict | None) -> str | None:
        if not f:
            return None
        if f.get("truncated") and f.get("raw_url"):
            raw = str(f["raw_url"])
            if not raw.startswith("https://gist.githubusercontent.com/"):  # only GitHub's own file host, never a URL the reply invents
                raise SyncError("GitHub sent an unexpected address for the sync file")
            try:
                with request.urlopen(request.Request(raw, headers={"User-Agent": "Lunete"}), timeout=20) as r:  # noqa: S310 -- checked above
                    return r.read().decode("utf-8")
            except (error.URLError, OSError, ValueError, client.HTTPException) as e:
                raise SyncError(f"couldn't fetch the gist content: {e}") from e
        return f.get("content")

    def write(self, text: str) -> None:
        files = {name: {"content": text} for name in (BLOB_NAME, OLD_BLOB_NAME)}  # one call: both names change together
        if self.gist_id:
            self._call("PATCH", f"/gists/{self.gist_id}", {"files": files})
        else:
            g = self._call("POST", "/gists", {"description": "Lunete sync (encrypted)", "public": False, "files": files})
            self.gist_id = g.get("id")
            if not self.gist_id:
                raise SyncError("GitHub created no gist")


# ---------------------------------------------------------------- one configuration, two running Lunetes

@contextlib.contextmanager
def file_turn(path: Path, wait_s: float = 30.0):
    """One process at a time. Goes on without the lock where the disk has none, or when another holds it for too long."""
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        yield
        return
    try:
        deadline = time.monotonic() + wait_s
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (BlockingIOError, PermissionError):  # held by another process
                if time.monotonic() > deadline:
                    break
                time.sleep(0.02)
            except OSError:  # a disk without locks
                break
        yield
    finally:
        os.close(fd)  # which gives the lock back


class SharedConfig:
    """A configuration file in ~/.lunete that every Lunete on this computer uses (two projects, two ports). Each takes
    a turn: it reads the file again when another changed it, acts, and writes. What was switched off in one window is
    off in all of them, and a file another window removed is never written back.
    A class using it has `file`, `lock` (an RLock) and `cfg`, and `_load(text)`, which fills cfg; None is no file."""

    _text: str | None = None  # the file as last read or written here
    _in_turn = False

    @contextlib.contextmanager
    def _turn(self):
        with self.lock:
            if self._in_turn:
                yield
                return
            with file_turn(self.file.with_suffix(".lock")):
                self._reload()
                self._in_turn = True
                try:
                    yield
                finally:
                    self._in_turn = False

    def _reload(self) -> None:
        try:
            text = self.file.read_text(encoding="utf-8")
        except FileNotFoundError:
            text = None
        except (OSError, ValueError):
            text = ""  # there, but it can't be read: treated as damaged
        if text != self._text:
            self._text = text
            self._load(text)

    def _glance(self) -> None:
        """For what the page shows: reads the file again, unless this Lunete is busy with it."""
        if self.lock.acquire(blocking=False):
            try:
                if not self._in_turn:
                    self._reload()
            finally:
                self.lock.release()

    def _save(self) -> None:
        if self._text is not None and not self.file.exists():  # removed since this turn began: it stays removed
            self._text = None
            self._load(None)
            return
        text = json.dumps(self.cfg)
        write_private(self.file, text)
        self._text = text


# ---------------------------------------------------------------- the syncer

class Syncer(SharedConfig):
    """Holds the configuration (sync.json), pushes and pulls, merges. `settings` is the Settings store."""

    def __init__(self, home: Path, settings, alerter=None, device: str | None = None):
        self.home, self.settings, self.alerter = home, settings, alerter
        self.file = home / "sync.json"
        self.lock = threading.RLock()
        self.cfg: dict = {}
        self.backend = None
        self._pushed_fp = None
        self._changed_at = 0.0
        self._retry_at = 0.0
        self._looked = False  # whether the copy was looked at since this start
        self._waited = False  # for a settings.json that couldn't be used
        self._lost = False  # whether settings.json is gone, with nothing here to put it back from
        self._reload()
        base, gone, stands = self.cfg.get("base"), self.configured and not settings.path.exists(), False
        if (settings.trouble or gone) and isinstance(base, dict) and isinstance(base.get("settings"), dict):
            last, unsent = json.loads(json.dumps(base["settings"])), self.cfg.get("changed")
            upgrade_layout(last.get("layout"))
            for name, noted in (unsent.items() if isinstance(unsent, dict) else ()):
                if isinstance(noted, list) and len(noted) == 2:  # when, and the value
                    _put(last, tuple(name.split(".")), noted[1])
            stands = settings.stand_in(last)
        # The file is gone, and what was in it isn't known: the defaults are nobody's choice, so the shared copy is taken whole.
        self._lost = gone and not (stands and self._base() is not None)
        if gone and stands and settings.data != defaults():  # else it was never there: nothing had been changed
            self._alert("info", "Your settings were put back", "settings.json was gone from Lunete's own folder. The settings as "
                        "last synced are back; to start over, change them in Settings.", "sync-config")
        self.default_device = device or socket.gethostname().split(".")[0][:60] or "this computer"

    # ----- configuration
    def _load(self, text: str | None) -> None:
        self.cfg, self.backend, self._pushed_fp = {}, None, None
        if text is None:
            return
        try:
            cfg = json.loads(text)
            if not isinstance(cfg, dict) or not all(isinstance(cfg.get(k), str) and cfg[k] for k in ("device", "key", "salt")):
                raise ValueError("not a sync configuration")
            if len(base64.b64decode(cfg["key"], validate=True)) != 32 or not base64.b64decode(cfg["salt"], validate=True):
                raise ValueError("a damaged key")
            self.backend = self._backend(cfg)
            self.cfg = cfg
            self._pushed_fp = cfg.get("pushed_fp")  # so that a restart with nothing changed sends nothing
        except (ValueError, KeyError, TypeError, RecursionError, SyncError):
            self._alert("medium", "Sync is off: its configuration can't be read",
                        "The file sync.json in Lunete's own folder is damaged or unreadable. Set sync up again in Settings; the "
                        "copy itself is untouched.",
                        "sync-config", expected=False)

    def _reload(self) -> None:
        super()._reload()
        if self.settings.refresh():  # by another Lunete here, or `sync now`: what this one still holds must not go out over it
            self._alert("info", "Settings changed outside this window", "Another Lunete on this computer, `lunete sync now` or an "
                        "edit of settings.json changed them. They apply now, some only after a restart.",
                        f"sync-pull-{secrets.token_hex(6)}", data={"reload": True})  # its own: a folded one would leave the page old

        self._finish_arrival()

    def _finish_arrival(self) -> None:
        """Lunete stopped, or the disk was full, while settings from another computer were being saved: those that are here now
        came from there. They are no change made here, and must not go out as one."""
        arriving = self.cfg.get("arriving")
        if not isinstance(arriving, dict) or self.settings.trouble:
            return
        base = self._base()
        if base is not None:
            came, here = dict(_leaves(arriving)), dict(_leaves(_strip(self.settings.data)))
            for path, value in here.items():
                if path in came and came[path] == value:
                    _put(base, path, value)
            self._agreed(base, _fp(base))
        self.cfg.pop("arriving", None)

    @staticmethod
    def _backend(cfg: dict):
        if cfg.get("kind") == "folder":
            return FolderBackend(cfg["path"])
        if cfg.get("kind") == "gist":
            return GistBackend(cfg["token"], cfg.get("gist_id"))
        raise SyncError("no sync configured")

    @property
    def configured(self) -> bool:
        return self.backend is not None

    def writer_id(self) -> str:
        """Tells this computer's copies from those of another with the same name. The same after sync is set up again."""
        try:
            key = (self.home / "owner.key").read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            key = str(self.home.resolve())
        return hashlib.sha256(f"sync|{socket.gethostname()}|{key}".encode("utf-8", "replace")).hexdigest()[:16]

    def _free_name(self, name: str, payload: dict, header: dict) -> str:
        """`name`, or "name 2" when another computer in the copy already has it."""
        me = self.writer_id()
        devices = payload.get("devices") if isinstance(payload.get("devices"), dict) else {}
        taken = {k for k, v in devices.items() if isinstance(v, dict) and v.get("id") and v["id"] != me}
        if header["id"] and header["id"] != me and not str(header["id"]).startswith(JOINED):
            taken.add(header["device"])
        n, free = 2, name
        while free in taken:
            free, n = f"{name[:56]} {n}", n + 1
        return free

    def _alert(self, severity: str, title: str, detail: str = "", fp: str | None = None, expected: bool = True, data=None) -> None:
        if self.alerter:
            self.alerter.raise_(severity, "sync", title, detail, fingerprint=fp, expected=expected, data=data)

    def status(self) -> dict:
        self._glance()
        c = self.cfg
        return {"configured": self.configured, "kind": c.get("kind"), "where": self.backend.where() if self.backend else None,
                "device": c.get("device"), "default_device": self.default_device, "last_push": c.get("last_push"),
                "last_pull": c.get("last_pull"), "last_error": (self.configured and self._unusable()) or c.get("last_error") or self._refusal(),
                "devices": {k: {"updated": v.get("updated")} for k, v in (c.get("devices") or {}).items()}}

    def setup(self, kind: str, passphrase: str, device: str | None = None, path: str | None = None,
              token: str | None = None, gist_id: str | None = None) -> dict:
        """Connect: join an existing copy (its passphrase must match) or start one."""
        if not isinstance(passphrase, str) or len(passphrase) < 8:
            raise SyncError("the passphrase needs at least 8 characters")
        for what, value in (("name of this computer", device), ("token", token), ("gist id", gist_id)):
            if value is not None and not isinstance(value, str):
                raise SyncError(f"the {what} must be text")
        device = (device or self.default_device).encode("utf-8", "replace").decode()  # half a character can't be written out
        device = device.strip()[:60] or self.default_device
        if kind == "folder":
            if not path:
                raise SyncError("which folder?")
            backend = FolderBackend(path)
            if not backend.dir.is_dir():
                raise SyncError(f"{backend.dir} is not a folder")
        elif kind == "gist":
            if not token:
                raise SyncError("a GitHub token with the gist scope is needed")
            backend = GistBackend(token.strip(), (gist_id or "").strip() or None)
        else:
            raise SyncError("kind must be folder or gist")
        with self._turn():
            self._settings_usable()
            existing = backend.read()
            header = peek(existing) if existing else None
            if existing and header is None:
                raise SyncError(f"{backend.where()} holds something that isn't a Lunete sync copy")
            salt = header["salt"] if header else os.urandom(16)
            try:
                key = derive_key(passphrase, salt)
            except UnicodeEncodeError as e:
                raise SyncError("the passphrase holds a character that can't be used; type it again") from e
            payload = open_blob(key, existing) if header else None
            if header and payload is None:
                raise SyncError("wrong passphrase for the existing copy")
            if isinstance(payload, dict):
                device = self._free_name(device, payload, header)
            before, own, taken = (self.cfg, self.backend, self._pushed_fp), self.settings.data, None
            self.cfg = {"kind": kind, "path": str(backend.dir) if kind == "folder" else None, "gist_id": backend.gist_id if kind == "gist" else None,
                        "token": backend.token if kind == "gist" else None, "device": device,
                        "salt": base64.b64encode(salt).decode(), "key": base64.b64encode(key).decode(),
                        "seen_updated": 0, "devices": {}, "last_push": None, "last_pull": None, "last_error": None}
            self.backend = backend
            try:
                if existing:
                    if not self._apply(payload, header, tell=False):
                        raise SyncError(self._refusal())
                    taken = self.settings.data
                    header, payload = self._look_again(header, payload)
                    taken = self.settings.data
                if existing and not self._is_own(header):
                    self._join_list(header, payload)
                else:
                    self.push()
                self.cfg["gist_id"] = backend.gist_id if kind == "gist" else None
                self._save()
            except BaseException:  # nothing was set up: what was there before, if anything, goes on
                self.cfg, self.backend, self._pushed_fp = before
                if taken and not self._put_back(own, taken):
                    self._arrived(header["device"], own)
                raise
            if taken:
                self._arrived(header["device"], own)
        self._alert("info", f"Sync set up: {backend.where()}",
                    f"This computer is called '{device}'. Settings travel encrypted; pairing and secrets never do.", "sync-setup")
        return self.status()

    def _put_back(self, own: dict, taken: dict) -> bool:
        """After a join that failed: the settings it took from the copy are again what they were. What was changed on the page
        meanwhile stays. False when they can't be saved."""
        change: dict = {}
        with self.settings.lock:
            was, now = dict(_leaves(taken)), dict(_leaves(self.settings.data))
            for path, value in _leaves(own):
                if was[path] != value and now[path] == was[path]:
                    _put(change, path, value)
            try:
                self.settings.update(change)
            except (SettingsError, OSError):
                return False
        return True

    def _arrived(self, device: str, before: dict) -> None:
        """Say that settings came from another computer, if any did."""
        after = self.settings.data
        if _fp(_strip(after)) != _fp(_strip(before)):  # a computer that only started, or sent ours back, changed nothing here
            self._alert("info", f"Settings arrived from '{device}'",
                        "They apply now" + (", some after a restart" if _restart_needed(before, after) else "") + ".",
                        f"sync-pull-{secrets.token_hex(6)}", data={"reload": True})  # its own: a folded one would leave the page old

    def _unusable(self) -> str | None:
        """Why sync waits for settings.json. Defaults that stand in for a file nobody could read are nobody's choice: they
        must not go out."""
        return self.settings.trouble and (f"{self.settings.trouble}. Sync waits, and nothing is sent, until the file in Lunete's "
                                          "own folder is repaired. Changing any setting in Lunete also ends this: it writes "
                                          "the file anew")

    def _settings_usable(self) -> None:
        if self.settings.trouble:
            raise SyncError(self._unusable())

    def disconnect(self) -> None:
        with self._turn():
            cfg, backend = self.cfg, self.backend
            self.cfg, self.backend = {}, None
            try:
                self.file.unlink()
            except OSError:
                pass
        listed = ""
        if backend:  # off already, whatever comes of this
            try:
                self._off_the_list(backend, cfg)
            except (SyncError, OSError):
                listed = " It couldn't be reached, so its list of computers still names this one."
        self._alert("info", "Sync switched off", "The copy stays where it is." + listed, "sync-off")

    def _off_the_list(self, backend, cfg: dict) -> None:
        """Take this computer out of the copy's list of computers; the rest goes back as it was, still as the copy of
        whoever wrote it: this computer may not have taken those settings up, so they mustn't look like its own when it
        joins again."""
        key, me = base64.b64decode(cfg["key"]), self.writer_id()
        text = backend.read()
        header = peek(text) if text else None
        payload = open_blob(key, text) if header else None
        devices = payload.get("devices") if isinstance(payload, dict) else None
        if not isinstance(devices, dict):
            return
        others = {k: v for k, v in devices.items() if not isinstance(v, dict) or v.get("id", me if k == cfg["device"] else None) != me}
        if others != devices:
            backend.write(seal(key, header["salt"], header["device"], {**payload, "devices": others}, after=header["updated"],
                               writer=header["id"]))

    def _look_again(self, header: dict, payload: dict) -> tuple[dict, dict]:
        """While joining, just before writing: the copy as it is now, taken up if someone wrote it since the first look."""
        text = self._read()
        now = peek(text) if text else None
        inside = open_blob(base64.b64decode(self.cfg["key"]), text) if now else None
        if inside is None:
            raise SyncError("the shared copy went away while this computer was joining; try again")
        if not self._is_new(now):
            return header, payload
        if not self._apply(inside, now, tell=False):
            raise SyncError(self._refusal())
        return now, inside

    def _join_list(self, header: dict, payload: dict) -> None:
        """Add this computer to the copy's list of computers; the settings in it go back as they were. The copy doesn't get
        this computer's own id: if the join fails after all, this computer gets its old settings back, and under its id the
        team's would look like its own when it tries again. Nor the last writer's: that one may be writing at this moment."""
        me, now = self.writer_id(), time.time()
        devices = {**self._others(payload.get("devices")), self.cfg["device"]: {"updated": now, "id": me}}
        text = seal(base64.b64decode(self.cfg["key"]), header["salt"], header["device"], {**payload, "devices": devices},
                    after=header["updated"], writer=JOINED + me)
        self.backend.write(text)
        self._seen(peek(text)["updated"], JOINED + me)
        self.cfg["last_push"] = now

    # ----- which copies were seen
    def _is_own(self, header: dict) -> bool:
        """Whether this computer wrote that copy, and still has what it wrote. One without an id is from an older Lunete:
        then the name tells."""
        if self._lost:
            return False
        return header["id"] == self.writer_id() if header["id"] else header["device"] == self.cfg["device"]

    def _seen(self, updated: float, writer: str | None) -> None:
        """Remember a copy taken or written here: its time and, for that time, everyone whose copy it was."""
        at = self.cfg.get("seen_at") or {}
        writers = at["writers"] if at.get("updated") == updated else []
        self.cfg["seen_updated"], self.cfg["seen_at"] = updated, {"updated": updated, "writers": [*writers, writer]}

    def _is_new(self, header: dict) -> bool:
        """Newer than what was seen, or of the same time from another computer: Windows' clock moves in steps of
        ~16 ms, so two computers can stamp a copy alike. Each writer's copy of one time is taken once."""
        if self._lost:
            return True
        seen = float(self.cfg.get("seen_updated") or 0)
        refused = self.cfg.get("refused")
        if isinstance(refused, dict) and refused["updated"] == header["updated"] and refused["by"] != __version__:
            return True  # updated since: it may know those settings now
        if header["updated"] != seen:
            return header["updated"] > seen
        at = self.cfg.get("seen_at") or {}  # none after an upgrade: then whose copy that was isn't known
        return at.get("updated") == seen and header["id"] not in at["writers"]

    # ----- payloads
    def _others(self, devices) -> dict:
        """The computers in a copy without this one, under its name of today or an earlier one."""
        me = self.writer_id()
        return {k: v for k, v in (devices if isinstance(devices, dict) else {}).items()
                if k != self.cfg.get("device") and isinstance(v, dict) and v.get("id") != me}

    def _payload(self) -> dict:
        now = time.time()
        devices = self._others(self.cfg.get("devices"))
        devices[self.cfg["device"]] = {"updated": now, "id": self.writer_id()}
        # What an older Lunete put in the copy (its XP, its Learn levels) goes back unread, so a computer
        # still running that version loses nothing.
        carried = json.loads(json.dumps(self.cfg.get("carried") or {}))
        settings, later = _strip(self.settings.data), carried.get("later_settings")
        later = later if isinstance(later, dict) else {}  # with what a newer version put there, passed on as it is
        for path in MACHINE_ONLY:  # 0.8.4 put Codex's switch there
            _take(later, path)
        for path in LATER:
            found, value = _take(settings, path)
            if found:
                _put(later, path, value)
        return {**carried, "settings": settings, "later_settings": later, "devices": devices}

    def fingerprint(self) -> str:
        return _fp(_strip(self.settings.data))

    # ----- what was changed here since the last copy
    def _agreed(self, settings: dict | None, fp: str) -> None:
        """This is what the shared copy holds now: sent from here, or taken from there. It is no change made here."""
        self.cfg["sent"] = [__version__, fp]
        self._pushed_fp = self.cfg["pushed_fp"] = fp  # kept: a start with nothing changed sends nothing
        self.cfg["base"] = {"fp": fp, "settings": settings}
        self.cfg.pop("arriving", None)
        self.cfg.pop("sending", None)

    def _base(self) -> dict | None:
        """The settings as last sent or taken, to tell what was changed here since; None when that isn't known (sync.json
        from 0.8.4, which kept only their fingerprint, until this computer next has nothing to send)."""
        base, sent = self.cfg.get("base"), self.cfg.get("sent")
        fp = sent[1] if isinstance(sent, list) and len(sent) == 2 else None
        if fp and not (isinstance(base, dict) and base.get("fp") == fp and isinstance(base.get("settings"), dict)):
            if self.fingerprint() != fp:
                return None
            base = self.cfg["base"] = {"fp": fp, "settings": _strip(self.settings.data)}
        if not fp:
            return None
        settings = json.loads(json.dumps(base["settings"]))
        upgrade_layout(settings.get("layout"))  # views that came or went with a version are no change made here
        return settings

    def _note_changes(self) -> dict[tuple, tuple[float, object]]:
        """The settings changed here and not sent yet: path -> (when that was first seen, value). Kept in sync.json, so
        that a change made while the folder is away still has its time days later."""
        base, now = self._base(), time.time()
        if base is None or self._lost:
            return {}
        was, old, changes, noted = dict(_leaves(base)), self.cfg.get("changed"), {}, {}
        old = old if isinstance(old, dict) else {}
        for path, value in _leaves(_strip(self.settings.data)):
            if path in was and value != was[path]:  # one that isn't there is new in this version
                name = ".".join(path)
                at = old[name][0] if name in old and old[name][1] == value else now
                changes[path], noted[name] = (at, value), [at, value]
        if noted != old:
            self.cfg["changed"] = noted
            with contextlib.suppress(OSError):  # a full disk: sync goes on
                self._save()
        return changes

    def _apply(self, payload: dict, header: dict, tell: bool = True) -> bool:
        """Merge a copy from elsewhere: settings follow the newest writer; keys this version doesn't use are carried.
        False when it holds a setting this version doesn't know: then none of it is taken, and nothing is sent over it. When
        the settings can't be saved here (a full disk), a SyncError: the copy stays new, and the next look tries again."""
        refused = None
        if not isinstance(payload, dict):
            raise SyncError("the copy is damaged")
        carried = json.loads(json.dumps({k: v for k, v in payload.items() if k not in ("settings", "devices")}))
        settings = json.loads(json.dumps(payload.get("settings")))
        for path in LATER:  # what this version knows is applied, not carried; one inside `settings` as well is newer
            found, value = _take(carried.get("later_settings"), path)
            if found and isinstance(settings, dict):
                inside, its_value = _take(settings, path)
                _put(settings, path, its_value if inside else value)
        if not self._is_own(header) and isinstance(settings, dict):
            had, now = self.settings.data, time.time()
            try:
                with self.settings.lock:  # a save from the page waits, so it isn't undone
                    mine = self._note_changes()
                    before = json.loads(json.dumps(self.settings.data))
                    was = dict(_leaves(self._base())) if mine else {}
                    for path in mine:
                        _put(before, path, was[path])
                    theirs = merge(before, _merge_settings(before, settings))
                    kept, there = json.loads(json.dumps(theirs)), dict(_leaves(theirs))
                    sending = self.cfg.get("sending")  # sent from here, but no answer came; another computer may have passed it on
                    passed_on = dict(_leaves(sending)) if isinstance(sending, dict) else {}
                    for path, (at, value) in mine.items():
                        # Nobody changed it there: the copy is newer, but not in this setting. Or both did, and the one here
                        # was just made: it goes out last, and the clocks aren't compared, as one may be behind.
                        # One that waited (the folder was away) may be older than theirs.
                        if there.get(path) in (was[path], passed_on.get(path, was[path])) or now - at <= PULL_EVERY_S or at >= header["updated"]:
                            _put(kept, path, value)
                    if tell and self.file.exists():  # first where they come from: a stop between the two saves then does no harm
                        self.cfg["arriving"] = _strip(theirs)
                        self._save()
                    self.settings.update(kept)
                    self._lost = False
                self._agreed(_strip(theirs), self.fingerprint() if kept == theirs else _fp(_strip(theirs)))
                if tell:
                    self._arrived(header["device"], had)
            except SettingsError as e:  # a copy from a newer version may hold settings this one doesn't know
                refused = {"by": __version__, "updated": header["updated"], "device": header["device"], "why": str(e)[:300]}
            except Exception as e:
                why = (isinstance(e, OSError) and e.strerror) or f"{type(e).__name__}: {e}"
                raise SyncError(f"the settings from '{header['device']}' couldn't be saved here: {why}. Nothing is sent until "
                                "that works; Lunete keeps trying") from e
        elif tell and isinstance(settings, dict) and self._base() is not None:  # sent from here, though no answer came
            with contextlib.suppress(SettingsError):
                sent = _strip(merge(self.settings.data, _merge_settings(self.settings.data, settings)))
                self._agreed(sent, _fp(sent))
        self.cfg["refused"] = refused
        if refused:
            self._alert("medium", "Settings from another computer couldn't be applied", self._refusal(), "sync-pull-bad", expected=False)
        else:
            self.cfg["devices"], self.cfg["carried"] = self._others(payload.get("devices")), carried
        self._seen(header["updated"], header["id"])
        self.cfg["last_pull"] = time.time()
        return not refused

    def _refusal(self) -> str | None:
        """Why the last copy wasn't taken and what to do, for as long as that stands. None after an update of Lunete: it may
        know those settings now."""
        r = self.cfg.get("refused")  # the Sync pane, `sync status` and a failed push all say this
        if not isinstance(r, dict) or r["by"] != __version__:
            return None
        return (f"the copy from '{r['device']}' holds a setting this version can't use ({r['why']}). None of it is taken, and "
                f"nothing is sent over it. If a newer Lunete wrote it, update Lunete here; if not, change a setting on "
                f"'{r['device']}', so that it sends again")

    def adopt_carried(self) -> None:
        """After an upgrade: take up the settings the older Lunete here carried without knowing them. Otherwise this
        computer's defaults would go out over them. Called before anything reads the settings."""
        with self._turn():
            carried = self.cfg.get("carried")
            later = json.loads(json.dumps(carried.get("later_settings"))) if isinstance(carried, dict) else None
            change: dict = {}
            for path in LATER if not self.settings.trouble else ():  # a file somebody has to repair isn't written over
                found, value = _take(later, path)
                if found:
                    _put(change, path, value)
            if not change:
                return
            try:
                self.settings.update(change)
                carried["later_settings"] = later
                self._save()
            except (SettingsError, OSError) as e:
                self._alert("medium", "Settings from another computer couldn't be applied", str(e)[:300], "sync-pull-bad",
                            expected=False)

    # ----- push / pull
    def _read(self) -> str | None:
        try:
            return self.backend.read()
        except SyncError as e:  # someone's change may be in it, and sending over it would undo that
            raise SyncError(f"{e}. Nothing is sent from here until the shared copy can be read; Lunete keeps trying") from e

    def pull(self, force: bool = False) -> bool:
        with self._turn():
            if not self.backend:
                return False
            self._settings_usable()
            text = self._read()
            header = peek(text) if text else None
            if header is None:
                self.cfg["last_pull"] = time.time()
                self._save()
                return False
            if not force and not self._is_new(header):
                self.cfg["last_pull"] = time.time()
                self._save()
                return False
            payload = open_blob(base64.b64decode(self.cfg["key"]), text)
            if payload is None:
                raise SyncError("the copy can't be decrypted with this passphrase any more")
            self._apply(payload, header)
            self._save()
            return True

    def _look_before_push(self) -> float:
        """Take up a copy that came since the last look, so a push doesn't undo what changed elsewhere. Returns the time of
        the copy about to be replaced; 0 when there is none that this passphrase opens."""
        text = self._read()
        header = peek(text) if text else None
        payload = open_blob(base64.b64decode(self.cfg["key"]), text) if header else None
        if payload is None:
            if header and header["salt"] != base64.b64decode(self.cfg["salt"]):  # started again with another passphrase
                raise SyncError("the copy can't be decrypted with this passphrase any more")
            return 0.0  # only a time that can't be forged
        if (self._lost or self._base() is not None) and self._is_new(header):  # without a base, what was changed here can't be told apart
            self._apply(payload, header)
        refused = self.cfg.get("refused")
        if isinstance(refused, dict) and refused["updated"] == header["updated"]:
            self._save()
            raise SyncError(self._refusal() or "the copy hasn't been taken up since the update")
        return header["updated"]

    def push(self) -> None:
        with self._turn():
            if not self.backend:
                return
            self._settings_usable()
            replaced = self._look_before_push()
            after, fp, sent_now = float(self.cfg.get("seen_updated") or 0), self.fingerprint(), _strip(self.settings.data)
            # A change made here is later than what it replaces, even if this computer's clock is behind the one that
            # wrote that. Not so for settings only sent again (every start does): those keep their own time. Another version
            # knows other settings, so what it noted says nothing about a change.
            sent = self.cfg.get("sent")
            if isinstance(sent, list) and sent[:1] == [__version__] and sent[1:] != [fp]:
                after = max(after, replaced)
            text = seal(base64.b64decode(self.cfg["key"]), base64.b64decode(self.cfg["salt"]), self.cfg["device"], self._payload(),
                        after=after, writer=self.writer_id())
            if self._base() is not None and self.file.exists():  # not while joining
                self._note_changes()  # were settings.json lost now, they would be put back from this
                self.cfg["sending"] = sent_now
                with contextlib.suppress(OSError):  # a full disk: it is known until the next start
                    self._save()
            self.backend.write(text)
            self._seen(peek(text)["updated"], self.writer_id())
            self.cfg["last_push"] = time.time()
            self.cfg["last_error"] = None
            self._agreed(sent_now, fp)
            self._save()

    def sync_now(self) -> dict:
        with self._turn():
            self.pull()
            self.push()
        return self.status()

    def tick(self) -> None:
        """Called every few seconds by the worker: pull on schedule, push after local changes settle."""
        if self.configured or self.file.exists():  # set up here, or by another Lunete on this computer
            with self._turn():
                if self.configured:
                    self._tick()

    def _tick(self) -> None:
        try:
            now = time.time()
            if 0 < self._retry_at - now <= GIST_RETRY_S:  # GitHub counts requests: not one every few seconds
                return
            self._waited = self._waited or bool(self.settings.trouble)
            self._settings_usable()
            if self._waited:
                self.adopt_carried()  # the start couldn't
            self._note_changes()
            if self.fingerprint() != self._pushed_fp:
                self._changed_at = min(self._changed_at or now, now)  # a time ahead of now: the clock was set back
            # Nothing known to be sent (an older Lunete's sync.json), or another version ran here before, whose settings
            # differ from these though nobody changed them: look at the copy before sending over it.
            sent = self.cfg.get("sent")
            other_version = not self._looked and (self._base() is None or not (isinstance(sent, list) and sent[:1] == [__version__]))
            if self._waited or self._pushed_fp is None or other_version or not 0 <= now - float(self.cfg.get("last_pull") or 0) < PULL_EVERY_S:
                self.pull()
                self._looked, self._waited = True, False
                if self.cfg.get("last_error") and self.fingerprint() == self._pushed_fp:  # reached again, and nothing left to send
                    self.cfg["last_error"] = None
                    self._save()
            if self._changed_at and now - self._changed_at >= PUSH_AFTER_S:
                self._changed_at = 0.0
                if self.fingerprint() != self._pushed_fp:
                    self.push()  # clears last_error; when it fails the error stays until a later push gets through
        except SyncError as e:
            if self.backend and self.backend.kind == "gist":
                self._retry_at = now + GIST_RETRY_S
            if self.cfg.get("last_error") != str(e):
                self.cfg["last_error"] = str(e)
                with contextlib.suppress(OSError):  # a full disk: the error is still shown, and the worker lives
                    self._save()
                self._alert("medium", "Sync isn't working", str(e), "sync-error", expected=False)
        except Exception as e:  # never let the worker die
            self.cfg["last_error"] = f"{type(e).__name__}: {e}"


def start_worker(syncer: Syncer) -> threading.Thread:
    def loop():
        while True:
            syncer.tick()
            time.sleep(TICK_S)
    t = threading.Thread(target=loop, daemon=True, name="lunete-sync")
    t.start()
    return t
