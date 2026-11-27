"""Start Lunete at login, and show exactly what starts and how.

`python -m lunete autostart enable <folder> | disable | status`.
Only this command line installs or removes anything: the web page shows the
policy (status) but never edits your login items.

- Linux: a systemd *user* unit (no root), hardened like Trioditis's.
- macOS: a launchd agent in ~/Library/LaunchAgents.
- Windows: a hidden Scheduled Task for the current user (no admin rights).

The terminal's on/off comes from Settings, not from this file. Under the
Linux unit, NoNewPrivileges means `sudo` doesn't work in the in-page terminal.
"""

from __future__ import annotations

import os
import platform
import shlex
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape

from . import env
from .programs import which

UNIT = "lunete.service"
LABEL = "io.github.lunete.watch"
TASK = "Lunete"
# What Lunete 0.5 and earlier installed. Status finds these, `enable` moves them to the names above
# and `disable` removes both. To be dropped in a later release.
OLD_UNIT = "hlidskjalv.service"
OLD_LABEL = "io.github.hlidskjalv.watch"
OLD_TASK = "Hlidskjalv"
MOVE = "python3 -m lunete autostart enable"  # with no folder: moves the old item, keeping its folder and port
_now, _sleep = time.time, time.sleep  # replaced in tests
PKG_PARENT = str(Path(__file__).resolve().parent.parent)  # works without `pip install`

# Trioditis's own installers (in its repo, deploy/*) use these names.
TRIODITIS = {"linux": "trioditis.service", "darwin": "io.github.trioditis.router",
               "windows": "Trioditis LLM router"}

HARDENING = {
    "UMask=0077": "files it creates are readable only by you",
    "NoNewPrivileges=true": "it and its children can never gain privileges (no sudo, no setuid)",
    "LockPersonality=true": "can't switch kernel execution domains",
    "RestrictRealtime=true": "can't take realtime CPU priority",
    "SystemCallArchitectures=native": "only native system calls",
    "MemoryMax=2G": "memory cap, shared with terminal shells it starts",
    "Restart=on-failure": "comes back after a crash, not after you stop it",
}


def system() -> str:
    s = platform.system().lower()
    return "windows" if s.startswith("win") else s


def interpreter() -> str:
    """The base Python, not a virtualenv's: Lunete needs only the standard library,
    and a venv that gets deleted or rebuilt must not break the login item."""
    base = getattr(sys, "_base_executable", None) if sys.prefix != sys.base_prefix else None
    exe = base if base and os.path.exists(base) else sys.executable
    stable = Path(exe).with_name("python3")  # survives 3.13 -> 3.14 upgrades (POSIX; harmless elsewhere)
    if stable.exists() and os.path.realpath(stable) == os.path.realpath(exe):
        return str(stable)
    return exe


def command(folder: Path, port: int) -> list[str]:
    exe = interpreter()
    if system() == "windows":
        w = Path(exe).with_name("pythonw.exe")  # no console window
        exe = str(w) if w.exists() else exe
    return [exe, "-m", "lunete", "watch", str(folder), "--no-open", "--port", str(port)]


def _home_env() -> dict:
    home = env("HOME")
    return {"LUNETE_HOME": home} if home else {}


def render_unit(folder: Path, port: int) -> str:
    env = {"PYTHONPATH": PKG_PARENT, "PYTHONUNBUFFERED": "1", **_home_env()}  # unbuffered: messages reach the journal
    lines = ["[Unit]", "Description=Lunete: live view of your work in " + str(folder),
             "After=default.target", "", "[Service]",
             f"WorkingDirectory={folder}",
             *(f'Environment="{k}={v}"' for k, v in env.items()),
             "ExecStart=" + " ".join(shlex.quote(a) for a in command(folder, port)),
             "RestartSec=5", *HARDENING, "", "[Install]", "WantedBy=default.target", ""]
    return "\n".join(lines)


def render_plist(folder: Path, port: int, log: Path) -> str:
    env = {"PYTHONPATH": PKG_PARENT, **_home_env()}
    args = "".join(f"<string>{escape(a)}</string>" for a in command(folder, port))
    envs = "".join(f"<key>{escape(k)}</key><string>{escape(v)}</string>" for k, v in env.items())
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{LABEL}</string>
  <key>WorkingDirectory</key><string>{escape(str(folder))}</string>
  <key>ProgramArguments</key><array>{args}</array>
  <key>EnvironmentVariables</key><dict>{envs}</dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>Umask</key><integer>63</integer>
  <key>StandardOutPath</key><string>{escape(str(log))}</string>
  <key>StandardErrorPath</key><string>{escape(str(log))}</string>
</dict>
</plist>
"""


def _ps_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def render_task_script(folder: Path, port: int) -> str:
    cmd = command(folder, port)
    args = subprocess.list2cmdline(cmd[1:])
    return (f"$env:PYTHONPATH = {_ps_quote(PKG_PARENT)}; $a = New-ScheduledTaskAction -Execute {_ps_quote(cmd[0])} -Argument {_ps_quote(args)} "
            f"-WorkingDirectory {_ps_quote(str(folder))}; "
            "$t = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; "
            "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
            "-RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero); "
            "$p = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited; "
            f"Register-ScheduledTask -TaskName {_ps_quote(TASK)} -Action $a -Trigger $t -Settings $s "
            "-Principal $p -Force | Out-Null; "
            f"Start-ScheduledTask -TaskName {_ps_quote(TASK)}")


def unit_path(unit: str = UNIT) -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user" / unit


def plist_path(label: str = LABEL) -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"


def _port_of(args: list[str]) -> int | None:
    for i, a in enumerate(args[:-1]):
        if a == "--port" and args[i + 1].isdigit():
            return int(args[i + 1])
    return None


def old_item() -> dict | None:
    """The login item Lunete 0.5 installed under its old name, if it is still there:
    {"name", "file", "folder", "port"}; folder and port are None when they can't be read.
    Reads files only (one PowerShell query on Windows); changes nothing."""
    sysname = system()
    if sysname == "linux":
        f = unit_path(OLD_UNIT)
        if not f.is_file():
            return None
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        folder = next((ln[len("WorkingDirectory="):] for ln in lines if ln.startswith("WorkingDirectory=")), None)
        exec_line = next((ln[len("ExecStart="):] for ln in lines if ln.startswith("ExecStart=")), "")
        try:
            port = _port_of(shlex.split(exec_line))
        except ValueError:
            port = None
        return {"name": OLD_UNIT, "file": str(f), "folder": folder or None, "port": port}
    if sysname == "darwin":
        import plistlib
        f = plist_path(OLD_LABEL)
        if not f.is_file():
            return None
        try:
            d = plistlib.loads(f.read_bytes())
        except (plistlib.InvalidFileException, ValueError, OSError):
            d = {}
        args = [str(a) for a in d.get("ProgramArguments") or []]
        return {"name": OLD_LABEL, "file": str(f), "folder": d.get("WorkingDirectory") or None, "port": _port_of(args)}
    if sysname == "windows":
        script = (f"$t = Get-ScheduledTask -TaskName {_ps_quote(OLD_TASK)} -ErrorAction SilentlyContinue; "
                  "if ($t) { 'folder=' + $t.Actions[0].WorkingDirectory; 'args=' + $t.Actions[0].Arguments }")
        code, txt = _run("powershell", "-NoProfile", "-NonInteractive", "-Command", script)
        found = dict(ln.strip().split("=", 1) for ln in txt.splitlines() if "=" in ln) if code == 0 else {}
        if "folder" not in found:
            return None
        return {"name": OLD_TASK, "file": None, "folder": found["folder"] or None,
                "port": _port_of(found.get("args", "").split())}
    return None


def _run(*args: str, timeout: float = 15) -> tuple[int, str]:
    exe = which(args[0])
    if not exe:
        return 127, f"{args[0]} not found"
    try:
        r = subprocess.run([exe, *args[1:]], capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def enable(folder: Path, port: int, home: Path) -> str:
    sysname = system()
    if sysname == "linux":
        from .alerts import remember_expected
        p, text = unit_path(), render_unit(folder, port)
        p.parent.mkdir(parents=True, exist_ok=True)
        remember_expected(home, p, text.encode())  # our own login item: not a foreign one
        p.write_text(text, encoding="utf-8")
        _run("systemctl", "--user", "daemon-reload")
        code, out = _run("systemctl", "--user", "enable", "--now", UNIT)
        return out if code else f"on: starts at login. Unit: {p}\nlogs: journalctl --user -u {UNIT} -f"
    if sysname == "darwin":
        from .alerts import remember_expected
        p, log = plist_path(), home / "lunete.log"
        text = render_plist(folder, port, log)
        p.parent.mkdir(parents=True, exist_ok=True)
        remember_expected(home, p, text.encode())
        old = os.umask(0o077)
        try:
            p.write_text(text, encoding="utf-8")
        finally:
            os.umask(old)
        domain = f"gui/{os.getuid()}"
        _run("launchctl", "bootout", f"{domain}/{LABEL}")
        code, out = _run("launchctl", "bootstrap", domain, str(p))
        return out if code else f"on: starts at login. Agent: {p}\nlogs: {log}"
    if sysname == "windows":
        code, out = _run("powershell", "-NoProfile", "-NonInteractive", "-Command", render_task_script(folder, port))
        if code:
            return out
        from .alerts import remember_expected, windows_tasks
        mine = windows_tasks().get("schtasks:\\" + TASK)  # read back what Windows recorded for our own task
        if mine is not None:
            remember_expected(home, "schtasks:\\" + TASK, mine)
        return f"on: starts at logon (Scheduled Task '{TASK}')"
    return f"autostart isn't supported on {sysname}"


def disable() -> str:
    sysname = system()
    if sysname == "linux":
        _run("systemctl", "--user", "disable", "--now", UNIT)
        unit_path().unlink(missing_ok=True)
        _run("systemctl", "--user", "daemon-reload")
    elif sysname == "darwin":
        _run("launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}")
        plist_path().unlink(missing_ok=True)
    elif sysname == "windows":
        _run("powershell", "-NoProfile", "-NonInteractive", "-Command",
             f"Unregister-ScheduledTask -TaskName {_ps_quote(TASK)} -Confirm:$false -ErrorAction SilentlyContinue")
    return "off: nothing starts at login any more"


# ---------------------------------------------------------------- status (read-only)

def _systemd_status(unit: str, file: Path | None, logs: int) -> dict:
    out = {"kind": "systemd user unit", "name": unit, "file": str(file) if file else None,
           "installed": bool(file and file.exists())}
    if file and file.exists():
        text = file.read_text(encoding="utf-8", errors="replace")
        out["exec"] = next((ln[10:] for ln in text.splitlines() if ln.startswith("ExecStart=")), None)
        out["hardening"] = [{"rule": ln, "means": HARDENING.get(ln, "")} for ln in text.splitlines()
                            if ln.split("=")[0] in {h.split("=")[0] for h in HARDENING}
                            or ln.split("=")[0] in ("PrivateTmp", "ProtectSystem", "ProtectHome")]
    code, txt = _run("systemctl", "--user", "show", unit, "-p",
                     "UnitFileState,ActiveState,SubState,MainPID,ActiveEnterTimestamp,FragmentPath")
    if code == 0:
        props = dict(ln.split("=", 1) for ln in txt.splitlines() if "=" in ln)
        out.update(enabled=props.get("UnitFileState") == "enabled", active=props.get("ActiveState") == "active",
                   state=f"{props.get('ActiveState', '?')} ({props.get('SubState', '?')})",
                   pid=int(props.get("MainPID") or 0) or None, since=props.get("ActiveEnterTimestamp") or None)
        if not out["installed"] and props.get("FragmentPath"):
            fp = Path(props["FragmentPath"])
            if fp.exists():
                return _systemd_status(unit, fp, logs)
    code, txt = _run("journalctl", "--user", "-u", unit, "-n", str(logs), "-o", "short-iso", "--no-pager")
    out["logs"] = txt.splitlines()[-logs:] if code == 0 else []
    out["stop"] = f"systemctl --user stop {unit}"
    return out


def _launchd_status(label: str, file: Path, log: Path | None, logs: int) -> dict:
    out = {"kind": "launchd agent", "name": label, "file": str(file), "installed": file.exists()}
    code, txt = _run("launchctl", "print", f"gui/{os.getuid()}/{label}")
    out.update(enabled=file.exists(), active=code == 0 and "state = running" in txt)
    if log and log.exists():
        out["logs"] = log.read_text(encoding="utf-8", errors="replace").splitlines()[-logs:]
    out["stop"] = f"launchctl bootout gui/{os.getuid()}/{label}"
    return out


NOT_INSTALLED = "not installed"


def _task_states(names: list[str]) -> list[str]:
    """One PowerShell launch for all tasks: Windows PowerShell takes seconds to start, so one call,
    not one per task. Get-ScheduledTask's State is an enum name, the same in every Windows language."""
    script = "foreach ($n in @(" + ",".join(_ps_quote(n) for n in names) + \
             ")) { try { (Get-ScheduledTask -TaskName $n -ErrorAction Stop).State } catch { " + \
             _ps_quote(NOT_INSTALLED) + " } }"
    code, txt = _run("powershell", "-NoProfile", "-NonInteractive", "-Command", script)
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()] if code == 0 else []
    return [lines[i] if i < len(lines) else NOT_INSTALLED for i in range(len(names))]


def _task_status(name: str, state: str) -> dict:
    installed = state != NOT_INSTALLED
    return {"kind": "Scheduled Task", "name": name, "installed": installed, "enabled": installed and state != "Disabled",
            "active": state == "Running", "state": state, "stop": f"Stop-ScheduledTask -TaskName '{name}'"}


def _with_old(new: dict, old: dict | None) -> dict:
    """Lunete's entry when the 0.5 item may still be installed: the old item itself when it is the only
    one (its state, file and logs are what runs), the new one otherwise; either way it says so and
    names the one command that moves it."""
    if not old or not old.get("installed"):
        return new
    this = new if new.get("installed") else old
    this["old"] = {k: old.get(k) for k in ("name", "file", "enabled", "active")}
    this["move"] = MOVE
    if this is old:
        this["note"] = (f"Installed by Lunete 0.5 under its old name, {old['name']}. It keeps working. "
                        f"To move it to {new['name']}, keeping its folder and port, run {MOVE} in a terminal "
                        "outside Lunete's page (the move restarts Lunete). Add --dry-run to see each step first.")
    else:
        this["note"] = (f"The 0.5 login item {old['name']} is still installed next to {new['name']}. "
                        f"{MOVE} removes it once {new['name']} is running. Add --dry-run to see each step first.")
    return this


def status(home: Path, logs: int = 50) -> dict:
    """What starts at login, for both apps. Never changes anything."""
    sysname = system()
    if sysname == "linux":
        old = unit_path(OLD_UNIT)
        this = _with_old(_systemd_status(UNIT, unit_path(), logs),
                         _systemd_status(OLD_UNIT, old, logs) if old.is_file() else None)
        sb = _systemd_status(TRIODITIS["linux"], unit_path().with_name(TRIODITIS["linux"]), logs)
    elif sysname == "darwin":
        old = plist_path(OLD_LABEL)
        this = _with_old(_launchd_status(LABEL, plist_path(), home / "lunete.log", logs),
                         _launchd_status(OLD_LABEL, old, home / "lunete.log", logs) if old.is_file() else None)
        sb = _launchd_status(TRIODITIS["darwin"], plist_path().with_name(TRIODITIS["darwin"] + ".plist"), None, logs)
    elif sysname == "windows":
        states = _task_states([TASK, OLD_TASK, TRIODITIS["windows"]])
        this = _with_old(_task_status(TASK, states[0]), _task_status(OLD_TASK, states[1]))
        sb = _task_status(TRIODITIS["windows"], states[2])
    else:
        return {"system": sysname, "services": []}
    this.update(app="Lunete", what="Watches one project folder and serves this page on 127.0.0.1",
                  enable="python3 -m lunete autostart enable <folder>",
                  remove="python3 -m lunete autostart disable")
    sb.update(app="Trioditis", what="Routes AI requests to local or cloud models on 127.0.0.1:8787",
              enable="./deploy/<your system>/install-service.sh  (in the Trioditis folder)",
              remove="./deploy/<your system>/install-service.sh --remove")
    return {"system": sysname, "services": [this, sb],
            "policy": ["Nothing starts at login unless you ran the enable command yourself.",
                       "Both listen on 127.0.0.1 only and run as you, never as administrator.",
                       "The in-page terminal stays off at login unless you switched it on in Settings.",
                       "This page can show the policy but can't change it: enabling and removing are command-line only."]}


def format_status(st: dict) -> str:
    out = []
    for s in st["services"]:
        out.append(f"{s['app']} ({s['kind']} {s['name']}): "
                   + ("ON" if s.get("enabled") else "off") + (", running" if s.get("active") else ", not running"))
        if s.get("exec"):
            out.append(f"  runs:  {s['exec']}")
        if s.get("since"):
            out.append(f"  since: {s['since']}")
        if s.get("file"):
            out.append(f"  file:  {s['file']}")
        if s.get("note"):
            out.append(f"  note:  {s['note']}")
        if s.get("move"):
            out.append(f"  move:  {s['move']}")
        out.append(f"  remove: {s['remove']}")
    out += ["", *("- " + p for p in st.get("policy", []))]
    return "\n".join(out)
