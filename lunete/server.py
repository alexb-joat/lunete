# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Local web server: serves Lunete page and streams events to it.

Security: binds loopback only, rejects foreign Host headers (DNS rebinding)
and never serves anything from the watched project. Reading is open to the
local machine; every change (settings, restart, the terminal) needs this
page's own Origin plus the owner key (see auth.py). Writes must also be JSON:
a cross-site page can't send that without a CORS preflight, which is never
answered.
"""

from __future__ import annotations

import json
import os
import platform
import re
import secrets
import select
import socket
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from contextlib import contextmanager
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from itertools import islice
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qs, urlparse

from . import me
from .auth import Owner, from_another_user
from .gate import REPLY_HEADER as GATE_REPLY_HEADER
from .gate import Gate, GateError, read_token, sign_reply
from .gate_hook import KEY_HEADER as GATE_KEY_HEADER
from .nodes import NodeError, Nodes, origin_of
from .settings import SECURITY_CHOICES, Settings, SettingsError
from .sso import SsoError
from .sync import SyncError
from .terminal import Terminal, WebSocket, accept_key

SESSION_NAME = re.compile(r"^\d{8}-\d{6}-[A-Za-z0-9._-]{1,60}\.jsonl$")
HEALTH_EVERY_S = 15.0  # source health on the event stream
DAMAGE_LOG_EVERY_S = 600  # a damaged totp.json is named in the log this often at most: anyone on this computer can enter wrong codes
BEAT_EVERY_S = 2  # how often an idle stream says it is alive; app.js takes over after three missed
MAX_EVENTS = 20_000
MAX_POST = 64 * 1024
HANDLER_TIMEOUT_S = 60  # a half-open connection can't hold a thread longer; a gate request held for a person is no such thing
YOU = {"kind": "person", "name": "You"}  # on an alert for something the owner did from a paired page (the page's actorMark)

# Static files served: the page's scripts (read once at start) and these vendored terminal files (see static/vendor/README.md).
SCRIPTS = ("brightness.js", "sun.js", "first-paint.js", "icons.js", "app.js", "nodes.js", "dashboard.js", "tour.js")
VENDOR = {"xterm.js": "text/javascript; charset=utf-8", "addon-fit.js": "text/javascript; charset=utf-8",
          "xterm.css": "text/css; charset=utf-8", "qrcode.js": "text/javascript; charset=utf-8"}
# The themes' six font faces, bundled so the page asks nothing of another site (sources, licences and checksums in
# static/fonts/SOURCES.md). Only these names are served; the licence files ship in the package but are not served.
FONTS = {name + ".woff2": "font/woff2" for name in ("alegreya-sans", "alegreya-sans-medium", "alegreya-sans-bold", "geist-mono")}


NICE_HOST = "lunete.localhost"
OLD_NICE_HOST = "hlidskjalv.localhost"  # the 0.4 address, accepted for one release so bookmarks keep working
KEY_HEADER = "X-Lunete-Key"  # the pairing session the page sends with every change
OLD_KEY_HEADER = "X-Hlidskjalv-Key"  # what a page from Lunete 0.5 or older sends, accepted for one release


def session_key(headers) -> str | None:
    """The session a request carries. The new header wins when both come with a value: each request
    is one guess, never two, and a page only ever sends one of them."""
    return headers.get(KEY_HEADER) or headers.get(OLD_KEY_HEADER)


# The logo, Earthshine, as icons: the files in static/brand/, drawn from the design board's `shine`. SVG for Chrome,
# Edge and Firefox, light or dark with the system; PNG for Safari (no SVG favicons) and for iOS home screens; a
# one-colour SVG for Safari's pinned tabs. The PNGs were rendered from the same drawing. Read once at start.
ICONS = {path: (ctype, resources.files("lunete").joinpath("static/brand" + path).read_bytes())
         for path, ctype in (("/icon.svg", "image/svg+xml"), ("/mask.svg", "image/svg+xml"),
                             ("/icon-32.png", "image/png"), ("/icon-180.png", "image/png"))}


def number(text: str) -> int | None:
    """A count from a request: ASCII digits only and short. isdigit() alone takes "²", and int() refuses thousands of digits."""
    return int(text) if re.fullmatch(r"[0-9]{1,15}", text) else None


def split_target(target: str):
    """urlparse, but a target that is no URL ("//[") is just a path nothing answers to, not an exception."""
    try:
        return urlparse(target)
    except ValueError:
        return urlparse("")


def utf8(text: str) -> bytes:
    """JSON text as bytes. A request can carry half a character (\\ud800), which UTF-8 can't hold: it goes out as that
    same JSON escape, instead of the encode failing and every later page load with it."""
    return text.encode("utf-8", "backslashreplace")


def csp(port: int, frame_origin: str | None = None) -> str:
    # No [::1]: the server binds 127.0.0.1 only, and WebKit rejects an IPv6 literal in a CSP source list.
    ws = " ".join(f"ws://{h}:{port}" for h in ("127.0.0.1", "localhost", NICE_HOST, OLD_NICE_HOST))
    # script-src 'self': the page's scripts are files under static/, so an injected inline script or handler
    # cannot run. style-src keeps 'unsafe-inline' because the page's stylesheet is the inline <style> block in
    # static/index.html and h() in app.js (and xterm.js) set style="" attributes; moving those out would let it go.
    # font-src 'self': the fonts are bundled (FONTS), nothing is fetched from a font service.
    return ("default-src 'none'; script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            f"font-src 'self'; connect-src 'self' {ws}; img-src 'self' data:; "
            + (f"frame-src {frame_origin}; " if frame_origin else "")
            + "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def private_file(path: Path):
    """Open for append, creating with owner-only permissions."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    return os.fdopen(fd, "a", encoding="utf-8", errors="backslashreplace", buffering=1)  # see utf8()


HISTORY_EVENTS = 3000  # how much of earlier sessions the live view starts with ...
HISTORY_DAYS = 7  # ... and no older than this


def load_history(folder: Path, limit: int = HISTORY_EVENTS, days: int = HISTORY_DAYS) -> list[dict]:
    """Events of earlier sessions, newest files first until `limit`, in time order: a restart
    (Settings do one) must not wipe the activity log."""
    out: list[dict] = []
    oldest = time.time() - days * 86400
    for s in list_sessions(folder):
        if len(out) >= limit:
            break
        evs = [e for e in (read_session(folder, s["id"], newest=True) or [])
               if e.get("type") != "snapshot"
               and isinstance(e.get("ts", 0), (int, float)) and e.get("ts", 0) >= oldest]
        out = evs[-(limit - len(out)):] + out if evs else out
    return out


class Hub:
    """Holds this session's events (after those of recent earlier sessions), writes the new ones to
    the session file, wakes listeners."""

    def __init__(self, project: str, snapshot: list[dict], session_path: Path | None, meta: dict,
                 history: list[dict] | None = None):
        self.cond = threading.Condition()
        self.folder: Path | None = None  # the watched folder's full path (Settings asks what its settings files do)
        hist = [{**e, "id": i + 1} for i, e in enumerate((history or [])[-MAX_EVENTS:])]
        # A ring: the oldest events fall off; ids keep counting; the session file keeps everything.
        self.events: deque = deque(hist, maxlen=MAX_EVENTS)
        self.next_id = len(hist) + 1
        self.history_n = len(hist)
        self.boot = round(time.time(), 3)  # a restarted Lunete has a new stamp: the page reloads on it
        self.pages = 0  # live event streams: the open pages, on this computer or a phone (tabs of one browser share one)
        self.page_seen = time.monotonic()  # when the last of them went; at the start, now: a page may be on its way back
        self.health: Callable[[], dict] | None = None  # per-source poll health (poller.py), for /api/state and the stream
        self.snapshot = {"type": "snapshot", "ts": time.time(), "project": project,
                         "files": snapshot, "boot": self.boot, **meta}
        self.out = private_file(session_path) if session_path else None
        if self.out:
            self.out.write(json.dumps(self.snapshot, ensure_ascii=False) + "\n")

    def publish(self, ev: dict) -> None:
        with self.cond:
            ev = {"id": self.next_id, "ts": round(time.time(), 3), **ev}
            self.next_id += 1
            self.events.append(ev)
            if self.out:
                self.out.write(json.dumps(ev, ensure_ascii=False) + "\n")
            self.cond.notify_all()

    @contextmanager
    def page(self):
        """Counts one open page for as long as its stream runs."""
        with self.cond:
            self.pages += 1
        try:
            yield
        finally:
            with self.cond:
                self.pages -= 1
                self.page_seen = time.monotonic()

    def page_away(self) -> float | None:
        """Seconds since the last open page went (or since the start), None while one is open. For the approval gate.
        Not 0 for an open one: on Windows before Python 3.13 the clock moves in steps of about 16 ms, so a page that
        just went can be 0.0 s away."""
        with self.cond:
            return None if self.pages else time.monotonic() - self.page_seen

    def after(self, last_id: int, timeout: float) -> list[dict]:
        """Events newer than last_id. If those fell off the ring, everything held, the first marked
        gap=True: the page then reloads the state instead of missing events silently."""
        with self.cond:
            if self.next_id - 1 <= last_id:
                self.cond.wait(timeout)
            if not self.events or self.events[-1]["id"] <= last_id:
                return []
            first = self.events[0]["id"]
            if last_id < first - 1:
                out = list(self.events)
                out[0] = {**out[0], "gap": True}
                return out
            return list(islice(self.events, last_id + 1 - first, None))

    def close(self) -> None:
        if self.out:
            self.out.close()
            self.out = None


def list_sessions(folder: Path) -> list[dict]:
    out = []
    for p in sorted(folder.glob("*.jsonl"), reverse=True):
        if SESSION_NAME.match(p.name):
            try:
                st = p.stat()
            except OSError:  # deleted since the listing, or a link to nothing
                continue
            out.append({"id": p.name, "bytes": st.st_size, "modified": st.st_mtime})
    return out


# NaN from an older version becomes None: the page can't parse it. Made once: json.loads() would build one for every line.
_SAVED = json.JSONDecoder(parse_constant=lambda _: None)


def read_session(folder: Path, sid: str, newest: bool = False) -> list[dict] | None:
    """A saved session's events from its start, or its last ones with `newest`, at most about MAX_EVENTS; None when there is no
    such session or its file can't be read."""
    if not SESSION_NAME.match(sid):
        return None
    # The file is picked from the folder's own listing by exact name, never built from the request,
    # so no value from the client ever becomes part of a path.
    path = next((p for p in folder.iterdir() if p.name == sid and p.is_file()), None) if folder.is_dir() else None
    if path is None:
        return None
    events: deque = deque(maxlen=MAX_EVENTS if newest else None)
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    ev = _SAVED.decode(line)
                except (ValueError, RecursionError):  # half a line, or nested past what the parser can hold
                    continue
                if not isinstance(ev, dict):  # an event is an object; the replay on the page expects nothing else
                    continue
                events.append(ev)
                if not newest and len(events) > MAX_EVENTS:
                    break
    except OSError:  # not ours to read, or gone since the listing: one bad file must not stop the start
        return None
    return list(events)


class UsageContext:
    """What the cost and usage endpoints read: Trioditis's files and Claude Code's transcripts for this project.

    `home` is Lunete's own folder; Trioditis's folder is looked up again on each request
    (usage.trioditis_home), so a `trioditis migrate` while Lunete runs is followed."""

    def __init__(self, home: Path, claude):
        self.home, self.claude = home, claude

    def trioditis(self) -> Path:
        from .usage import trioditis_home
        return trioditis_home(self.home)


class AlertsContext:
    """What the alert endpoints need: the publisher, the history file, acknowledgements, journal status."""

    def __init__(self, alerter, history: Path, acks, system_log=None):
        self.alerter, self.history, self.acks, self.system_log = alerter, history, acks, system_log


def make_handler(hub: Hub, sessions: Path, port: int, terminal: Terminal | None = None,
                 owner: Owner | None = None, settings: Settings | None = None, restart=None,
                 alerts: AlertsContext | None = None, usage: UsageContext | None = None, syncer=None, sso=None,
                 nodes: Nodes | None = None, changes: Path | None = None, gate: Gate | None = None, team=None, board=None):
    def refused(severity: str, title: str, detail: str, fp: str):
        if alerts:
            alerts.alerter.raise_(severity, "refused_access", title, detail[:300], fingerprint=fp)

    damage_lock, damage_due = threading.Lock(), 0.0  # when the log may name the damaged file again (monotonic)

    stranger_due = 0.0  # when the terminal may say again why a pairing link was refused

    def two_factor_hint() -> str:
        """The end of every answer to a wrong code. The same words whether the file is damaged or not, because a stranger may
        read them; what is wrong goes to the terminal Lunete runs in (or its journal)."""
        nonlocal damage_due
        if damage := owner.totp_damage():
            with damage_lock:
                now = time.monotonic()
                if due := now >= damage_due:
                    damage_due = now + DAMAGE_LOG_EVERY_S
            if due:
                print(f"lunete: two-factor is on, but {damage}", file=sys.stderr, flush=True)
        return f". If this keeps happening, `{me()} 2fa status` in a terminal on this computer checks the two-factor file"

    def autostart_status():
        from .autostart import status
        return status(sessions.parent)

    # The page file is written without <html>/<head> (it's also published as a
    # hosted demo, which adds them); add them here for the local server.
    page = (b'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            b'<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
            b'<link rel="icon" type="image/png" sizes="32x32" href="/icon-32.png">'
            b'<link rel="icon" type="image/svg+xml" href="/icon.svg">'
            b'<link rel="apple-touch-icon" sizes="180x180" href="/icon-180.png">'
            b'<link rel="mask-icon" href="/mask.svg" color="#2b55c9">'
            b'<meta name="theme-color" content="#3b5bdb"></head><body>'
            + resources.files("lunete").joinpath("static/index.html").read_bytes()
            + b"</body></html>")
    scripts = {f"/static/{name}": resources.files("lunete").joinpath("static/" + name).read_bytes() for name in SCRIPTS}
    # *.localhost resolves to loopback in Chrome, Edge and Firefox without any setup.
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"{NICE_HOST}:{port}", f"{OLD_NICE_HOST}:{port}"}
    allowed_origins = {"http://" + h for h in allowed_hosts}
    if nodes is None:
        nodes = Nodes(port, lambda: settings.data["nodes"]["ninshubur_url"] if settings is not None else None)
    if nodes.log is None:
        def _log_switch(severity: str, title: str, detail: str):  # a switch is something you did; it still leaves a line
            if alerts:
                alerts.alerter.raise_(severity, "security", title, detail, fingerprint="nodes-" + secrets.token_hex(6), expected=True,
                                      data={"actor": YOU})
        nodes.log = _log_switch
    if board is None:  # sampled when the tab asks; `lunete watch` passes one that samples in the background
        from .board import Board
        board = Board(nodes, lambda: usage.trioditis() / "metrics.db" if usage is not None else None)

    def policy() -> str:  # the framed Ninshubur page's origin may change in Settings, so it is read per response
        return csp(port, origin_of(nodes.ninshubur_url()))

    class Handler(BaseHTTPRequestHandler):
        server_version = "lunete"
        sys_version = ""
        timeout = HANDLER_TIMEOUT_S  # a half-open local connection can't hold a thread forever (the terminal lifts this once paired)

        def log_message(self, *args):  # keep the terminal quiet
            pass

        def handle_one_request(self):
            self.command, self.headers, self.body_read = None, None, False
            super().handle_one_request()
            if self.command in ("POST", "PUT", "PATCH", "DELETE") and self.headers is not None and not self.body_read:
                self._discard_body()

        def _discard_body(self):
            """The request was answered without reading its body (a refusal). Closing a socket with unread data resets
            the connection, and Windows then loses the answer on its way to the program refused. So end the answer, then
            take the body in and drop it: no more than MAX_POST, and for no longer in all than the read timeout."""
            length = number(self.headers.get("Content-Length", ""))
            left = MAX_POST if length is None else min(length, MAX_POST)  # no usable length: until the program closes
            if not left:
                return
            deadline = time.monotonic() + self.timeout
            try:
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_WR)  # the answer is complete: nothing waits for the rest of this
                while left > 0 and (wait := deadline - time.monotonic()) > 0:
                    self.connection.settimeout(wait)
                    got = len(self.rfile.read1(left))
                    if not got:
                        break
                    left -= got
            except OSError:  # it went away, or the time ran out
                pass

        def _headers(self, status: int, ctype: str, length: int | None = None, extra: dict | None = None):
            self.send_response(status)
            for name, value in (extra or {}).items():
                self.send_header(name, value)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", policy())
            if length is not None:
                self.send_header("Content-Length", str(length))
            self.end_headers()

        def _json(self, obj, status=200):
            data = utf8(json.dumps(obj, ensure_ascii=False))
            self._headers(status, "application/json; charset=utf-8", len(data))
            self.wfile.write(data)

        def _foreign_host(self) -> bool:
            host = self.headers.get("Host", "")
            if host in allowed_hosts:
                return False
            refused("high", "Blocked a request for another host name",
                    f"Host: {host[:100]!r}. A web page using DNS rebinding looks like this; so does typing another name for this computer.",
                    "host-" + host[:60])
            self._json({"error": "forbidden host"}, HTTPStatus.FORBIDDEN)
            return True

        def _foreign_origin(self, what: str) -> bool:
            origin = self.headers.get("Origin")
            if origin in allowed_origins:
                return False
            refused("high", f"A web page tried to {what}", f"Origin: {str(origin)[:100]!r}. Only this Lunete's own page may do that.",
                    "origin-" + str(origin)[:60])
            self._json({"error": "forbidden origin"}, HTTPStatus.FORBIDDEN)
            return True

        def _nodes_switch(self, body, step_up_needed):
            """Two calls: without `token`, a preview of what the switch touches; with it, the switch itself.
            Ids only: the unit comes from the registry, never from the request."""
            ids = [body.get(k) for k in ("node", "service", "action")]
            if not all(isinstance(i, str) and len(i) <= 60 for i in ids):
                return self._json({"error": "send node, service and action as text"}, HTTPStatus.BAD_REQUEST)
            token = body.get("token")
            try:
                if token is None:
                    return self._json(nodes.preview(*ids))
                if (r := step_up_needed()) is not None:  # the confirming call is the one that changes something
                    return r
                return self._json(nodes.switch(*ids, token))
            except NodeError as e:
                return self._json({"error": str(e)}, e.status)

        def do_GET(self):
            if self._foreign_host():
                return
            url = split_target(self.path)
            q = parse_qs(url.query)
            if url.path == "/":
                self._headers(200, "text/html; charset=utf-8", len(page))
                self.wfile.write(page)
            elif url.path == "/api/state":
                with hub.cond:  # only to copy: sending under it would make every publisher and stream wait for this reader
                    events = list(hub.events)
                self._json({"snapshot": hub.snapshot, "events": events, "sources": hub.health() if hub.health else {},
                            "progress": {"history": hub.history_n}})
            elif url.path == "/api/events":
                after = number((q.get("after") or ["0"])[0])
                if after is None:
                    return self._json({"error": "after must be a number"}, HTTPStatus.BAD_REQUEST)
                self._stream(after)
            elif url.path == "/api/log":  # read only: the change log, newest first (changes.py)
                self._log(q)
            elif url.path == "/api/gate":  # read only: the commands waiting for a person; a paired page only
                self._gate_pending()
            elif url.path == "/api/gate/state":  # read only: is the hook installed, the wait, the key; a paired page only
                self._gate_state()
            elif url.path == "/api/sessions":
                self._json(list_sessions(sessions))
            elif url.path == "/api/nodes":  # read only: systemd's word on a few units, and a few local pages
                self._json(nodes.state())
            elif url.path == "/api/dashboard":  # read only: one row per tool, its state, up to 3 numbers, 1 hour of trend
                self._json(board.state())
            elif url.path in ICONS:
                ctype, data = ICONS[url.path]
                self._headers(200, ctype, len(data))
                self.wfile.write(data)
            elif url.path in scripts:
                self._headers(200, "text/javascript; charset=utf-8", len(scripts[url.path]))
                self.wfile.write(scripts[url.path])
            elif url.path.startswith("/static/fonts/") and url.path[14:] in FONTS:  # an exact name from the list, so no traversal
                data = resources.files("lunete").joinpath("static/fonts/" + url.path[14:]).read_bytes()
                self._headers(200, FONTS[url.path[14:]], len(data))
                self.wfile.write(data)
            elif url.path == "/static/places/cities.tsv":  # Follow the sun's city list (tools/cities.py, from GeoNames)
                data = resources.files("lunete").joinpath("static/places/cities.tsv").read_bytes()
                self._headers(200, "text/tab-separated-values; charset=utf-8", len(data))
                self.wfile.write(data)
            elif url.path.startswith("/static/vendor/") and url.path[15:] in VENDOR:
                data = resources.files("lunete").joinpath("static/vendor/" + url.path[15:]).read_bytes()
                self._headers(200, VENDOR[url.path[15:]], len(data))
                self.wfile.write(data)
            elif url.path == "/api/term":
                self._terminal()
            elif url.path in ("/api/budget", "/api/hardware", "/api/claude-usage", "/api/accounts"):
                from . import usage as u
                if usage is None:
                    return self._json({"available": False})
                if url.path == "/api/budget":
                    self._json(u.budget(usage.trioditis()))
                elif url.path == "/api/accounts":
                    self._json(u.accounts(usage.trioditis()))
                elif url.path == "/api/hardware":
                    self._json(u.hardware(usage.trioditis()))
                else:
                    if usage.claude and settings is not None:
                        anchor = settings.data.get("usage", {}).get("week_anchor")
                        usage.claude.week_anchor = u._epoch(anchor) if anchor else None
                    self._json(usage.claude.report() if usage.claude else {"available": False, "sessions": []})
            elif url.path == "/api/alerts":
                if alerts is None:
                    return self._json({"alerts": [], "acks": [], "system_log": None})
                from .alerts import read_history
                self._json({"alerts": read_history(alerts.history), "acks": alerts.acks.ids,
                            "system_log": alerts.system_log() if alerts.system_log else None})
            elif url.path == "/api/settings":
                if settings is None:
                    return self._json({"error": "settings are off"}, HTTPStatus.NOT_FOUND)
                self._json({"settings": settings.data, "password_set": bool(owner and owner.has_password()),
                            "totp": bool(owner and owner.totp_enabled()), "system": platform.system()})
            elif url.path == "/api/team":  # read only: is the team view on, where, under which name; a paired page only
                if team is None or owner is None:
                    return self._json({"error": "the team view isn't available here"}, HTTPStatus.NOT_FOUND)
                if not owner.check(session_key(self.headers)):
                    return self._json({"error": "this browser isn't paired, or its session ended"}, HTTPStatus.UNAUTHORIZED)
                self._json(team.status())
            elif url.path == "/api/sync":
                self._json(syncer.status() if syncer else {"configured": False, "available": False})
            elif url.path == "/api/sso":  # which providers can pair a browser: what an unpaired page may know
                self._json({"providers": sso.available() if sso else {}})
            elif url.path == "/api/sso/poll":
                flow = sso.poll((q.get("id") or [""])[0]) if sso else None
                if flow is None:
                    return self._json({"error": "unknown sign-in"}, HTTPStatus.NOT_FOUND)
                if flow["status"] == "ok" and flow["purpose"] == "pair" and owner is not None:
                    done = sso.consume((q.get("id") or [""])[0])
                    if done:
                        flow["token"] = owner.start_session(second_factor=True)
                        flow["expires_in"] = int(owner.ttl_s)
                        flow["password_set"] = owner.has_password()
                self._json(flow)
            elif url.path == "/api/session":
                events = read_session(sessions, (q.get("id") or [""])[0])
                if events is None:
                    return self._json({"error": "unknown session"}, HTTPStatus.NOT_FOUND)
                self._json(events)
            else:
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def _gate_pending(self):
            if gate is None or owner is None:
                return self._json({"error": "approvals are off here"}, HTTPStatus.NOT_FOUND)
            if not owner.check(session_key(self.headers)):
                return self._json({"error": "this browser isn't paired, or its session ended"}, HTTPStatus.UNAUTHORIZED)
            stalls, permissions, shared = gate.stalls(), gate.permissions(), None
            if team is not None and team.configured:
                try:  # the team's stops, and a team note on each of yours; a team folder that fails never hides your own
                    view = team.view()
                    stalls, permissions = team.annotate(stalls, view["mine"]), team.annotate(permissions, view["mine"])
                    shared = {"stops": view["stops"]}
                except Exception as e:
                    shared = {"stops": [], "error": str(e)[:300]}
            self._json({"pending": gate.pending(), "wait_seconds": gate.wait_s(), "results": gate.results(), "questions": gate.questions(),
                        "stalls": stalls, "permissions": permissions, "team": shared})

        def _gate_state(self):
            if gate is None or owner is None:
                return self._json({"error": "approvals are off here"}, HTTPStatus.NOT_FOUND)
            if not owner.check(session_key(self.headers)):
                return self._json({"error": "this browser isn't paired, or its session ended"}, HTTPStatus.UNAUTHORIZED)
            from . import gate_install
            self._json(gate_install.state(gate_install.default_settings_path(), gate.home, wait=gate.wait_s(),
                                          folders=[hub.folder or Path.cwd()]))

        def _gate_decide(self, body, step_up_needed):
            """A paired person's Allow or Deny (every do_POST check and Owner.check already passed). Allow on a rule at
            danger level needs a fresh second factor when one is set up; Deny never does."""
            if gate is None:
                return self._json({"error": "approvals are off here"}, HTTPStatus.NOT_FOUND)
            rid, decision, reason = body.get("id"), body.get("decision"), body.get("reason")
            if not isinstance(rid, str) or decision not in ("allow", "deny"):
                return self._json({"error": "send the request's id and decision: allow or deny"}, HTTPStatus.BAD_REQUEST)
            req = gate.get(rid)
            if req is not None and decision == "allow" and req.danger and (r := step_up_needed()) is not None:
                return r
            try:
                result = gate.decide(rid, decision, reason)
            except GateError as e:
                return self._json({"error": str(e)}, e.status)
            self._json({"ok": True, "outcome": result["outcome"],
                        "message": ("Lunete won't stop this command. Claude Code's own checks still apply, so it may still be refused."
                                    if decision == "allow" else "Claude was told you denied it, with your reason.")})

        def _peer_gone(self) -> bool:
            """True once the hook's side of this connection has closed. The request body is fully read, so anything
            readable now is the end of the stream."""
            try:
                readable, _, _ = select.select([self.connection], [], [], 0)
                return bool(readable) and self.connection.recv(1, socket.MSG_PEEK) == b""
            except (OSError, ValueError):
                return True

        def _gate_ask(self):
            """The hook asks whether a risky command may run, and is held until a person answers or the wait ends.
            Authorised by the gate token alone, which can ask and never decide. It is not a browser request, so it
            has no Origin check; a request that carries an Origin (a web page) is refused. The hold is no half-open
            connection: nothing is read while it waits, so HANDLER_TIMEOUT_S, which bounds reads, doesn't apply."""
            if gate is None:
                return self._json({"error": "approvals are off here"}, HTTPStatus.NOT_FOUND)
            if self.headers.get("Origin") is not None:
                return self._json({"error": "only the Claude Code hook may ask here"}, HTTPStatus.FORBIDDEN)
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return self._json({"error": "send JSON"}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            length = number(self.headers.get("Content-Length", ""))
            if length is None or length > MAX_POST:
                return self._json({"error": "body missing or too large"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            self.body_read = True
            raw = self.rfile.read(length)
            asked = self.headers.get(GATE_KEY_HEADER)  # the hook's signature of this very body, made with the key
            if not gate.authorise(asked, raw):
                refused("high", "A request with a wrong approval key was refused",
                        "Something on this computer asked Lunete to hold a command without a valid signature from the key in the gate-token file. "
                        "A hook installed for another data folder (or before the key was renewed) does this; "
                        "so would anything guessing, or a recorded request sent again.",
                        "gate-key")
                return self._json({"error": "wrong key"}, HTTPStatus.UNAUTHORIZED)
            try:
                body = json.loads(raw or b"{}")
            except (ValueError, RecursionError):  # not JSON, or nested past what the parser can hold
                return self._json({"error": "body must be JSON"}, HTTPStatus.BAD_REQUEST)
            if not isinstance(body, dict) or not isinstance(body.get("command"), str):
                return self._json({"error": "send an object with the command as text"}, HTTPStatus.BAD_REQUEST)
            try:
                req = gate.submit(body)
            except GateError as e:
                return self._json({"error": str(e)}, e.status)
            if req is None:  # the hook judged it risky, this Lunete's rules say harmless: leave it to Claude Code
                return self._gate_reply({"decision": "pass"}, asked)
            result = gate.wait(req, lambda: not self._peer_gone())
            if result["outcome"] == "gone":
                return
            self._gate_reply({k: result[k] for k in ("decision", "reason", "outcome") if k in result}
                             | {"fallback": bool(result.get("fallback"))}, asked)

        def _gate_reply(self, obj, asked):
            """An answer to the hook, signed with the key and bound to this request: the hook believes no reply without it
            (another program may be answering on this port)."""
            data = json.dumps(obj, ensure_ascii=False).encode()
            mac = sign_reply(read_token(gate.home), asked, data)
            self._headers(200, "application/json; charset=utf-8", len(data), {GATE_REPLY_HEADER: mac})
            self.wfile.write(data)

        def _log(self, q):
            from . import changes as ch
            one = {k: (q.get(k) or [None])[0] for k in ("before", "limit", "who", "item", "gate_before")}
            for k in ("before", "limit", "gate_before"):
                # ASCII digits only and short: isdigit() takes "²", and a huge number overflows SQLite's integer.
                if one[k] is not None and not re.fullmatch(r"[0-9]{1,15}", one[k]):
                    return self._json({"error": f"{k} must be a number"}, HTTPStatus.BAD_REQUEST)
            if one["item"] is not None and not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", one["item"]):
                return self._json({"error": "item must be an item id"}, HTTPStatus.BAD_REQUEST)
            limit = int(one["limit"]) if one["limit"] else ch.PAGE
            more = {}
            # Approvals decided at the gate: person-only rows, not about any item (see gate.log_rows). They hold the
            # command and the typed reason, so only a paired reader gets them.
            if gate is not None and owner is not None and owner.check(session_key(self.headers)):
                rows = ({"rows": [], "next": None} if one["item"] or one["who"] not in (None, "person") else
                        gate.log_rows(before=int(one["gate_before"]) if one["gate_before"] else None,
                                      limit=min(limit, ch.MAX_PAGE) or ch.PAGE, person_only=one["who"] == "person"))
                more = {"gate": rows["rows"], "gate_next": rows["next"]}
            if changes is None:
                return self._json({"changes": [], "next": None, "exists": False, **more})
            try:
                self._json({**ch.read(changes, before=int(one["before"]) if one["before"] else None,
                                      limit=limit, who_kind=one["who"], item=one["item"]), **more})
            except ch.LogError as e:
                status = HTTPStatus.BAD_REQUEST if str(e).startswith("who=") else HTTPStatus.INTERNAL_SERVER_ERROR
                self._json({"error": str(e)}, status)

        def _terminal(self):
            if terminal is None:
                return self._json({"error": "terminal is off; start with --terminal"}, HTTPStatus.NOT_FOUND)
            # Browsers don't apply CORS to WebSockets: only our own page may connect.
            if self._foreign_origin("open the terminal"):
                return
            key = self.headers.get("Sec-WebSocket-Key", "")
            if (self.headers.get("Upgrade", "").lower() != "websocket"
                    or "upgrade" not in self.headers.get("Connection", "").lower() or len(key) != 24):
                return self._json({"error": "websocket upgrade required"}, HTTPStatus.BAD_REQUEST)
            # The handshake reply must say HTTP/1.1: Firefox drops a "HTTP/1.0 101" at once
            # (the browser then reports "connection lost"); Chromium happens to accept it.
            self.protocol_version = "HTTP/1.1"
            self.send_response(HTTPStatus.SWITCHING_PROTOCOLS)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", accept_key(key))
            self.end_headers()
            self.wfile.flush()
            self.close_connection = True
            try:
                terminal.run(WebSocket(self.rfile, self.wfile, self.connection), self.connection)
            except (ConnectionError, OSError):
                pass

        def _stream(self, last: int):
            with hub.page():
                self._follow_events(last)

        def _follow_events(self, last: int):
            self._headers(200, "text/event-stream")
            try:
                self.wfile.write(f"event: hello\ndata: {json.dumps({'boot': hub.boot})}\n\n".encode())  # which process this is
                self.wfile.flush()
                next_health = time.monotonic() + HEALTH_EVERY_S
                next_beat = time.monotonic() + BEAT_EVERY_S
                while True:
                    new = hub.after(last, timeout=BEAT_EVERY_S)
                    if time.monotonic() >= next_beat:  # the tabs that share this stream listen for it (app.js)
                        next_beat = time.monotonic() + BEAT_EVERY_S
                        self.wfile.write(b"event: beat\ndata: 1\n\n")
                    for ev in new:
                        self.wfile.write(utf8(f"id: {ev['id']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"))
                        last = ev["id"]
                    if hub.health and time.monotonic() >= next_health:  # how each source is doing, now and then
                        next_health = time.monotonic() + HEALTH_EVERY_S
                        self.wfile.write(f"event: health\ndata: {json.dumps(hub.health())}\n\n".encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                return

        def _stranger(self) -> str | None:
            """Why this connection may not spend a pairing code, or None when it may. A refusal is also said in the
            terminal and in Alerts, because an honest browser can get it (Lunete run as root, WSL2's mirrored network)."""
            nonlocal stranger_due
            theirs = from_another_user(self.client_address, self.connection.getsockname())
            try:
                self.connection.getpeername()  # asked after the table: a reset caller has left both
            except OSError:
                theirs = True
            if not theirs:
                return None
            why = ("The one-time link was refused: the browser runs as another user than Lunete, or Lunete can't tell whose "
                   f"it is. Pair with a password instead: set one with `{me()} password` as the user that runs Lunete, "
                   "then type it in Settings > Pairing.")
            refused("high", "A one-time pairing link was refused",
                    "Its code came from another user of this computer (they can read it in the list of running programs), "
                    "or from a connection Lunete can't place. The code was not used up.", "pair-user")
            with damage_lock:
                if due := time.monotonic() >= stranger_due:
                    stranger_due = time.monotonic() + DAMAGE_LOG_EVERY_S
            if due:
                print(f"  note: {why}", file=sys.stderr, flush=True)
            return why

        def do_POST(self):
            if self._foreign_host():
                return
            path = split_target(self.path).path
            if path == "/api/gate":
                return self._gate_ask()
            if path not in ("/api/pair", "/api/gate/decide", "/api/ping", "/api/logout", "/api/password", "/api/settings", "/api/restart",
                            "/api/autostart", "/api/alerts/ack", "/api/2fa/begin", "/api/2fa/confirm", "/api/2fa/disable",
                            "/api/2fa/verify", "/api/sync/setup", "/api/sync/now", "/api/sync/off",
                            "/api/team/setup", "/api/team/off", "/api/team/hide", "/api/team/help", "/api/team/know",
                            "/api/sso/start", "/api/sso/configure", "/api/sso/unlink", "/api/sso/info",
                            "/api/nodes/switch") or owner is None:
                return self._json({"error": "read-only"}, HTTPStatus.METHOD_NOT_ALLOWED)
            if self._foreign_origin("change Lunete"):
                return
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return self._json({"error": "send JSON"}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            length = number(self.headers.get("Content-Length", ""))
            if length is None or length > MAX_POST:
                return self._json({"error": "body missing or too large"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            self.body_read = True
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, RecursionError):  # not JSON, or nested past what the parser can hold
                return self._json({"error": "body must be JSON"}, HTTPStatus.BAD_REQUEST)
            if not isinstance(body, dict):
                return self._json({"error": "body must be a JSON object"}, HTTPStatus.BAD_REQUEST)

            if path == "/api/pair":
                if "password" in body:
                    if owner.totp_enabled() and not body.get("code"):
                        return self._json({"error": "second-factor code needed", "needs_code": True}, HTTPStatus.FORBIDDEN)
                    token = owner.login(body.get("password"), body.get("code"))
                    if not token:
                        wait, codes = owner.password_lock_s(), owner.has_password() and owner.totp_enabled()
                        refused("medium", "A wrong password or code was entered" if codes else "A wrong password was entered",
                                "Pairing with a password needs the one set with `python3 -m lunete password`."
                                if owner.has_password() else "No password is set: pair with the link once, then set one in Settings > Pairing.",
                                "password")
                        return self._json({"error": ("no password is set" if not owner.has_password() else
                                                     "wrong password or code" if codes else "wrong password")
                                           + (f"; wait {wait} s" if wait else "") + (two_factor_hint() if codes else ""), "wait": wait},
                                          HTTPStatus.FORBIDDEN)
                else:
                    if why := self._stranger():  # the code stays usable
                        return self._json({"error": why}, HTTPStatus.FORBIDDEN)
                    token = owner.redeem(body.get("code"))
                    if not token:
                        refused("medium", "A pairing code was refused",
                                "It was wrong, already used or expired. Opening an old pairing link twice does this too.", "pair")
                        return self._json({"error": "pairing code is wrong, used or expired"}, HTTPStatus.FORBIDDEN)
                return self._json({"token": token, "expires_in": int(owner.ttl_s), "password_set": owner.has_password()})
            if path == "/api/sso/start" and body.get("purpose") != "link":  # pairing: no session yet, by design
                if sso is None:
                    return self._json({"error": "sign-in isn't available here"}, HTTPStatus.NOT_FOUND)
                try:
                    return self._json(sso.start(str(body.get("provider") or ""), "pair"))
                except SsoError as e:
                    refused("info", "A provider sign-in couldn't start", str(e), "sso-start")
                    return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            given = session_key(self.headers)
            if not owner.check(given):
                if given:
                    refused("medium", "A request with an ended or wrong session was refused",
                            f"{path}. A browser whose session ran out, or paired before `pair --rotate`, does this once; "
                            "anything else is someone guessing.", "key")
                return self._json({"error": "this browser isn't paired, or its session ended"}, HTTPStatus.UNAUTHORIZED)
            if path == "/api/ping":
                info = owner.session_info(given) or {}
                return self._json({"ok": True, "expires_in": info.get("expires_in"), "password_set": owner.has_password(),
                                   "totp": owner.totp_enabled(), "fresh": owner.fresh_factor(given)})

            def step_up_needed():  # security changes and root shells want a code from the app within STEP_UP_S
                if owner.fresh_factor(given):
                    return None
                self._json({"error": "second-factor code needed", "step_up": True}, HTTPStatus.FORBIDDEN)
                return True  # answered: the caller stops here (_json returns nothing, so None would let the change run too)

            if path == "/api/gate/decide":
                return self._gate_decide(body, step_up_needed)
            if path.startswith("/api/sso/"):
                if sso is None:
                    return self._json({"error": "sign-in isn't available here"}, HTTPStatus.NOT_FOUND)
                if path == "/api/sso/info":
                    return self._json({"providers": sso.status()})
                if (r := step_up_needed()) is not None:  # linking, configuring and unlinking are security changes
                    return r
                try:
                    if path == "/api/sso/start":
                        return self._json(sso.start(str(body.get("provider") or ""), "link"))
                    if path == "/api/sso/configure":
                        sso.configure(str(body.get("provider") or ""), body.get("client_id"), body.get("client_secret"))
                    elif path == "/api/sso/unlink":
                        sso.unlink(str(body.get("provider") or ""))
                except SsoError as e:
                    return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                return self._json({"providers": sso.status()})
            if path.startswith("/api/team/"):
                from .team import NameTaken, TeamError
                if team is None:
                    return self._json({"error": "the team view isn't available here"}, HTTPStatus.NOT_FOUND)
                if path in ("/api/team/setup", "/api/team/off") and (r := step_up_needed()) is not None:
                    return r
                try:
                    if path == "/api/team/setup":
                        return self._json(team.setup(body.get("path"), body.get("passphrase"), body.get("name"),
                                                     hide_project=body.get("hide_project") is True,
                                                     new_team=body.get("new_team") is True))
                    if path == "/api/team/off":
                        team.leave()
                        return self._json(team.status())
                    if not team.configured:
                        raise TeamError("the team view isn't set up here")
                    if path == "/api/team/hide":
                        return self._json(team.set_hide(body.get("on") is True))
                    if path == "/api/team/help":
                        team.help(str(body.get("member") or ""), str(body.get("stop") or ""), body.get("on") is True)
                    else:
                        team.know(str(body.get("stop") or ""), body.get("on") is True)
                    return self._json({"ok": True})
                except NameTaken as e:
                    return self._json({"error": str(e)}, HTTPStatus.CONFLICT)
                except TeamError as e:
                    return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            if path.startswith("/api/sync/"):
                if syncer is None:
                    return self._json({"error": "sync isn't available here"}, HTTPStatus.NOT_FOUND)
                if path in ("/api/sync/setup", "/api/sync/off") and (r := step_up_needed()) is not None:
                    return r
                try:
                    if path == "/api/sync/setup":
                        st = syncer.setup(str(body.get("kind") or ""), body.get("passphrase"), body.get("device"),
                                          path=body.get("path"), token=body.get("token"), gist_id=body.get("gist_id"))
                    elif path == "/api/sync/now":
                        st = syncer.sync_now()
                    else:
                        syncer.disconnect()
                        st = syncer.status()
                except SyncError as e:
                    return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                return self._json(st)
            def already_on():  # another tab may have switched it on since this one was drawn
                refused("medium", "Setting up two-factor was refused: it is already on",
                        "A paired browser tried to set up an authenticator app. Nothing changed: replacing the one in use takes turning it off first.",
                        "totp-already-on")
                self._json({"error": "two-factor is already on, and nothing changed. To use another app, turn it off first: in Settings > Pairing with "
                                     f"a code from the app or a recovery code, or with `{me()} 2fa off` in a terminal on this computer",
                            "totp": True}, HTTPStatus.CONFLICT)

            if path == "/api/2fa/begin":
                if owner.totp_enabled():
                    return already_on()
                import getpass
                import socket as _socket
                return self._json(owner.totp_begin(f"{getpass.getuser()}@{_socket.gethostname()}"))
            if path == "/api/2fa/confirm":
                codes = owner.totp_confirm(body.get("code"))
                if codes is None and owner.totp_enabled():
                    return already_on()
                if codes is None:
                    refused("medium", "A wrong second-factor code was entered", "While setting up the authenticator app.", "totp")
                    return self._json({"error": "that code didn't match; try the next one the app shows", "wait": owner.password_lock_s()},
                                      HTTPStatus.FORBIDDEN)
                owner.mark_fresh(given)
                if alerts:
                    alerts.alerter.raise_("medium", "security", "Two-factor authentication switched on",
                                          "Pairing with the password now also needs a code from the authenticator app.",
                                          fingerprint="totp-on", expected=True, data={"actor": YOU})
                return self._json({"recovery": codes})
            if path == "/api/2fa/disable":
                if not owner.totp_enabled():  # switched off elsewhere since this tab was drawn
                    return self._json({"totp": False})
                if not owner.totp_verify(body.get("code")):
                    refused("medium", "A wrong second-factor code was entered", "While switching two-factor authentication off.", "totp")
                    return self._json({"error": "wrong code" + two_factor_hint(), "wait": owner.password_lock_s()}, HTTPStatus.FORBIDDEN)
                owner.totp_disable()
                if alerts:
                    alerts.alerter.raise_("medium", "security", "Two-factor authentication switched off",
                                          "Pairing with the password alone works again.", fingerprint="totp-off", expected=True, data={"actor": YOU})
                return self._json({"totp": False})
            if path == "/api/2fa/verify":
                if not owner.step_up(given, body.get("code")):
                    refused("medium", "A wrong second-factor code was entered", f"{path}", "totp")
                    return self._json({"error": "wrong code" + two_factor_hint(), "wait": owner.password_lock_s()}, HTTPStatus.FORBIDDEN)
                return self._json({"fresh": True})
            if path == "/api/logout":
                owner.end_session(given)
                return self._json({"ok": True})
            if path == "/api/password":
                if (r := step_up_needed()) is not None:
                    return r
                if owner.has_password() and not owner.check_password(body.get("current")):
                    refused("medium", "A wrong password was entered", "Changing the password needs the current one.", "password")
                    return self._json({"error": "the current password is wrong"}, HTTPStatus.FORBIDDEN)
                try:
                    owner.set_password(body.get("new") or None)
                except ValueError as e:
                    return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                return self._json({"password_set": owner.has_password()})
            if path == "/api/settings":
                if settings is None:
                    return self._json({"error": "settings are off"}, HTTPStatus.NOT_FOUND)
                change = body.get("change") if isinstance(body.get("change"), dict) else {}
                feats = change.get("features") if isinstance(change.get("features"), dict) else {}
                root_change = feats.get("terminal_root")
                if root_change is not None:  # a privilege change: the guard rails live here, not in the schema
                    if (r := step_up_needed()) is not None:
                        return r
                    if root_change is True and not owner.has_password():
                        return self._json({"error": "set a pairing password first (Settings > Pairing): "
                                                    "a root-capable shell deserves more than a one-time link"},
                                          HTTPStatus.BAD_REQUEST)
                    if root_change is True:
                        from .terminal import sudo_passwordless
                        if sudo_passwordless():
                            return self._json({"error": "sudo works without a password on this computer, so root in the browser "
                                                        "would need no password at all; refused until sudo asks for one"},
                                              HTTPStatus.BAD_REQUEST)
                try:
                    # What is watched for, how long a browser stays paired and whether there is a shell: a fresh code too.
                    reset = body.get("reset") is True
                    with settings.lock:  # looked at and saved in one go: a change between the two would be undone without a code
                        refuse = (settings.would_change(None if reset else change, SECURITY_CHOICES)
                                  and not owner.fresh_factor(given))
                        if not refuse:
                            data, again = (settings.reset(), True) if reset else settings.update(change)
                    if refuse:
                        return self._json({"error": "second-factor code needed", "step_up": True}, HTTPStatus.FORBIDDEN)  # sent outside the lock
                except SettingsError as e:
                    return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                except OSError:
                    return self._json({"error": "couldn't save settings"}, HTTPStatus.INTERNAL_SERVER_ERROR)
                if root_change is not None and alerts:
                    alerts.alerter.raise_("medium", "security",
                                          "Root allowed in the Terminal tab" if root_change else "Root no longer allowed in the Terminal tab",
                                          "The shell in the browser may use sudo (with your password); Lunete itself stays sandboxed."
                                          if root_change else "The shell in the browser can't elevate any more.",
                                          fingerprint="root-toggle", expected=True, data={"actor": YOU})
                return self._json({"settings": data, "restart": again})
            if path == "/api/alerts/ack":
                if alerts is None:
                    return self._json({"error": "alerts are off"}, HTTPStatus.NOT_FOUND)
                ids = body.get("ids")
                if not isinstance(ids, list):
                    return self._json({"error": "ids must be a list"}, HTTPStatus.BAD_REQUEST)
                try:
                    return self._json({"acks": alerts.acks.add(ids)})
                except OSError:
                    return self._json({"error": "couldn't save"}, HTTPStatus.INTERNAL_SERVER_ERROR)
            if path == "/api/nodes/switch":
                return self._nodes_switch(body, step_up_needed)
            if path == "/api/autostart":  # owner-only: it includes recent log lines
                return self._json(autostart_status())
            if path == "/api/restart":
                if restart is None:
                    return self._json({"error": "restart isn't available here"}, HTTPStatus.NOT_FOUND)
                self._json({"restarting": True}, HTTPStatus.ACCEPTED)
                threading.Timer(0.3, restart).start()  # after this answer is sent

        def do_PUT(self):
            self._json({"error": "read-only"}, HTTPStatus.METHOD_NOT_ALLOWED)

        do_DELETE = do_PATCH = do_PUT

    return Handler


CLIENT_GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


class Server(ThreadingHTTPServer):
    """A browser that closes a tab or reloads mid-response is normal, not an error: say nothing.
    Anything else still prints its traceback, so real bugs stay visible in the log."""

    def server_bind(self):
        # Python's own also asks for this computer's network name (socket.getfqdn), which can wait on the network: over
        # 30 seconds on GitHub's Macs. Nothing here needs the name.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], CLIENT_GONE):
            return
        super().handle_error(request, client_address)


def serve(hub: Hub, sessions: Path, port: int, terminal: Terminal | None = None,
          owner: Owner | None = None, settings: Settings | None = None, restart=None,
          alerts: AlertsContext | None = None, usage: UsageContext | None = None, syncer=None, sso=None,
          nodes: Nodes | None = None, changes: Path | None = None, gate: Gate | None = None, team=None, board=None) -> Server:
    if owner is not None and settings is not None:
        owner.ttl_provider = lambda: settings.data["security"]["session_minutes"] * 60
    httpd = Server(("127.0.0.1", port),
                   make_handler(hub, sessions, port, terminal, owner, settings, restart, alerts, usage, syncer,
                                sso, nodes, changes, gate, team, board))
    httpd.daemon_threads = True
    return httpd
