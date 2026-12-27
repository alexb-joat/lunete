# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Who may change things: sessions, pairing codes and the password.

Everything Lunete shows is readable by any local process (it binds
loopback, like any dev server). Anything that *changes* something (settings,
the terminal, acknowledging alerts) needs a session token, which a browser
gets by pairing and keeps until the session runs out:

- A session lasts as long as it is used; after `security.session_minutes`
  without a request it ends. Tokens are stored hashed in
  ~/.lunete/web-sessions.json (owner-only) so they survive restarts.
- Pairing, two ways: a password set with `python -m lunete password`
  (stored as a salted scrypt hash in ~/.lunete/password, owner-only;
  five wrong tries in ten minutes lock it for a minute), or a one-time code
  that expires after PAIR_TTL_S. Codes come from the link Lunete opens at
  launch, or from `python -m lunete pair`, which writes one to
  ~/.lunete/pair (owner-only), so only your own user can pair a browser.
  Launch links are visible to other users in /proc/<pid>/cmdline, which is
  why they must stop working once used. On Linux the server also asks whose
  connection brought a code, and another user's is refused without using the
  code up (from_another_user). Elsewhere only single use and expiry protect it.
- The owner key in ~/.lunete/owner.key never leaves the machine's files:
  sessions are bound to it, so `pair --rotate` ends every session at once,
  without a restart.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import os
import secrets
import socket
import struct
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote

from . import me

PAIR_TTL_S = 600
SESSION_TTL_S = 4 * 3600  # default; Settings (security.session_minutes) override it
PASSWORD_MIN = 8
PASSWORD_MAX = 1000  # longer ones are never checked, so they must not be set either
PASSWORD_TRIES = 5  # wrong passwords within PASSWORD_WINDOW_S ...
PASSWORD_WINDOW_S = 600
PASSWORD_LOCK_S = 60  # ... lock pairing by password this long (wrong second-factor codes count too)
TOTP_STEP_S = 30  # RFC 6238 defaults: 30-second steps, six digits, SHA-1, as authenticator apps expect
TOTP_DIGITS = 6
TOTP_DRIFT = 1  # accept the previous and the next step too (clock skew, typing time)
STEP_UP_S = 600  # a second-factor code counts as "fresh" this long: root shells and security changes need one
RECOVERY_CODES = 8


def new_token() -> str:
    return secrets.token_urlsafe(32)


_write_lock = threading.Lock()


def write_private(path: Path, text: str) -> None:
    """Write a file only its owner can read, atomically. Writes in this process take turns, and each
    uses its own temporary file, so two saves of one file (two requests, or the CLI beside the server)
    can't move each other's file away; the last one wins."""
    with _write_lock:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")  # mode 0600
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise


def _same(a, b: str | None) -> bool:
    return isinstance(a, str) and bool(b) and hmac.compare_digest(a.encode("utf-8", "surrogatepass"), b.encode())


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()  # JSON can carry half a character: no match, no error


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${h.hex()}"


def check_password_hash(stored: str, password: str) -> bool:
    try:
        kind, salt, h = stored.strip().split("$")
        if kind != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(got, bytes.fromhex(h))
    except (ValueError, TypeError):
        return False


def totp_code(secret_b32: str, counter: int) -> str:
    """RFC 6238 / 4226: HMAC-SHA1 of the step counter, dynamically truncated to six digits."""
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8), casefold=True)
    if not any(key):  # empty, or zeros, which HMAC reads as empty: anyone can compute its codes, so none may count
        raise ValueError("the secret is empty")
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    off = mac[-1] & 0x0F
    return f"{(int.from_bytes(mac[off:off + 4], 'big') & 0x7FFFFFFF) % 10 ** TOTP_DIGITS:0{TOTP_DIGITS}d}"


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def otpauth_uri(label: str, secret: str) -> str:
    return (f"otpauth://totp/Lunete:{quote(label, safe='')}?secret={secret}&issuer=Lunete"
            f"&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_STEP_S}")


def _recovery_hash(code: str) -> str:
    return hashlib.sha256(code.replace("-", "").lower().encode("utf-8", "surrogatepass")).hexdigest()


def _is_time(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e12  # not NaN, endless or too big to count with


def _code_alive(issued: float) -> bool:
    """Within PAIR_TTL_S of when it was issued. A time well ahead of now means the clock was set back since."""
    return -60 < time.time() - issued < PAIR_TTL_S


class Owner:
    def __init__(self, home: Path):
        self.home = home
        self.key_file = home / "owner.key"
        self.pair_file = home / "pair"
        self.password_file = home / "password"
        self.sessions_file = home / "web-sessions.json"
        self.totp_file = home / "totp.json"
        self._totp_pending: tuple[str, float] | None = None  # secret being set up, not yet confirmed
        self.ttl_provider = None  # callable -> seconds; the server wires Settings in
        self._lock = threading.RLock()  # redeem() starts a session while holding it
        self._launch: tuple[str, float, str] | None = None  # code, when, and the key it was issued under
        self._stamp: tuple | None = None
        self._key = ""
        self._sessions: dict[str, dict] = {}
        self._sessions_key = ""  # digest of the key the sessions belong to
        self._saved = 0.0
        self._sessions_stamp: tuple | None = None  # the file as last read or written here
        self._fails: list[float] = []
        if len(self.key) < 40:
            write_private(self.key_file, new_token())
        self._load_sessions()

    # ------------------------------------------------------------- the key
    @property
    def key(self) -> str:
        """Re-read when the file changes, so `pair --rotate` applies without a restart."""
        try:
            st = self.key_file.stat()
            # mtime alone is not enough: Windows stamps files with the ~1-15 ms system tick, so a
            # rotation right after the previous write can look unchanged. write_private replaces
            # the file, which gives it a new inode / file id, so that is compared too.
            stamp = (st.st_mtime_ns, st.st_ino, st.st_size)
            if stamp != self._stamp:
                self._key, self._stamp = self.key_file.read_text(encoding="utf-8").strip(), stamp
        except OSError:
            self._key, self._stamp = "", None
        return self._key

    # ------------------------------------------------------------- sessions
    @property
    def ttl_s(self) -> float:
        try:
            return float(self.ttl_provider()) if self.ttl_provider else SESSION_TTL_S
        except Exception:
            return SESSION_TTL_S

    def _file_stamp(self) -> tuple | None:
        try:
            st = self.sessions_file.stat()
        except OSError:
            return None
        return st.st_mtime_ns, st.st_ino, st.st_size  # as for the key: mtime alone is too coarse on Windows

    def _load_sessions(self) -> None:
        self._sessions_stamp = self._file_stamp()
        try:
            data = json.loads(self.sessions_file.read_text(encoding="utf-8"))
            self._sessions = {k: v for k, v in data.get("sessions", {}).items()
                              if isinstance(k, str) and isinstance(v, dict) and _is_time(v.get("seen")) and _is_time(v.get("created"))
                              and _is_time(v.get("mfa", 0))}
            self._sessions_key = str(data.get("key", ""))
        except (OSError, ValueError, AttributeError, RecursionError):
            self._sessions, self._sessions_key = {}, ""

    def _save_sessions(self) -> None:
        try:
            write_private(self.sessions_file, json.dumps({"key": self._sessions_key, "sessions": self._sessions}))
            self._sessions_stamp = self._file_stamp()
        except OSError:
            pass
        self._saved = time.time()

    def _prune(self, now: float) -> None:
        """Drop expired sessions, and every session if the key was rotated (by any process). A second Lunete on this
        computer keeps its sessions in the same file: read it again when that one paired or signed out a browser."""
        if self._file_stamp() != self._sessions_stamp:
            self._load_sessions()
        current = _digest(self.key)[:16]
        if current != self._sessions_key:
            self._sessions, self._sessions_key = {}, current
        ttl = self.ttl_s
        for s in self._sessions.values():
            # A time from the future was noted before the clock was set back: it counts from now, so limits still end.
            s["seen"], s["mfa"] = min(s["seen"], now), min(s.get("mfa", 0), now)
        for k in [k for k, s in self._sessions.items() if now - float(s.get("seen", 0)) > ttl]:
            del self._sessions[k]

    def start_session(self, second_factor: bool = False) -> str:
        token = new_token()
        now = time.time()
        with self._lock:
            self._prune(now)
            self._sessions[_digest(token)] = {"created": now, "seen": now, "mfa": now if second_factor else 0}
            self._save_sessions()
        return token

    def fresh_factor(self, given) -> bool:
        """True when no second factor is set up, or this session proved one within STEP_UP_S."""
        if not self.totp_enabled():
            return True
        if not self.check(given):
            return False
        s = self._sessions.get(_digest(given)) or {}  # another tab may have signed out since the check
        return time.time() - float(s.get("mfa", 0)) <= STEP_UP_S

    def mark_fresh(self, given) -> None:
        with self._lock:
            if self.check(given):
                self._sessions[_digest(given)]["mfa"] = time.time()
                self._save_sessions()

    def step_up(self, given, code) -> bool:
        """Prove the second factor for an existing session (root shells, security changes)."""
        if not self.check(given) or not self.totp_verify(code):
            return False
        self.mark_fresh(given)
        return True

    def check(self, given, use: bool = True) -> bool:
        """True for a live session token; using it keeps the session alive. With use=False it is only looked at,
        so that an open shell can ask whether its session stands without holding it open for ever."""
        if not isinstance(given, str) or not 20 <= len(given) <= 100:
            return False
        now = time.time()
        with self._lock:
            self._prune(now)
            s = self._sessions.get(_digest(given))
            if s is None:
                return False
            if not use:
                return True
            s["seen"] = now
            if now - self._saved > 30:  # the file only needs to be roughly right
                self._save_sessions()
            return True

    def session_info(self, given) -> dict | None:
        s = self._sessions.get(_digest(given)) if self.check(given) else None
        if s is None:
            return None
        return {"expires_in": int(self.ttl_s - (time.time() - s["seen"])), "since": s["created"]}

    def end_session(self, given) -> None:
        if not isinstance(given, str):
            return
        with self._lock:
            self._prune(time.time())
            if self._sessions.pop(_digest(given), None) is not None:
                self._save_sessions()

    def end_all(self) -> None:
        with self._lock:
            self._sessions = {}
            self._save_sessions()

    # ------------------------------------------------------------- pairing
    def launch_code(self) -> str:
        """A one-time code for the link Lunete opens itself."""
        code = new_token()
        with self._lock:
            self._launch = (code, time.time(), self.key)
        return code

    def redeem(self, code) -> str | None:
        """Trade a pairing code for a session token. Each code works once."""
        if not isinstance(code, str) or len(code) > 100:
            return None
        with self._lock:
            if self._launch and _same(code, self._launch[0]):
                fresh = _code_alive(self._launch[1]) and self._launch[2] == self.key
                self._launch = None
                return self.start_session() if fresh else None
            try:
                st = self.pair_file.stat()
                stored = self.pair_file.read_text(encoding="utf-8").strip()
            except OSError:
                return None
            if not _same(code, stored):
                return None
            try:
                self.pair_file.unlink()
            except OSError:
                pass
            return self.start_session() if _code_alive(st.st_mtime) else None

    # ------------------------------------------------------------- password
    def has_password(self) -> bool:
        return self.password_file.exists()

    def set_password(self, password: str | None) -> None:
        """Set (at least PASSWORD_MIN characters) or, with None, remove the password."""
        if not password:
            try:
                self.password_file.unlink()
            except OSError:
                pass
            return
        if not isinstance(password, str) or len(password) < PASSWORD_MIN:
            raise ValueError(f"the password needs at least {PASSWORD_MIN} characters")
        if len(password) > PASSWORD_MAX:
            raise ValueError(f"the password can have at most {PASSWORD_MAX} characters")
        write_private(self.password_file, hash_password(password))

    def password_lock_s(self) -> int:
        """Seconds until a password may be tried again; 0 when it may be tried now."""
        now = time.time()
        with self._lock:
            # A try from the future was made before the clock was set back: it counts from now, not for hours.
            self._fails = [min(t, now) for t in self._fails if now - t < PASSWORD_WINDOW_S]
            if len(self._fails) >= PASSWORD_TRIES:
                return max(0, int(PASSWORD_LOCK_S - (now - self._fails[-1])) + 1)
        return 0

    def check_password(self, password) -> bool:
        with self._lock:  # one try at a time: tries sent together must not all pass the lock before the first one counts
            if self.password_lock_s():
                return False
            try:
                stored = self.password_file.read_text(encoding="utf-8")
            except OSError:
                return False
            ok = isinstance(password, str) and len(password) <= PASSWORD_MAX and check_password_hash(stored, password)
            if not ok:
                self._fails.append(time.time())
            return ok

    def login(self, password, code=None) -> str | None:
        """A session token for the right password (and, with two-factor on, the right code), else None."""
        if not self.check_password(password):
            return None
        if self.totp_enabled():
            return self.start_session(second_factor=True) if self.totp_verify(code) else None
        return self.start_session()

    # ------------------------------------------------------------- second factor (TOTP)
    def totp_enabled(self) -> bool:
        return self._totp_load() is not None

    def _totp_load(self) -> dict | None:
        """None when two-factor is off. A file that is there but can't be read or understood is {}:
        still on, and no code matches, until `2fa off` removes it."""
        try:
            d = json.loads(self.totp_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, RecursionError):
            return {}
        return d if isinstance(d, dict) and isinstance(d.get("secret"), str) else {}

    def totp_damage(self) -> str | None:
        """What is wrong with totp.json and the way out, or None. For the terminal and the log of this computer only: a page
        that isn't paired must not learn it, nor whether a password was right (see totp_verify)."""
        d = self._totp_load()
        if d is None:
            return None
        try:
            totp_code(d["secret"], 0)
            return None
        except (KeyError, ValueError):
            return (f"{self.totp_file} is damaged or can't be read, so no code from the app matches. "
                    f"`{me()} 2fa off` switches two-factor off; then set it up again")

    def _totp_save(self, d: dict) -> None:
        write_private(self.totp_file, json.dumps(d))

    def totp_begin(self, label: str) -> dict:
        """Start setting up an authenticator app: the secret is kept in memory until confirmed."""
        secret = new_totp_secret()
        with self._lock:
            self._totp_pending = (secret, time.time())
        return {"secret": secret, "uri": otpauth_uri(label, secret)}

    def _code_matches(self, secret: str, code, last_counter: int = -1) -> int | None:
        """The step counter the code belongs to, within the drift window and after last_counter."""
        if not isinstance(code, str):
            return None
        code = code.replace(" ", "")
        if not (code.isdecimal() and len(code) == TOTP_DIGITS):
            return None
        code = f"{int(code):0{TOTP_DIGITS}d}"  # full-width and other scripts' digits, as some keyboards type them
        now = int(time.time() // TOTP_STEP_S)
        try:
            for c in range(now - TOTP_DRIFT, now + TOTP_DRIFT + 1):
                if c > last_counter and hmac.compare_digest(totp_code(secret, c), code):
                    return c
        except ValueError:  # a damaged secret in totp.json: no code matches it
            pass
        return None

    def totp_confirm(self, code) -> list[str] | None:
        """Finish the setup with a code from the app; returns the recovery codes (shown once), or None."""
        with self._lock:
            pending = self._totp_pending
            if not pending or time.time() - pending[1] > PAIR_TTL_S or self.password_lock_s():
                return None
            if self.totp_enabled():  # replacing it takes switching it off first, which takes a code
                return None
            counter = self._code_matches(pending[0], code)
            if counter is None:
                self._fails.append(time.time())
                return None
            codes = [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(RECOVERY_CODES)]
            self._totp_pending = None
            self._totp_save({"secret": pending[0], "created": time.time(), "last_counter": counter,
                             "recovery": [_recovery_hash(c) for c in codes]})
        return codes

    def totp_verify(self, code) -> bool:
        """A code from the app (each step counts once) or an unused recovery code (used up by this)."""
        with self._lock:  # read, compare and use up in one go: a code sent twice at the same moment counts once
            d = self._totp_load()
            if d is None or self.password_lock_s():
                return False
            if not d:  # damaged: counts as a wrong code, or only a wrong password would ever lock, which tells a right one
                self._fails.append(time.time())
                return False
            last = d.get("last_counter")
            counter = self._code_matches(d["secret"], code, last if isinstance(last, int) else -1)
            if counter is not None:
                d["last_counter"] = counter
                self._totp_save(d)
                return True
            if isinstance(code, str) and 6 <= len(code) <= 12:
                h = _recovery_hash(code)
                have = [r for r in d["recovery"] if isinstance(r, str)] if isinstance(d.get("recovery"), list) else []
                left = [r for r in have if not _same(r, h)]
                if len(left) < len(have):
                    d["recovery"] = left
                    self._totp_save(d)
                    return True
            self._fails.append(time.time())
            return False

    def totp_disable(self) -> None:
        try:
            self.totp_file.unlink()
        except OSError:
            pass


TCP_TABLES = ("/proc/net/tcp", "/proc/net/tcp6")  # Linux's list of connections, with each socket's user


def _table_address(address: tuple, mapped: bool = False) -> str:
    """127.0.0.1:80 the way the table writes it; `mapped` for a program that reached IPv4 through an IPv6 socket."""
    raw = (b"\0" * 10 + b"\xff\xff" if mapped else b"") + socket.inet_aton(address[0])
    return "".join(f"{word:08X}" for word in struct.unpack(f"={len(raw) // 4}I", raw)) + f":{address[1]:04X}"


def from_another_user(peer: tuple, server: tuple) -> bool:
    """Whether the connection from `peer` to this server is another user's (root aside: it can read the code's file).

    False where nothing can tell (no such table: macOS, Windows), so pairing still works there."""
    try:
        theirs = {(_table_address(peer, m), _table_address(server, m)) for m in (False, True)}
    except OSError:  # not an IPv4 address
        return False
    ours = {(there, here) for here, there in theirs}
    saw_our_end = False
    for _ in range(3):  # a busy table can skip a line in one reading
        for table in TCP_TABLES:
            try:
                with open(table, encoding="ascii") as f:
                    for line in f:
                        row = line.split()
                        if len(row) < 10:
                            continue
                        ends = (row[1], row[2])
                        if ends in theirs:  # inode 0: already closed, and then the table says user 0 for anyone
                            return row[9] == "0" or int(row[7]) not in (0, os.geteuid())
                        saw_our_end = saw_our_end or ends in ours
            except (OSError, ValueError):
                continue
    return saw_our_end  # our end is listed and the caller's is not: the caller has gone


def issue_pair_code(home: Path) -> str:
    """For the `pair` command: a fresh one-time code the running Lunete will accept."""
    code = new_token()
    write_private(home / "pair", code)
    return code


def rotate_key(home: Path) -> None:
    """A new owner key: every session and unused pairing code ends (the running Lunete notices by itself)."""
    write_private(home / "owner.key", new_token())
    for name in ("web-sessions.json", "pair"):
        with contextlib.suppress(OSError):
            (home / name).unlink()
