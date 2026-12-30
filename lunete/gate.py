# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The approval gate's engine: a Claude Code hook stops a risky Bash command and asks Lunete.

How it fits together
- `python3 -m lunete gate check` is the hook (gate_hook.py). It runs `risks.classify` itself; a command with no danger
  rule passes with no network (caution rules run, and show in Review after). A danger one is sent to the running
  Lunete with the gate token and waits for a person.
- The gate token (`<home>/gate-token`, mode 0600) lets the hook *ask*. It can never decide anything: deciding
  needs a paired browser (server.py, `POST /api/gate/decide`).
- This module holds the pending requests (in memory), writes every request and outcome to `<home>/gate.jsonl`
  (masked commands only) and answers the Log.
- One request per session is asked at a time. Claude Code runs a session's hooks one after another, so a second
  risky call can only arrive after the first is answered; if one does arrive, it queues behind the first.
- After an Allow, the session's transcript says how the command ended (gate_result.py); that goes to the Log, to the page
  and onto the card when the same command is asked about again.
- Nothing here ever returns `allow` by default. When nobody can answer (Lunete down, no page open, a bad
  token, the wait runs out, any error) `fallback()` decides: `ask` where a person sits at the terminal, `deny` everywhere else.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from pathlib import Path

from . import gate_result
from .auth import write_private
from .gate_preview import RM_RULE, preview
from .redact import redact, redact_command, unchecked, visible, visible_command
from .risks import classify, holds, severity

TOKEN_FILE = "gate-token"  # noqa: S105 (a file name, not a secret)
LOG_FILE = "gate.jsonl"
DEFAULT_WAIT_S = 300
PAGE_GRACE_S = 15  # with no page open this long, nobody would see a held command; a reload or a restart takes less
MAX_PENDING = 100
SHOWN_COMMAND = 4000  # characters of the masked command kept and shown: a risky tail must not be cut off silently
MAX_REASON = 300
SHOWN_END = 1000  # of SHOWN_COMMAND, for a command too long to show: how much of it is its end
UNCHECKED = ("Too slow to read for Lunete to check what the ••• hide ({:,} characters), so it can't be allowed here. "
             "Deny it.")
FOLLOW_S = 24 * 3600  # an allowed command with no result after this long is no longer looked for
MAX_FOLLOWED = 200
UNREAD_PARTS = ("command", "cmd", "args", "script")  # of a call, the parts the hook can say it didn't read (gate_hook.unread_parts)
PERSON = "A person"  # who decided, in the words Claude reads; Lunete's pairings have no names

# Modes where a person sits at the terminal and Claude Code's own prompt shows the hook's reason: `ask` is safe there.
# Everything else (auto, bypassPermissions, dontAsk, a mode this version doesn't know, no mode at all) gets `deny`:
# in `auto`, an `ask` was measured running `rm -rf build` with no person involved (docs/design/gate-facts.md, row 8).
ASK_MODES = ("default", "acceptEdits", "plan")

CAUSES = {  # why nobody could answer, as the first half of the reason
    "down": "Lunete isn't running",
    "token": "Lunete didn't accept this hook's key",
    "timeout": "Nobody answered in Lunete in time",
    "error": "Lunete's approval check failed",
    "gone": "The hook stopped waiting",
    "no page": "No Lunete page is open",
}


def token_path(home: Path) -> Path:
    return Path(home) / TOKEN_FILE


def ensure_token(home: Path) -> str:
    """The gate token, made (mode 0600) when it doesn't exist yet."""
    t = read_token(home)
    if len(t) >= 40:
        return t
    t = secrets.token_urlsafe(32)
    write_private(token_path(home), t)
    return t


def read_token(home: Path) -> str:
    try:
        return token_path(home).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


# The hook never sends the key. server.json outlives a stopped Lunete, so any program may be answering on that port: the
# hook sends a signature of its own request (made with the key), and Lunete signs its reply the same way. A reply
# without the right signature is treated as no answer, whatever it says, `pass` and `allow` included.
SIGN_WINDOW_S = 120  # a signed request older (or newer) than this is refused
REQUEST_HEADER = "X-Lunete-Gate"  # "<unix time>.<nonce>.<signature>"
REPLY_HEADER = "X-Lunete-Gate-Reply"  # the signature of the reply body, bound to that request's header


_SURROGATES = re.compile("[\ud800-\udfff]")


def clean(text: str) -> str:
    """The text with lone surrogates (which JSON can carry and a file or a reply can't) replaced by U+FFFD."""
    return _SURROGATES.sub("\ufffd", text)


def _mac(token: str, label: bytes, text: str, data: bytes) -> str:
    return hmac.new(token.encode(), label + b"\n" + text.encode() + b"\n" + data, "sha256").hexdigest()


def sign_request(token: str, body: bytes, now: float | None = None) -> str:
    """The value of the request header for this body: time, a fresh nonce and the signature of both and the body."""
    stamp = f"{int(time.time() if now is None else now)}.{secrets.token_hex(8)}"
    return f"{stamp}.{_mac(token, b'request', stamp, body)}"


def verify_request(token: str, header, body: bytes, now: float | None = None) -> bool:
    """Whether `header` is a signature of `body` made with `token`, fresh enough. Constant time."""
    parts = header.split(".") if isinstance(header, str) else []
    if len(parts) != 3 or not parts[0].isascii() or not parts[0].isdigit() or len(parts[0]) > 15 or len(token) < 40:
        return False  # (a stamp is ten digits for the next few thousand years; more than 15 is no time)
    if abs((time.time() if now is None else now) - int(parts[0])) > SIGN_WINDOW_S:
        return False
    return hmac.compare_digest(_mac(token, b"request", ".".join(parts[:2]), body).encode(), parts[2].encode())


def sign_reply(token: str, request_header: str, reply: bytes) -> str:
    return _mac(token, b"reply", request_header, reply)


def verify_reply(token: str, request_header: str, reply: bytes, mac) -> bool:
    return isinstance(mac, str) and hmac.compare_digest(sign_reply(token, request_header, reply).encode(), mac.encode())


def fallback(mode, cause: str = "error", page_url: str = "") -> dict:
    """The hook's answer when no person could be asked. Never `allow`. `page_url`: where the page is, for "no page"."""
    why = CAUSES.get(cause, CAUSES["error"])
    if cause == "no page":
        page = page_url or "Lunete's page"
        if mode in ASK_MODES:
            return decision("ask", f"{why}, so Claude Code decides: it asks you in the terminal, or refuses where it can't ask. "
                                   f"To answer in Lunete next time, open {page} first.")
        return decision("deny", f"{why}, so nobody could approve this: open {page} and run it again.")
    if mode in ASK_MODES:
        return decision("ask", f"{why}, so Claude Code decides: it asks you in the terminal, or refuses where it can't ask.")
    return decision("deny", f"{why}, so nobody could approve this; start Lunete or run it yourself.")


def decision(kind: str, reason: str) -> dict:
    """The hook's stdout JSON for PreToolUse (code.claude.com/docs/en/hooks)."""
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": kind,
                                   "permissionDecisionReason": reason}}


SHOWN_HEAD = SHOWN_COMMAND - SHOWN_END - 100  # and how much is its beginning


def _ends(shown: str) -> str:
    """The beginning and the end of a command too long for a card, with how much is left out between them."""
    return f"{shown[:SHOWN_HEAD]}\n… {len(shown) - SHOWN_HEAD - SHOWN_END:,} characters are not shown …\n{shown[-SHOWN_END:]}"


def _masked_on_card(plain: str, shown: str) -> bool:
    """Whether a ••• on the card stands for hidden text; one that the command itself holds doesn't. Up to the first mask, and
    from the last one on, `shown` is the same as `plain`, the command with nothing hidden."""
    if len(shown) <= SHOWN_COMMAND:
        return shown != plain
    return shown[:SHOWN_HEAD] != plain[:SHOWN_HEAD] or shown[-SHOWN_END:] != plain[-SHOWN_END:]


def project_of(cwd: str) -> tuple[str, str | None]:
    """What a person calls the place a command runs in: (the repo's folder name, the worktree's name or None). The
    folder's own name when it is in no repo, "" when there is none. Reads at most one small file, and never raises."""
    try:
        here = Path(cwd)
        for folder in (here, *here.parents) if here.is_absolute() else ():
            git = folder / ".git"
            if git.is_dir():
                return folder.name, None
            if git.is_file():  # a worktree: one line, "gitdir: <repo>/.git/worktrees/<name>"
                with git.open(encoding="utf-8", errors="replace") as f:
                    parts = Path(f.read(4096).removeprefix("gitdir:").strip()).parts
                if len(parts) > 3 and parts[-3:-1] == (".git", "worktrees"):
                    return parts[-4], folder.name if folder.parent.name == "worktrees" else parts[-1]
                return folder.name, None  # a submodule, or something else entirely
        return here.name, None
    except (OSError, ValueError):
        return "", None


class GateError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Request:
    """One risky command waiting for a person."""

    def __init__(self, body: dict, wait_s: float):
        command = clean(str(body.get("command") or ""))
        self.id = secrets.token_hex(8)
        self.session_id = clean(str(body.get("session_id") or ""))[:100]
        cwd = clean(str(body.get("cwd") or ""))
        self.cwd = cwd[:500]
        self.project, self.worktree = project_of(self.cwd)
        self.tool_use_id = clean(str(body.get("tool_use_id") or ""))[:100]
        self.mode = clean(body["permission_mode"]) if isinstance(body.get("permission_mode"), str) else None
        self.rules = classify(command)  # on the raw command, as everywhere: a masked secret still counts
        self.severity = severity(self.rules)
        self.danger = any(level == "danger" for level, _ in self.rules)
        self.unchecked = unchecked(command) if self.danger else 0  # masks that may hide what runs: no Allow then
        if self.unchecked:
            self.rules = [*self.rules, ("danger", UNCHECKED.format(self.unchecked))]
        shown = redact_command(command, limit=None, paths=True)
        self.truncated = len(shown) > SHOWN_COMMAND
        self.command = _ends(shown) if self.truncated else shown  # for the card
        self.saved = redact_command(command, SHOWN_COMMAND)  # for the log and the results: long paths masked
        plain = visible_command(command)
        self.masked = _masked_on_card(plain, shown)  # the card has a ••• for text that is hidden
        self.hidden = plain != command  # the command shown has labels for characters that can't be seen
        unread = body.get("unread")
        self.unread = [part for part in UNREAD_PARTS if isinstance(unread, list) and part in unread]  # the card names them
        self.created = time.time()
        self.deadline = self.created + wait_s
        self.preview = None  # what a destructive rm would delete, measured read only (gate_preview.py); other rules have none
        if any(text == RM_RULE for _, text in self.rules):
            try:
                # a folder cut short can be another one, and a part nobody read can name more to delete
                self.preview = preview(command, cwd) if cwd == self.cwd and not self.unread else None
            except Exception:
                self.preview = None
        self.unmeasured = self.preview is None and any(text == RM_RULE for _, text in self.rules)  # a delete the card can't name
        self.wait_s = wait_s
        self.result: dict | None = None
        self.shown = False  # whether a page was open at some moment of the wait
        self.key = hashlib.sha256(f"{self.session_id}\0{command}".encode()).hexdigest()  # the same command in the same session; memory only
        self.earlier: dict | None = None  # how it ended when it was allowed before and didn't work

    def view(self, head: bool) -> dict:
        """What a paired page may see. No token, no raw command, and no name with characters that can't be seen."""
        return {"id": self.id, "session": self.session_id, "cwd": visible(self.cwd), "project": visible(self.project),
                "worktree": self.worktree and visible(self.worktree), "tool_use_id": self.tool_use_id, "command": self.command,
                "truncated": self.truncated, "hidden": self.hidden, "masked": self.masked, "unread": self.unread, "mode": self.mode,
                "rules": [{"level": lv, "text": tx} for lv, tx in self.rules], "severity": self.severity,
                "danger": self.danger, "created": round(self.created, 3), "deadline": round(self.deadline, 3),
                "queued": not head, "preview": self.preview, "unmeasured": self.unmeasured, "earlier": self.earlier}


class Gate:
    def __init__(self, home: Path, wait: Callable[[], int | float] | None = None,
                 publish: Callable[[dict], None] | None = None, questions: Callable[[], list[dict]] | None = None,
                 stalls: Callable[[], list[dict]] | None = None, permissions: Callable[[], list[dict]] | None = None,
                 transcripts: Path | None = None, page_away: Callable[[], float | None] | None = None, page_url: str = "",
                 warn: Callable[[str, str, str, str], object] | None = None):
        self._warn = warn  # raises an alert: severity, title, detail, fingerprint
        self._log_saved = True  # whether the last line written to the log got there
        self.home = Path(home)
        self.log_path = self.home / LOG_FILE
        self.cond = threading.Condition()
        self.items: list[Request] = []  # unanswered, oldest first
        self._wait = wait
        self._questions = questions  # sessions waiting on a question Claude asked (sources.py); the page lists them, nothing more
        self._stalls = stalls  # sessions Claude Code stopped on a limit or an API error (sources.py); listed the same way
        self._permissions = permissions  # sessions waiting on a Claude Code permission prompt (sources.py); the same
        self.publish = publish or (lambda ev: None)  # the Hub's publish; called with no gate lock held
        self._page_away = page_away  # gives the seconds since the last open page went, None while one is open (Hub.page_away); not given: not known
        self.page_url = page_url  # what a person opens when no page is
        self.page_grace_s = float(PAGE_GRACE_S)
        self.poll_s = 1.0  # how often a held request looks at its deadline and at its caller
        self._seen: dict[str, float] = {}  # nonces of signed requests already taken, until they are too old to be taken again
        self.transcripts = transcripts  # Claude Code's projects folder; None: what happens after an Allow is not looked for
        self.follow_s = 2.0  # how often the transcripts of allowed commands are looked at, while there are any
        self._followed: list[dict] = []  # allowed commands whose result isn't known yet
        self._results: deque[dict] = deque(maxlen=20)  # newest first, for the page
        self._failed: OrderedDict[str, dict] = OrderedDict()  # Request.key -> how the last allowed run of it went wrong
        self._closed = threading.Event()
        self._follower: threading.Thread | None = None
        ensure_token(self.home)
        self._resume()

    # ----------------------------------------------------------------- settings
    def wait_s(self) -> float:
        try:
            return max(1.0, float(self._wait())) if self._wait else float(DEFAULT_WAIT_S)
        except Exception:
            return float(DEFAULT_WAIT_S)

    def authorise(self, header, body: bytes) -> bool:
        """Whether the hook's signed request is genuine: signed with the key on disk (re-read, so a new key applies at
        once), fresh, and not seen before (a recorded request can't be replayed)."""
        token = read_token(self.home)
        if not verify_request(token, header, body):
            return False
        nonce, now = header.split(".")[1], time.time()
        with self.cond:
            self._seen = {n: t for n, t in self._seen.items() if now - t <= 2 * SIGN_WINDOW_S}
            if nonce in self._seen:
                return False
            self._seen[nonce] = now
        return True

    # ----------------------------------------------------------------- the store
    def _append(self, rec: dict) -> None:
        line = json.dumps({"ts": round(time.time(), 3), **rec}, ensure_ascii=False) + "\n"
        try:
            fd = os.open(self.log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8", errors="replace") as f:
                f.write(line)
            self._log_saved = True
        except OSError as e:  # the answer matters more than its record; the in-memory state and the Hub event still exist
            was, self._log_saved = self._log_saved, False
            if was and self._warn:  # once, until a line is saved again
                try:
                    self._warn("medium", "The Log can't save what you allow or deny",
                               f"Lunete couldn't write {LOG_FILE} in its data folder ({e.strerror or type(e).__name__}). Your answers still reach "
                               "Claude Code, but the Log won't show them. Free some space or fix the file's permissions.", "gate-log")
                except Exception:  # noqa: S110 (an alert that fails never gets in the way of an answer)
                    pass

    def _head(self, req: Request) -> bool:
        return next((r for r in self.items if r.session_id == req.session_id), None) is req

    def submit(self, body: dict) -> Request | None:
        """Take a request from the hook. None when the gate doesn't hold the command: harmless, or only a caution rule
        (the server judges again itself, so a hook from an older install can't hold a caution command either)."""
        req = Request(body, self.wait_s())
        if not holds(req.rules):
            return None
        with self.cond:
            if len(self.items) >= MAX_PENDING:
                raise GateError("too many requests are waiting; answer or clear some in Lunete", 429)
            self.items.append(req)
            req.earlier = self._failed.get(req.key)
        self._append({"event": "request", "id": req.id, "session": req.session_id, "cwd": req.cwd,
                      "tool_use_id": req.tool_use_id, "mode": req.mode, "command": req.saved,
                      "rules": [t for _, t in req.rules], "severity": req.severity})
        # The Hub's stream and /api/state are readable without pairing, so an event says only which request, never what:
        # a paired page fetches the rest from GET /api/gate.
        self.publish({"type": "gate", "action": "request", "item": {"id": req.id, "session": req.session_id}})
        return req

    def _nobody_sees(self, req: Request) -> bool:
        """Whether no page has been open for longer than a reload takes. Once one was open during the wait, the whole
        wait stands: a phone that locks doesn't refuse a command somebody has seen. Not knowing counts as open."""
        if req.shown or self._page_away is None:
            return False
        try:
            away = self._page_away()
        except Exception:
            return False
        req.shown = away is None
        return away is not None and away >= self.page_grace_s

    def wait(self, req: Request, alive: Callable[[], bool] | None = None) -> dict:
        """Hold until a person answers, the deadline passes, the caller hangs up or it is plain that no page is open.
        Returns the hook's answer:
        {"decision": allow | deny | ask, "reason": ..., "outcome": allowed | denied | no answer | no page | gone}."""
        while True:
            if self._nobody_sees(req):
                return self._finish(req, "no page", None, None)
            with self.cond:
                if req.result is not None:
                    return req.result
                left = req.deadline - time.time()
                if left > 0:
                    self.cond.wait(min(left, self.poll_s))
                    if req.result is not None:
                        return req.result
                    left = req.deadline - time.time()
            if left <= 0:
                return self._finish(req, "no answer", None, None)
            if alive is not None and not alive():
                return self._finish(req, "gone", None, None)

    def _finish(self, req: Request, outcome: str, reason: str | None, by: str | None) -> dict:
        follow = self._followable(req) if outcome == "allowed" else None  # before the hook hears it: the result comes after
        with self.cond:
            if req.result is not None:  # a person answered while the deadline passed: the answer stands
                return req.result
            if outcome == "allowed":
                result = {"decision": "allow", "outcome": outcome,
                          "reason": f"{PERSON} allowed this in Lunete. Lunete won't stop it; Claude Code's own checks still apply."}
            elif outcome == "denied":
                result = {"decision": "deny", "outcome": outcome,
                          "reason": f"{PERSON} denied this in Lunete: {reason or req.rules[0][1]}"}
            else:
                cause = "timeout" if outcome == "no answer" else outcome
                out = fallback(req.mode, cause, self.page_url)["hookSpecificOutput"]
                result = {"decision": out["permissionDecision"], "reason": out["permissionDecisionReason"],
                          "outcome": outcome, "fallback": True}
            req.result = result
            self.items.remove(req)
            nxt = next((r for r in self.items if r.session_id == req.session_id), None)
            head = {"id": nxt.id, "session": nxt.session_id} if nxt else None
            self.cond.notify_all()
        self._append({"event": "outcome", "id": req.id, "outcome": outcome, "by": by, "typed": reason,
                      "command": req.saved, "rules": [t for _, t in req.rules], "mode": req.mode,
                      "session": req.session_id, "severity": req.severity})
        if follow:
            self._follow(follow)
        self.publish({"type": "gate", "action": outcome, "item": {"id": req.id, "session": req.session_id}})
        if head:  # the next request of that session is now the one being asked
            self.publish({"type": "gate", "action": "next", "item": head})
        return result

    def decide(self, rid, decision, reason=None) -> dict:
        """A person's answer. Raises GateError for an unknown, already answered or still queued request."""
        if decision not in ("allow", "deny"):
            raise GateError("decision must be allow or deny")
        if reason is not None and not isinstance(reason, str):
            raise GateError("reason must be text")
        reason = clean(reason or "").strip()[:MAX_REASON] or None
        with self.cond:
            req = next((r for r in self.items if r.id == rid), None)
            if req is None:
                raise GateError("no such request: it was answered, timed out or Lunete restarted", 404)
            if not self._head(req):
                raise GateError("this session is still waiting on an earlier request; answer that one first", 409)
            if decision == "allow" and req.unchecked:
                raise GateError("Lunete couldn't check what is hidden in this command, so it can only be denied here", 409)
        asked = "allowed" if decision == "allow" else "denied"
        result = self._finish(req, asked, redact(reason, limit=MAX_REASON) if reason else None, "person")
        if result["outcome"] != asked:  # another answer, or the end of the wait, came first and stands
            raise GateError("no such request: it was answered or timed out a moment before this answer", 404)
        return result

    # ----------------------------------------------------------------- after an Allow
    def _followable(self, req: Request) -> dict | None:
        if self.transcripts is None or not req.tool_use_id:
            return None
        try:
            offsets = gate_result.sizes(self.transcripts, req.session_id)
        except Exception:
            return None  # finding out how it ended never gets in the way of an answer
        if not offsets:
            return None
        return {"id": req.id, "session": req.session_id, "tool": req.tool_use_id, "command": req.saved, "key": req.key,
                "until": time.time() + FOLLOW_S, "offsets": offsets}

    def _follow(self, *items: dict) -> None:
        with self.cond:
            self._followed = [*self._followed, *items][-MAX_FOLLOWED:]
            if self._followed and self._follower is None and not self._closed.is_set():
                self._follower = threading.Thread(target=self._follow_loop, name="gate-results", daemon=True)
                self._follower.start()

    def _follow_loop(self) -> None:
        """Runs only while an allowed command has no result yet."""
        while not self._closed.wait(self.follow_s):
            with self.cond:
                items = list(self._followed)
            for x in items:
                try:
                    found = gate_result.find(self.transcripts, x["session"], x["tool"], x["offsets"])
                except Exception:
                    found = None
                if found or time.time() > x["until"]:
                    self._ended(x, found)
            with self.cond:
                if not self._followed:
                    self._follower = None
                    return

    def _ended(self, x: dict, found: dict | None) -> None:
        with self.cond:
            self._followed = [y for y in self._followed if y is not x]
            if not found:
                return
            self._results.appendleft({"id": x["id"], "session": x["session"], "command": x["command"],
                                      "at": round(time.time(), 3), **found})
            if x["key"]:
                before = self._failed.pop(x["key"], None)
                if found["state"] == "failed":
                    self._failed[x["key"]] = {"times": (before["times"] if before else 0) + 1, **found}
                    while len(self._failed) > MAX_FOLLOWED:
                        self._failed.popitem(last=False)
        self._append({"event": "result", "id": x["id"], "session": x["session"], **found})
        self.publish({"type": "gate", "action": "result", "item": {"id": x["id"], "session": x["session"]}})

    def _resume(self) -> None:
        """After a restart: look again for the results of what was allowed in the last day and had none yet. Each
        transcript is read from its start, once, because where it ended at the Allow is not kept."""
        if self.transcripts is None:
            return
        asked, open_ = {}, {}
        for rec in self._records():
            kind, rid = rec.get("event"), rec.get("id")
            if not isinstance(rid, str):
                continue
            if kind == "request":
                asked[rid] = rec
            elif kind == "outcome" and rec.get("outcome") == "allowed":
                open_[rid] = rec
            elif kind == "result":
                open_.pop(rid, None)
        items = []
        for rid, rec in open_.items():
            tool, session, at = asked.get(rid, {}).get("tool_use_id"), rec.get("session"), rec.get("ts")
            if (isinstance(tool, str) and tool and isinstance(session, str) and isinstance(at, int | float)
                    and at + FOLLOW_S > time.time()):
                items.append({"id": rid, "session": session, "tool": tool, "command": str(rec.get("command", "")), "key": None,
                              "until": at + FOLLOW_S, "offsets": {}})
        if items:
            self._follow(*items)

    def settle(self) -> None:
        """At a start: a request in the log with no outcome was waiting when Lunete stopped, or its answer couldn't be saved
        (a full disk). Which of the two isn't known, and the row in the Log says so. It has the time it was asked. Another Lunete on the same data
        may still hold it: its own outcome then takes the place of this one (`log_rows`)."""
        waiting = {}
        for rec in self._records():
            rid = rec.get("id")
            if isinstance(rid, str) and rec.get("event") == "request":
                waiting[rid] = rec
            elif isinstance(rid, str) and rec.get("event") == "outcome":
                waiting.pop(rid, None)
        for rid, rec in waiting.items():
            asked = {"ts": rec["ts"]} if isinstance(rec.get("ts"), int | float) else {}
            rules = rec["rules"] if isinstance(rec.get("rules"), list) else []
            self._append({**asked, "event": "outcome", "id": rid, "outcome": "stopped", "by": None, "typed": None, "rules": rules,
                          **{k: rec[k] for k in ("command", "mode", "session", "severity") if k in rec}})

    def close(self) -> None:
        """Stop looking for results (the server is going away; a restart picks them up again)."""
        self._closed.set()
        t = self._follower
        if t is not None:
            t.join(timeout=2)

    def following(self) -> int:
        with self.cond:
            return len(self._followed)

    def results(self) -> list[dict]:
        """How the last allowed commands ended, newest first."""
        with self.cond:
            return list(self._results)

    def questions(self) -> list[dict]:
        try:
            return list(self._questions()) if self._questions else []
        except Exception:
            return []  # a list for the page's comfort: a bug in finding questions never gets in the way of an answer

    def stalls(self) -> list[dict]:
        try:
            return list(self._stalls()) if self._stalls else []
        except Exception:
            return []  # as with questions: finding stopped sessions never gets in the way of an answer

    def permissions(self) -> list[dict]:
        try:
            return list(self._permissions()) if self._permissions else []
        except Exception:
            return []  # as with questions

    def get(self, rid) -> Request | None:
        with self.cond:
            return next((r for r in self.items if r.id == rid), None)

    def pending(self) -> list[dict]:
        with self.cond:
            return [r.view(self._head(r)) for r in self.items]

    # ----------------------------------------------------------------- the Log
    def _records(self) -> list[dict]:
        out = []
        try:
            with self.log_path.open(encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(rec, dict):
                        out.append(rec)
        except OSError:
            pass
        return out

    def log_rows(self, *, before: int | None = None, limit: int = 50, person_only: bool = False) -> dict:
        """Outcomes as Log rows, newest first: {"rows": [...], "next": seq or None}. `seq` counts outcomes from 1."""
        records = self._records()
        outcomes = [r for r in records if r.get("event") == "outcome"]
        ended = {str(r.get("id")): {"state": str(r.get("state")), "code": r.get("code") if isinstance(r.get("code"), int) else None,
                                    "line": str(r.get("line") or "")} for r in records if r.get("event") == "result"}
        answered = {str(r.get("id")) for r in outcomes if r.get("outcome") != "stopped"}
        rows = []
        for seq, rec in enumerate(outcomes, 1):
            if before is not None and seq >= before:
                continue
            if rec.get("outcome") == "stopped" and str(rec.get("id")) in answered:
                continue  # another Lunete on the same data was still holding it (see settle)
            person = rec.get("by") == "person"
            if person_only and not person:
                continue
            outcome = str(rec.get("outcome"))
            rules = rec.get("rules") or []
            why = "".join(str(x) for x in rules[:1])  # the rule that held it; the typed reason is its own field
            rows.append({"seq": seq, "at": int(float(rec.get("ts", 0)) * 1000), "kind": "gate", "refused": False,
                         "who": {"kind": "person", "name": "You"} if person
                         else {"kind": "store", "name": "not known" if outcome == "stopped" else "no answer"},
                         "what": visible(str(rec.get("command", ""))), "outcome": outcome, "why": why,
                         "reason": str(rec["typed"]) if rec.get("typed") else "", "session": rec.get("session", ""),
                         "result": ended.get(str(rec.get("id"))) if outcome == "allowed" else None})
        rows.reverse()
        page, rest = rows[:limit], rows[limit:]
        return {"rows": page, "next": page[-1]["seq"] if rest else None}
