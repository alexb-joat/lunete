# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Nodes: the other programs connected to Lunete, their services, and what travels between them.

The page draws what this module says, nothing else. A *registry* lists the nodes Lunete knows
(this one, Trioditis, Ninshubur, Euboulia, Ollama, plus the outside boxes: the public web, Claude
Code, cloud models). Each has services (systemd user units, or a port) and the links it takes part
in; every link records where in code or config it was found (`found_in`).

Honesty rules, kept here rather than in the page:

- A node appears only when it is *detected*: one of its units exists, or one of its ports answers an
  HTTP request with data. A bare TCP connect is not evidence (a firewall can complete the handshake
  and say nothing). This node always appears. A link appears only when both its ends do.
- Services are read with `systemctl [--user] show` (read only), never guessed. Off Linux, or with
  no user systemd, the services part says so and has no switches; nodes still appear by their ports.
- A switch runs `systemctl --user start|stop <unit>` with the unit taken from the registry by node
  and service id, never from the request; it needs a preview first, and the result is read back.
- A number that can't be read is not shown.

Everything outside the machine is injected (`systemctl`, `http_get`, the clock), so the tests run
without systemd, a network or real services.
"""

from __future__ import annotations

import http.client
import json
import math
import platform
import re
import secrets
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .autostart import MOVE as LUNETE_MOVE
from .autostart import OLD_UNIT as LUNETE_OLD_UNIT
from .autostart import UNIT as LUNETE_UNIT
from .programs import which

PROBE_TIMEOUT_S = 1.0  # one request to a local port; a slow answer counts as no answer
CACHE_S = 5.0  # how long a read of the machine is reused
PREVIEW_S = 120.0  # how long a switch preview can be confirmed
MAX_BODY = 64 * 1024
DEFAULT_NINSHUBUR_URL = "http://127.0.0.1:8790/"
SHOW_PROPS = ("LoadState,ActiveState,SubState,UnitFileState,Result,NextElapseUSecRealtime,LastTriggerUSec,"
              "MemoryCurrent,CPUUsageNSec,NRestarts,ActiveEnterTimestamp,Triggers")
MAX_NUMBERS = 8  # a tool's own figures in its /healthz `numbers`: at most this many are read

ON, STOPPED, ATTENTION, UNKNOWN = "on", "stopped", "attention", "unknown"


class NodeError(Exception):
    """A request the nodes page can't honour; `status` is the HTTP status to answer with."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Service:
    id: str
    label: str
    unit: str | None = None  # systemd unit name; None for a port-only service
    system: bool = False  # a system unit (needs sudo to change): read, never switched
    port: int | None = None
    path: str = "/"  # the read-only HTTP path that returns data on that port
    note: str = ""  # one plain line under the service
    locked: str = ""  # why it has no working switch ("" = switchable)
    stop_effect: str = ""  # what turning it off does, for the preview
    start_effect: str = ""


@dataclass(frozen=True)
class Node:
    id: str
    name: str
    role: str
    services: tuple[Service, ...] = ()
    outside: bool = False  # outside this machine: drawn dashed, shown with the node it hangs off
    anchor: str | None = None  # for outside boxes: the node whose presence shows it
    note: str = ""
    page: str | None = None  # an `Open ›` target inside Lunete ("ninshubur")
    always: bool = False  # this node: it is the page being read


@dataclass(frozen=True)
class Link:
    id: str
    src: str
    dst: str
    label: str
    detail: str
    style: str  # "auto" (arrow), "hand" (dashed arrow: when you ask), "both" (calls both ways)
    found_in: str  # repo and file, no absolute path


def lunete_services(port: int) -> tuple[Service, ...]:
    return (
        Service("lunete-unit", LUNETE_UNIT, unit=LUNETE_UNIT,
                locked="off closes this page", note="starts Lunete at login"),
        # Lunete 0.5's name for the same login item: shown only while it is still installed.
        Service("lunete-unit-old", LUNETE_OLD_UNIT, unit=LUNETE_OLD_UNIT, locked="off closes this page",
                note=f"starts Lunete at login, under its 0.5 name; {LUNETE_MOVE} moves it"),
        Service("lunete-page", f"127.0.0.1:{port}", port=port, path="/api/sessions", note="this page"),
    )


REGISTRY_NODES: tuple[Node, ...] = (
    Node("ninshubur", "Ninshubur", "crawler", page="ninshubur", services=(
        Service("ninshubur-service", "ninshubur.service", unit="ninshubur.service", note="policy-first crawler",
                stop_effect="The crawler stops fetching; sources go stale until it is back.",
                start_effect="The crawler starts fetching again."),
        Service("ninshubur-explorer", "ninshubur-explorer.timer", unit="ninshubur-explorer.timer", note="explorer, on a timer",
                stop_effect="The explorer stops its scheduled runs.",
                start_effect="The explorer's schedule starts again."),
        Service("ninshubur-page", "its page", port=8790, path="/healthz", note="`ninshubur serve`"),
    )),
    Node("euboulia", "Euboulia", "model suggestions", services=(
        Service("euboulia-catalog", "euboulia-catalog.timer", unit="euboulia-catalog.timer", note="daily catalog check",
                stop_effect="The daily catalog check doesn't run; the prices file goes stale.",
                start_effect="The daily catalog check runs on its schedule again."),
        Service("euboulia-extension", "browser extension", note="in your browser, not visible from here", locked="not visible from here"),
    )),
    Node("trioditis", "Trioditis", "LLM router", services=(
        Service("trioditis-service", "trioditis.service", unit="trioditis.service", port=8787, path="/health",
                note="router and gate",
                stop_effect="Chats that route through :8787 fail until it is back.",
                start_effect="Chats that route through :8787 work again."),
        Service("trioditis-refit", "trioditis-refit.timer", unit="trioditis-refit.timer", note="nightly fit",
                stop_effect="The nightly fit doesn't run; routing keeps using the last fit.",
                start_effect="The nightly fit runs on its schedule again."),
    )),
    Node("ollama", "Ollama", "local models", services=(
        Service("ollama-service", "ollama.service", unit="ollama.service", system=True, port=11434, path="/api/tags",
                locked="system service, needs sudo", note="local models"),
    )),
    Node("web", "Public web", "", outside=True, anchor="ninshubur", note="sources Ninshubur reads"),
    Node("claude-code", "Claude Code", "", outside=True, anchor="trioditis", note="chats via the gate"),
    Node("cloud", "Cloud models", "", outside=True, anchor="trioditis", note="routed calls"),
)

# Each link is drawn only when it is found in code or config of the repos named in `found_in`.
LINKS: tuple[Link, ...] = (
    Link("web-ninshubur", "web", "ninshubur", "sources in", "Ninshubur fetches the provider documentation pages you list as sources.",
         "auto", "ninshubur: config.example.yaml (sources), ninshubur/adapters/provider_docs.py"),
    Link("ninshubur-euboulia", "ninshubur", "euboulia", "provider-docs export",
         "Before Euboulia's daily catalog check, Ninshubur writes an export that the check compares against. A failed export is ignored.",
         "auto", "euboulia: deploy/linux/install.sh, scripts/refresh-catalog.mjs; ninshubur: ninshubur/export_facts.py"),
    Link("euboulia-trioditis", "euboulia", "trioditis", "prices file",
         "Trioditis reads Euboulia's model facts file by path when it refits; it is a file read, not a call.",
         "auto", "trioditis: config.example.yaml (facts), trioditis/refit.py, trioditis/pricefacts.py"),
    Link("trioditis-lunete", "trioditis", "lunete", "decisions, usage, security",
         "Lunete reads Trioditis's decisions, security and usage files from its data folder.",
         "auto", "lunete: lunete/sources.py (TrioditisWatcher), lunete/alerts.py, lunete/usage.py"),
    Link("ninshubur-trioditis", "ninshubur", "trioditis", "qualify calls",
         "When you run `ninshubur qualify`, Ninshubur can send its test calls through Trioditis (off unless configured).",
         "hand", "ninshubur: config.example.yaml (router), ninshubur/__main__.py (qualify)"),
    Link("ninshubur-ollama", "ninshubur", "ollama", "local model calls",
         "`ninshubur qualify` can ask a local model: a prompt goes out and the answer comes back.",
         "both", "ninshubur: ninshubur/config.py (local), ninshubur/llm.py"),
    Link("trioditis-ollama", "trioditis", "ollama", "local model calls",
         "Trioditis sends requests the router keeps local to Ollama and reads the answer back.",
         "both", "trioditis: config.example.yaml, trioditis/router.py, trioditis/hardware.py"),
    Link("claude-code-trioditis", "claude-code", "trioditis", "chats via the gate",
         "Claude Code talks to Trioditis wherever `ANTHROPIC_BASE_URL` points at it: `claude-t` sets it for one session; "
         "an `env` entry in `~/.claude/settings.json` or VS Code's `claudeCode.environmentVariables` sets it for every "
         "session that reads it.",
         "auto", "trioditis: scripts/claude-t, docs/claude-code.md, trioditis/gate.py"),
    Link("trioditis-cloud", "trioditis", "cloud", "routed calls",
         "Trioditis forwards calls it routes away from local models to the cloud providers in its config.",
         "auto", "trioditis: config.example.yaml (providers), trioditis/app.py, trioditis/gate.py"),
)


def lunete_node(port: int) -> Node:
    return Node("lunete", "Lunete", "this page", services=lunete_services(port), always=True)


# ----------------------------------------------------------------------------- readers (real ones)

def real_systemctl(args: list[str]) -> tuple[int, str]:
    """Run systemctl with these arguments; (return code, stdout). (127, "") when there is no systemctl."""
    exe = which("systemctl")
    if exe is None:
        return 127, ""
    try:
        r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=10, check=False)  # noqa: S603
    except (OSError, subprocess.SubprocessError):
        return 126, ""
    return r.returncode, r.stdout


def real_http_get(url: str, timeout: float = PROBE_TIMEOUT_S) -> tuple[int, bytes] | None:
    """GET a loopback URL: (status, body up to 64 KB), or None when nothing answers with an HTTP reply.
    The whole reply has `timeout` seconds: a socket's own timeout starts again at every byte, so a page that sends one
    now and then would hold the read, and with it the Dashboard, for as long as it likes."""
    u = urlsplit(url)
    if u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost") or u.port is None:
        return None
    try:
        conn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
        late = threading.Event()
        cut = None
        try:
            conn.connect()
            sock = conn.sock

            def hang_up():
                late.set()
                try:
                    sock.shutdown(socket.SHUT_RDWR)  # wakes the read below
                except OSError:
                    pass  # it ended by itself just now

            cut = threading.Timer(timeout, hang_up)
            cut.daemon = True
            cut.start()
            conn.request("GET", (u.path or "/") + (f"?{u.query}" if u.query else ""),
                         headers={"Accept": "application/json", "User-Agent": "lunete-nodes"})
            r = conn.getresponse()
            body = r.read(MAX_BODY)
            return None if late.is_set() else (r.status, body)
        finally:
            if cut:
                cut.cancel()
            conn.close()
    except (OSError, http.client.HTTPException):
        return None


# ----------------------------------------------------------------------------- reading unit state

_WHEN = re.compile(r"(\d{4})-(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d)")


def parse_when(text: str) -> float | None:
    """systemd's printed time ("Fri 2026-11-27 08:07:02 CET", in this computer's own zone) as epoch seconds."""
    m = _WHEN.search(text or "")
    if not m:
        return None
    y, mo, d, hh, mm, ss = (int(x) for x in m.groups())
    try:
        return time.mktime((y, mo, d, hh, mm, ss, 0, 0, -1))
    except (OverflowError, ValueError):
        return None


def parse_show(text: str) -> dict[str, str]:
    out = {}
    for line in (text or "").splitlines():
        k, sep, v = line.partition("=")
        if sep:
            out[k.strip()] = v.strip()
    return out


def _count(text: str | None) -> int | None:
    """A systemd counter or size; None for "[not set]", empty, or the all-ones value systemd prints for "unknown"."""
    try:
        n = int(text or "")
    except ValueError:
        return None
    return n if 0 <= n < 2**64 - 1 else None


def _finite(value: float) -> bool:
    """Whether a number is an ordinary one: not NaN or Infinity, and (for an int) small enough to be a float."""
    try:
        return math.isfinite(value)
    except OverflowError:  # an int of 400 digits
        return False


def contract_numbers(body: bytes) -> list[dict]:
    """The optional `numbers` in a tool's /healthz reply: [{label, value, unit}], a tool's own figures.
    Each entry is checked alone: a label of 1-40 characters, a finite value of 0 or more (not true/false), a unit of
    at most 12 characters. Bad entries are dropped; anything else in the reply is ignored."""
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):  # not JSON, or nested past what the parser can hold
        return []
    items = data.get("numbers") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    out = []
    for x in items:
        if not isinstance(x, dict):
            continue
        label, value, unit = x.get("label"), x.get("value"), x.get("unit", "")
        if (isinstance(label, str) and 0 < len(label.strip()) <= 40 and isinstance(value, (int, float)) and not isinstance(value, bool)
                and _finite(value) and value >= 0 and isinstance(unit, str) and len(unit) <= 12):
            out.append({"label": label.strip(), "value": value, "unit": unit.strip()})
        if len(out) == MAX_NUMBERS:
            break
    return out


def fmt(value: float) -> str:
    """A figure as people read it: whole numbers with thousands separators, small ones with two significant digits."""
    if isinstance(value, int) or float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.0f}" if abs(value) >= 10 else f"{value:.2g}"


def unit_state(props: dict[str, str]) -> dict | None:
    """What `systemctl show` said as {state, detail, active, result, next, last, memory, cpu_ns, restarts, since},
    or None when the unit doesn't exist."""
    load, active, sub = props.get("LoadState", ""), props.get("ActiveState", ""), props.get("SubState", "")
    filestate, result = props.get("UnitFileState", ""), props.get("Result", "")
    if not active or load == "not-found" or (not filestate and active == "inactive" and load != "loaded"):
        return None
    nxt, last = parse_when(props.get("NextElapseUSecRealtime", "")), parse_when(props.get("LastTriggerUSec", ""))
    if active == "active":
        state, detail = ON, ("waiting for its next run" if sub == "waiting" else "running" if sub == "running" else sub or "active")
    elif active == "failed":
        state, detail = ATTENTION, "failed" + (f" ({result})" if result and result != "success" else "")
    elif active == "activating":
        state, detail = ATTENTION, "restarting after a failure" if sub == "auto-restart" else "starting"
    elif active in ("deactivating", "reloading"):
        state, detail = ATTENTION, "stopping" if active == "deactivating" else "reloading"
    elif result and result != "success":
        state, detail = ATTENTION, f"stopped ({result})"
    else:
        state = STOPPED
        detail = {"enabled": "stopped · starts at login", "disabled": "stopped · not started at login"}.get(filestate, "stopped")
    return {"state": state, "detail": detail, "active": active, "result": result, "next": nxt if state == ON else None, "last": last,
            "memory": _count(props.get("MemoryCurrent")), "cpu_ns": _count(props.get("CPUUsageNSec")),
            "restarts": _count(props.get("NRestarts")), "since": parse_when(props.get("ActiveEnterTimestamp", ""))}


def rollup(states: list[str]) -> str:
    """A node's one mark from its services' states: a problem beats on, on beats stopped."""
    if ATTENTION in states:
        return ATTENTION
    if ON in states:
        return ON
    if STOPPED in states:
        return STOPPED
    return UNKNOWN


def clean_url(value: str | None) -> str | None:
    """A Ninshubur page address Lunete will read and frame: http, this computer only, a port, no credentials."""
    if value is None or value == "":
        return None
    try:
        u = urlsplit(value)
        port = u.port
    except ValueError:
        return None
    if (u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost") or port is None or not 0 < port < 65536
            or u.username or u.password or u.query or u.fragment or len(value) > 200):
        return None
    return f"http://{u.hostname}:{port}{u.path or '/'}"


def origin_of(url: str) -> str:
    u = urlsplit(url)
    return f"{u.scheme}://{u.hostname}:{u.port}"


# ----------------------------------------------------------------------------- the nodes service

@dataclass
class Preview:
    token: str
    node: str
    service: str
    action: str
    at: float


@dataclass
class _Read:
    systemd: str  # "ok" | "no-user-systemd" | "not-linux"
    units: dict[str, dict | None] = field(default_factory=dict)  # unit -> unit_state() or None (absent)
    ports: dict[int, bool] = field(default_factory=dict)
    numbers: dict[int, list[dict]] = field(default_factory=dict)  # port -> contract_numbers() of its reply
    ninshubur_state: dict | None = None
    at: float = 0.0
    number: int = 0  # readings are numbered as they start


class Nodes:
    """Reads the machine for the nodes page and runs its switches."""

    def __init__(self, port: int, ninshubur_url: Callable[[], str | None] = lambda: None, *,
                 systemctl: Callable[[list[str]], tuple[int, str]] = real_systemctl,
                 http_get: Callable[..., tuple[int, bytes] | None] = real_http_get,
                 clock: Callable[[], float] = time.time, system: str | None = None, ttl: float = CACHE_S,
                 log: Callable[[str, str, str], None] | None = None):
        self.port = port
        self._ninshubur_url = ninshubur_url
        self._systemctl, self._http_get, self._clock = systemctl, http_get, clock
        self._system = system if system is not None else platform.system()
        self._ttl = ttl
        self.log = log
        self._lock = threading.Lock()
        self._cache: _Read | None = None
        self._busy = False
        self._started = 0
        self._previews: dict[str, Preview] = {}
        self.me = lunete_node(port)
        self.nodes: tuple[Node, ...] = (self.me, *REGISTRY_NODES)

    # -- addresses

    def ninshubur_url(self) -> str:
        return clean_url(self._ninshubur_url()) or DEFAULT_NINSHUBUR_URL

    # -- reading

    def _read(self) -> _Read:
        read = _Read(systemd="not-linux" if self._system != "Linux" else "ok", at=self._clock())
        if read.systemd == "ok":
            rc, out = self._systemctl(["--user", "show", "-p", "Version"])
            if rc != 0 or "Version=" not in out:
                read.systemd = "no-user-systemd"
        units = [s for n in self.nodes for s in n.services if s.unit]
        probes = self._probe_targets()
        with ThreadPoolExecutor(max_workers=8) as pool:
            unit_f = {s.unit: pool.submit(self._show, s) for s in units} if read.systemd == "ok" else {}
            port_f = {p: pool.submit(self._answers, url) for p, url in probes.items()}
            ns_f = pool.submit(self._ninshubur_numbers)
            for u, f in unit_f.items():
                read.units[u] = f.result()
            for p, f in port_f.items():
                read.ports[p], read.numbers[p] = f.result()
            read.ninshubur_state = ns_f.result() if read.ports.get(self._ninshubur_port()) else None
        return read

    def _ninshubur_port(self) -> int:
        return urlsplit(self.ninshubur_url()).port or 8790

    def _probe_targets(self) -> dict[int, str]:
        out = {}
        for node in self.nodes:
            for s in node.services:
                if s.port is None or s.id == "lunete-page":
                    continue
                if s.id == "ninshubur-page":
                    out[self._ninshubur_port()] = origin_of(self.ninshubur_url()) + "/healthz"
                else:
                    out[s.port] = f"http://127.0.0.1:{s.port}{s.path}"
        return out

    def _show(self, s: Service) -> dict | None:
        show = ["show"] if s.system else ["--user", "show"]
        rc, out = self._systemctl(show + [s.unit, "-p", SHOW_PROPS])
        if rc != 0:
            return None
        props = parse_show(out)
        u = unit_state(props)
        ran = props.get("Triggers", "").split()
        if u and u["state"] == ON and s.unit.endswith(".timer") and ran:
            # A timer waits happily while the service it starts has failed: read that service too, or the row says ok
            rc, out = self._systemctl(show + [ran[0], "-p", "ActiveState,Result"])
            last = parse_show(out) if rc == 0 else {}
            if last.get("ActiveState") == "failed":
                why = last.get("Result") or "failed"
                u = {**u, "state": ATTENTION, "detail": f"last run failed ({why}) · {u['detail']}"}
        return u

    def _answers(self, url: str) -> tuple[bool, list[dict]]:
        """(whether an HTTP request returned data, the reply's own `numbers`): a bare connect proves nothing."""
        got = self._http_get(url, PROBE_TIMEOUT_S)
        up = bool(got and 200 <= got[0] < 300 and got[1].strip())
        return up, contract_numbers(got[1]) if up else []

    def _ninshubur_numbers(self) -> dict | None:
        got = self._http_get(origin_of(self.ninshubur_url()) + "/api/state", PROBE_TIMEOUT_S)
        if not got or not 200 <= got[0] < 300:
            return None
        try:
            data = json.loads(got[1])
        except (ValueError, RecursionError):
            return None
        if not isinstance(data, dict):
            return None
        # Only these three values are read, from where `ninshubur serve` puts them: totals.suggestions.new, and budgets.bytes
        # (what the last 24 hours fetched, and the daily cap). Anything that is missing or isn't a plain count is left out.
        def count(*path):
            at = data
            for key in path:
                at = at.get(key) if isinstance(at, dict) else None
            return at if isinstance(at, (int, float)) and not isinstance(at, bool) and _finite(at) and at >= 0 else None
        found = {"new_suggestions": count("totals", "suggestions", "new"), "bytes_24h": count("budgets", "bytes", "used"),
                 "bytes_cap": count("budgets", "bytes", "cap")}
        return {k: v for k, v in found.items() if v is not None}

    def _latest(self, force: bool) -> tuple[_Read, bool]:
        """(a read of the machine, whether it is older than the cache time). The first read waits;
        after that a stale one is returned at once while a fresh one is taken in the background."""
        now = self._clock()
        with self._lock:
            cached = self._cache
            if cached and not force and now - cached.at < self._ttl:
                return cached, False
            if cached and not force:
                if not self._busy:
                    self._busy = True
                    threading.Thread(target=self._refresh, daemon=True).start()
                return cached, True
        return self._read_and_keep(), False

    def _read_and_keep(self) -> _Read:
        """Take a reading and return the newest one there is: one that began earlier and ends later
        (it may have seen a service as it was before a switch) never replaces a newer one."""
        with self._lock:
            self._started += 1
            number = self._started
        read = self._read()
        read.number = number
        with self._lock:
            if self._cache is None or number > self._cache.number:
                self._cache = read
            return self._cache

    def _refresh(self) -> None:
        try:
            self._read_and_keep()
        finally:
            with self._lock:
                self._busy = False

    # -- the state the page draws

    def state(self, force: bool = False) -> dict:
        read, stale = self._latest(force)
        present: dict[str, dict] = {}
        for node in self.nodes:
            if node.outside:
                continue
            services = [self._service(node, s, read) for s in node.services]
            seen = [x for x in services if x["present"]]
            if not (node.always or seen):
                continue
            shown = [x for x in services if x["present"] or x["kind"] == "port" or x["kind"] == "manual"]
            if node.id == "euboulia" and not any(x["kind"] == "unit" and x["present"] for x in shown):
                shown = [x for x in shown if x["kind"] != "manual"]
            for x in shown:
                x.pop("present", None)
            counted = [x["state"] for x in shown if x["kind"] != "manual"]
            numbers = self._numbers(node, read)
            present[node.id] = {"id": node.id, "name": node.name, "role": node.role, "outside": False,
                                "page": node.page, "state": rollup(counted), "services": shown,
                                "numbers": numbers, "note": node.note}
        nodes = list(present.values())
        for node in self.nodes:
            if node.outside and node.anchor in present:
                nodes.append({"id": node.id, "name": node.name, "role": node.role, "outside": True, "page": None,
                              "state": UNKNOWN, "services": [], "numbers": [], "note": node.note})
        ids = {n["id"] for n in nodes}
        links = [{"id": k.id, "from": k.src, "to": k.dst, "label": k.label, "detail": k.detail, "style": k.style,
                  "found_in": k.found_in} for k in LINKS if k.src in ids and k.dst in ids]
        url = self.ninshubur_url()
        up = bool(read.ports.get(self._ninshubur_port()))
        return {"read_at": read.at, "stale": stale, "systemd": read.systemd,
                "systemd_note": {"ok": "", "no-user-systemd": "can't see services on this system (no user systemd to ask)",
                                 "not-linux": "can't see services on this system (this part reads systemd, which is Linux)"}[read.systemd],
                "nodes": nodes, "links": links,
                "ninshubur": {"url": url, "origin": origin_of(url), "up": up}}

    def _service(self, node: Node, s: Service, read: _Read) -> dict:
        kind = "unit" if s.unit else "port" if s.port else "manual"
        port_up = bool(s.port and (s.id == "lunete-page" or read.ports.get(self._ninshubur_port() if s.id == "ninshubur-page" else s.port)))
        u = read.units.get(s.unit) if s.unit else None
        present = bool(u) or port_up or (node.always and s.id == "lunete-page")
        if kind == "manual":
            state, detail, nxt, last = UNKNOWN, s.note, None, None
        elif u:
            state, detail, nxt, last = u["state"], u["detail"], u["next"], u["last"]
            if s.port and not port_up and state == ON:
                state, detail = ATTENTION, f"running, but :{s.port} doesn't answer"
        elif s.unit and read.systemd != "ok" and not port_up and not s.port:
            state, detail, nxt, last = UNKNOWN, "can't see", None, None
        elif port_up:
            state, detail, nxt, last = ON, "answering", None, None
        elif s.port:
            state, detail, nxt, last = STOPPED, "not answering", None, None
        else:
            state, detail, nxt, last = UNKNOWN, "can't see", None, None
        if kind == "port" and s.id == "lunete-page":
            state, detail = ON, "serving this page"
        locked = s.locked
        if not locked and (not s.unit):
            locked = "no switch for this one"
        if not locked and read.systemd != "ok":
            locked = "can't see or change services on this system"
        return {"id": s.id, "label": s.label, "unit": s.unit, "kind": kind, "present": present, "state": state, "detail": detail,
                "note": s.note, "next": nxt, "last": last, "locked": locked, "switch": not locked,
                **{k: (u or {}).get(k) for k in ("memory", "cpu_ns", "restarts", "since")}}

    def _numbers(self, node: Node, read: _Read) -> list[dict]:
        """A node's figures, `value` as text for the page and `n` as the number: first what its own pages say in
        the /healthz `numbers`, else (Ninshubur before that contract) the counts read from its /api/state."""
        own = []
        for s in node.services:
            if s.port is not None and s.id != "lunete-page":
                own += read.numbers.get(self._ninshubur_port() if s.id == "ninshubur-page" else s.port, [])
        if own:
            return [{"label": x["label"], "value": fmt(x["value"]) + (f" {x['unit']}" if x["unit"] else ""),
                     "n": x["value"], "unit": x["unit"]} for x in own[:MAX_NUMBERS]]
        if node.id != "ninshubur" or not read.ninshubur_state:
            return []
        s, out = read.ninshubur_state, []
        if "new_suggestions" in s:
            out.append({"label": "new suggestions", "value": f"{int(s['new_suggestions'])}", "n": s["new_suggestions"], "unit": ""})
        if "bytes_24h" in s:
            used = f"{s['bytes_24h'] / 1_000_000:.1f}"
            out.append({"label": "fetched in the last 24 hours", "value": f"{used} of {s['bytes_cap'] / 1_000_000:g} MB" if "bytes_cap" in s else f"{used} MB",
                        "n": round(s["bytes_24h"] / 1_000_000, 1), "unit": "MB"})
        return out

    # -- switches

    def _find(self, node_id: str, service_id: str) -> tuple[Node, Service]:
        for node in self.nodes:
            if node.id == node_id:
                for s in node.services:
                    if s.id == service_id:
                        return node, s
        raise NodeError(404, "no such node or service")

    def _check(self, node_id: str, service_id: str, action: str) -> tuple[Node, Service]:
        if action not in ("start", "stop"):
            raise NodeError(400, "action must be start or stop")
        node, s = self._find(node_id, service_id)
        if not s.unit:
            raise NodeError(409, f"{s.label} has no switch")
        if s.locked or s.system:
            raise NodeError(409, f"{s.label} is locked: {s.locked or 'system service, needs sudo'}")
        return node, s

    def preview(self, node_id: str, service_id: str, action: str) -> dict:
        """What a switch would do, and what else it touches; nothing is changed. The token confirms it."""
        node, s = self._check(node_id, service_id, action)
        read, _ = self._latest(False)
        if read.systemd != "ok":
            raise NodeError(409, "can't change services on this system")
        if read.units.get(s.unit) is None:
            raise NodeError(409, f"{s.unit} isn't installed here")
        verb = "Off stops" if action == "stop" else "On starts"
        text = f"{verb} `{s.unit}`." + (f" {s.stop_effect if action == 'stop' else s.start_effect}" if (s.stop_effect or s.start_effect) else "")
        if action == "start":
            text += " It doesn't change whether it starts at login."
        touches = []
        if action == "stop" and node.id != "lunete":
            ids = {n["id"] for n in self.state()["nodes"]}
            main = node.services[0] is s
            if main:
                for k in LINKS:
                    if node.id in (k.src, k.dst) and k.src in ids and k.dst in ids:
                        other = k.dst if k.src == node.id else k.src
                        touches.append(f"{k.label} ({_name(self.nodes, k.src)} → {_name(self.nodes, k.dst)}) goes quiet" if other else k.label)
        now = self._clock()
        self._previews = {t: p for t, p in self._previews.items() if now - p.at < PREVIEW_S}
        token = secrets.token_urlsafe(16)
        self._previews[token] = Preview(token, node_id, service_id, action, now)
        return {"token": token, "node": node_id, "service": service_id, "action": action, "unit": s.unit, "text": text,
                "touches": touches, "expires_in": int(PREVIEW_S), "keep": "Keep on" if action == "stop" else "Keep off",
                "confirm": "Turn off" if action == "stop" else "Turn on"}

    def switch(self, node_id: str, service_id: str, action: str, token: str) -> dict:
        """Run a previewed switch (once), then read the unit back; the answer is what systemd says now."""
        node, s = self._check(node_id, service_id, action)
        now = self._clock()
        p = self._previews.pop(token, None) if isinstance(token, str) else None
        if p is None or now - p.at >= PREVIEW_S or (p.node, p.service, p.action) != (node_id, service_id, action):
            raise NodeError(409, "show the preview first: it was never made, already used, or has run out")
        rc, out = self._systemctl(["--user", action, s.unit])
        after = self._show(s)
        got, reads = (after["state"], after["detail"]) if after else (UNKNOWN, "unknown")
        ok, title, message = False, "", f"systemctl couldn't {action} {s.unit}; it reads {reads} now."
        if action == "start":
            if rc == 0 and got == ON:
                ok, title, message = True, f"{s.unit} turned on from the Nodes page", f"{s.unit} is on."
        elif after and after["active"] in ("inactive", "failed"):  # it has stopped, whatever systemctl returned and however it ended
            ok, title, message = True, f"{s.unit} turned off from the Nodes page", f"{s.unit} is off."
            if got != STOPPED:
                why = after["result"]
                message = f"{s.unit} stopped, but ended with an error" + (f" ({why})." if why and why != "success" else ".")
        elif after and after["active"] == "deactivating":  # a stop can take longer than the 10 s Lunete waits for systemctl
            ok, title, message = True, f"{s.unit} asked to stop from the Nodes page", f"{s.unit} is stopping."
        if self.log:
            if ok:
                self.log("info", title, f"It now reads {reads}.")
            else:
                self.log("medium", f"{s.unit} didn't {action} from the Nodes page", f"systemctl {action} returned {rc}; the unit now reads {reads}.")
        self.state(force=True)
        return {"ok": ok, "node": node_id, "service": service_id, "action": action, "unit": s.unit,
                "state": got, "detail": after["detail"] if after else "can't see", "message": message}


def _name(nodes: tuple[Node, ...], node_id: str) -> str:
    return next((n.name for n in nodes if n.id == node_id), node_id)
