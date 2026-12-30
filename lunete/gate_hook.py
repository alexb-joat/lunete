# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""`python3 -m lunete gate check`: the Claude Code PreToolUse hook that asks Lunete before a risky command runs.

Claude Code sends the call as JSON on stdin. This prints Claude Code's answer as JSON on stdout and always exits 0:
a hook that crashes or times out lets the call through, so every failure here becomes `gate.fallback()` instead.
- Not a shell tool (SHELLS, or a name like one), or no danger rule matches by `risks.classify` (a caution rule runs and shows in Review after): prints
  nothing and opens no connection (the normal flow runs).
- Danger: asks the running Lunete (port from `server.json`, key from `gate-token`) and waits for a person.
"""

from __future__ import annotations

import json
import math
import re
import signal
import socket
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from .risks import classify, holds

# The shell tools that are documented, by the program that has them (docs/approvals.md, "Other programs"). Their command
# is `tool_input.command`, and it goes through the same rules as Bash.
CLAUDE_SHELLS = ("Bash", "PowerShell", "Monitor")  # Claude Code. Monitor can also watch a WebSocket: no command then
SHELLS = (*CLAUDE_SHELLS, "Shell",  # Grok Build's Agents Window (formerly Cursor)
          "run_terminal_command", "run_terminal_cmd", "bash", "monitor",  # Grok Build's terminal
          "exec")  # Devin CLI
# A name that reads like a shell's. An MCP server's shell is only known by it.
SHELL_WORDS = "[Ss]hell|[Bb]ash|[Tt]erminal|[Ee]xec|[Cc]ommand"
# The hook's matcher in the settings file. One regular expression that Claude Code, Grok Build and Devin CLI all read.
MATCHER = f"^({'|'.join(SHELLS)})$|^mcp__.*({SHELL_WORDS})"
UNREADABLE = ("Lunete couldn't read this command (it arrived cut short or in a form Lunete doesn't know), so nobody "
              "could approve it; run it yourself.")

# Claude Code runs this before every Bash command, so a harmless one must cost almost nothing: the heavier modules
# (`gate`, `http.client`, the data folder lookup in __main__) are imported only on the path that needs them.

# What the hook prints when nothing better can be built, not even the usual fallback (gate.py, or this module's own
# import, is what broke). A deny, because a hook that crashes exits 1 and Claude Code lets the command run
# (docs/design/gate-facts.md rows A and D: a deny blocks, even in bypass mode). The same text sits in __main__.py.
LAST_RESORT = ('{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", '
               '"permissionDecisionReason": "The approval check in Lunete failed, so nobody could approve this; start Lunete or run it yourself."}, '
               '"decision": "block", "reason": "The approval check in Lunete failed, so nobody could approve this; start Lunete or run it yourself."}')

MAX_WAIT_S = 1800  # the longest wait Settings allows
CLIENT_MARGIN_S = 30  # the hook waits this much longer than Lunete does, so Lunete's own answer always arrives first
JUDGE_BUDGET_S = 20  # the longest the rules may take: a hook killed at its timeout lets the command run
KEY_HEADER = "X-Lunete-Gate"  # carries the signature of the request, never the key
REPLY_HEADER = "X-Lunete-Gate-Reply"  # Lunete's signature of its reply: without it the reply is not believed


def configured_wait(home: Path) -> float:
    """The wait Lunete uses (Settings > approvals), read from its settings file; the default when unreadable."""
    from . import gate
    try:
        data = json.loads((Path(home) / "settings.json").read_text(encoding="utf-8"))
        wait = float(data["approvals"]["wait_seconds"])
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return float(gate.DEFAULT_WAIT_S)
    # Settings keeps this between 10 and 1800; the file may have been edited by hand, and NaN, Infinity or a huge number
    # must neither crash `gate install` nor stretch the hook past what Claude Code allows.
    return min(max(1.0, wait), float(MAX_WAIT_S)) if math.isfinite(wait) else float(gate.DEFAULT_WAIT_S)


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


def _cut(held: list, cut: threading.Event) -> None:
    """Hang up the connection in `held` from another thread (a blocked read ends when its socket is shut down). The
    socket is kept here because the connection object lets go of it once a reply has started."""
    cut.set()
    for sock in held:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class Unanswered(Exception):
    def __init__(self, cause: str):
        super().__init__(cause)
        self.cause = cause


def parse_limit(argv: list[str]) -> float | None:
    """`--limit SECONDS` from the command line: the longest this hook may run. None when absent or not a usable number."""
    if "--limit" not in argv or argv.index("--limit") + 1 >= len(argv):
        return None
    try:
        value = float(argv[argv.index("--limit") + 1])
    except ValueError:
        return None
    return value if 0 < value < float("inf") else None


def ask(home: Path, body: dict, limit: float | None = None) -> dict | None:
    """Ask the running Lunete. Returns the hook's JSON, or None when Lunete itself judged the command harmless.
    Raises Unanswered(cause) when nobody could be asked. `limit` is the longest this may wait, whatever Lunete's own
    wait is now: Claude Code kills a hook at its timeout and lets the command run, so the hook ends sooner itself."""
    import http.client

    from . import gate
    port = server_port(home)
    if port is None:
        raise Unanswered("down")
    token = gate.read_token(home)
    if not token:
        raise Unanswered("token")
    wait = configured_wait(home) + CLIENT_MARGIN_S
    total = wait if limit is None else min(wait, limit)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=total)
    payload = json.dumps(body).encode()
    signature = gate.sign_request(token, payload)
    # The socket timeout is per read, so a program that sends one byte now and then would keep the hook for ever, and
    # Claude Code lets the command run when it kills a hook. This cuts the connection at the limit, whatever arrives.
    cut = threading.Event()
    held: list = []
    timer = threading.Timer(total, _cut, (held, cut))
    timer.daemon = True
    timer.start()
    try:
        conn.connect()
        held.append(conn.sock)
        if cut.is_set():
            raise TimeoutError
        conn.request("POST", "/api/gate", payload, {"Content-Type": "application/json", KEY_HEADER: signature})
        resp = conn.getresponse()
        raw = resp.read(65536)
        mac = resp.getheader(REPLY_HEADER)
    except TimeoutError:
        raise Unanswered("timeout") from None
    except (OSError, http.client.HTTPException):  # refused, reset, no route, or not HTTP at all: nothing answered
        raise Unanswered("timeout" if cut.is_set() else "down") from None
    finally:
        timer.cancel()
        conn.close()
    if cut.is_set():  # hung up at the limit, whatever had arrived by then
        raise Unanswered("timeout")
    if resp.status in (401, 403):
        raise Unanswered("token")
    if resp.status != 200 or not gate.verify_reply(token, signature, raw, mac):
        raise Unanswered("error")  # another program on the port, or a broken reply: never believed, whatever it says
    try:
        answer = json.loads(raw)
        kind = answer["decision"]
    except (ValueError, KeyError, TypeError):
        raise Unanswered("error") from None
    if kind == "pass":
        return None
    if kind in ("allow", "deny", "ask") and isinstance(answer.get("reason"), str):
        return gate.decision(kind, answer["reason"])
    raise Unanswered("error")


def _judge(command: str) -> list[tuple[str, str]]:
    """`classify` with a time budget. Running out raises, which run() answers with the fallback (never allow). The
    regex engine lets a signal in between its steps, a thread can't. Without SIGALRM (Windows) there is no budget."""
    if not hasattr(signal, "SIGALRM") or threading.current_thread() is not threading.main_thread():
        return classify(command)

    def late(*_):
        raise TimeoutError("judging the command took too long")

    before = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, JUDGE_BUDGET_S)
    try:
        return classify(command)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def _says(part) -> bool:
    """Whether a field of a call holds anything: not when it is missing, empty, blank, or a list of nothing else."""
    if isinstance(part, str):
        return bool(part.strip())
    return any(map(_says, part)) if isinstance(part, list) else part is not None


def _takes_cmd(tool_input: dict) -> bool:
    """Whether an unknown shell's command is read from `cmd`: `command` is no text or list, or is empty and `cmd`
    is text or a list of text that isn't."""
    command, cmd = tool_input.get("command"), tool_input.get("cmd")
    if not isinstance(command, (str, list)):
        return True
    text = isinstance(cmd, str) or (isinstance(cmd, list) and all(isinstance(c, str) for c in cmd))
    return text and _says(cmd) and not _says(command)


def command_of(name: str, tool_input) -> str | None:
    """The command a shell tool is about to run; None when the input names none."""
    if not isinstance(tool_input, dict):
        return None
    command = tool_input.get("command")
    if name in SHELLS:
        return command if isinstance(command, str) else None
    command = tool_input.get("cmd") if _takes_cmd(tool_input) else command  # an unknown shell: the usual other name
    args = tool_input.get("args")
    args = args if isinstance(args, list) and all(isinstance(a, str) for a in args) else []
    if isinstance(command, list) and command and all(isinstance(c, str) for c in command):
        import shlex
        # Program and arguments, as mcp-shell-server takes them; or, when the first item holds a space, whole command
        # lines. A program path can hold a space too and nothing tells the two apart, so then the list is judged both ways.
        tail = f" {shlex.join(args)}" if args else ""
        if " " in command[0].strip():
            return " ".join(command + args) + "\n" + "\n".join(command) + tail
        return (shlex.join(command) + tail).strip()
    if not isinstance(command, str):
        return None
    if args:
        import shlex
        command = f"{command} {shlex.join(args)}".strip()
    return command


def unread_parts(name: str, tool_input) -> list[str]:
    """Which parts of an unknown shell's call `command_of` passes over: a `command` that is no text or list, a `cmd`
    that differs from the `command` it read, `args` that is no list of text, and any `script`."""
    if name in SHELLS or not isinstance(tool_input, dict):
        return []
    cmd, args, script = tool_input.get("cmd"), tool_input.get("args"), tool_input.get("script")
    command, takes_cmd = tool_input.get("command"), _takes_cmd(tool_input)
    odd, other = takes_cmd and _says(command), not takes_cmd and _says(cmd) and cmd != command
    read = isinstance(args, list) and all(isinstance(a, str) for a in args)
    missed = (("command", odd), ("cmd", other), ("args", args and not read), ("script", script))
    return [part for part, yes in missed if yes]


def asks_claude(call) -> bool:
    """Whether this call can be answered with "ask". Devin CLI has no such answer and Grok Build's Agents Window doesn't
    enforce it, so a command of theirs would just run: they get a yes or a no."""
    name = call.get("tool_name") if isinstance(call, dict) else None
    return isinstance(name, str) and (name in CLAUDE_SHELLS or name.startswith("mcp__"))


def check(raw: str, home_fn: Callable[[], Path], asker=ask, limit: float | None = None) -> dict | None:
    """The hook's answer for one call as JSON on stdin, or None for 'no opinion'. May raise: run() catches."""
    call = json.loads(raw)
    name = call.get("tool_name") if isinstance(call, dict) else None
    if not isinstance(name, str) or not (name in SHELLS or re.search(SHELL_WORDS, name)):
        return None
    tool_input = call.get("tool_input")
    if isinstance(tool_input, str) and tool_input.endswith(" [truncated]"):  # Grok Build sends an input over 128 KB as one cut string
        from . import gate
        return gate.decision("deny", UNREADABLE)
    command, unread = command_of(name, tool_input), unread_parts(name, tool_input)
    shown = "".join(c for c in name[:80] if c.isprintable())
    if command is None:
        if name in SHELLS:
            return None
        return {"systemMessage": f"Lunete didn't check {shown}: it can't read which command this tool runs."}
    if not holds(_judge(command)):  # harmless, or only a caution rule: no network, no wait
        return {"systemMessage": f"Lunete checked only a part of {shown}: it can't read its {' and '.join(unread)}."} if unread else None
    mode = call.get("permission_mode") if asks_claude(call) else None
    body = {"session_id": call.get("session_id"), "cwd": call.get("cwd"), "tool_use_id": call.get("tool_use_id"),
            "permission_mode": mode, "command": command, **({"unread": unread} if unread else {})}
    try:
        return asker(home_fn(), body) if limit is None else asker(home_fn(), body, limit=limit)
    except Unanswered as e:
        from . import gate
        return gate.fallback(mode, e.cause)


def heard(call, out: dict) -> dict:
    """The same answer in the words the calling program acts on. Devin CLI documents only a top-level `decision`:
    "block" (its shell is `exec`); an "ask" that the program can't ask becomes a refusal."""
    answer = out.get("hookSpecificOutput")
    if not isinstance(answer, dict):
        return out
    name = call.get("tool_name") if isinstance(call, dict) else None
    if answer["permissionDecision"] == "ask" and name is not None and not asks_claude(call):
        answer["permissionDecision"] = "deny"
    if answer["permissionDecision"] == "deny" and (name == "exec" or str(name).startswith("mcp__")):
        out.update(decision="block", reason=answer["permissionDecisionReason"])
    return out


def run(raw: str, home_fn: Callable[[], Path], asker=ask, limit: float | None = None) -> str:
    """What the hook prints: '' for no opinion, else one line of JSON. Never raises."""
    call = mode = None
    try:
        try:
            call = json.loads(raw)
            mode = call.get("permission_mode") if asks_claude(call) else None
        except ValueError:
            pass
        out = check(raw, home_fn, asker, limit)
        return "" if out is None else json.dumps(heard(call, out))
    except Exception:  # a crash would let the call through: answer as if nobody could be asked
        try:
            from . import gate
            return json.dumps(heard(call, gate.fallback(mode, "error")))
        except Exception:  # even the fallback can't be built
            return LAST_RESORT


def main(argv: list[str]) -> int:
    """`gate check` as Claude Code runs it: the call as JSON on stdin, the answer on stdout, exit 0 whatever happens.
    `--home DIR` names Lunete's data folder (written at install when LUNETE_HOME was set, so a Lunete with its own
    folder is still found); without it the usual folder is used. `--limit SECONDS` (written at install) is the longest the
    hook waits."""
    given = None
    if "--home" in argv and argv.index("--home") + 1 < len(argv):
        given = Path(argv[argv.index("--home") + 1]).expanduser()

    def home_fn() -> Path:
        if given is not None:
            return given
        from .__main__ import data_home  # the heavy import, only once a command is risky enough to ask
        return data_home()
    out = run(read_stdin(), home_fn, limit=parse_limit(argv))
    if out:
        try:
            print(out)
        except Exception:  # a closed stdout: nothing left to say it to
            return 0
    return 0


def read_stdin() -> str:
    """The call as text. Anything unreadable (no stdin, a closed one, bytes that aren't UTF-8) gives '', which run()
    answers with the fallback: a hook that can't read its call must not let the command through."""
    try:
        return sys.stdin.buffer.read().decode("utf-8", errors="replace")
    except Exception:
        try:
            return sys.stdin.read()
        except Exception:
            return ""
