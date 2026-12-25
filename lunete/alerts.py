# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Alerts: things you didn't do yourself, sorted by how much they matter.

Every alert is an event {"type": "alert", "severity", "source", "title",
"detail", "fingerprint", "expected"} published like any other event, and
appended to ~/.lunete/alerts.jsonl so it survives restarts.

Sources (each can be switched off in Settings → Watching → Review, no restart needed):

- persistence: something set itself up to run later. Login items (systemd
  user units, launchd agents, ~/.config/autostart, Windows Run/Startup),
  crontab, shell startup files, SSH authorized_keys, ~/.gitconfig and this
  project's Git hooks. The baseline is taken when Lunete starts, so
  only changes after that alert.
- system_log: sudo use, SSH logins and new login sessions from the system
  journal (Linux; needs the adm or systemd-journal group).
- refused_access: requests Lunete or Trioditis turned away (see
  server.py and TrioditisSecurityWatcher).
- ai_commands: risky commands an AI agent ran are flagged by the page from
  the command events (sources.ClaudeCodeWatcher).
- stalls: a Claude Code session stopped on its own (a usage limit, an API
  error it gave up on) and waits for a person (sources.ClaudeCodeWatcher).
"""

from __future__ import annotations

import base64
import csv
import difflib
import hashlib
import hmac
import io
import json
import os
import platform
import re
import secrets
import subprocess
import threading
import time
from pathlib import Path

from .auth import write_private
from .programs import which
from .redact import redact, redact_command, redact_path

SEVERITIES = ("info", "medium", "high", "critical")
REPEAT_WINDOW_S = 300
HISTORY_MAX_LINES = 2000


class Alerter:
    """Publishes alerts, folding repeats of the same thing within REPEAT_WINDOW_S into one."""

    def __init__(self, publish, settings=None, history: Path | None = None):
        self.publish = publish
        self.settings = settings
        self.history = history
        self._seen: dict[str, tuple[float, int]] = {}
        self._lock = threading.Lock()
        self._history_lock = threading.Lock()  # an alert added while another thread trims the file would be lost

    def enabled(self, source: str) -> bool:
        if self.settings is None:
            return True
        return bool(self.settings.data.get("alerts", {}).get(source, True))

    def raise_(self, severity: str, source: str, title: str, detail: str = "", fingerprint: str | None = None,
               expected: bool = False, data: dict | None = None, masked: bool = False) -> dict | None:
        """`masked`: the detail is a command that went through redact_command, which `redact` would mask too much of."""
        if not self.enabled(source):
            return None
        fp = fingerprint or hashlib.sha256(f"{source}|{title}|{detail}".encode("utf-8", "surrogatepass")).hexdigest()[:16]
        now = time.time()
        with self._lock:
            last, repeats = self._seen.get(fp, (0.0, 0))
            if 0 <= now - last < REPEAT_WINDOW_S:  # below 0: the clock was set back, and folding would last until it caught up
                self._seen[fp] = (last, repeats + 1)
                return None
            self._seen[fp] = (now, 0)
        if repeats:
            detail = f"{detail} (and {repeats} more time{'s' if repeats != 1 else ''} in the {REPEAT_WINDOW_S // 60} minutes after the previous alert)".strip()
        ev = {"type": "alert", "severity": severity if severity in SEVERITIES else "medium", "source": source,
              "title": title[:200], "detail": detail[:2000] if masked else redact(detail, 2000), "fingerprint": fp, "expected": expected,
              "uid": hashlib.sha256(f"{fp}|{now}".encode()).hexdigest()[:20]}
        if data:
            ev["data"] = data
        self.publish(ev)
        self._remember(ev)
        return ev

    def _remember(self, ev: dict) -> None:
        if not self.history:
            return
        try:
            with self._history_lock:
                fd = os.open(self.history, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                # A file name that isn't valid UTF-8 has lone surrogates in it: written as \udcff, which is JSON for the same.
                with os.fdopen(fd, "a", encoding="utf-8", errors="backslashreplace") as f:
                    f.write(json.dumps({**ev, "ts": time.time()}, ensure_ascii=False) + "\n")
                if self.history.stat().st_size > HISTORY_MAX_LINES * 1500:  # keep the newest half
                    lines = _history_lines(self.history)[-HISTORY_MAX_LINES // 2:]
                    write_private(self.history, "\n".join(lines) + "\n")
        except OSError:
            pass


def _history_lines(path: Path) -> list[str]:
    """One alert a line. Split on "\n" only: str.splitlines() also cuts at U+2028, U+2029 and U+0085, which JSON leaves
    unescaped inside a string, so one alert would arrive as two broken halves."""
    return [ln for ln in path.read_text(encoding="utf-8", errors="replace").split("\n") if ln]


def read_history(path: Path, limit: int = 500) -> list[dict]:
    try:
        lines = _history_lines(path)[-limit:]
    except OSError:
        return []
    out = []
    for ln in lines:
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("type") == "alert":
            out.append(ev)
    return out


class Acks:
    """Which alerts you've marked as seen (~/.lunete/alerts-ack.json)."""

    def __init__(self, path: Path):
        self.path = path
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.ids = [str(x) for x in data][-5000:] if isinstance(data, list) else []
        except (OSError, ValueError):
            self.ids = []

    def add(self, ids) -> list[str]:
        new = [str(i)[:40] for i in ids if isinstance(i, str)][:1000]
        self.ids = list(dict.fromkeys(self.ids + new))[-5000:]
        write_private(self.path, json.dumps(self.ids))
        return self.ids


# ---------------------------------------------------------------- persistence

def _system() -> str:
    s = platform.system().lower()
    return "windows" if s.startswith("win") else s


def _link_target(p: Path) -> str:
    """A link's target as it was written: Windows hands it back with the \\\\?\\ long-path prefix,
    which would make Lunete's own login link look like a stranger's."""
    t = os.readlink(p)
    return t[4:] if t.startswith("\\\\?\\") and not t.startswith("\\\\?\\UNC\\") else t


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _ssh_fingerprints(text: str) -> list[str]:
    """SHA256 fingerprints like `ssh-keygen -lf` prints; the keys themselves are never shown."""
    out = []
    for ln in text.splitlines():
        parts = ln.split()
        for i, p in enumerate(parts):
            if p.startswith(("ssh-", "ecdsa-", "sk-")) and i + 1 < len(parts):
                try:
                    blob = base64.b64decode(parts[i + 1], validate=True)
                except ValueError:
                    break
                out.append("SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("="))
                break
    return out


class Target:
    """One place where something can set itself up to run later."""

    def __init__(self, label: str, severity: str, why: str, path: Path | None = None, glob: str | None = None,
                 command: list[str] | None = None, reader=None, kind: str = "text", follow: bool = False):
        """`follow`: in a folder, a linked file also counts by what it says, not only by where it is."""
        self.label, self.severity, self.why = label, severity, why
        self.path, self.glob, self.command, self.reader, self.kind, self.follow = path, glob, command, reader, kind, follow

    def read(self) -> dict[str, bytes] | None:
        """name -> content, for everything this target covers right now; None when it can't be read
        (no permission, a command that gave no answer), so the watcher keeps what it knew instead of reporting every file as gone."""
        try:
            return self._read()
        except PermissionError:
            return None

    def _read(self) -> dict[str, bytes] | None:
        if self.reader:
            return self.reader()
        if self.command:
            exe = which(self.command[0])
            if not exe:
                return {}
            try:
                r = subprocess.run([exe, *self.command[1:]], capture_output=True, timeout=5, stdin=subprocess.DEVNULL)
            except (OSError, subprocess.TimeoutExpired):
                return None  # no answer is not "no jobs"
            if r.returncode < 0:  # killed before it could answer
                return None
            return {" ".join(self.command): r.stdout} if r.returncode == 0 and r.stdout.strip() else {}
        if self.path is None:
            return {}
        files = []
        if self.glob:
            if self.path.is_dir():
                files = [p for p in self.path.glob(self.glob) if p.is_file() or p.is_symlink()]
        elif self.path.is_file():
            files = [self.path]
        out = {}
        for p in files[:500]:
            try:
                link = b"-> " + os.fsencode(_link_target(p)) if p.is_symlink() else b""
                # A single file kept elsewhere and linked here (dotfiles): what it says counts, not only where it is.
                # In a folder the link alone, unless `follow`: expected.json knows Lunete's own login link by it, and system
                # folders link to files that every update changes.
                if link and self.glob:
                    out[str(p)] = link + (b"\n" + self._linked(p) if self.follow else b"")
                else:
                    out[str(p)] = (link + b"\n" if link else b"") + p.read_bytes()[:200_000]
            except PermissionError:
                raise  # one unreadable file: the whole target counts as unreadable this round
            except OSError:
                continue
        return out

    @staticmethod
    def _linked(p: Path) -> bytes:
        """What a linked file says; nothing for a folder, a broken link or a closed file, which only the link stands for."""
        try:
            return p.read_bytes()[:200_000] if p.is_file() else b""
        except OSError:
            return b""


def _windows_run_keys(hive: str = "HKCU") -> dict[str, bytes]:
    """Run and RunOnce values: HKCU (this user) or HKLM (every user; read-only, no admin needed)."""
    try:
        import winreg
    except ImportError:
        return {}
    root = winreg.HKEY_CURRENT_USER if hive == "HKCU" else winreg.HKEY_LOCAL_MACHINE
    out = {}
    for sub in (r"Software\Microsoft\Windows\CurrentVersion\Run", r"Software\Microsoft\Windows\CurrentVersion\RunOnce"):
        try:
            with winreg.OpenKey(root, sub) as k:
                i = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    out[f"{hive}\\{sub}\\{name}"] = str(value).encode()
                    i += 1
        except OSError:
            continue
    return out


def windows_tasks(runner=None) -> dict[str, bytes]:
    """Scheduled Tasks as {"schtasks:<name>": what it runs}. Only the name and the action are kept:
    next-run times and states change all the time and would make every poll a "change"."""
    run = runner or _schtasks
    out_text = run()
    if not out_text:
        return {}
    out: dict[str, bytes] = {}
    for row in csv.reader(io.StringIO(out_text)):
        # schtasks /query /fo csv /v /nh: HostName, TaskName, Next Run Time, Status, Logon Mode, Last Run Time,
        # Last Result, Author, Task To Run, ...; one row per trigger, so a task can repeat.
        if len(row) > 8 and row[1].startswith("\\"):
            out["schtasks:" + row[1]] = row[8].encode()
    return out


def _schtasks() -> str:
    exe = which("schtasks")
    if not exe:
        return ""
    try:
        r = subprocess.run([exe, "/query", "/fo", "csv", "/v", "/nh"], capture_output=True, text=True, timeout=20,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout if r.returncode == 0 else ""


def persistence_targets(root: Path, home: Path | None = None) -> list[Target]:
    home = home or Path.home()
    cfg = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    t = [
        Target("SSH login keys", "critical", "A new key here lets someone log in to this computer as you.",
               home / ".ssh" / "authorized_keys", kind="ssh"),
        Target("Git settings", "medium", "Git runs hooks and helpers named here (hooksPath, fsmonitor, sshCommand).",
               home / ".gitconfig", kind="gitconfig"),
        Target("Git hooks in this project", "high", "Hooks run automatically on commit, checkout, push…",
               root / ".git" / "hooks", glob="*", follow=True),
        Target("Git settings of this project", "medium", "Git runs hooks and helpers named here (hooksPath, fsmonitor, sshCommand).",
               root / ".git" / "config", kind="gitconfig"),
        Target("Git settings (XDG)", "medium", "Git runs hooks and helpers named here (hooksPath, fsmonitor, sshCommand).",
               cfg / "git" / "config", kind="gitconfig"),
        Target("SSH client settings", "medium", "ProxyCommand and LocalCommand here run a program on every SSH connection.",
               home / ".ssh" / "config", kind="sshconfig"),
    ]
    for name in (".bashrc", ".bash_profile", ".profile", ".bash_login", ".bash_logout", ".zshrc", ".zprofile", ".zshenv"):
        t.append(Target(f"Shell startup ({name})", "high", "Runs every time a terminal opens.", home / name))
    t.append(Target("Shell startup (fish)", "high", "Runs every time a terminal opens.", cfg / "fish" / "config.fish"))
    sysname = _system()
    if sysname == "linux":
        t += [Target("Login services (systemd user units)", "high", "Programs that start at login or on a timer.",
                     cfg / "systemd" / "user", glob="**/*"),
              Target("Desktop autostart", "high", "Programs your desktop starts at login.", cfg / "autostart", glob="*.desktop"),
              Target("Scheduled jobs (crontab)", "high", "Commands that run on a schedule.", command=["crontab", "-l"]),
              Target("Login environment (environment.d)", "high", "Variables every program of your session starts with.",
                     cfg / "environment.d", glob="*.conf"),
              # System-wide: changing these needs root, so a change you didn't make matters more.
              Target("System scheduled jobs (/etc/crontab)", "high", "Commands the system runs on a schedule.", Path("/etc/crontab")),
              Target("System scheduled jobs (/etc/cron.d)", "high", "Commands the system runs on a schedule.", Path("/etc/cron.d"), glob="*"),
              Target("System services (/etc/systemd/system)", "high", "Services the system starts at boot or on a timer.",
                     Path("/etc/systemd/system"), glob="**/*")]
    elif sysname == "darwin":
        t += [Target("Login agents (launchd)", "high", "Programs macOS starts at login.", home / "Library" / "LaunchAgents", glob="*.plist"),
              Target("Scheduled jobs (crontab)", "high", "Commands that run on a schedule.", command=["crontab", "-l"]),
              Target("Login agents for every user", "high", "Programs macOS starts at every user's login.",
                     Path("/Library/LaunchAgents"), glob="*.plist"),
              Target("System daemons (launchd)", "high", "Programs macOS starts at boot, as root.",
                     Path("/Library/LaunchDaemons"), glob="*.plist")]
    elif sysname == "windows":
        appdata = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
        t += [Target("Startup folder", "high", "Programs Windows starts at sign-in.",
                     appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup", glob="*"),
              Target("Run keys (registry)", "high", "Programs Windows starts at sign-in.", reader=_windows_run_keys),
              Target("Run keys for every user (registry)", "high", "Programs Windows starts at every sign-in.",
                     reader=lambda: _windows_run_keys("HKLM")),
              Target("Scheduled tasks", "high", "Programs Windows runs at logon, at boot or on a schedule.",
                     reader=lambda: windows_tasks() or None)]  # Windows always has tasks: none means schtasks gave no answer
    return t


def _is_sample_hook(name: str) -> bool:
    return name.endswith(".sample")


# Matched against diff lines ("+\thooksPath = …"), so the leading + or - is allowed.
RISKY_GIT = re.compile(r"^[+-]?\s*(hookspath|fsmonitor|sshcommand|askpass|pager|editor|helper)\s*=", re.I | re.M)
# In a diff line ("+    ProxyCommand nc %h %p"): options that make every SSH connection run a program.
RISKY_SSH = re.compile(r"^[+-]?\s*(proxycommand|localcommand|permitlocalcommand|knownhostscommand)\b", re.I | re.M)


class PersistenceWatcher:
    def __init__(self, root: Path, alerter: Alerter, every_s: float = 15.0, home: Path | None = None,
                 expected: Path | None = None):
        self.alerter, self.every = alerter, every_s
        self.targets = persistence_targets(root, home)
        self.expected = expected  # ~/.lunete/expected.json: {path: sha256} Lunete wrote itself
        self.state = {id(t): self._snap(t) for t in self.targets}
        self._next = time.monotonic() + every_s
        self._key = secrets.token_bytes(32)  # see _fingerprint; new at every start, like what the Alerter has seen

    def _snap(self, t: Target) -> dict[str, bytes] | None:
        snap = t.read()
        if snap is None:
            return None
        if t.glob == "*" and t.path and t.path.name == "hooks":
            snap = {k: v for k, v in snap.items() if not _is_sample_hook(k)}
        return snap

    def _expected(self, name: str, data: bytes | None) -> bool:
        if not self.expected:
            return False
        try:
            known = json.loads(self.expected.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return isinstance(known, dict) and known.get(name) == (_sha(data) if data is not None else REMOVED)

    def poll(self) -> list[dict]:
        if time.monotonic() < self._next or not self.alerter.enabled("persistence"):
            return []
        self._next = time.monotonic() + self.every
        for t in self.targets:
            before, after = self.state[id(t)], self._snap(t)
            if after is None:  # unreadable right now: "unavailable", never "deleted"
                continue
            if before is None:  # readable for the first time: that is the baseline, not a change
                self.state[id(t)] = after
                continue
            if before == after:
                continue
            self.state[id(t)] = after
            for name in sorted(set(before) | set(after)):
                old, new = before.get(name), after.get(name)
                if old == new:
                    continue
                self._report(t, name, old, new)
        return []  # alerts go out through the Alerter

    def _report(self, t: Target, name: str, old: bytes | None, new: bytes | None) -> None:
        change = "added" if old is None else "removed" if new is None else "changed"
        sev = t.severity if change != "removed" else "medium"
        home = str(Path.home())
        shown = "~" + name[len(home):] if name.startswith(home + os.sep) else name
        # Masked before it is cut, and whole, so that a very long path keeps the file's name; the title and the data carry it too.
        shown = redact_path(shown, 100_000)
        short = shown if len(shown) < 120 else "…" + shown[-118:]
        diff = self._diff(old, new)
        if t.kind == "ssh":
            before = set(_ssh_fingerprints((old or b"").decode("utf-8", "replace")))
            now = set(_ssh_fingerprints((new or b"").decode("utf-8", "replace")))
            added, gone = sorted(now - before), sorted(before - now)
            sev = "critical" if added else "medium"
            detail = (f"{len(now)} key(s) now. " + (f"New: {', '.join(added)}. " if added else "")
                      + (f"Removed: {', '.join(gone)}." if gone else "")).strip()
            title = f"SSH login keys {'gained a key' if added else 'changed'}"
        else:
            detail = self._masked(diff)
            if t.kind == "gitconfig":
                sev = "high" if RISKY_GIT.search(detail) else "medium"
            elif t.kind == "sshconfig":
                sev = "high" if RISKY_SSH.search(detail) else "medium"
            title = f"{t.label}: {change} {Path(short).name if '/' in short or os.sep in short else short}"
        expected = self._expected(name, new)
        self.alerter.raise_("info" if expected else sev, "persistence", title,
                            f"{short}\n{t.why}\n{detail}".strip(),
                            fingerprint=self._fingerprint(title, detail, name, *diff),
                            expected=expected, masked=t.kind != "ssh",
                            data={"path": short, "change": change, "what": t.label})

    def _fingerprint(self, *parts: str) -> str:
        """Tells apart what only looks the same once names and keys are masked. Alerts are stored and shown, so it is made
        with a key that never leaves this process: a plain hash would let anyone try names until one fits."""
        text = json.dumps(parts).encode()  # as JSON, no part can run into the next, and half a character is no error
        return hmac.new(self._key, text, hashlib.sha256).hexdigest()[:16]

    @staticmethod
    def _diff(old: bytes | None, new: bytes | None) -> list[str]:
        """The changed lines as they are: nothing here is masked yet."""
        def lines(b):
            if b is None:
                return []
            if b"\0" in b[:4096]:
                return [f"(binary, {len(b)} bytes, sha256 {_sha(b)[:16]})"]
            return b.decode("utf-8", "replace").splitlines()
        return [ln for ln in difflib.unified_diff(lines(old), lines(new), lineterm="", n=0)
                if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]

    @staticmethod
    def _masked(diff: list[str]) -> str:
        shown = "\n".join(ln[0] + redact_command(ln[1:], 299) for ln in diff[:40])  # a shell may read it: hide no command
        return shown + (f"\n… {len(diff) - 40} more changed lines" if len(diff) > 40 else "")


REMOVED = "removed"  # in expected.json: Lunete removed this login item itself


def remember_expected(home: Path, path: Path | str, data: bytes | None) -> None:
    """Called right before Lunete writes a login item itself (`data`, the bytes it writes) or removes one
    (None), so the change isn't reported as foreign."""
    f = home / "expected.json"
    try:
        known = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(known, dict):
            known = {}
    except (OSError, ValueError):
        known = {}
    known[str(path)] = _sha(data) if data is not None else REMOVED
    write_private(f, json.dumps(known))


# ---------------------------------------------------------------- system journal

class SystemLogWatcher:
    """sudo, SSH and login sessions from the system journal (Linux)."""

    MATCHES = ["SYSLOG_IDENTIFIER=sudo", "+", "SYSLOG_IDENTIFIER=sshd", "+", "SYSLOG_IDENTIFIER=sshd-session",
               "+", "SYSLOG_IDENTIFIER=systemd-logind", "+", "SYSLOG_IDENTIFIER=su", "+", "SYSLOG_IDENTIFIER=pkexec",
               "+", "SYSLOG_IDENTIFIER=doas"]
    FAILED = ("authentication failure", "incorrect password", "failed", "not authorized", "not permitted", "not in sudoers")

    def __init__(self, alerter: Alerter, every_s: float = 10.0, runner=None):
        self.alerter, self.every = alerter, every_s
        self.run = runner or self._journalctl
        self.cursor: str | None = None
        self.available, self.why = False, "only on Linux"
        self._next = 0.0
        self._error: str | None = None  # why the last read failed; raised until one works, so the page shows the source as stalled
        self.since = int(time.time())
        if _system() == "linux" and (runner or which("journalctl")):
            out = self.run(["-n", "1", "-o", "json", "--system", *self.MATCHES])
            rows = self._rows(out or "")
            if out is None:
                self.why = "journalctl failed"
            elif not rows and ("insufficient permissions" in out.lower() or "no journal files" in out.lower()):
                self.why = "no permission: add yourself to the adm or systemd-journal group"
            else:
                self.available, self.why = True, ""
                for rec in rows:
                    self._follow(rec)

    @staticmethod
    def _journalctl(args: list[str]) -> str | None:
        exe = which("journalctl")
        if not exe:
            return None
        try:
            r = subprocess.run([exe, "--no-pager", "-q", *args], capture_output=True, encoding="utf-8", errors="replace",
                               timeout=10, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return r.stdout + (r.stderr if r.returncode else "")

    @staticmethod
    def _rows(out: str) -> list[dict]:
        """journalctl's entries, one JSON object a line. Split at the newline only: the journal leaves Unicode's own line
        breaks in a message as they are, and splitlines() would cut such an entry in two and lose it."""
        rows = []
        for ln in out.split("\n"):
            try:
                rec = json.loads(ln)
            except ValueError:
                continue
            if isinstance(rec, dict):
                rows.append(rec)
        return rows

    @staticmethod
    def _texts(value) -> list[str]:
        """A journal field as texts: a string; a list of numbers when it holds bytes that aren't text; a list of either
        when the entry has the field more than once."""
        def one(v) -> str | None:
            if isinstance(v, str):
                return v
            if isinstance(v, list) and v and all(type(b) is int and 0 <= b < 256 for b in v):
                return bytes(v).decode("utf-8", "replace")
            return None
        whole = one(value)
        found = [whole] if whole is not None else [one(v) for v in value] if isinstance(value, list) else []
        return [t for t in found if t is not None]

    def _follow(self, rec: dict) -> None:
        cursor = rec.get("__CURSOR")
        if cursor and isinstance(cursor, str):
            self.cursor = cursor

    def poll(self) -> list[dict]:
        if not self.available or not self.alerter.enabled("system_log"):
            return []
        if time.monotonic() < self._next:
            if self._error:
                raise RuntimeError(self._error)
            return []
        self._next = time.monotonic() + self.every
        # No cursor yet: the journal held nothing of ours at the start, so everything since then is new.
        start = ["--after-cursor", self.cursor] if self.cursor else ["--since", f"@{self.since}"]
        out = self.run(["-o", "json", "--system", *start, *self.MATCHES])
        rows, said = self._rows(out or ""), (out or "").strip()
        self._error = ("journalctl gave no answer" if out is None
                       else f"journalctl: {said[:120]}" if said and not rows and not said.startswith("--") else None)
        if self._error:
            raise RuntimeError(self._error)
        for rec in rows:
            self._follow(rec)
            ident = next(iter(self._texts(rec.get("SYSLOG_IDENTIFIER"))), "")
            if "MESSAGE" in rec and rec["MESSAGE"] is None:
                # journalctl writes null for a field over 4096 bytes. --all would give it whole, however large, and any
                # program here can write to the journal, so say that the entry is there and how to read it.
                self.alerter.raise_("medium", "system_log", f"{ident}: an entry too long to show",
                                    f"To read it: journalctl --system --all -t {ident}")
                continue
            self.classify(ident, " ".join(self._texts(rec.get("MESSAGE"))))
        return []

    def classify(self, ident: str, msg: str) -> None:
        a = self.alerter.raise_
        if ident == "sudo":
            if "incorrect password" in msg or "authentication failure" in msg or "NOT in sudoers" in msg:
                a("high", "system_log", "sudo: failed attempt", redact_command(msg, 2000), masked=True)
            elif "COMMAND=" in msg:
                user = msg.split(" :", 1)[0].strip()
                cmd = msg.split("COMMAND=", 1)[1].strip()
                a("medium", "system_log", f"sudo by {user}", redact_command(cmd, 2000), masked=True,
                  data={"user": user, "command": redact_command(cmd, 300)})
        elif ident.startswith("sshd"):
            if msg.startswith("Accepted"):
                a("high", "system_log", "SSH login", msg)
            elif msg.startswith(("Failed password", "Invalid user", "Failed publickey")):
                a("high", "system_log", "SSH login failed", msg, fingerprint="ssh-failed")
        elif ident == "systemd-logind" and msg.startswith("New session"):
            a("info", "system_log", "New login session", msg)
        elif ident in ("su", "pkexec", "doas"):
            # Other ways to become root (or another user). Session-closed lines say nothing new.
            low = msg.lower()
            if "session closed" in low:
                return
            if any(f in low for f in self.FAILED):
                a("high", "system_log", f"{ident}: failed attempt", redact_command(msg, 300), masked=True)
            else:
                a("medium", "system_log", f"{ident} used", redact_command(msg, 300), masked=True, data={"tool": ident})


# ---------------------------------------------------------------- Trioditis refusals

class TrioditisSecurityWatcher:
    """Requests Trioditis refused (wrong or missing API key), from its logs/security.jsonl."""

    def __init__(self, path: Path | None, alerter: Alerter):
        from .sources import Tail
        self.tail = Tail(path)
        self.alerter = alerter

    def poll(self) -> list[dict]:
        for ln in self.tail.lines():
            try:
                r = json.loads(ln)
            except (ValueError, RecursionError):
                continue
            if not isinstance(r, dict):
                continue
            client = str(r.get("client") or "?")[:60]
            local = client in ("127.0.0.1", "::1", "localhost") or client.startswith("172.17.")
            self.alerter.raise_("medium" if local else "high", "refused_access",
                                f"Trioditis refused a request ({r.get('reason', 'refused')})",
                                f"{r.get('method', '?')} {str(r.get('path', '?'))[:120]} from {client}",
                                fingerprint="sb-" + hashlib.sha256(f"{client}{r.get('reason')}".encode()).hexdigest()[:12],
                                data={"client": client})
        return []
