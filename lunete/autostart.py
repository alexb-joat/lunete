# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Start Lunete at login, and show exactly what starts and how.

`python -m lunete autostart enable <folder> | disable | status`.
Only this command line installs or removes anything: the web page shows the
policy (status) but never edits your login items.

- Linux: a systemd *user* unit (no root), hardened like Trioditis's.
- macOS: a launchd agent in ~/Library/LaunchAgents.
- Windows: a hidden Scheduled Task for the current user (no admin rights).

A login item Lunete 0.5 installed under its old names (OLD_* below) is shown by `status` and moved by
`enable`: the new item is written, the old one stopped (it holds the port) but kept, the new one started
and checked, and only then is the old one removed; if the new one doesn't answer, the old one comes back.
`--dry-run` lists those steps and changes nothing.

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

from . import env, me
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


def _unit_text(v) -> str:
    """A value as systemd reads it back: % starts one of its codes (%h is the home folder), %% is the sign itself."""
    return str(v).replace("%", "%%")


def _unit_arg(v: str, program: bool = False) -> str:
    """One word of ExecStart. systemd reads backslashes and quotes in it, and $NAME as a variable except in the program's
    own path; it isn't a shell, so shlex's quoting only fits plain words."""
    q = _unit_text(v) if program else _unit_text(v).replace("$", "$$")
    return q if shlex.quote(v) == v else "'" + q.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _unit_env(k: str, v: str) -> str:
    text = _unit_text(v).replace("\\", "\\\\").replace('"', '\\"')
    return f'Environment="{k}={text}"'


def render_unit(folder: Path, port: int) -> str:
    env = {"PYTHONPATH": PKG_PARENT, "PYTHONUNBUFFERED": "1", **_home_env()}  # unbuffered: messages reach the journal
    lines = ["[Unit]", "Description=Lunete: live view of your work in " + _unit_text(folder),
             "After=default.target", "", "[Service]",
             f"WorkingDirectory={_unit_text(folder)}",
             *(_unit_env(k, v) for k, v in env.items()),
             "ExecStart=" + " ".join(_unit_arg(a, program=i == 0) for i, a in enumerate(command(folder, port))),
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


def _task_args(cmd: list[str]) -> list[str]:
    """`command()` as a scheduled task's arguments. The task inherits nothing from the PowerShell that registers it,
    so its own start line says where the package is and which data folder to use."""
    env = {"PYTHONPATH": PKG_PARENT, **_home_env()}  # PYTHONPATH also for what Lunete starts itself
    code = (f"import os, sys; os.environ.update({env!r}); "
            f"sys.path[:] = [{PKG_PARENT!r}] + [p for p in sys.path if p]; "  # '' is the watched folder: not on the path
            "import runpy; runpy.run_module('lunete', run_name='__main__', alter_sys=True)")
    return ["-c", code, *cmd[3:]]  # cmd[1:3] is `-m lunete`


def render_task_script(folder: Path, port: int, start: bool = True) -> str:
    cmd = command(folder, port)
    args = subprocess.list2cmdline(_task_args(cmd))
    # Stop: a registration Windows refuses must not be forgotten when a later line works
    return ("$ErrorActionPreference = 'Stop'; "
            f"$a = New-ScheduledTaskAction -Execute {_ps_quote(cmd[0])} -Argument {_ps_quote(args)} "
            f"-WorkingDirectory {_ps_quote(str(folder))}; "
            "$t = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; "
            "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
            "-RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero); "
            "$p = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited; "
            f"Register-ScheduledTask -TaskName {_ps_quote(TASK)} -Action $a -Trigger $t -Settings $s "
            "-Principal $p -Force | Out-Null"
            + (f"; Start-ScheduledTask -TaskName {_ps_quote(TASK)}" if start else ""))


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
        d = d if isinstance(d, dict) else {}  # an empty <plist/> reads as None
        args =[str(a) for a in d.get("ProgramArguments") or []]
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
        r = subprocess.run([exe, *args[1:]], capture_output=True, text=True, errors="replace", timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


CHECK_S = 20.0  # how long a move waits for the new login item to answer before putting the old one back


class AutostartError(Exception):
    """A change `enable` refused or undid; the message says what is installed now and what to do."""


class _Systemd:
    """A systemd user unit, by name."""

    def __init__(self, name: str):
        self.name, self.file = name, unit_path(name)
        self.where, self.logs = str(self.file), f"journalctl --user -u {name} -n 50 --no-pager"

    def installed(self) -> bool:
        return self.file.is_file()

    def link(self) -> Path:
        """What `systemctl --user enable` creates: WantedBy=default.target, as a link to the unit file."""
        return self.file.parent / "default.target.wants" / self.name

    def write(self, home: Path, text: str) -> tuple[int, str]:
        from .alerts import remember_expected
        self.file.parent.mkdir(parents=True, exist_ok=True)
        remember_expected(home, self.file, text.encode())  # our own login item: not a foreign one
        remember_expected(home, self.link(), b"-> " + str(self.file).encode())  # read as the alerts watcher reads links
        self.file.write_bytes(text.encode())  # the very bytes remembered above: no \r\n added on Windows
        return _run("systemctl", "--user", "daemon-reload")

    def enable(self) -> tuple[int, str]:
        return _run("systemctl", "--user", "enable", self.name)

    def start(self) -> tuple[int, str]:
        return _run("systemctl", "--user", "restart", self.name)  # restart: also right if it already runs

    def stop(self) -> tuple[int, str]:
        return _run("systemctl", "--user", "stop", self.name)

    def running(self) -> tuple[bool, str, int | None]:
        code, txt = _run("systemctl", "--user", "show", self.name, "-p", "ActiveState,SubState,MainPID")
        props = dict(ln.split("=", 1) for ln in txt.splitlines() if "=" in ln) if code == 0 else {}
        active, sub = props.get("ActiveState", "?"), props.get("SubState", "?")
        return active == "active" and sub == "running", f"{active} ({sub})", int(props.get("MainPID") or 0) or None

    def remove(self, home: Path) -> tuple[int, str]:
        from .alerts import remember_expected
        for f in (self.file, self.link()):
            if f.is_file() or f.is_symlink():
                remember_expected(home, f, None)  # removed by Lunete itself: not news
        code, out = _run("systemctl", "--user", "disable", "--now", self.name)
        self.file.unlink(missing_ok=True)
        _run("systemctl", "--user", "daemon-reload")
        return code, out

    def say(self, verb: str) -> str:
        return {"enable": f"systemctl --user enable {self.name}", "start": f"systemctl --user restart {self.name}",
                "stop": f"systemctl --user stop {self.name}",
                "remove": f"systemctl --user disable --now {self.name}; delete {self.file}"}[verb]


class _Launchd:
    """A launchd agent in ~/Library/LaunchAgents, by label. Its plist being there is what starts it at login."""

    def __init__(self, label: str, log: Path):
        self.name, self.file, self.log = label, plist_path(label), log
        self.where, self.logs = str(self.file), str(log)
        self.domain = _gui_domain()

    def installed(self) -> bool:
        return self.file.is_file()

    def write(self, home: Path, text: str) -> tuple[int, str]:
        from .alerts import remember_expected
        self.file.parent.mkdir(parents=True, exist_ok=True)
        remember_expected(home, self.file, text.encode())
        old = os.umask(0o077)
        try:
            self.file.write_bytes(text.encode())  # the very bytes remembered above: no \r\n added on Windows
        finally:
            os.umask(old)
        return 0, ""

    enable = None  # the plist in LaunchAgents is what starts it at login

    def start(self) -> tuple[int, str]:
        _run("launchctl", "bootout", f"{self.domain}/{self.name}")  # not loaded: an error that changes nothing
        return _run("launchctl", "bootstrap", self.domain, str(self.file))

    def stop(self) -> tuple[int, str]:
        return _run("launchctl", "bootout", f"{self.domain}/{self.name}")

    def running(self) -> tuple[bool, str, int | None]:
        code, txt = _run("launchctl", "print", f"{self.domain}/{self.name}")
        state = next((ln.split("=", 1)[1].strip() for ln in txt.splitlines() if ln.strip().startswith("state =")), "not loaded")
        pid = next((ln.split("=", 1)[1].strip() for ln in txt.splitlines() if ln.strip().startswith("pid =")), "")
        return code == 0 and state == "running", state, int(pid) if pid.isdigit() else None

    def remove(self, home: Path) -> tuple[int, str]:
        if self.file.is_file():
            from .alerts import remember_expected
            remember_expected(home, self.file, None)
        self.stop()
        self.file.unlink(missing_ok=True)
        return 0, ""

    def say(self, verb: str) -> str:
        return {"start": f"launchctl bootstrap {self.domain} {self.file}", "stop": f"launchctl bootout {self.domain}/{self.name}",
                "remove": f"launchctl bootout {self.domain}/{self.name}; delete {self.file}"}[verb]


class _Task:
    """A Scheduled Task of the current user, by name. Registered with a logon trigger: that is the login item."""

    def __init__(self, name: str, script: str = ""):
        self.name, self.script, self.file = name, script, None
        self.where, self.logs = f"Scheduled Task '{name}'", "Task Scheduler > Task Scheduler Library > " + name

    def _ps(self, command: str) -> tuple[int, str]:
        return _run("powershell", "-NoProfile", "-NonInteractive", "-Command", command)

    def installed(self) -> bool:
        return _task_states([self.name])[0] != NOT_INSTALLED

    def write(self, home: Path, text: str) -> tuple[int, str]:
        code, out = self._ps(text)
        if code == 0:
            from .alerts import remember_expected, windows_tasks
            mine = windows_tasks().get("schtasks:\\" + self.name)  # read back what Windows recorded for our own task
            if mine is not None:
                remember_expected(home, "schtasks:\\" + self.name, mine)
        return code, out

    enable = None  # registering it with a logon trigger is what starts it at login

    def start(self) -> tuple[int, str]:
        q = _ps_quote(self.name)
        return self._ps(f"Stop-ScheduledTask -TaskName {q} -ErrorAction SilentlyContinue; Start-ScheduledTask -TaskName {q}")

    def stop(self) -> tuple[int, str]:
        return self._ps(f"Stop-ScheduledTask -TaskName {_ps_quote(self.name)}")

    def running(self) -> tuple[bool, str, int | None]:
        state = _task_states([self.name])[0]
        return state == "Running", state, None

    def remove(self, home: Path) -> tuple[int, str]:
        from .alerts import remember_expected
        remember_expected(home, "schtasks:\\" + self.name, None)
        # no such task: nothing to do, no error. Still there after a refusal: why, and exit code 1
        return self._ps(f"try {{ Unregister-ScheduledTask -TaskName {_ps_quote(self.name)} -Confirm:$false -ErrorAction Stop }} "
                        "catch { $why = $_.Exception.Message; $left = @(Get-ScheduledTask -ErrorAction Stop | "
                        f"Where-Object {{ $_.TaskName -eq {_ps_quote(self.name)} }}); if ($left.Count) {{ $why; exit 1 }} }}; exit 0")

    def say(self, verb: str) -> str:
        return {"start": f"Start-ScheduledTask -TaskName '{self.name}'", "stop": f"Stop-ScheduledTask -TaskName '{self.name}'",
                "remove": f"Unregister-ScheduledTask -TaskName '{self.name}'"}[verb]


def _items(sysname: str, home: Path) -> tuple:
    """(new, old) login items for this system, or None where autostart isn't supported."""
    if sysname == "linux":
        return _Systemd(UNIT), _Systemd(OLD_UNIT)
    if sysname == "darwin":
        return _Launchd(LABEL, home / "lunete.log"), _Launchd(OLD_LABEL, home / "lunete.log")
    if sysname == "windows":
        return _Task(TASK), _Task(OLD_TASK)
    return None


def _render(sysname: str, folder: Path, port: int, home: Path, start: bool = True) -> str:
    if sysname == "linux":
        return render_unit(folder, port)
    if sysname == "darwin":
        return render_plist(folder, port, home / "lunete.log")
    return render_task_script(folder, port, start=start)


def _serving(home: Path, port: int, since: float, pid: int | None) -> bool:
    """Lunete writes server.json once it listens: this one, if it is newer than the start and names our port
    (and the process the system started, where the system says which)."""
    import json
    try:
        st = json.loads((home / "server.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (isinstance(st, dict) and st.get("port") == port and float(st.get("started") or 0) >= since
            and (pid is None or st.get("pid") == pid))


def _wait_running(item, home: Path, port: int, since: float) -> tuple[bool, str]:
    deadline = _now() + CHECK_S
    while True:
        ok, state, pid = item.running()
        if ok and _serving(home, port, since, pid):
            return True, state
        if _now() >= deadline:
            return False, f"{state}, not answering on port {port}" if ok else state
        _sleep(0.5)


def _in_page_terminal() -> bool:
    """The in-page terminal is a child of the Lunete it belongs to: restarting Lunete ends it."""
    return bool(os.environ.get("LUNETE_TERMINAL") or os.environ.get("HLIDSKJALV_TERMINAL"))


def move_plan(new, old, port: int) -> list[str]:
    """What a move does, in order: the lines `enable --dry-run` prints."""
    steps = [f"write   {new.where}" + ("" if new.file else " (registered, not started yet)")]
    if new.enable:
        steps.append(f"enable  {new.name}, so it starts at login   ({new.say('enable')})")
    steps += [f"stop    {old.name}, which runs Lunete on port {port} now; it stays installed until the check passes   ({old.say('stop')})",
              f"start   {new.name}   ({new.say('start')})",
              f"check   {new.name} is running and Lunete answers on port {port} (waits up to {CHECK_S:.0f} s)",
              f"remove  {old.name}   ({old.say('remove')})"]
    return [f"{i}. {s}" for i, s in enumerate(steps, 1)]


def enable(folder: Path, port: int, home: Path, dry_run: bool = False) -> str:
    """Install the login item; if Lunete 0.5's is still there, move it: the old one is removed only once the
    new one is running, and put back if it doesn't come up. `dry_run`: say what would happen, change nothing.
    Raises AutostartError when the system refuses."""
    sysname = system()
    items = _items(sysname, home)
    if not items:
        raise AutostartError(f"autostart isn't supported on {sysname}")
    new, old = items
    if old.installed():
        return _move(sysname, new, old, folder, port, home, dry_run)
    text = _render(sysname, folder, port, home)
    if dry_run:
        return "\n".join([f"Dry run: nothing is changed. Without --dry-run, this installs {new.name}:",
                          f"1. write   {new.where}", f"2. start   {new.name}, now and at every login", "",
                          f"{new.where}:" if new.file else "PowerShell:", _indent(text)])
    if sysname == "linux":
        fresh = not new.installed()
        stale = new.installed() and new.file.read_bytes() != text.encode() and new.running()[0]  # runs what the unit said before
        new.write(home, text)
        code, out = _run("systemctl", "--user", "enable", "--now", UNIT)
        note = ""
        if stale and not code:
            if _in_page_terminal():
                note = (f"\nLunete still runs with the old folder and port: this terminal is inside its page, and a restart would end it. "
                        f"In another terminal: {new.say('start')}")
            else:
                code, out = new.start()
        if code:
            if fresh:
                new.remove(home)  # a unit that was never switched on is only in the way
            raise _refused(new, out)
        return f"on: starts at login. Unit: {new.file}\nlogs: journalctl --user -u {UNIT} -f{note}"
    if sysname == "darwin":
        new.write(home, text)
        code, out = new.start()
        if code:
            raise _refused(new, out)
        return f"on: starts at login. Agent: {new.file}\nlogs: {new.log}"
    code, out = new.write(home, text)
    if code:
        raise _refused(new, out)
    return f"on: starts at logon (Scheduled Task '{TASK}')"


def _refused(item, why: str) -> AutostartError:
    """`enable` failed: why, and what is on this computer now."""
    left = (f"{item.name} is still installed ({item.where}) and may start Lunete at your next login. To remove it: "
            f"{me()} autostart disable") if item.installed() else "Nothing was installed."
    return AutostartError(f"Couldn't switch on {item.name}: {why.rstrip('.') or 'the system gave no reason'}. {left}")


def _indent(text: str) -> str:
    return "\n".join("    " + ln for ln in text.rstrip("\n").splitlines())


def _move(sysname: str, new, old, folder: Path, port: int, home: Path, dry_run: bool) -> str:
    text = _render(sysname, folder, port, home, start=False)
    plan = move_plan(new, old, port)
    if dry_run:
        return "\n".join([f"Dry run: nothing is changed. Without --dry-run, this moves Lunete's login item "
                          f"from {old.name} (Lunete 0.5's name) to {new.name}:", *plan,
                          f"If {new.name} isn't running at the check, it is removed again and {old.name} is started "
                          "again, as it was.", "", f"{new.where}:" if new.file else "PowerShell:", _indent(text)])
    if _in_page_terminal():
        raise AutostartError(
            f"Not moved: this terminal runs inside Lunete's page, and the move restarts Lunete, which would end this "
            f"terminal halfway. {old.name} is unchanged. Run the same command in a terminal outside Lunete "
            "(add --dry-run here to see each step first).")
    was_running = old.running()[0]
    try:
        code, out = new.write(home, text)
    except OSError as e:
        code, out = 1, str(e)
    if code == 0 and new.enable:
        code, out = new.enable()
    if code:
        new.remove(home)
        raise AutostartError(f"Not moved: couldn't install {new.name} ({out}). {old.name} is unchanged.")
    old.stop()
    since = _now()
    code, out = new.start()
    ok, state = _wait_running(new, home, port, since) if code == 0 else (False, out or "didn't start")
    if not ok:
        new.remove(home)
        back = ""
        if was_running:
            bcode, bout = old.start()
            back = " and was started again" if bcode == 0 else f", but didn't start again ({bout}); start it with: {old.say('start')}"
        raise AutostartError(f"Not moved: {new.name} didn't come up ({state.rstrip('.')}). It is removed again; "
                             f"{old.name} still starts at login{back}. To see why {new.name} failed: {new.logs}")
    code, out = old.remove(home)
    done = f"moved: {old.name} -> {new.name}, running on port {port} for {folder}."
    if code:
        return f"{done}\nBut {old.name} couldn't be removed ({out}). Remove it with: {old.say('remove')}"
    return done + (f"\nUnit: {new.file}\nlogs: journalctl --user -u {new.name} -f" if sysname == "linux"
                   else f"\nAgent: {new.file}\nlogs: {new.log}" if sysname == "darwin" else "")


def disable(home: Path, dry_run: bool = False) -> str:
    """Remove the login item under both names, Lunete's and 0.5's. Raises AutostartError when one is still there."""
    sysname = system()
    items = _items(sysname, home)
    if not items:
        return "off: nothing starts at login any more"
    if dry_run:
        return "\n".join(["Dry run: nothing is changed. Without --dry-run, this removes both names:",
                          *(f"{i}. remove  {it.name}   ({it.say('remove')})" for i, it in enumerate(items, 1))])
    kept, notes = [], ""
    for it in items:
        was = bool(it.file) and it.installed()
        code, out = it.remove(home)
        why = out.rstrip(".") or "the system gave no reason"
        if code and not it.file:  # a Scheduled Task is only gone when Windows says so
            kept.append(f"{it.name} still starts at login: {why}. Remove it in {it.logs}, or with: {it.say('remove')}")
        elif code and was:  # its file is gone, so nothing starts at login; what runs now may go on
            notes += f"\nBut couldn't stop {it.name} ({why}): if it is running, it goes on until you log out."
    if kept:
        raise AutostartError("\n".join(kept))
    return "off: nothing starts at login any more" + notes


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


def _gui_domain() -> str:
    """launchd's domain for this user; os.getuid is missing on Windows, where a test can still ask for a macOS status."""
    return f"gui/{os.getuid()}" if hasattr(os, "getuid") else "gui/0"


def _launchd_status(label: str, file: Path, log: Path | None, logs: int) -> dict:
    out = {"kind": "launchd agent", "name": label, "file": str(file), "installed": file.exists()}
    code, txt = _run("launchctl", "print", f"{_gui_domain()}/{label}")
    out.update(enabled=file.exists(), active=code == 0 and "state = running" in txt)
    if log and log.exists():
        out["logs"] = log.read_text(encoding="utf-8", errors="replace").splitlines()[-logs:]
    out["stop"] = f"launchctl bootout {_gui_domain()}/{label}"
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
                  enable=f"{me()} autostart enable <folder>",
                  remove=f"{me()} autostart disable")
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
