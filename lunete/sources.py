# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Event sources: files in the project, Git, terminal commands and Trioditis calls.

Every source is read-only. None of them executes anything from the project,
and file *contents* never leave this module: only names and line counts do.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import subprocess
import time
from collections import Counter, OrderedDict
from datetime import datetime
from pathlib import Path

from . import permission_prompts, risks
from .programs import which
from .redact import redact, redact_command, redact_path

SKIP_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "env", "node_modules", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".nox", ".cache", ".idea",
    "dist", "build", ".next", ".turbo", "target", "site-packages",
}
SKIP_FILE = re.compile(r"(~$|\.swp$|\.swx$|\.tmp$|^\.#|^#.*#$|\.pyc$|^\.DS_Store$|^Thumbs\.db$)")
# Files whose contents are never read, even for line counts.
SENSITIVE = re.compile(
    r"(^\.env($|\.)|\.pem$|\.key$|\.p12$|\.pfx$|\.keystore$|^id_(rsa|dsa|ecdsa|ed25519)"
    r"|credential|secret|\.kdbx$|^\.netrc$|^\.npmrc$|^\.pypirc$)", re.I)
TEXT_MAX_BYTES = 200_000
READ_MAX = 1_000_000
MAX_FILES = 5000
# Lines are kept in memory only for this many small files (an LRU), so a precise diff is
# available for the files being edited while the watcher's memory stays bounded.
CACHE_FILES = 256
CACHE_MAX_BYTES = 64_000


def is_sensitive(rel: str) -> bool:
    return bool(SENSITIVE.search(rel.rsplit("/", 1)[-1]))


def _read_text(path: Path) -> tuple[bytes, int, list[str] | None] | None:
    """(digest, line count, lines) of a small text file; lines only when it fits the cache.
    None for binary, large or unreadable files, and for what isn't a regular file: opening a named pipe
    that nobody writes to never returns."""
    try:
        st = path.stat()
        if not stat.S_ISREG(st.st_mode) or st.st_size > TEXT_MAX_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    digest = hashlib.blake2b(data, digest_size=16).digest()
    if len(data) <= CACHE_MAX_BYTES:
        lines = data.decode("utf-8", "replace").splitlines()
        return digest, len(lines), lines
    return digest, data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0), None


def _shown(rel: str) -> str:
    """A file name the page can receive. A name that isn't valid UTF-8 (a Latin-1 name from an old disk) reaches Python
    with lone surrogates in it, which can't be written as UTF-8 and would stop the event from being sent."""
    return rel.encode("utf-8", "backslashreplace").decode("utf-8")


def _line_delta(old: list[str], new: list[str]) -> tuple[int, int]:
    """Lines added and removed, as a multiset difference: linear, and exact enough for a map tile."""
    o, n = Counter(old), Counter(new)
    return sum((n - o).values()), sum((o - n).values())


class FileWatcher:
    """Polls the project tree and reports created, changed and deleted files.

    Per file it remembers (mtime, size) from the scan and, for text files, a digest and a
    line count. Only the lines of the last CACHE_FILES small files are kept, so a change is
    diffed exactly when they are cached and counted as a net delta otherwise.
    """

    def __init__(self, root: Path, skip_dirs: set[str] | None = None):
        self.root = root
        self.skip_dirs = SKIP_DIRS | set(skip_dirs or ())
        self.state: dict[str, tuple[int, int]] = {}
        self.info: dict[str, tuple[bytes, int]] = {}  # text files: (digest, line count)
        self.cache: OrderedDict[str, list[str]] = OrderedDict()
        self.truncated = False
        self.raw: dict[str, str] = {}  # shown name -> real name, for the few names that aren't valid UTF-8
        self.unread: list[str] = []  # folders and files the last scan could not look at, though they are there
        self.total = 0  # files seen by the last full count (the snapshot), cap or not

    def _scan(self, count: bool = False) -> dict[str, tuple[int, int]]:
        """The first MAX_FILES files in a stable (sorted) walk order. With count=True the
        walk goes on past the cap, counting only, so the page can say how many were left out."""
        found: dict[str, tuple[int, int]] = {}
        total = 0
        self.truncated = False
        self.unread = []
        worktrees_parent = os.path.join(self.root, ".claude")
        for dirpath, dirnames, filenames in os.walk(self.root, onerror=self._out_of_reach):  # never follows symlinks
            dirnames[:] = sorted(d for d in dirnames if d not in self.skip_dirs)
            if dirpath == worktrees_parent and "worktrees" in dirnames:
                # <root>/.claude/worktrees holds full copies of the project (Claude Code's git
                # worktrees); mapping them would push the folder's own files past MAX_FILES.
                # Their sessions still reach the Live log through ClaudeCodeWatcher.
                dirnames.remove("worktrees")
            for name in sorted(filenames):
                if SKIP_FILE.search(name):
                    continue
                full = os.path.join(dirpath, name)
                if os.path.islink(full):
                    continue
                if len(found) >= MAX_FILES:
                    self.truncated = True
                    if not count:
                        return found
                    total += 1
                    continue
                try:
                    st = os.stat(full)
                except OSError as e:
                    self._out_of_reach(e)
                    continue
                rel = Path(full).relative_to(self.root).as_posix()
                shown = _shown(rel)
                if shown != rel:
                    self.raw[shown] = rel
                    rel = shown
                found[rel] = (st.st_mtime_ns, st.st_size)
                total += 1
        if count:
            self.total = total
        return found

    def _out_of_reach(self, e: OSError) -> None:
        if not isinstance(e, (FileNotFoundError, NotADirectoryError)) and e.filename:
            self.unread.append(_shown(Path(e.filename).relative_to(self.root).as_posix()))

    def _keep_unread(self, now: dict[str, tuple[int, int]]) -> None:
        """What the scan could not look at stays as it was: a folder that is closed for a moment is no deletion."""
        closed = set(self.unread)
        for rel in self.state.keys() - now.keys() if closed else ():
            # its own path and each folder above it, so thousands of closed folders cost no more than one
            if "." in closed or rel in closed or any(rel[:i] in closed for i, c in enumerate(rel) if c == "/"):
                now[rel] = self.state[rel]

    def _remember(self, rel: str) -> tuple[bytes, int, list[str] | None] | None:
        """Read a file, record its digest and line count, cache its lines if small."""
        if is_sensitive(rel):
            return None
        got = _read_text(self.root / self.raw.get(rel, rel))
        if got is None:
            self.info.pop(rel, None)
            self.cache.pop(rel, None)
            return None
        digest, n, lines = got
        self.info[rel] = (digest, n)
        if lines is None:
            self.cache.pop(rel, None)
        else:
            self.cache[rel] = lines
            self.cache.move_to_end(rel)
            while len(self.cache) > CACHE_FILES:
                self.cache.popitem(last=False)
        return got

    def _forget(self, rel: str) -> int:
        """Drop everything held for a file; returns its last known line count."""
        self.cache.pop(rel, None)
        self.raw.pop(rel, None)
        return self.info.pop(rel, (b"", 0))[1]

    def snapshot(self) -> list[dict]:
        self.state = self._scan(count=True)
        files = []
        for rel, (_, size) in sorted(self.state.items()):
            got = self._remember(rel)
            files.append({"path": rel, "size": size, "lines": got[1] if got is not None else None,
                          "sensitive": is_sensitive(rel)})
        return files

    def poll(self) -> list[dict]:
        now = self._scan()
        self._keep_unread(now)
        events = []
        for rel, sig in now.items():
            old = self.state.get(rel)
            if old == sig:
                continue
            before = self.info.get(rel)
            before_lines = self.cache.get(rel)
            after = self._remember(rel)
            ev = {"type": "file_created" if old is None else "file_changed", "path": rel,
                  "size": sig[1], "sensitive": is_sensitive(rel)}
            if after is not None:
                digest, n, lines = after
                if old is not None and before is not None and before[0] == digest:
                    continue  # saved twice: same contents, no event
                if old is None or before is None:
                    ev["added"], ev["removed"] = n, 0
                elif before_lines is not None and lines is not None:
                    ev["added"], ev["removed"] = _line_delta(before_lines, lines)
                else:  # the old lines aren't held: the net change is all we know
                    ev["added"], ev["removed"] = max(n - before[1], 0), max(before[1] - n, 0)
                ev["lines"] = n
                if old is not None and ev["added"] == ev["removed"] == 0:
                    continue  # touched but no content change (e.g. saved twice)
            events.append(ev)
        for rel in self.state.keys() - now.keys():
            if self.truncated and os.path.lexists(self.root / self.raw.get(rel, rel)):
                self._forget(rel)  # still there, just past the cap now (a new file came earlier in the walk)
                continue
            removed = self._forget(rel)
            events.append({"type": "file_deleted", "path": rel, "removed": removed,
                           "sensitive": is_sensitive(rel)})
        self.state = now
        return events


class GitWatcher:
    """Reports new commits, branch switches and other moves of HEAD (reset, rebase, checkout).
    Runs only read-only git commands."""

    # A repository's own settings can name programs for git to run (fsmonitor, hooks, the program that checks a
    # signature) and places to fetch missing objects from. Switch those off so a cloned repo can't execute anything
    # or connect anywhere through us. Every git command goes through _run, which applies both.
    SAFE = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull, "-c", "log.showSignature=false",
            "-c", "fetch.bundleURI=",  # a bundle address is downloaded before git looks at the allowed transports
            "-c", "log.diffMerges=first-parent"]  # "remerge" would redo a merge with the repository's merge drivers
    # Environment variables, because no setting in the repository can override them. GIT_ALLOW_PROTOCOL lists the
    # only transports git may use and "none" isn't one: that covers gits that don't know GIT_NO_LAZY_FETCH.
    SAFE_ENV = {"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "none"}

    def __init__(self, root: Path, folder_only: bool = False):
        self.root = root
        self.folder_only = folder_only  # in a folder inside a bigger repository: list only the commits that change it
        self.prefix: str | None = None  # where root sits in its repository ("pkg/", "" at the top); read when first needed
        self.git = which("git")
        self.head: str | None = None
        self.branch: str | None = None
        self.me: str | None = None  # git config user.email, read once
        self.next_check = 0.0
        self.fresh = True  # False when the first look failed, so the first HEAD seen later is a baseline, not a first commit

    def _run(self, *args: str) -> str | None:
        if not self.git:
            return None
        try:
            r = subprocess.run([self.git, *self.SAFE, "-C", str(self.root), *args],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
                               env={**os.environ, **self.SAFE_ENV})
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout.strip() if r.returncode == 0 else None

    def available(self) -> bool:
        # The repository may sit in a folder above (a package inside a bigger repository): Git looks upward the same
        # way, and every command here runs with -C root.
        return self.git is not None and any((p / ".git").exists() for p in (self.root, *self.root.parents))

    def _only(self) -> tuple[str, ...]:
        """The path filter for commit lists: this folder, when folder_only is on and the folder isn't the repository's top."""
        if not self.folder_only:
            return ()
        if self.prefix is None:
            self.prefix = self._run("rev-parse", "--show-prefix")  # None if git didn't answer: asked again next time
        return ("--", ".") if self.prefix else ()

    def prime(self) -> None:
        if self.available():
            self.head = self._run("rev-parse", "HEAD")
            self.branch = self._branch(self.head)
            # No HEAD yet is a repository with no commits only if Git answered; a timeout looks the same from here.
            self.fresh = self.head is not None or self._run("symbolic-ref", "-q", "HEAD") is not None

    def _branch(self, head: str | None) -> str | None:
        """The checked-out branch's own name, "HEAD" when detached. Not `rev-parse --abbrev-ref`, which answers
        "heads/main" once a tag is also called main."""
        ref = self._run("symbolic-ref", "-q", "HEAD")
        if ref:
            return ref.removeprefix("refs/heads/")
        return "HEAD" if head else None

    MAX_NEW = 20  # commits reported at once (a big pull says how many more there were)

    def poll(self) -> list[dict]:
        if time.monotonic() < self.next_check or not self.available():
            return []
        self.next_check = time.monotonic() + 2.0
        events = []
        head = self._run("rev-parse", "HEAD")
        branch = self._branch(head)
        if self.head is None and not self.fresh and head:
            self.head, self.branch, self.fresh = head, branch, True  # the first look failed: this is where we are, not news
            return []
        switched = bool(branch and self.branch and branch != self.branch)
        if switched:
            events.append({"type": "branch", "branch": self._label(branch, head), "previous": self._label(self.branch, self.head)})
        if head and head != self.head:
            old = self.head
            if old is None:  # the very first commit of a new repository
                if not self._only() or self._run("rev-list", "-1", head, *self._only()):
                    events.append(self._commit(head, first=True))
            elif switched:
                pass  # the branch event says it: those commits weren't made just now
            elif self._run("merge-base", "--is-ancestor", old, head) is not None:
                # HEAD moved forward: every new commit since the last look, oldest first
                total = int(self._run("rev-list", "--count", f"{old}..{head}", *self._only()) or 0)
                shas = (self._run("rev-list", "--reverse", f"--max-count={self.MAX_NEW}", f"{old}..{head}", *self._only())
                        or "").split()
                for i, sha in enumerate(shas):
                    ev = self._commit(sha)
                    if i == 0 and total > len(shas):
                        ev["skipped"] = total - len(shas)
                    events.append(ev)
            else:
                # Back or sideways (reset, rebase, amend, checkout of another commit): a move, not a save point
                events.append({"type": "checkout", "sha": head[:7], "previous": old[:7],
                               "message": redact(self._run("log", "--no-walk", "--format=%s", head) or "", 140)})
            self.head = head
        self.branch = branch or self.branch
        return events

    def _label(self, branch: str | None, head: str | None) -> str:
        if branch == "HEAD":  # detached: no branch name, only a commit
            return f"detached at {head[:7]}" if head else "detached"
        return redact(branch or "?", 80)

    def _commit(self, sha: str, first: bool = False) -> dict:
        # `log --no-walk`, not `show -s`: show wants the commit's folders even to print its message
        info = (self._run("log", "--no-walk", "--format=%s%x00%ae", sha) or "").split("\0")
        stat = self._run("show", "--no-ext-diff", "--no-textconv", "--shortstat", "--format=", sha)
        nums = {k: int(v) for v, k in re.findall(r"(\d+) (file|insertion|deletion)", stat or "")}
        if stat is None:  # a partial clone without the old contents: the files can still be counted, the lines can't
            names = self._run("show", "--no-ext-diff", "--no-textconv", "--find-renames=100%", "--first-parent",
                              "--name-only", "--format=", sha)  # a merge counts against its first parent, like --shortstat
            nums = {"file": len((names or "").splitlines())}
        ev = {"type": "commit", "sha": sha[:7], "message": redact(info[0], 140),
              "files_changed": nums.get("file", 0), "insertions": nums.get("insertion", 0),
              "deletions": nums.get("deletion", 0), "first": first}
        if self.me is None:
            self.me = (self._run("config", "user.email") or "").lower()
        if self.me and len(info) > 1:
            ev["mine"] = info[1].strip().lower() == self.me  # a pulled commit reads "someone else's"
        return ev


class Tail:
    """Reads lines appended to a file since it was opened (survives truncation/rotation). A file replaced by another
    is told by its first bytes: the new one may already be longer than the old one was."""

    HEAD = 256

    def __init__(self, path: Path | None):
        self.path = path
        self.offset = 0
        self.restarted = False  # went back to the start, so old lines come again
        self.skipping = False  # inside a line longer than one read: drop it
        self.head = b""  # the first bytes of the file being read, as far as they were there
        if path:
            try:
                self.offset = path.stat().st_size  # only new lines
                if self.offset and path.is_file():
                    with path.open("rb") as f:
                        self.head = f.read(min(self.offset, self.HEAD))
            except OSError:
                pass  # no file yet, or it went away just now: read from the start when it comes

    def lines(self) -> list[str]:
        """The whole lines added since the last call. A file that is gone, or can't be read right now, gives none:
        one bad log must not make its poller lose what the other logs said in the same pass."""
        if not self.path:
            return []
        try:
            size = self.path.stat().st_size
            if size < self.offset:
                self.offset, self.skipping, self.restarted = 0, False, True
            if size == self.offset:
                return []
            with self.path.open("rb") as f:
                head = f.read(self.HEAD)
                if not head.startswith(self.head):  # another file under the same name
                    self.offset, self.skipping, self.restarted = 0, False, True
                self.head = head
                f.seek(self.offset)
                data = f.read(READ_MAX)
        except OSError:
            return []
        if self.skipping:
            nl = data.find(b"\n")
            if nl < 0:
                self.offset += len(data)
                return []
            self.offset += nl + 1
            data, self.skipping = data[nl + 1:], False
        end = data.rfind(b"\n")
        if end < 0:
            if len(data) == READ_MAX:  # one line bigger than a whole read (e.g. an inline image)
                self.offset += len(data)
                self.skipping = True
            return []
        self.offset += end + 1
        # Split on "\n" only: str.splitlines() also cuts at U+2028, U+2029 and U+0085, which JSON leaves unescaped inside
        # a string, so one event would arrive as two broken halves.
        return [ln[:-1] if ln.endswith("\r") else ln for ln in data[:end].decode("utf-8", "replace").split("\n")]


class CommandWatcher:
    """Terminal commands recorded by the optional shell hook, limited to this project."""

    def __init__(self, root: Path, log: Path):
        self.root = root
        self.tail = Tail(log)

    def poll(self) -> list[dict]:
        events = []
        for line in self.tail.lines():
            parts = line.split("\t", 2)
            if len(parts) != 3 or not parts[2].strip():
                continue
            _, cwd, cmd = parts
            try:
                rel = Path(cwd).resolve().relative_to(self.root)
            except (ValueError, OSError):
                continue  # typed somewhere else: not part of this project
            events.append({"type": "command", "cmd": redact_command(cmd.strip(), 400),
                           "cwd": rel.as_posix() if str(rel) != "." else "."})
        return events


def load_prices(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # as Trioditis reads it: PowerShell writes a mark
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):  # valid JSON, but not a table of models
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict) and not k.startswith("_")}


class TrioditisWatcher:
    """AI calls from Trioditis's decision log (metadata only — no prompt text)."""

    def __init__(self, log: Path | None, prices: dict):
        self.tail = Tail(log)
        self.prices = prices

    def poll(self) -> list[dict]:
        events = []
        for line in self.tail.lines():
            try:
                r = json.loads(line)
            except (ValueError, RecursionError):  # not JSON, or nested past what the parser can hold
                continue
            if not isinstance(r, dict):
                continue
            try:
                events.append(self._event(r))
            except (TypeError, AttributeError, ValueError):
                continue  # a line of the wrong shape: skip it, keep the lines after it
        return events

    def _event(self, r: dict) -> dict:
        usage = r.get("usage") if isinstance(r.get("usage"), dict) else {}
        tin, tout = usage.get("prompt_tokens"), usage.get("completion_tokens")
        model = r.get("model")
        attempts, reasons, sensitive = (x if isinstance(x, list) else [] for x in
                                        (r.get("failed_attempts"), r.get("reasons"), r.get("sensitive")))
        cost = None
        if r.get("local"):
            cost = 0.0
        elif isinstance(model, str) and model in self.prices and isinstance(tin, int) and isinstance(tout, int):
            cost = price_call(self.prices[model], tin, tout)
        return {
            "type": "ai_call",
            "route": str(r.get("route") or "?")[:40],
            "model": str(model or "none")[:60],
            "local": r.get("local") if isinstance(r.get("local"), bool) else None,
            "status": _finite(r.get("status")),
            "latency_ms": _finite(r.get("latency_ms")),
            "tokens_in": tin if isinstance(tin, int) else None,
            "tokens_out": tout if isinstance(tout, int) else None,
            "cost": cost,
            "sensitive": [str(s)[:30] for s in sensitive][:10],
            "fallbacks": len(attempts),
            "reasons": [redact(str(x))[:160] for x in reasons][:20],
            "attempts": [_attempt(a) for a in attempts][:10],
            # Trioditis 0.4+: the calling tool, and why no model answered
            "client": r["client"] if isinstance(r.get("client"), str) and _CLIENT.fullmatch(r["client"]) else None,
            "error": r["error"] if isinstance(r.get("error"), str) and r["error"] in _ERRORS else None,
        }


_CLIENT = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")
# Why a call failed, as Trioditis writes it: no model answered (rate_limited, budget_exceeded, upstream_error), the
# answer broke off halfway (stream_broken, 0.9.0+), or the router refused before asking a model (refused, after 0.9.2).
_ERRORS = {"rate_limited", "budget_exceeded", "upstream_error", "stream_broken", "refused"}


def _finite(v) -> int | float | None:
    """A number the page can parse, else None: NaN and Infinity aren't JSON."""
    return v if isinstance(v, int) or (isinstance(v, float) and math.isfinite(v)) else None


def price_call(p: dict, tin: int, tout: int) -> float | None:
    """USD for one call, the way Trioditis prices it: a model with a long_context tier pays the
    tier's prices for the whole call once the prompt is over the threshold."""
    rates, tier = p, p.get("long_context")
    if isinstance(tier, dict) and isinstance(tier.get("threshold"), (int, float)) and tin > tier["threshold"]:
        rates = tier
    try:
        cost = round((tin * float(rates.get("input", 0)) + tout * float(rates.get("output", 0))) / 1e6, 6)
    except (TypeError, ValueError, OverflowError):
        return None
    return cost if math.isfinite(cost) else None  # NaN and Infinity aren't JSON: the page couldn't read the event


def _attempt(a) -> dict:
    """One failed or skipped model from Trioditis's log, e.g. a budget block."""
    if not isinstance(a, dict):
        return {"model": str(a)[:60]}
    out = {"model": str(a.get("model") or "?")[:60]}
    for k in ("error", "reason"):
        if a.get(k) is not None:
            out[k] = str(a[k])[:160]
    if isinstance(a.get("status"), int):
        out["status"] = a["status"]
    if isinstance(a.get("retry_after"), int) and not isinstance(a.get("retry_after"), bool):
        out["retry_after"] = max(0, min(a["retry_after"], 3600))
    return out


def claude_code_project_dir(root: Path, claude_home: Path | None = None) -> Path:
    """Claude Code's own transcript folder for a project root.

    Claude Code names each project's folder after its absolute path with every
    character that isn't a letter or digit replaced by "-" (so /home/me/My App
    becomes -home-me-My-App, C:\\code\\app becomes C--code-app). `root` must
    already be resolved, as watch() does. If Claude Code ever changes that scheme, the
    folder simply isn't found and this source reports nothing, like GitWatcher
    does for a non-git folder.
    """
    home = claude_home or Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    return home / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(root))


QUESTION_TAIL = 64 * 1024  # the first window of a transcript read to find a question nobody has answered
QUESTION_TAIL_MAX = 1024 * 1024  # the window doubles until a whole question line is in it, but never past this
QUESTION_MAX_AGE_S = 24 * 3600  # a transcript untouched for a day is a session that was left, not one waiting


# Why Claude Code stopped a turn on its own, by the apiError its "<synthetic>" line carries (seen in real transcripts,
# 14 Dec 2026). A kind not listed here is still an alert: "an API error".
STALL_KINDS = {
    "usage_limit_reached": "usage limit reached",
    "connection_failed": "it couldn't reach the API",
    "autocompact_thrashing": "its context kept refilling",
}


# A transcript line that holds the question tool's own call: the tool's name as a JSON value of "name", not words that mention it.
_ASK_CALL = re.compile(rb'"name"\s*:\s*"AskUserQuestion"')
# A line that is a prompt, a tool result or a turn: the only kinds that start, end or move a session on.
_TURN_LINE = re.compile(rb'"type"\s*:\s*"(?:user|assistant)"')
# The reset time in Claude Code's usage-limit text: "You've hit your 5-hour limit · resets 9:10pm (Europe/Belgrade) · …".
_RESETS = re.compile(r"\bresets\s+([^·\n]{1,60})")


# A line with a session's name: the one a person gave it (`claude -n`, /rename) or the one Claude Code wrote itself.
_TITLE_LINE = re.compile(rb'"type"\s*:\s*"(?:custom-title|ai-title)"')
_SESSION_ID = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def _epoch(v) -> float | None:
    if isinstance(v, str):
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except (ValueError, OverflowError, OSError):  # a date no clock can hold: no time, not a failed poll
            return None
    return None


def _tail_lines(path: Path, wanted: re.Pattern) -> list[bytes] | None:
    """The whole lines at the end of a transcript: the last QUESTION_TAIL bytes, the window doubling (up to
    QUESTION_TAIL_MAX) until a line matching `wanted` is in it. None when the file can't be read."""
    try:
        size = path.stat().st_size
        window = QUESTION_TAIL
        with path.open("rb") as f:
            while True:
                f.seek(max(0, size - window))
                lines = f.read(window).split(b"\n")
                if size > window:
                    lines = lines[1:]  # the first line was cut in the middle
                if size <= window or window >= QUESTION_TAIL_MAX or any(wanted.search(ln) for ln in lines):
                    return lines
                window *= 2
    except OSError:
        return None


def session_title(path: Path) -> str | None:
    """A Claude Code session's name, from the end of its transcript: the one a person gave it, else the title Claude Code
    wrote for it, the last of each: Claude Code goes on writing ai-title lines after a rename, so the last line of either
    kind would be wrong (format and order: github.com/sirmalloc/ccstatusline/issues/734). One line, masked and cut; None
    without one."""
    given = written = None
    for raw in _tail_lines(path, _TITLE_LINE) or []:
        if not _TITLE_LINE.search(raw):
            continue
        try:
            r = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        if not isinstance(r, dict):
            continue
        if isinstance(r.get("customTitle"), str) and r["customTitle"].strip():
            given = r["customTitle"]
        elif isinstance(r.get("aiTitle"), str) and r["aiTitle"].strip():
            written = r["aiTitle"]
    name = given or written
    return redact(" ".join(name.split()), 80) if name else None


def open_command(session: str) -> str | None:
    """The command that opens a session again, from any folder. None unless `session` is an id Claude Code could have made:
    someone pastes this in a shell, and a transcript's file name can be anything."""
    return f"claude --resume {session}" if _SESSION_ID.fullmatch(session) else None


def stopped_turn(path: Path) -> dict | None:
    """The stop a Claude Code session ends on, from the end of its transcript: a "<synthetic>" line marked
    isApiErrorMessage with no user or assistant line after it (the bookkeeping lines Claude Code writes after a stop
    don't count; a new prompt or a new turn does). {"kind", "text", "cwd", "at", "uuid"}; None when the session moved on, never
    stopped, or the file can't be read. The window grows like a question's until a user or assistant line is in it."""
    lines = _tail_lines(path, _TURN_LINE)
    if lines is None:
        return None
    stop = None
    for raw in lines:
        if not _TURN_LINE.search(raw):
            continue
        try:
            r = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        if not isinstance(r, dict) or r.get("type") not in ("user", "assistant"):
            continue
        if r.get("type") == "assistant" and r.get("isApiErrorMessage") is True:
            msg = r.get("message") if isinstance(r.get("message"), dict) else {}
            content = msg.get("content") if isinstance(msg.get("content"), list) else []
            stop = {"kind": r.get("apiError") if isinstance(r.get("apiError"), str) else "",
                    "text": " ".join(b["text"] for b in content if isinstance(b, dict) and isinstance(b.get("text"), str)).strip(),
                    "cwd": r.get("cwd") if isinstance(r.get("cwd"), str) else None, "at": _epoch(r.get("timestamp")),
                    "uuid": r.get("uuid") if isinstance(r.get("uuid"), str) else None}
        else:
            stop = None  # the session moved on after it
    return stop


def moved_on_since(path: Path, at: float) -> bool:
    """Whether the session's transcript has a prompt, tool result or turn newer than `at` (epoch seconds), or is
    gone or unreadable (then nothing there waits any more). A line without a readable time doesn't count."""
    lines = _tail_lines(path, _TURN_LINE)
    if lines is None:
        return True
    for raw in reversed(lines):
        if not _TURN_LINE.search(raw):
            continue
        try:
            r = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        if isinstance(r, dict) and r.get("type") in ("user", "assistant"):
            t = _epoch(r.get("timestamp"))
            if t is not None:
                return t > at
    return False


def unanswered_question(path: Path) -> dict | None:
    """The question a Claude Code session is waiting on, from the end of its transcript: an AskUserQuestion tool call
    with no tool result after it, and no later turn (a session that was killed at the question and goes on without its
    answer isn't waiting). {"id": the call's id, "question": text, "cwd": folder or None, "at": epoch or None}, the latest
    if several; None when everything asked was answered, or the file can't be read. The last QUESTION_TAIL bytes are read first; if
    no whole line in them holds a question (a long line after it can push it out) the window doubles, up to
    QUESTION_TAIL_MAX. A line that doesn't parse is skipped, and nothing but the question's own words is returned."""
    lines = _tail_lines(path, _ASK_CALL)
    if lines is None:
        return None
    pending: dict[str, dict] = {}
    cwd = None
    for raw in lines:
        if not raw.strip():
            continue
        try:
            r = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        if not isinstance(r, dict):
            continue
        if isinstance(r.get("cwd"), str):
            cwd = r["cwd"]
        msg = r.get("message") if isinstance(r.get("message"), dict) else {}
        content = msg.get("content")
        blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
        if r.get("type") == "assistant":
            turn = msg.get("id") if isinstance(msg.get("id"), str) else None  # one turn is split over lines with one id
            if turn and r.get("isSidechain") is not True:
                pending = {k: q for k, q in pending.items() if q["turn"] in (None, turn)}
            for b in blocks:
                if b.get("type") == "tool_use" and b.get("name") == "AskUserQuestion" and isinstance(b.get("id"), str):
                    qs = (b.get("input") or {}).get("questions") if isinstance(b.get("input"), dict) else None
                    qs = [q for q in qs if isinstance(q, dict)] if isinstance(qs, list) else []
                    first = qs[0].get("question") if qs and isinstance(qs[0].get("question"), str) else "a question"
                    pending[b["id"]] = {"question": first + (f" (and {len(qs) - 1} more)" if len(qs) > 1 else ""),
                                        "cwd": cwd, "at": _epoch(r.get("timestamp")), "id": b["id"], "turn": turn}
        elif r.get("type") == "user":
            for b in blocks:
                if b.get("type") == "tool_result":
                    if isinstance(b.get("tool_use_id"), str):  # a list or object there can't match, and can't be hashed
                        pending.pop(b["tool_use_id"], None)
    return list(pending.values())[-1] if pending else None


def raise_risk(alerter, tool_id: str, raw_cmd: str, ev: dict) -> None:
    """An alert when a command an AI ran is risky. Classified on the raw command (a masked secret still counts); the alert
    shows the masked one. One alert per tool call: the fingerprint is the agent's own id for it."""
    found = risks.classify(raw_cmd) if alerter is not None else None
    if not found:
        return
    alerter.raise_(risks.severity(found), "ai_commands", f"{ev['agent']} ran a risky command",
                   ev["cmd"] + "\n" + "\n".join("• " + text for _, text in found),
                   fingerprint="ai-cmd-" + str(tool_id)[:80], masked=True,
                   data={"cwd": ev["cwd"], "why": ev["why"], **({"worktree": ev["worktree"]} if "worktree" in ev else {}),
                         "actor": {"kind": "ai", "name": ev["agent"], **({"model": ev["model"]} if "model" in ev else {})}})


class ClaudeCodeWatcher:
    """AI turns from Claude Code's own session transcripts (metadata only).

    Claude Code talks to Anthropic directly on your subscription, not through
    Trioditis, so those calls never reach Trioditis's decision log. This
    tails Claude Code's per-session JSONL transcripts for the watched project
    instead (including its subagents' transcripts) and reports each finished
    assistant turn: model and token counts only. Prompt and response text are
    never read into an event.

    A session working in a git worktree under <root>/.claude/worktrees/<name>
    (background agents, `claude --worktree`) writes to that worktree's own
    transcript folder; those are tailed too, and their events carry
    "worktree": "<name>". Only worktrees that exist on disk are read, so a
    removed one, or another project whose folder name starts the same, never is.
    """

    MAX_SEEN = 20_000

    def __init__(self, root: Path, claude_home: Path | None = None):
        self.root = root
        self.claude_home = claude_home
        self.dir = claude_code_project_dir(root, claude_home)
        self.worktrees_dir = root / ".claude" / "worktrees"
        self.tails: dict[Path, Tail] = {}
        self._started = time.time(), time.monotonic()
        self._late: set[Path] = set()  # transcripts that appeared after the start, read from their first line
        self.seen: dict[str, None] = {}  # insertion-ordered, so trimming drops the oldest
        self.alerter = None  # set by watch(): risky commands the AI runs become alerts (risks.py)
        self.prompts_file: Path | None = None  # set by watch(): permission prompts the `gate notify` hook wrote down
        self._prompts_tail: Tail | None = None
        self._untimed: dict[tuple[Path, str], float] = {}  # stops whose line has no readable time -> when first seen
        for p, _ in self._transcripts():
            self.tails[p] = Tail(p)  # skip transcript history predating this watch

    def _since(self) -> float:
        """When this watch began, on the wall clock as it is now: one set back since then must not make new lines look old."""
        wall, mono = self._started
        return min(wall, time.time() - (time.monotonic() - mono)) - 1

    def available(self) -> bool:
        return self.dir.is_dir() or any(d.is_dir() for d in self.worktrees().values())

    def worktrees(self) -> dict[str, Path]:
        """Each worktree on disk under <root>/.claude/worktrees (one scandir), with its transcript folder."""
        try:
            with os.scandir(self.worktrees_dir) as it:
                names = sorted(e.name for e in it if e.is_dir())
        except OSError:  # no worktrees folder (the usual case), or it can't be read
            return {}
        return {n: claude_code_project_dir(self.worktrees_dir / n, self.claude_home) for n in names}

    def _transcripts(self) -> list[tuple[Path, str | None]]:
        """Every transcript to tail, with the worktree it belongs to (None: the root's own)."""
        folders = [(self.dir, None), *((d, n) for n, d in self.worktrees().items())]
        # <session>.jsonl, plus <session>/subagents/*.jsonl for agents it starts
        return sorted(((p, name) for d, name in folders if d.is_dir()
                       for p in [*d.glob("*.jsonl"), *d.glob("*/subagents/*.jsonl")]), key=lambda t: t[0])

    def transcript_paths(self) -> list[Path]:
        """The transcript files this watcher tails, for the Dashboard's Agents' tools lane (board.AgentTools)."""
        return [p for p, _ in self._transcripts()]

    def _events(self, line: str, subagent: bool, worktree: str | None = None, since: float | None = None) -> list[dict]:
        if '"assistant"' not in line:  # cheap pre-filter: most lines are tool results
            return []
        try:
            r = json.loads(line)
        except (ValueError, RecursionError):
            return []
        if not isinstance(r, dict) or r.get("type") != "assistant":
            return []
        at = _epoch(r.get("timestamp")) if since is not None else None
        if at is not None and at < since:  # copied by a fork or a resume, or read again after a rewrite: that work isn't new
            return []
        msg = r.get("message") if isinstance(r.get("message"), dict) else {}
        model = msg.get("model")
        model = model[:60] if isinstance(model, str) and model and not model.startswith("<") else None
        content = msg.get("content") if isinstance(msg.get("content"), list) else []
        out = [self._command(b, r.get("cwd"), subagent, worktree, model) for b in content
               if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Bash"]
        if r.get("isApiErrorMessage") is True:
            self._stall_alert(r, content, subagent, worktree)
        turn = self._event(r, subagent)
        if turn and worktree:
            turn["worktree"] = worktree[:60]
        return [e for e in [turn, *out] if e]

    def _command(self, block: dict, cwd, subagent: bool, worktree: str | None = None, model: str | None = None) -> dict | None:
        """A shell command the AI ran (its Bash tool), with the model that ran it when the transcript names one.
        Masked like typed commands; never its output."""
        bid = block.get("id")
        inp = block.get("input") if isinstance(block.get("input"), dict) else {}
        cmd = inp.get("command")
        if not isinstance(bid, str) or not bid or bid in self.seen or not isinstance(cmd, str) or not cmd.strip():
            return None
        self.seen[bid] = None
        where = "?"
        if isinstance(cwd, str) and cwd:
            try:
                rel = Path(cwd).resolve().relative_to(self.root)
                where = "." if str(rel) == "." else rel.as_posix()
            except (ValueError, OSError):
                home = str(Path.home())
                where = "~" + cwd[len(home):] if cwd.startswith(home) else cwd
        ev = {"type": "command", "cmd": redact_command(cmd, 1000), "cwd": where[:300], "actor": "ai",
              "agent": "Claude Code" + (" (subagent)" if subagent else ""),
              "why": redact(str(inp.get("description") or ""), 200) or None}
        if worktree:
            ev["worktree"] = worktree[:60]
        if model:
            ev["model"] = model
        raise_risk(self.alerter, bid, cmd, ev)
        return ev

    def _stall_alert(self, r: dict, content: list, subagent: bool, worktree: str | None) -> None:
        """Claude Code gave up a turn on its own and waits for a person: it writes a "<synthetic>" line marked
        isApiErrorMessage, with the kind in apiError (usage_limit_reached carries the reset time in its text).
        One alert per line: the fingerprint is the line's uuid, so reading the transcript again never repeats it."""
        if self.alerter is None:
            return
        msg = r.get("message") if isinstance(r.get("message"), dict) else {}
        uid = r.get("uuid") if isinstance(r.get("uuid"), str) and r.get("uuid") else msg.get("id")
        if not isinstance(uid, str) or not uid or ("stall-" + uid) in self.seen:
            return
        self.seen["stall-" + uid] = None
        kind = r.get("apiError") if isinstance(r.get("apiError"), str) else ""
        text = " ".join(b["text"] for b in content if isinstance(b, dict) and isinstance(b.get("text"), str)).strip()
        agent = "Claude Code" + (" (subagent)" if subagent else "")
        session = r.get("sessionId") if isinstance(r.get("sessionId"), str) else ""
        cwd = r.get("cwd") if isinstance(r.get("cwd"), str) else ""
        self.alerter.raise_("medium", "stalls", f"{agent} stopped: {STALL_KINDS.get(kind, 'an API error')}",
                            redact(text, 300) or "It wrote no reason.", fingerprint="stall-" + uid[:80],
                            data={"session": session[:100], "cwd": redact_path(cwd, 500), "kind": kind[:60],
                                  **({"worktree": worktree[:60]} if worktree else {}),
                                  "actor": {"kind": "ai", "name": agent}})

    def _event(self, r: dict, subagent: bool) -> dict | None:
        msg = r.get("message") if isinstance(r.get("message"), dict) else {}
        mid, model = msg.get("id"), msg.get("model")
        # One message is split over several lines (one per content block); count it once.
        # "<synthetic>" marks messages Claude Code wrote itself (errors, notices), not a model call.
        if not isinstance(mid, str) or not mid or not isinstance(model, str) or model.startswith("<") or mid in self.seen:
            return None
        self.seen[mid] = None
        if len(self.seen) > self.MAX_SEEN:
            for old in list(self.seen)[: self.MAX_SEEN // 2]:
                del self.seen[old]
        usage = msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
        tin, tout = usage.get("input_tokens"), usage.get("output_tokens")
        written, cached = (n if isinstance(n, int) and not isinstance(n, bool) else 0
                           for n in (usage.get("cache_creation_input_tokens"), usage.get("cache_read_input_tokens")))
        return {
            "type": "ai_call",
            "route": "claude-code" + (" (subagent)" if subagent else ""),
            "model": model[:60],
            "local": False,
            "subscription": True,
            "status": 200,
            "latency_ms": None,
            # Everything the model read this turn; the cached share is re-read context, cheaper to serve.
            "tokens_in": tin + written + cached if isinstance(tin, int) else None,
            "tokens_cached": cached if isinstance(tin, int) else None,
            "tokens_out": tout if isinstance(tout, int) else None,
            "cost": None,
            "sensitive": [],
            "fallbacks": 0,
        }

    def waiting_questions(self, now: float | None = None) -> list[dict]:
        """Sessions of this project (and its worktrees) that wait on a question Claude asked, newest first. Read only:
        the question is masked and cut, and a session whose transcript hasn't moved for a day isn't waiting, it was left.
        A resumed or forked session's copy of a question (same call id, time and text) is the same question: it is listed
        once, under the transcript untouched the longest, because the copy was made after the session stopped to ask."""
        now = time.time() if now is None else now
        found: dict[tuple, tuple[float, dict]] = {}  # (call id, time, text) -> when its transcript was touched, its row
        for p, worktree in self._transcripts():
            if p.parent.name == "subagents":  # a subagent can't ask a person
                continue
            try:
                touched = p.stat().st_mtime
            except OSError:
                continue
            q = unanswered_question(p) if now - touched <= QUESTION_MAX_AGE_S else None
            key = (q["id"], q["at"], q["question"]) if q else None  # not the id alone: nothing promises it is unique
            if q and touched <= found.get(key, (touched,))[0]:
                found[key] = (touched, {"session": p.stem[:100], "worktree": worktree, "cwd": (q["cwd"] or "")[:500],
                            "question": redact(q["question"], 300), "at": q["at"] or touched,
                            "title": session_title(p), "open": open_command(p.stem)})
        return sorted((r for _, r in found.values()), key=lambda r: -r["at"])[:20]

    def waiting_stalls(self, now: float | None = None) -> list[dict]:
        """Sessions of this project (and its worktrees) that Claude Code stopped on its own (a usage limit, an API error)
        and that nobody has moved on since, newest first. Read only, masked and cut like the questions; a transcript
        untouched for a day was left. A subagent's stop is left out: its session goes on or stops on its own line.
        A transcript can hold a copy of another's stop line, same uuid (a resumed session): that stop is listed once,
        under the transcript touched last."""
        now = time.time() if now is None else now
        found = []
        for p, worktree in self._transcripts():
            if p.parent.name == "subagents":
                continue
            try:
                touched = p.stat().st_mtime
            except OSError:
                continue
            s = stopped_turn(p) if now - touched <= QUESTION_MAX_AGE_S else None
            if s:
                found.append((touched, p, worktree, s))
        # A stop line without a readable time takes its file's modified time, kept from the first look: the bookkeeping
        # lines Claude Code writes later move the file's time, and the stop's team id is made from this one.
        self._untimed = {(p, s["uuid"] or s["text"]): self._untimed.get((p, s["uuid"] or s["text"]), touched)
                         for touched, p, _, s in found if not s["at"]}
        out, listed = [], set()
        for _, p, worktree, s in sorted(found, key=lambda f: -f[0]):
            if s["uuid"]:
                if s["uuid"] in listed:
                    continue
                listed.add(s["uuid"])
            resets = _RESETS.search(s["text"])
            out.append({"session": p.stem[:100], "worktree": worktree, "cwd": redact_path(s["cwd"] or "", 500),
                        "kind": s["kind"][:60], "reason": STALL_KINDS.get(s["kind"], "an API error"),
                        "detail": redact(s["text"], 300) or "It wrote no reason.",
                        "resets": resets.group(1).strip()[:60] if resets else None, "at": s["at"] or self._untimed[(p, s["uuid"] or s["text"])],
                        "title": session_title(p), "open": open_command(p.stem)})
        return sorted(out, key=lambda r: -r["at"])[:20]

    def _owner(self, transcript: str) -> tuple[bool, str | None]:
        """(is it a session of this project, its worktree) for a transcript path the hook wrote down; a subagent's
        isn't, since a subagent's prompt waits in its parent's session."""
        p = Path(transcript)
        if p.suffix != ".jsonl":
            return False, None
        if p.parent == self.dir:
            return True, None
        for name, d in self.worktrees().items():
            if p.parent == d:
                return True, name
        return False, None

    def _prompt_alerts(self) -> None:
        """One "stalls" alert per permission prompt of this project that the hook wrote since the last poll."""
        if self.prompts_file is None or self.alerter is None:
            return
        if self._prompts_tail is None or self._prompts_tail.path != self.prompts_file:
            self._prompts_tail = Tail(self.prompts_file)  # from now on: prompts before this watch are only listed
        for line in self._prompts_tail.lines():
            try:
                r = json.loads(line)
            except (ValueError, RecursionError):  # not JSON, or nested past what the parser can hold
                continue
            if not isinstance(r, dict) or not isinstance(r.get("transcript"), str):
                continue
            if isinstance(r.get("at"), (int, float)) and r["at"] < self._since():
                continue  # from before this watch: the file was trimmed, so the tail began again at its start
            mine, worktree = self._owner(r["transcript"])
            key = f"perm-{r.get('session')}-{r.get('at')}"[:120]
            if not mine or key in self.seen:
                continue
            self.seen[key] = None
            cwd = r.get("cwd") if isinstance(r.get("cwd"), str) else ""
            self.alerter.raise_("medium", "stalls", "Claude Code waits for a permission answer",
                                redact(str(r.get("message") or ""), 300) or "Claude needs your permission",
                                fingerprint=key, data={"session": str(r.get("session") or "")[:100], "cwd": redact_path(cwd, 500),
                                                       "kind": "permission_prompt", **({"worktree": worktree[:60]} if worktree else {}),
                                                       "actor": {"kind": "ai", "name": "Claude Code"}})

    def waiting_permissions(self, now: float | None = None) -> list[dict]:
        """Sessions of this project (and its worktrees) waiting on a permission prompt, newest first: the latest prompt
        the hook wrote down for each session, while its transcript has no prompt, tool result or turn newer than it.
        Read only, masked and cut like the questions; a prompt older than a day was left. An approved tool that runs
        long stays listed until it finishes: no hook fires on the answer, and its result is the first sign of it."""
        now = time.time() if now is None else now
        latest: dict[str, dict] = {}
        for r in permission_prompts.read(self.prompts_file):
            if now - r["at"] <= QUESTION_MAX_AGE_S:
                latest[r["transcript"]] = r  # oldest first, so the newest of each session wins
        out = []
        for transcript, r in latest.items():
            mine, worktree = self._owner(transcript)
            if mine and not moved_on_since(Path(transcript), r["at"]):
                out.append({"session": str(r.get("session") or Path(transcript).stem)[:100], "worktree": worktree,
                            "cwd": redact_path(str(r.get("cwd") or ""), 500), "message": redact(str(r.get("message") or ""), 300),
                            "at": r["at"], "title": session_title(Path(transcript)), "open": open_command(Path(transcript).stem)})
        return sorted(out, key=lambda r: -r["at"])[:20]

    def poll(self) -> list[dict]:
        self._prompt_alerts()
        events = []
        current = self._transcripts()
        live = {p for p, _ in current}
        for gone in [p for p in self.tails if p not in live]:
            self._late.discard(gone)
            del self.tails[gone]  # its worktree was removed (or the file deleted): stop tailing it
        for p, worktree in current:
            if p not in self.tails:
                t = Tail(p)
                t.offset = 0  # a transcript that started after we began watching: read it all (but see _events)
                self._late.add(p)
                self.tails[p] = t
            sub = p.parent.name == "subagents"
            lines = self.tails[p].lines()  # first: it notices a rewritten file
            since = self._since() if p in self._late or self.tails[p].restarted else None
            for line in lines:
                try:
                    events.extend(self._events(line, sub, worktree, since))
                except (TypeError, AttributeError, ValueError):
                    continue  # a line of the wrong shape: skip it, keep the turns after it
        return events
