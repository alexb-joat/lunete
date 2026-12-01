"""`python3 -m lunete gate check`: the Claude Code PreToolUse hook that asks Lunete before a risky command runs.

Claude Code sends the call as JSON on stdin. This prints Claude Code's answer as JSON on stdout and always exits 0:
a hook that crashes or times out lets the call through, so every failure here becomes `gate.fallback()` instead.
- Not Bash, or no danger rule matches by `risks.classify` (a caution rule runs, and shows in Review after): prints
  nothing and opens no connection (the normal flow runs).
- Danger: asks the running Lunete (port from `server.json`, key from `gate-token`) and waits for a person.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path

from .risks import classify, holds

# Claude Code runs this before every Bash command, so a harmless one must cost almost nothing: the heavier modules
# (`gate`, `http.client`, the data folder lookup in __main__) are imported only on the path that needs them.

CLIENT_MARGIN_S = 30  # the hook waits this much longer than Lunete does, so Lunete's own answer always arrives first
KEY_HEADER = "X-Lunete-Gate"


def configured_wait(home: Path) -> float:
    """The wait Lunete uses (Settings > approvals), read from its settings file; the default when unreadable."""
    try:
        data = json.loads((Path(home) / "settings.json").read_text(encoding="utf-8"))
        return max(1.0, float(data["approvals"]["wait_seconds"]))
    except (OSError, ValueError, KeyError, TypeError):
        from . import gate
        return float(gate.DEFAULT_WAIT_S)


def server_port(home: Path) -> int | None:
    """The port the last started Lunete wrote to server.json (it outlives a stopped server: see answers())."""
    try:
        return int(json.loads((Path(home) / "server.json").read_text(encoding="utf-8"))["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def answers(port: int) -> bool:
    """True if an HTTP server replies on 127.0.0.1:port; a bare TCP connect can lie, a reply can't."""
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", "/api/gate")  # a paired page's list: unpaired it answers 401, which is all this needs
        conn.getresponse().read(1)
        return True
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


class Unanswered(Exception):
    def __init__(self, cause: str):
        super().__init__(cause)
        self.cause = cause


def ask(home: Path, body: dict) -> dict | None:
    """Ask the running Lunete. Returns the hook's JSON, or None when Lunete itself judged the command harmless.
    Raises Unanswered(cause) when nobody could be asked."""
    import http.client

    from . import gate
    port = server_port(home)
    if port is None:
        raise Unanswered("down")
    token = gate.read_token(home)
    if not token:
        raise Unanswered("token")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=configured_wait(home) + CLIENT_MARGIN_S)
    try:
        conn.request("POST", "/api/gate", json.dumps(body), {"Content-Type": "application/json", KEY_HEADER: token})
        resp = conn.getresponse()
        raw = resp.read(65536)
    except TimeoutError:
        raise Unanswered("timeout") from None
    except OSError:  # refused, reset, no route: nothing answered
        raise Unanswered("down") from None
    finally:
        conn.close()
    if resp.status in (401, 403):
        raise Unanswered("token")
    try:
        answer = json.loads(raw)
        kind = answer["decision"]
    except (ValueError, KeyError, TypeError):
        raise Unanswered("error") from None
    if resp.status != 200:
        raise Unanswered("error")
    if kind == "pass":
        return None
    if kind in ("allow", "deny", "ask") and isinstance(answer.get("reason"), str):
        return gate.decision(kind, answer["reason"])
    raise Unanswered("error")


def check(raw: str, home_fn: Callable[[], Path], asker=ask) -> dict | None:
    """The hook's answer for one call as JSON on stdin, or None for 'no opinion'. May raise: run() catches."""
    call = json.loads(raw)
    if not isinstance(call, dict) or call.get("tool_name") != "Bash":
        return None
    tool_input = call.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str) or not holds(classify(command)):
        return None  # harmless, or only a caution rule: no network, no wait
    mode = call.get("permission_mode")
    body = {"session_id": call.get("session_id"), "cwd": call.get("cwd"), "tool_use_id": call.get("tool_use_id"),
            "permission_mode": mode, "command": command}
    try:
        return asker(home_fn(), body)
    except Unanswered as e:
        from . import gate
        return gate.fallback(mode, e.cause)


def run(raw: str, home_fn: Callable[[], Path], asker=ask) -> str:
    """What the hook prints: '' for no opinion, else one line of JSON. Never raises."""
    mode = None
    try:
        try:
            call = json.loads(raw)
            mode = call.get("permission_mode") if isinstance(call, dict) else None
        except ValueError:
            pass
        out = check(raw, home_fn, asker)
        return "" if out is None else json.dumps(out)
    except Exception:  # a crash would let the call through: answer as if nobody could be asked
        from . import gate
        return json.dumps(gate.fallback(mode, "error"))


def main(argv: list[str]) -> int:
    """`gate check` as Claude Code runs it: the call as JSON on stdin, the answer on stdout, exit 0 whatever happens.
    `--home DIR` names Lunete's data folder (written at install when LUNETE_HOME was set, so a Lunete with its own
    folder is still found); without it the usual folder is used."""
    given = None
    if "--home" in argv and argv.index("--home") + 1 < len(argv):
        given = Path(argv[argv.index("--home") + 1]).expanduser()

    def home_fn() -> Path:
        if given is not None:
            return given
        from .__main__ import data_home  # the heavy import, only once a command is risky enough to ask
        return data_home()
    out = run(sys.stdin.read(), home_fn)
    if out:
        print(out)
    return 0
