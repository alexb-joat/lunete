# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""python -m lunete [watch|hook|sessions]"""

from __future__ import annotations

import sys

if __name__ == "__main__" and sys.argv[1:3] == ["gate", "check"]:
    # Claude Code runs `python3 -m lunete gate check` before every Bash command: answer it before the rest of Lunete
    # is imported (about 60 ms against 120 to 160), and leave everything below untouched for every other command.
    # A crash here would exit 1, which Claude Code treats as "no objection" and runs the command. So whatever goes
    # wrong, even the import, ends in a deny on stdout and exit 0. (The same text is gate_hook.LAST_RESORT; a test
    # checks they match.)
    try:
        from .gate_hook import main as _gate_check

        _code = _gate_check(sys.argv[3:])
    except Exception:
        # One literal, matching gate_hook.LAST_RESORT: tests/test_gate_fixes.py looks for the whole text in this file.
        print('{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "The approval check in Lunete failed, so nobody could approve this; start Lunete or run it yourself."}, "decision": "block", "reason": "The approval check in Lunete failed, so nobody could approve this; start Lunete or run it yourself."}')  # noqa: E501
        _code = 0
    sys.exit(_code)

import argparse
import errno
import json
import os
import platform
import re
import shlex
import socket
import subprocess
import threading
import time
import webbrowser
from pathlib import Path, PureWindowsPath

from . import __version__, deprecated, env, me, permission_prompts
from . import terminal as term
from .alerts import Acks, Alerter, PersistenceWatcher, SystemLogWatcher, TrioditisSecurityWatcher
from .auth import Owner, issue_pair_code, rotate_key, write_private
from .codex import CodexWatcher
from .cost_alerts import CostWatcher
from .poller import health_of, start_all
from .server import NICE_HOST, AlertsContext, Hub, UsageContext, list_sessions, load_history, serve
from .settings import Settings
from .sources import ClaudeCodeWatcher, CommandWatcher, FileWatcher, GitWatcher, TrioditisWatcher, load_prices
from .sso import PROVIDERS, Sso, SsoError
from .sync import Syncer, start_worker
from .usage import ClaudeUsage, shown_path, trioditis_home

HOOKS = {
    "bash": r'''
# --- Lunete: record terminal commands (local file, owner-only) ---
# Commands that start with a space are not recorded (Ubuntu's default HISTCONTROL).
__arcade_last=$(HISTTIMEFORMAT= builtin history 1 | awk '{print $1}')
__arcade_log() {
  local h n c f="${LUNETE_HOME:-${HLIDSKJALV_HOME:-${ARCADE_HOME:-$HOME/.lunete}}}/commands.log"
  h=$(HISTTIMEFORMAT= builtin history 1) || return
  read -r n c <<<"$h"
  { [ -z "$c" ] || [ "$n" = "$__arcade_last" ]; } && return
  __arcade_last=$n
  [ -f "$f" ] || ( umask 077; mkdir -p "${f%/*}"; : >> "$f" )
  printf '%s\t%s\t%s\n' "$(date +%s)" "$PWD" "$c" >> "$f"
}
case ";$PROMPT_COMMAND;" in *";__arcade_log;"*) ;; *) PROMPT_COMMAND="__arcade_log${PROMPT_COMMAND:+;$PROMPT_COMMAND}";; esac
# --- end Lunete ---
''',
    "zsh": r'''
# --- Lunete: record terminal commands (local file, owner-only) ---
setopt HIST_IGNORE_SPACE   # commands starting with a space are not recorded
__arcade_last=$(fc -l -1 2>/dev/null | awk '{print $1}')
__arcade_log() {
  local h n c f="${LUNETE_HOME:-${HLIDSKJALV_HOME:-${ARCADE_HOME:-$HOME/.lunete}}}/commands.log"
  h=$(fc -l -1 2>/dev/null) || return
  read -r n c <<<"$h"
  [[ -z "$c" || "$n" == "$__arcade_last" ]] && return
  __arcade_last=$n
  [[ -f "$f" ]] || ( umask 077; mkdir -p "${f:h}"; : >> "$f" )
  printf '%s\t%s\t%s\n' "$(date +%s)" "$PWD" "$c" >> "$f"
}
autoload -Uz add-zsh-hook && add-zsh-hook precmd __arcade_log
# --- end Lunete ---
''',
    "powershell": r'''
# --- Lunete: record terminal commands (local file in your profile folder) ---
# Commands that start with a space are not recorded.
$global:__LuneteLastId = -1
$global:__LuneteOriginalPrompt = $function:prompt
function global:prompt {
  $h = Get-History -Count 1
  if ($h -and $h.Id -ne $global:__LuneteLastId -and -not $h.CommandLine.StartsWith(' ')) {
    $global:__LuneteLastId = $h.Id
    $dir = $env:LUNETE_HOME; if (-not $dir) { $dir = $env:HLIDSKJALV_HOME }; if (-not $dir) { $dir = $env:ARCADE_HOME }
    if (-not $dir) { $dir = Join-Path $HOME '.lunete' }
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    $ts = [DateTimeOffset]::Now.ToUnixTimeSeconds()
    $line = "$ts`t$($PWD.Path)`t$($h.CommandLine -replace "`r?`n", ' ')"
    Add-Content -Path (Join-Path $dir 'commands.log') -Value $line -Encoding utf8
  }
  & $global:__LuneteOriginalPrompt
}
# --- end Lunete ---
''',
}


GUIDE = "https://github.com/alexb-joat/lunete/blob/main/docs/guide.md"  # docs/ isn't in the wheel, so tips give the address


def _move_leaving_link(old: Path, new: Path) -> Path:
    """Move `old` to `new` and leave a symlink at `old`; returns the folder to use. Without the
    link, old shell hooks would make a fresh `old` and their commands would go missing, so a
    move whose link fails is undone."""
    try:
        os.rename(old, new)
    except OSError:
        return old
    try:
        os.symlink(new, old, target_is_directory=True)
    except OSError:
        try:
            os.rename(new, old)
            return old
        except OSError:
            return new  # moved and can't be moved back: the new folder is the one that holds the data
    return new


def data_home() -> Path:
    """$LUNETE_HOME (or the older $HLIDSKJALV_HOME or $ARCADE_HOME), else ~/.lunete.

    An existing ~/.hlidskjalv (0.4) or ~/.arcade (0.2) folder is moved to ~/.lunete once, with a
    symlink left at the old path, so installed shell hooks and the programs that write there
    (Trioditis's metrics and adopted values, for one) keep working. If the folder can't be moved,
    or no link can be left behind (Windows without symlink rights), the old folder is used."""
    given = env("HOME")
    if given:
        home = Path(given)
    else:
        home = Path.home() / ".lunete"
        for old in (Path.home() / ".hlidskjalv", Path.home() / ".arcade"):
            if not home.exists() and old.is_dir() and not old.is_symlink():
                home = _move_leaving_link(old, home)
                break
    home.mkdir(parents=True, exist_ok=True)
    (home / "sessions").mkdir(exist_ok=True)
    if os.name == "posix":
        os.chmod(home, 0o700)
        os.chmod(home / "sessions", 0o700)
    return home


def prune(sessions: Path, keep: int) -> None:
    for old in [s["id"] for s in list_sessions(sessions)][keep:]:
        try:
            (sessions / old).unlink()
        except OSError:
            pass


def check_folder(folder: Path) -> None:
    home = Path.home().resolve()
    if folder == home or folder == Path(folder.anchor):
        sys.exit(f"Pick a project folder (not your whole home folder or drive): {folder}")
    if folder.is_file():
        sys.exit(f"{folder} is a file. Give the project folder it is in: {folder.parent}")
    if not folder.is_dir():
        sys.exit(f"There is no folder {folder}. Give the path of a project folder that exists.")


def _quote(arg: str) -> str:
    return subprocess.list2cmdline([arg]) if os.name == "nt" else shlex.quote(arg)


def port_number(text: str) -> int:
    try:
        port = int(text)
    except ValueError:
        port = 0
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError(f"{text!r} is not a port: give a number from 1 to 65535")
    return port


def default_port() -> int:
    """$LUNETE_PORT, else 8788. Read only by the commands that use a port."""
    try:
        return port_number(env("PORT") or "8788")
    except argparse.ArgumentTypeError as e:
        sys.exit(f"LUNETE_PORT: {e}")


def _try_port(port: int) -> None:
    """Bind the port as the server will, and let it go. OSError says why it can't be had."""
    with socket.socket() as s:
        if os.name == "nt":  # there SO_REUSEADDR would let two programs share the port
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # a port closed a moment ago is free
        s.bind(("127.0.0.1", port))


def _free_port(start: int) -> int | None:
    for port in range(start, min(start + 50, 65536)):
        try:
            _try_port(port)
        except OSError:
            continue
        return port
    return None


def check_port(port: int, folder: Path) -> None:
    """Stop with the reason and the next step when the port can't be had, before anything is written."""
    for last in ((False, False, False, True) if os.name == "nt" else (True,)):  # Windows: a restart overlaps the old process briefly
        try:
            return _try_port(port)
        except PermissionError:
            why, other = f"Port {port} needs administrator rights, or this system keeps it for itself.", _free_port(8788)
            break
        except OSError as e:
            if e.errno != errno.EADDRINUSE:
                sys.exit(f"Port {port} can't be used: {e.strerror or e}")
            why, other = f"Port {port} is already in use, by another program or by a Lunete that is still running.", _free_port(port + 1)
            if not last:
                time.sleep(0.5)
    sys.exit(why + (f" Start on another port:\n  {me()} watch {_quote(str(folder))} --port {other}" if other else ""))


def trioditis_prices(home: Path) -> dict:
    """Per-model prices from Trioditis's prices.json (usage.trioditis_home); {} when there is none."""
    return load_prices(trioditis_home(home) / "prices.json")


def watch(args, argv: list[str]) -> None:
    root = Path(args.folder).expanduser().resolve()
    check_folder(root)
    port = args.port = args.port or default_port()
    check_port(port, root)
    home = data_home()
    sessions = home / "sessions"
    prune(sessions, max(args.keep - 1, 0))
    owner = Owner(home)
    settings = Settings(home / "settings.json")
    Syncer(home, settings).adopt_carried()  # first run after an upgrade: before the sources read their settings
    prefs = settings.data

    # Command-line flags win; otherwise Settings decide.
    sb_log = (args.trioditis_log or (env("TRIODITIS_LOG"))
              or prefs["sources"]["trioditis_log"])
    sb_path = Path(sb_log).expanduser().resolve() if sb_log else None
    files = FileWatcher(root, skip_dirs=set(prefs["sources"]["skip_dirs"]))
    git = GitWatcher(root, folder_only=prefs["sources"]["git_folder_only"])
    cmds = CommandWatcher(root, home / "commands.log")
    ai = TrioditisWatcher(sb_path, trioditis_prices(home))
    claude_code = ClaudeCodeWatcher(root) if prefs["sources"]["claude_code"] else None

    codex = CodexWatcher(root) if prefs["sources"]["codex"] else None

    snapshot = files.snapshot()
    git.prime()
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", root.name)[:60] or "project"
    meta = {
        "git": git.available(), "branch": git.branch,
        "commands_hook": (home / "commands.log").exists(),
        "trioditis": bool(sb_path and sb_path.exists()),
        # the folder the page's tips name for prices.json and budget.json, with / on every system
        "trioditis_home": Path(shown_path(trioditis_home(home))).as_posix(),
        "claude_code": bool(claude_code and claude_code.available()),
        "codex": bool(codex and codex.available()),
        "terminal": bool((args.terminal or prefs["features"]["terminal"]) and term.supported()),
        "truncated": files.truncated, "files_total": files.total, "version": __version__,
    }
    session_path = sessions / f"{time.strftime('%Y%m%d-%H%M%S')}-{name}.jsonl"
    # The live view continues from recent sessions.
    hub = Hub(root.name, snapshot, session_path, meta, history=load_history(sessions))
    hub.folder = root

    # Alerts: things you didn't do yourself (see alerts.py). Each source can be switched off in Settings.
    alerter = Alerter(hub.publish, settings, home / "alerts.jsonl")
    if codex is not None:
        codex.alerter = alerter
    if claude_code is not None:
        claude_code.prompts_file = home / permission_prompts.FILE  # written by the `gate notify` hook
        claude_code.alerter = alerter  # a risky command Claude Code runs is an alert, counted by `status`
    persistence = PersistenceWatcher(root, alerter, expected=home / "expected.json")
    syslog = SystemLogWatcher(alerter)
    sb_security = TrioditisSecurityWatcher(sb_path.parent / "security.jsonl" if sb_path else None, alerter)
    cost = CostWatcher(home, alerter)
    alerts_ctx = AlertsContext(alerter, home / "alerts.jsonl", Acks(home / "alerts-ack.json"),
                               lambda: {"available": syslog.available, "why": syslog.why})

    # One thread per source, each on its own cadence; a slow one never holds the others back.
    pollers = start_all({
        "files": files, "git": git, "commands": cmds, "trioditis": ai, "claude_code": claude_code, "codex": codex,
        "persistence": persistence, "system_log": syslog, "security": sb_security, "cost": cost,
    }, args.interval, hub.publish)
    hub.health = lambda: health_of(pollers)

    def restart():
        """Start over with the same command line (new settings apply); same PID under systemd."""
        again = [a for a in argv if a != "--no-open"] + ["--no-open"]
        os.execv(sys.executable, [sys.executable, "-m", "lunete", *again])

    shell = term.Terminal(root, owner, lambda sev, title, detail, fp: alerter.raise_(sev, "refused_access", title, detail, fingerprint=fp),
                          lambda sev, source, title, detail, fp, expected: alerter.raise_(sev, source, title, detail, fingerprint=fp, expected=expected),
                          lambda: bool(settings.data["features"]["terminal_root"])) if meta["terminal"] else None
    usage_ctx = UsageContext(home, ClaudeUsage(claude_code.dir, worktrees=claude_code.worktrees) if claude_code else None)
    if usage_ctx.claude:
        usage_ctx.claude.plan = ClaudeUsage(claude_code.dir, all_projects=True)  # account-wide windows, cached separately
    syncer = Syncer(home, settings, alerter)  # settings between your computers (opt-in)
    start_worker(syncer)
    from . import team as team_view
    team = team_view.Team(home, stalls=claude_code.waiting_stalls if claude_code else None,
                          permissions=claude_code.waiting_permissions if claude_code else None, alerter=alerter, folder=root)
    team_view.start_worker(team)  # your stopped agents shared with your team through a folder (opt-in)
    sso = Sso(home, alerter)  # sign in with GitHub or Google to pair (opt-in)
    from . import personal
    from .gate import Gate
    gate = Gate(home, wait=lambda: settings.data["approvals"]["wait_seconds"], publish=hub.publish,
                questions=claude_code.waiting_questions if claude_code else None,
                stalls=claude_code.waiting_stalls if claude_code else None,
                permissions=claude_code.waiting_permissions if claude_code else None,
                page_away=hub.page_away, page_url=f"http://127.0.0.1:{args.port}/",
                warn=lambda sev, title, detail, fp: alerter.raise_(sev, "security", title, detail, fingerprint=fp),
                transcripts=claude_code.dir.parent if claude_code else None)  # a risky command waits for a person; then, how it ended
    from . import usage as usage_mod
    from .board import AgentTools, Board, Outside, TeamLane
    from .nodes import Nodes
    nodes = Nodes(args.port, lambda: settings.data["nodes"]["ninshubur_url"])
    plan = ClaudeUsage(claude_code.dir, all_projects=True) if claude_code else None  # its own cache: read on the board's thread

    def plan_windows():
        anchor = settings.data.get("usage", {}).get("week_anchor")
        return plan.windows(week_anchor=usage_mod._epoch(anchor) if anchor else None) if plan else None
    outside = Outside(metrics=lambda: usage_ctx.trioditis() / "metrics.db", budget=lambda: usage_mod.budget(usage_ctx.trioditis()),
                      accounts=lambda: usage_mod.accounts(usage_ctx.trioditis()), windows=plan_windows,
                      stalls=claude_code.waiting_stalls if claude_code else list,
                      repos=lambda: settings.data.get("runs", {}).get("remote_repos") or [])
    board = Board(nodes, lambda: usage_ctx.trioditis() / "metrics.db",  # the Dashboard's hour of history, in memory only
                  tools=AgentTools(claude_code.transcript_paths) if claude_code else None, outside=outside,
                  team=TeamLane(team.members))
    team.board = board.summary  # this computer's four counts travel in its team file (only while the team view is on)
    board.start()
    httpd = serve(hub, sessions, args.port, shell, owner, settings, restart, alerts_ctx, usage_ctx, syncer, sso,
                  nodes=nodes, changes=personal.path(home), gate=gate, team=team, board=board)
    gate.settle()  # after serve(): with the port taken this start ends there, and the Lunete that has it may be holding commands
    write_private(home / "server.json", json.dumps({
        "port": args.port, "pid": os.getpid(), "folder": str(root), "version": __version__,
        "started": time.time()}))
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Lunete is watching {root}")
    print(f"  open {url}   (Ctrl+C to stop)")
    print(f"  same page, friendlier address in Chrome, Edge or Firefox: http://{NICE_HOST}:{args.port}/")
    if not args.no_open:
        url += f"#pair={owner.launch_code()}"  # one use: pairs this browser for settings and the terminal
    else:
        print("  to pair a browser (needed for settings and the terminal): your password in Settings > Pairing,"
              f" or: {me()} pair")
    if damage := owner.totp_damage():
        print(f"  note: two-factor is on, but {damage}")
    if shell:
        print("  terminal: ON (a real shell in this folder, in the Terminal tab)"
              + (" · root allowed" if prefs["features"]["terminal_root"] else " · no root") * (platform.system() == "Linux"))
    elif args.terminal or prefs["features"]["terminal"]:
        print("  note: the in-browser terminal needs Linux, macOS or Windows 10 (1809+); it stays off on this system")
    from . import gate_install
    # beside the page, never before it: a project's file, which may be a stranger's, can take long to check
    threading.Thread(target=gate_install.warn_old_hook, args=(gate_install.default_settings_path(), home, alerter),
                     kwargs={"out": lambda line: print(line, flush=True), "folder": root}, daemon=True).start()
    if settings.trouble:  # said here too: without sync nothing else did
        kept = "Defaults stand in for what can't be used, and a save from the page first keeps a copy of the file."
        print(f"  note: {settings.trouble}. {kept}")
        alerter.raise_("medium", "security", "Some of your settings can't be read", f"{settings.trouble}. {kept}",
                       fingerprint="settings-unreadable")
    if files.truncated:
        print(f"  note: {files.total:,} files; showing the first {len(snapshot):,}. Leave folders out in Settings > Watching > Skip folders")
    if not meta["commands_hook"]:
        print(f"  tip: terminal commands aren't recorded yet; how to: {GUIDE}#your-terminal-commands")
    if sb_log and not meta["trioditis"]:
        print(f"  note: Trioditis log not found yet at {sb_path}; it appears after the first AI call")
    if claude_code and not meta["claude_code"]:
        print("  tip: no Claude Code session transcripts found for this folder yet; run `claude` here to see its AI steps too")
    if not args.no_open:
        open_page(url)
    if args.until_stdin_closes:
        threading.Thread(target=_stop_with_stdin, args=(httpd,), daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    print("\nSaved this session for Replay.")


def _stop_with_stdin(httpd) -> None:
    """The desktop app holds the other end: it closes when the app quits, and also when the app crashes."""
    try:
        while os.read(0, 4096):
            pass
    except OSError:  # no standard input at all
        pass
    httpd.shutdown()


def open_page(url: str) -> None:
    """Open the page; when there is no browser to open (a server, a container), say how to pair one later."""
    if not webbrowser.open(url):
        print(f"  note: no browser opened here. Open the address above yourself; to pair that browser, run: {me()} pair")


def status_text(home: Path) -> str:
    """The usage panel, for the terminal: plan windows, spend, alerts, services."""
    from . import usage as u
    from .alerts import Acks, read_history
    from .autostart import status as auto_status
    from .cost_alerts import u_money
    from .sources import claude_code_project_dir
    lines = []
    cc = claude_code_project_dir(Path.cwd())
    w = u.ClaudeUsage(cc, all_projects=True).windows()
    prefs = Settings(home / "settings.json").data
    anchor = prefs.get("usage", {}).get("week_anchor")
    if anchor:
        w = u.ClaudeUsage(cc, all_projects=True).windows(week_anchor=u._epoch(anchor))
    lines.append("Claude plan (estimate from Claude Code transcripts on this computer)")
    for key, label in (("session", "Session (5h)"), ("week", "Weekly (7d)")):
        x = w.get(key) or {}
        if x.get("active"):
            left = x["resets_at"] - time.time()
            fam = ", ".join(f"{k} {v / 1e6:.1f}M" for k, v in (x.get("by_family") or {}).items())
            lines.append(f"  {label:<13} {x['turns']:>4} turns  {(x['in'] + x['out']) / 1e6:6.1f}M tokens  "
                         f"resets in {left / 3600:.1f} h   [{fam}]")
        else:
            lines.append(f"  {label:<13} no active window")
    trioditis = u.trioditis_home(home)
    b = u.budget(trioditis)
    if b.get("available"):
        def _of_cap(cap):
            return "(no cap)" if cap is None else f"of {u_money(cap)}"
        lines.append("Trioditis spend")
        if b.get("problem"):
            lines.append(f"  cloud calls are held: {b['problem']}")
        lines.append(f"  today      {u_money(b['today']):>8} {_of_cap(b['caps']['daily_usd'])}")
        lines.append(f"  this month {u_money(b['month']):>8} {_of_cap(b['caps']['monthly_usd'])}")
        for name, p in sorted((b.get("providers") or {}).items()):
            caps = p.get("caps") or {}
            cap = f" of {u_money(caps['monthly_usd'])}" if "monthly_usd" in caps else ""
            lines.append(f"  {name:<10} {u_money(p['month']):>8}{cap} this month, {p['calls_month']} calls")
        for lim in b.get("limits") or []:
            if lim.get("remaining") is not None:
                lines.append(f"  {lim['provider']} {lim['name'].replace('_', ' ')}: {lim['remaining']:,} left"
                             + (f" of {lim['limit']:,}" if lim.get("limit") else ""))
    if b.get("problem") and not b.get("available"):  # no call recorded yet, so no spend section to say it in
        lines.append(f"Trioditis: cloud calls are held: {b['problem']}")
    acct = u.accounts(trioditis)
    for name, a in sorted((acct.get("providers") or {}).items()):
        if not a.get("error") and a.get("limit") is not None:
            lines.append(f"  {name}: {a.get('label', 'account')} {u_money(a['used'])} of {u_money(a['limit'])}")
    acks = set(Acks(home / "alerts-ack.json").ids)
    unread = [a for a in read_history(home / "alerts.jsonl") if not a.get("expected") and a.get("uid") not in acks]
    worst = max((a["severity"] for a in unread), default=None, key=lambda s: ["info", "medium", "high", "critical"].index(s))
    lines.append(f"Alerts: {len(unread)} unread" + (f", highest {worst}" if worst else ""))
    for a in unread[-3:]:
        lines.append(f"  [{a['severity']}] {a['title']}")
    st = auto_status(home, logs=0)
    for s in st.get("services", []):
        lines.append(f"{s['app']}: " + ("running" if s.get("active") else "on, not running" if s.get("enabled") else "not set to start at login"))
    return "\n".join(lines)


def password(args) -> None:
    """Set or remove the pairing password (asked for twice, never shown)."""
    import getpass
    owner = Owner(data_home())
    if args.clear:
        owner.set_password(None)
        print(f"Password removed. Browsers now pair with a one-time link only ({me()} pair).")
        return
    pw = getpass.getpass("New password (at least 8 characters): ")
    if pw != getpass.getpass("Again: "):
        sys.exit("They differ; nothing changed.")
    try:
        owner.set_password(pw)
    except ValueError as e:
        sys.exit(f"Nothing changed: {e}")
    print("Password set. In the browser: Settings > Pairing > enter it. Already paired browsers stay paired.")


def two_factor(args) -> None:
    """Authenticator-app codes for pairing: setup, status, or the emergency off switch."""
    owner = Owner(data_home())
    if args.action == "status":
        damage = owner.totp_damage()
        print("two-factor: " + (f"ON, but {damage}." if damage else "ON (authenticator app)" if owner.totp_enabled() else "off"))
    elif args.action == "off":
        owner.totp_disable()
        if owner.totp_enabled():
            sys.exit(f"Two-factor is still on: {owner.totp_file} can't be removed. Remove it by hand.")
        print("Two-factor authentication is off. Pairing with the password alone works again.")
    else:
        import getpass
        import socket
        if damage := owner.totp_damage():
            sys.exit(f"Two-factor is on, but {damage}.")
        if owner.totp_enabled():
            sys.exit(f"Already set up. Run `{me()} 2fa off` first to start over.")
        d = owner.totp_begin(f"{getpass.getuser()}@{socket.gethostname()}")
        print("In your authenticator app, add an account by entering this key (or scan the QR code in Settings > Pairing):")
        print(f"  {d['secret']}\n  {d['uri']}")
        codes = owner.totp_confirm(input("Code the app shows now: ").strip())
        if codes is None:
            sys.exit("That code didn't match; nothing changed.")
        print("Two-factor authentication is on. Recovery codes (each works once; keep them somewhere safe):")
        print("  " + "  ".join(codes))


def sso_cmd(args) -> None:
    """Sign in with GitHub or Google: status | configure | link | unlink."""
    sso = Sso(data_home())
    if args.action == "status":
        for st in sso.status().values():
            print(f"{st['name']}: " + ("not set up" if not st["configured"] else f"linked as {st['linked']}" if st["linked"] else "set up, nothing linked"))
        return
    provider = (args.provider or "").lower()
    if provider not in PROVIDERS:
        sys.exit("Which provider? github or google")
    try:
        if args.action == "configure":
            secret = None
            if PROVIDERS[provider]["secret"]:
                import getpass
                secret = getpass.getpass(f"{PROVIDERS[provider]['name']} client secret (shown nowhere): ")
            sso.configure(provider, args.client_id or input("Client id: "), secret)
            print(f"{PROVIDERS[provider]['name']} is set up. Link your account: {me()} sso link {provider}")
        elif args.action == "unlink":
            sso.unlink(provider)
            print("Unlinked.")
        else:
            flow = sso.start(provider, "link")
            print(f"Open {flow['uri']} and enter this code: {flow['user_code']}   (valid {flow['expires_in'] // 60} min)")
            while (st := sso.poll(flow["id"]))["status"] == "pending":
                time.sleep(2)
            if st["status"] != "ok":
                sys.exit(f"Not linked: {st['why']}")
            print(f"Linked as {st['identity']}. Any browser on this computer can now pair by signing in with {PROVIDERS[provider]['name']}.")
    except SsoError as e:
        sys.exit(f"Not done: {e}")


def sync_cmd(args) -> None:
    """Sync between computers: status, or push and pull now."""
    home = data_home()
    syncer = Syncer(home, Settings(home / "settings.json"))
    if not syncer.configured:
        print("sync: off (set it up in Settings > Sync)")
        return
    if args.action == "now":
        try:
            syncer.sync_now()
        except Exception as e:
            sys.exit(f"sync failed: {e}")
    st = syncer.status()
    def when(t):
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else "never"
    print(f"sync: {st['where']} as '{st['device']}'")
    print(f"  last push {when(st['last_push'])}, last pull {when(st['last_pull'])}" + (f", error: {st['last_error']}" if st["last_error"] else ""))
    for name, d in st["devices"].items():
        print(f"  other computer '{name}': last sent something {when(d['updated'])}")


def _answers(port: int) -> bool:
    """True if a Lunete replies on 127.0.0.1:port; another program there, or a bare TCP connect, doesn't count."""
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", "/api/sso")
        return "providers" in json.loads(conn.getresponse().read(65536))
    except (OSError, http.client.HTTPException, ValueError, TypeError, RecursionError):
        return False
    finally:
        conn.close()


def pair(args) -> None:
    home = data_home()
    if args.rotate:
        rotate_key(home)
        print("New owner key: every browser is un-paired.")
    try:
        last = json.loads((home / "server.json").read_text(encoding="utf-8"))
        started = True
        port, folder = int(last["port"]), _quote(str(last["folder"])) if last.get("folder") else "~/projects/my-app"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        port, folder, started = default_port(), "~/projects/my-app", False  # every `watch` leaves server.json: none ran here
    if not started or not _answers(port):  # server.json outlives a stopped server; a link to it opens an error page
        sys.exit(f"Lunete isn't running on port {port}, so the link would open an error page.\n"
                 f"Start it with `{me()} watch {folder}`, then run `{me()} pair` again.")
    url = f"http://127.0.0.1:{port}/#pair={issue_pair_code(home)}"
    print(f"Open this once, within 10 minutes, in the browser to pair:\n  {url}")
    if args.open:
        webbrowser.open(url)


def _store_path(choice: str) -> Path:
    from . import personal
    return personal.path(data_home()) if choice == "personal" else Path(choice).expanduser()


def ask_yes(question: str) -> bool:
    """A yes/no question at the terminal. When nothing can answer it (input closed: Windows says a NUL stdin is a terminal) it is a no."""
    try:
        return input(question).strip().lower() in ("y", "yes")
    except EOFError:
        print()
        return False


def graph_cli(args) -> int:
    from . import graph
    path = _store_path(args.store)
    if not path.exists():
        print(f"lunete graph check: no store at {path} yet; it is made the first time you log something", file=sys.stderr)
        return 1
    try:
        store = graph.Store.open(path)
    except graph.GraphError as e:
        print(f"lunete graph check: {e}", file=sys.stderr)
        return 1
    try:
        return _graph_report(store, path, args.action == "rebuild")
    finally:
        store.close()


def _graph_report(store, path: Path, rebuild: bool) -> int:
    from . import graph
    if rebuild:
        try:
            n = graph.rebuild(store)
        except graph.GraphError as e:
            print(f"lunete graph rebuild: {e}", file=sys.stderr)
            return 1
        print(f"{path}: view rebuilt from {n} accepted changes")
    report = graph.check(store)
    c = report["counts"]
    print(f"{path}")
    print(f"  {c['changes']} changes: {c['accepted']} accepted, {c['refusals']} refused")
    print(f"  view: {c['items']} items, {c['links']} live links")
    print(f"  payloads: {c['payloads']} present, {c['erased']} erased, {c['lost']} lost")
    if report["ok"]:
        print("  ok: the chain verifies and replaying the log gives the same view")
        return 0
    for p in report["problems"]:
        print(f"  problem: {p}", file=sys.stderr)
    if all(p.startswith(("view table", "meta.applied_seq")) for p in report["problems"]):
        print("  Only the view differs from the log. The log is the record: `lunete graph rebuild` remakes the view from it.",
              file=sys.stderr)
    else:
        print("  The log itself doesn't verify. Keep a copy of the file before changing anything, and report it.",
              file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> None:
    # A Windows pipe writes cp1252: a letter it has no room for (a Cyrillic user folder) prints as "?" instead of stopping the command.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    # The 0.4 command, still installed by pip. PureWindowsPath splits at either slash, on any system.
    if argv is None and PureWindowsPath(sys.argv[0]).stem.lower() == "hlidskjalv":
        deprecated("the `hlidskjalv` command", "`lunete`", "same arguments")
    env("PORT")  # its old names warn on every command; the value is read by the commands that use a port
    ap = argparse.ArgumentParser(prog="lunete", description="A live view of your coding workflow.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd")

    w = sub.add_parser("watch", help="watch a project folder and open Lunete")
    w.add_argument("folder", nargs="?", default=".",
                   help="one project folder, not your whole home folder (default: the folder you are in)")
    w.add_argument("--port", type=port_number, default=None,
                   help="where the page opens on 127.0.0.1 (default: 8788, or $LUNETE_PORT)")
    w.add_argument("--trioditis-log", "--switchboard-log", dest="trioditis_log",  # old name: one more version
                   help="path to Trioditis' logs/decisions.jsonl")
    w.add_argument("--interval", type=float, default=1.0, help="seconds between checks (default: 1)")
    w.add_argument("--keep", type=int, default=50, help="how many past sessions to keep for Replay (default: 50)")
    w.add_argument("--no-open", action="store_true", help="don't open the browser")
    w.add_argument("--until-stdin-closes", action="store_true",
                   help="stop when standard input closes: for a program that starts Lunete and must not leave it behind")
    w.add_argument("--terminal", action="store_true",
                   help="also allow a real shell in the browser (Terminal tab); off by default")

    sub.add_parser("status", help="plan windows, spend against caps, unread alerts and services, in the terminal")

    pr = sub.add_parser("pair", help="print a one-time link that pairs a browser with the running Lunete")
    pr.add_argument("--open", action="store_true", help="also open it in the browser")
    pr.add_argument("--rotate", action="store_true", help="new owner key first: un-pairs every browser")

    pw = sub.add_parser("password", help="set the password that pairs a browser (Settings > Pairing)")
    pw.add_argument("--clear", action="store_true", help="remove the password; the one-time link still works")

    tf = sub.add_parser("2fa", help="authenticator-app codes for pairing: setup | status | off")
    tf.add_argument("action", choices=["setup", "status", "off"])

    sy = sub.add_parser("sync", help="settings between your computers: status | now")
    sy.add_argument("action", choices=["status", "now"])

    so = sub.add_parser("sso", help="sign in with GitHub or Google to pair: status | configure | link | unlink")
    so.add_argument("action", choices=["status", "configure", "link", "unlink"])
    so.add_argument("provider", nargs="?", help="github or google")
    so.add_argument("client_id", nargs="?", help="for configure: the OAuth app's client id")

    a = sub.add_parser("autostart", help="start Lunete at login: enable <folder> | disable | status")
    a.add_argument("action", choices=["enable", "disable", "status"])
    a.add_argument("folder", nargs="?", help="project folder to watch (for enable; with a Lunete 0.5 login item "
                                              "installed, its folder is the default)")
    a.add_argument("--port", type=port_number, default=None,
                   help="default: the 0.5 login item's port when one is installed, else $LUNETE_PORT or 8788")
    a.add_argument("--dry-run", action="store_true", help="say what enable or disable would do; change nothing")

    h = sub.add_parser("hook", help="print the shell snippet that records terminal commands")
    h.add_argument("shell", choices=sorted(HOOKS))

    sub.add_parser("sessions", help="list saved sessions")

    gt = sub.add_parser("gate", help="ask Lunete before Claude Code runs a risky command: install | remove | status",
                        description="install: add Lunete's two Claude Code hooks, one before shell commands and one for "
                                    "permission prompts (shows the change first, keeps a backup). "
                                    "remove: take out only those hooks. status: are they installed, does Lunete answer. "
                                    "check, notify: the hooks themselves, run by Claude Code with JSON on stdin; not for typing.")
    gt.add_argument("action", choices=["install", "remove", "status", "check", "notify"])
    gt.add_argument("--settings", default=None, metavar="FILE",
                    help="Claude Code's settings file (default: settings.json in $CLAUDE_CONFIG_DIR or ~/.claude)")
    gt.add_argument("--home", default=None, metavar="DIR", help="Lunete's data folder, as $LUNETE_HOME (install writes it into the hooks)")
    gt.add_argument("--limit", type=float, default=None, metavar="SECONDS", help="check: the longest the hook waits (install writes it)")
    gt.add_argument("--yes", action="store_true", help="install: write after showing the change, without asking")
    gt.add_argument("--dry-run", action="store_true", help="install, remove: show the change; write nothing")

    g = sub.add_parser("graph", help="the change log behind Lunete's items: check (read-only) | rebuild",
                       description="check: verify the hash chain and that replaying the log gives the view (read-only). "
                                   "rebuild: drop the view and rebuild it from the log, which is the record.")
    g.add_argument("action", choices=["check", "rebuild"])
    g.add_argument("--store", default="personal", help="'personal' (the default) or the path of a store file")

    args, extra = ap.parse_known_args(argv)
    # Python before 3.12 can't read `autostart enable --dry-run <folder>`, the order the guide shows: take the folder here.
    if extra and args.cmd == "autostart" and args.folder is None and len(extra) == 1 and not extra[0].startswith("-"):
        args.folder = extra.pop()
    if extra:
        ap.error(f"unrecognized arguments: {' '.join(extra)}")
    if args.cmd is None:
        ap.error("say what to do. To start: lunete watch ~/projects/my-app")
    if args.cmd == "watch":
        watch(args, list(argv if argv is not None else sys.argv[1:]))
    elif args.cmd == "pair":
        pair(args)
    elif args.cmd == "password":
        password(args)
    elif args.cmd == "2fa":
        two_factor(args)
    elif args.cmd == "sync":
        sync_cmd(args)
    elif args.cmd == "sso":
        sso_cmd(args)
    elif args.cmd == "status":
        print(status_text(data_home()))
    elif args.cmd == "autostart":
        from . import autostart
        home = data_home()
        if args.action == "enable":
            old = autostart.old_item()  # Lunete 0.5's login item: enable moves it, keeping its folder and port
            given = args.folder or (old or {}).get("folder")
            if not given:
                sys.exit(f"Which folder? {me()} autostart enable ~/projects/my-app")
            folder = Path(given).expanduser().resolve()
            check_folder(folder)
            port = args.port or (old or {}).get("port") or default_port()
            try:
                print(autostart.enable(folder, port, home, dry_run=args.dry_run))
            except autostart.AutostartError as e:
                sys.exit(str(e))
            if not args.dry_run and not old:  # a moved item keeps the browsers already paired
                print(f"Pair a browser: {me()} pair --open")
        elif args.action == "disable":
            try:
                print(autostart.disable(home, dry_run=args.dry_run))
            except autostart.AutostartError as e:
                sys.exit(str(e))
        else:
            print(autostart.format_status(autostart.status(home)))
    elif args.cmd == "hook":
        print(HOOKS[args.shell].strip())
    elif args.cmd == "gate":
        if args.action == "check":
            from . import gate_hook
            home_given = Path(args.home).expanduser() if args.home else None
            out = gate_hook.run(sys.stdin.read(), (lambda: home_given) if home_given else data_home,
                                limit=args.limit)  # never raises, always exits 0
            if out:
                print(out)
        elif args.action == "notify":  # record() never raises: exit 0, silently (Claude Code ignores this hook's exit code)
            try:
                raw = sys.stdin.buffer.read().decode("utf-8", "replace")
            except (OSError, ValueError, AttributeError):  # no stdin, or a closed one: nothing was said
                raw = ""
            permission_prompts.record(Path(args.home).expanduser() if args.home else data_home(), raw)
        else:
            from . import gate_install as gi
            if args.home:
                os.environ["LUNETE_HOME"] = str(Path(args.home).expanduser().resolve())
            target = Path(args.settings).expanduser() if args.settings else gi.default_settings_path()
            home = data_home()
            if args.action == "install":
                ask = ask_yes if sys.stdin.isatty() else None
                sys.exit(gi.install(target, home, yes=args.yes, dry_run=args.dry_run, confirm=ask))
            elif args.action == "remove":
                sys.exit(gi.remove(target, home, dry_run=args.dry_run))
            else:
                sys.exit(gi.status(target, home))
    elif args.cmd == "graph":
        sys.exit(graph_cli(args))
    elif args.cmd == "sessions":
        for s in list_sessions(data_home() / "sessions"):
            print(f"{s['id']}  {s['bytes']:>8} bytes")


if __name__ == "__main__":
    main()
