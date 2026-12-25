# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A Lunete with fixed Nodes state, for the browser tests and for looking at the Nodes page.

    python -m tests.e2e.fixture_server --home DIR --port N --ninshubur-port M [--ninshubur up|down]

Nothing here touches this machine: `systemctl` is a fake whose units live in memory (every start or stop it is asked for is
appended to DIR/systemctl-changes.log, one command per line), and the ports Lunete would probe answer from a table. The one
real server besides Lunete is a stub Ninshubur on --ninshubur-port: /healthz, /api/state, and a page that allows framing by
Lunete only and draws the `Nodes ›` link back from ?parent=. With `--ninshubur down` the stub is not started, so that port
answers nothing. Settings › This computer reads login items from tests/test_autostart_names.py's fake systemd too, with unit
files under DIR/config; `--autostart old` puts Lunete 0.5's unit there, enabled and running. Prints one JSON line when ready,
then serves until it is terminated.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from lunete.alerts import Acks, Alerter
from lunete.auth import Owner
from lunete.gate import Gate
from lunete.nodes import Nodes, real_http_get
from lunete.server import AlertsContext, Hub, serve
from lunete.settings import Settings
from tests.test_nodes import ACTIVE, FAILED, TIMER, FakeSystem

# the same places `ninshubur serve` puts them in /api/state
STATE = {"totals": {"suggestions": {"new": 177, "held": 2}}, "budgets": {"bytes": {"used": 22_700_000, "cap": 200_000_000}}}


class LoggedSystem(FakeSystem):
    def __init__(self, units, log: Path):
        super().__init__(units)
        self.log = log

    def __call__(self, args):
        out = super().__call__(args)
        if args[-2:-1] in (["start"], ["stop"]):
            with self.log.open("a", encoding="utf-8") as f:
                f.write(" ".join(args) + "\n")
        return out


def stub_ninshubur(port: int, lunete_port: int) -> ThreadingHTTPServer:
    frame_ok = " ".join(f"http://{h}:{lunete_port}" for h in ("127.0.0.1", "localhost"))

    class Stub(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, body: bytes, kind: str):
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy", f"frame-ancestors {frame_ok}")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/healthz":
                return self._send(json.dumps({"ok": True, "name": "ninshubur", "version": "stub"}).encode(), "application/json")
            if url.path == "/api/state":
                return self._send(json.dumps(STATE).encode(), "application/json")
            q = parse_qs(url.query)
            parent = (q.get("parent") or [""])[0]
            theme = "dark" if (q.get("theme") or [""])[0] == "dark" else "light"
            back = parent if parent.startswith(tuple(f"http://{h}:{lunete_port}/" for h in ("127.0.0.1", "localhost"))) else "#"
            colours = ("#111112", "#ececea", "#8ea6ff") if theme == "dark" else ("#ffffff", "#1d1d1b", "#3b5bdb")
            page = (f'<!doctype html><meta charset="utf-8"><title>Ninshubur</title>'
                    f'<body style="margin:0;font:15px system-ui;background:{colours[0]};color:{colours[1]}">'
                    f'<p style="margin:0;padding:12px 16px"><a id="crumb" target="_top" href="{html.escape(back, quote=True)}" '
                    f'style="color:{colours[2]};font-weight:700">Nodes ›</a> <b>Ninshubur</b></p>'
                    f'<h1 style="padding:0 16px">Ninshubur (stub)</h1><p id="theme" style="padding:0 16px">theme: {theme}</p></body>')
            self._send(page.encode(), "text/html; charset=utf-8")

    return ThreadingHTTPServer(("127.0.0.1", port), Stub)


def fake_autostart(home: Path, which: str) -> None:
    """Point lunete.autostart at a fake systemd and unit files under home/config, so status never reads this machine."""
    from lunete import autostart
    from tests.test_autostart_names import FakeSystemd, old_unit_text
    os.environ["XDG_CONFIG_HOME"] = str(home / "config")
    autostart.system = lambda: "linux"
    (home / "autostart").mkdir(exist_ok=True)
    fake = FakeSystemd(home / "autostart", {autostart.OLD_UNIT: {"enabled": True}} if which == "old" else {})
    if which == "old":
        unit = autostart.unit_path(autostart.OLD_UNIT)
        unit.parent.mkdir(parents=True, exist_ok=True)
        unit.write_text(old_unit_text(str(home / "my-app"), 8788))
        fake.start(autostart.OLD_UNIT)
    autostart._run = fake


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--ninshubur-port", type=int, required=True)
    ap.add_argument("--ninshubur", choices=("up", "down"), default="up")
    ap.add_argument("--autostart", choices=("none", "old"), default="none")
    args = ap.parse_args(argv)
    home = Path(args.home)
    home.mkdir(parents=True, exist_ok=True)
    fake_autostart(home, args.autostart)
    (home / "settings.json").write_text(json.dumps({"version": 1, "setup_done": True}))
    ns_url = f"http://127.0.0.1:{args.ninshubur_port}/"
    answers = {"http://127.0.0.1:8787/health": (200, b'{"status": "ok"}'), "http://127.0.0.1:11434/api/tags": (200, b'{"models": []}')}

    def http_get(url, timeout=1.0):  # the stub is the only real server; everything else is a table
        if url.startswith(ns_url.rstrip("/")):
            return real_http_get(url, timeout)
        return answers.get(url)

    system = LoggedSystem({"ninshubur.service": ACTIVE, "ninshubur-explorer.timer": FAILED, "euboulia-catalog.timer": TIMER,
                           "trioditis.service": ACTIVE, "trioditis-refit.timer": TIMER, "lunete.service": ACTIVE,
                           "ollama.service": ACTIVE}, home / "systemctl-changes.log")
    owner = Owner(home)
    settings = Settings(home / "settings.json")
    nodes = Nodes(args.port, lambda: ns_url, systemctl=system, http_get=http_get, system="Linux")
    hub = Hub("fixture", [], None, {})
    alerter = Alerter(hub.publish, settings, home / "alerts.jsonl")
    ctx = AlertsContext(alerter, home / "alerts.jsonl", Acks(home / "acks.json"))
    httpd = serve(hub, home, args.port, None, owner, settings, None, ctx, nodes=nodes,
                  gate=Gate(home, publish=hub.publish, page_away=hub.page_away, page_url=f"http://127.0.0.1:{args.port}/"))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    if args.ninshubur == "up":
        threading.Thread(target=stub_ninshubur(args.ninshubur_port, args.port).serve_forever, daemon=True).start()
    print(json.dumps({"ready": True, "url": f"http://127.0.0.1:{args.port}/", "ninshubur": ns_url}), flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
