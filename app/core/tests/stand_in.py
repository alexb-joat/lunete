# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A stand-in for `python -m lunete` in the app's tests: the same commands, record file and Server header, and nothing else.

STAND_IN=refuse, or a folder named "refused", stops at once with Lunete's own message; STAND_IN=mute starts and never answers.
tests/test_app_contract.py checks that the real Lunete keeps what this one imitates.
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

home = Path(os.environ["LUNETE_HOME"])
cmd, *rest = sys.argv[1:]


class Page(BaseHTTPRequestHandler):
    server_version, sys_version = "lunete", ""

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


def stop_with_stdin(httpd):
    while os.read(0, 4096):
        pass
    httpd.shutdown()


if cmd == "pair":
    port = json.loads((home / "server.json").read_text())["port"]
    print(f"Open this once, within 10 minutes, in the browser to pair:\n  http://127.0.0.1:{port}/#pair=stand-in-code-0123456789")
else:
    folder, port = rest[0], int(rest[rest.index("--port") + 1])
    (home / "pid").write_text(str(os.getpid()))
    mode = os.environ.get("STAND_IN")
    if mode == "refuse" or Path(folder).name == "refused":
        sys.exit(f"Pick a project folder (not your whole home folder or drive): {folder}")
    if mode == "mute":
        time.sleep(60)
    (home / "watched").write_text(folder)
    httpd = HTTPServer(("127.0.0.1", port), Page)
    (home / "server.json").write_text(json.dumps({"port": port, "pid": os.getpid(), "folder": folder, "version": "0.8.2"}))
    if "--until-stdin-closes" in rest:
        threading.Thread(target=stop_with_stdin, args=(httpd,), daemon=True).start()
    httpd.serve_forever()
    (home / "ended-well").write_text("")
