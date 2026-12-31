# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""`gate install | remove | status`: put Lunete's two hooks into Claude Code's settings file, and take them out again.

Nothing here runs unless the person types it. `install` shows the exact change first, keeps a backup and writes a
PreToolUse hook matched on Bash (`gate check`, the approvals) and a Notification hook matched on permission_prompt
(`gate notify`, which writes the prompt down for Review → Waiting on you); a file that already has one gets only the
other. `remove` takes out only Lunete's hooks, so edits made since survive; when the file is still exactly as
`install` left it, the original bytes come back, or the file goes if there was none.
"""

from __future__ import annotations

import ast
import contextvars
import copy
import difflib
import functools
import hashlib
import json
import math
import ntpath
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import ENV_NAMES, env, gate, gate_hook, me

# How Lunete's own entry is recognised, and only it: the form this version writes, and the older `-m lunete` form.
# The last form holds the name in double quotes (Linux, macOS, older Windows lines) or single ones (Windows). Its middle
# stops at a further launcher: with .* a line that repeats it took time by the square of its length.
_LAUNCHER = r"""\brun_module\((?:\\?"|')lunete"""
HOOK_RE, NOTIFY_RE = (re.compile(rf"""(^|\s)-m\s+lunete\s+gate\s+{word}(\s|$)|{_LAUNCHER}(?:\\?"|')(?:(?!{_LAUNCHER}).)*\sgate\s+{word}(\s|$)""")
                      for word in ("check", "notify"))
NOTIFY_MATCHER = "permission_prompt"  # Claude Code's notification type for a permission prompt (hooks docs, 15 Dec 2026)
NOTIFY_TIMEOUT_S = 10  # it appends one line; Claude Code doesn't wait for a Notification hook anyway
# A skill's or slash command's !`command` lines run without PreToolUse; Claude Code gives them their own event (hooks
# page, "PreSkillShellCommand", read 26 December 2026). "ask" counts as "deny" there. An older Claude Code shows a
# warning at each start when a settings file names the event, so `install` writes it only for one that knows it.
SKILL_EVENT = "PreSkillShellCommand"
SKILL_MATCHER = "Bash|PowerShell"
SKILL_SINCE = (2, 1, 332)
SKILLS_OFF = ("Commands written into a skill or slash command (the lines that start with !) aren't held: this file has no "
              "PreSkillShellCommand hook of Lunete's that can start. `gate install` adds it with Claude Code 2.1.332 or later.")
TIMEOUT_EXTRA_S = 120  # the hook's timeout in Claude Code's settings: Lunete's wait plus this (a timed-out hook lets the call through)
STATE = "gate-install.json"
LOOK_MOST = 1 << 20  # the largest settings file that a start or `gate status` reads, in bytes
LOOK_ENTRIES = 500  # and the most hook entries in it
_ASKED: contextvars.ContextVar[dict | None] = contextvars.ContextVar("asked", default=None)


def _one_look(fn):
    """What this function finds out about a hook's command is asked once per distinct command, however many entries of a
    file, or files, hold it; also when it calls another such function. The next look asks anew."""
    @functools.wraps(fn)
    def look(*args, **kw):
        if _ASKED.get() is not None:
            return fn(*args, **kw)
        token = _ASKED.set({})
        try:
            return fn(*args, **kw)
        finally:
            _ASKED.reset(token)
    return look


def _once(key, ask):
    """`ask()`, or its answer from earlier in this look."""
    asked = _ASKED.get()
    if asked is None:
        return ask()
    if key not in asked:
        asked[key] = ask()
    return asked[key]


class InstallError(Exception):
    """Something the person has to fix first; the message names the file and the fix."""


def default_settings_path() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(base).expanduser() if base else Path.home() / ".claude") / "settings.json"


def other_gate_names(home: Path) -> list[str]:
    """`approvals.other_gates` from Lunete's settings file: plugin names of other tools that also hold risky commands.
    Missing or unreadable counts as none."""
    try:
        names = json.loads((Path(home) / "settings.json").read_text(encoding="utf-8"))["approvals"]["other_gates"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [n for n in names if isinstance(n, str)] if isinstance(names, list) else []


def other_gate(home: Path, *files: Path) -> str | None:
    """The id, as the person's own file spells it (for example `<name>@<marketplace>`), of an enabled plugin whose
    name is in `approvals.other_gates`, from `enabledPlugins` of any of these Claude Code settings files, read only.
    A file that is missing, unreadable or not valid JSON counts as having none: this is a courtesy line, never a
    reason to fail."""
    names = set(other_gate_names(home))
    if not names:
        return None
    for path in files:
        try:
            plugins = _look(Path(path)).get("enabledPlugins")
        except InstallError:
            continue
        if isinstance(plugins, dict):
            for key, on in plugins.items():
                if on is True and isinstance(key, str) and key.split("@", 1)[0] in names:
                    return key
    return None


def other_gate_line(plugin: str) -> str:
    return (f"Another tool also holds risky commands: the plugin {plugin} is on in your Claude Code settings. Both will ask "
            f"for the same command, one after the other. Pick one: turn it off with `claude plugin disable {plugin}` "
            f"(or the /plugin menu inside Claude Code), or take Lunete's hook out with `{me()} gate remove`.")


def user_settings_path() -> Path:
    """The person's own Claude Code settings file, read only for the line about another tool (a name tests replace)."""
    return default_settings_path()


def _windows() -> bool:
    """A name tests replace: patching `os.name` itself would break every path."""
    return os.name == "nt"


def launcher() -> str:
    """The Python code the hook runs in place of `-m lunete`. `-m` puts the current folder first on sys.path, and Claude
    Code runs hooks in the project folder, so a `lunete/` package there would run instead of Lunete. This drops the
    current folder from the path and adds the folder this Lunete was loaded from (last, so it matters only for a
    source checkout that isn't installed), then runs Lunete exactly as `-m lunete` does. Nothing but the built-in `sys`
    is imported before the folder is off the path: a `types.py` in the project would be loaded in place of Python's own,
    and a hook that ends in an error lets the command through.

    The hook starts it with `-Ic`: `-I` makes Python ignore PYTHONPATH (which can name the project folder), PYTHONHOME and
    PYTHONIOENCODING. It also leaves out the person's own site-packages, where `pip install --user` puts Lunete, so that
    folder is added last: when the folder named here is gone, a Lunete there still holds commands."""
    return launcher_code()


def launcher_code(here: str | None = None, windows: bool | None = None) -> str:
    """`launcher`'s code for the folder `here`. For Windows it holds no double quote, `$`, backtick, `%` or doubled
    backslash, so that it can stand between double quotes for Git Bash, PowerShell and cmd and arrive unchanged."""
    here = str(Path(__file__).resolve().parent.parent) if here is None else here
    windows = _windows() if windows is None else windows
    if windows:
        q = "'"
        folder = q + "".join(c if c.isascii() and c.isprintable() and c not in """'"$`%!\\"""
                             else f"\\x{ord(c):02x}" if ord(c) < 0x100 else f"\\u{ord(c):04x}" if ord(c) <= 0xFFFF
                             else f"\\U{ord(c):08x}" for c in here.replace("\\", "/")) + q
    else:
        q = '"'
        # Python reads JSON's escapes the same way, except a pair like \ud83d\ude80 (an emoji): that character goes in as it is.
        folder = q + "".join(c if ord(c) > 0xFFFF else json.dumps(c)[1:-1] for c in here) + q
    return (f'import sys; sys.path[:] = [p for p in sys.path if p not in ({q}{q}, {q}.{q})] + [' + folder + ']; '
            f'import runpy, site; sys.path.append(site.getusersitepackages()); runpy.run_module({q}lunete{q}, '
            f'run_name={q}__main__{q}, alter_sys=True)')


# A word that Git Bash, PowerShell and cmd all take as it is, unquoted.
PLAIN_RE = re.compile(r"[\w.:/~+\-]+")


def _short_path(path: str) -> str | None:
    """Windows' short (8.3) name of a file, which has no spaces; None where there is none."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        length = ctypes.windll.kernel32.GetShortPathNameW(path, buf, len(buf))
    except (AttributeError, OSError, ValueError):
        return None
    return buf.value if 0 < length < len(buf) else None


def windows_line(program: str, code: str, rest: list[str], short=_short_path) -> str:
    """The hook's command line on Windows, where Claude Code hands it to Git Bash, or to PowerShell when Git Bash isn't
    installed (code.claude.com/docs/en/hooks, 26 Dec 2026). Git Bash eats unquoted backslashes, so every path has
    forward ones. A program path with a space has no spelling that both run: its short name is used, and failing that
    the line is PowerShell's own, which `entry` tells Claude Code."""
    path = program.replace("\\", "/")
    if not PLAIN_RE.fullmatch(path):
        near = (short(program) or "").replace("\\", "/")
        path = near if PLAIN_RE.fullmatch(near) else "& '" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", path) + "'"
    words = [path, "-Ic", f'"{code}"']
    for i, arg in enumerate(rest):
        if i and rest[i - 1] == "--home":
            arg = arg.replace("\\", "/")
            if set(arg) & set('"$`%\u201c\u201d\u201e'):
                raise InstallError(f"Lunete's data folder {arg} holds a character that a Windows shell would rewrite "
                                   '(one of " $ ` %). Choose a folder without it')
        words.append(arg if PLAIN_RE.fullmatch(arg) else f'"{arg}"')
    return " ".join(words)


def entry(command: str, timeout: int) -> dict:
    """One hook as Claude Code's settings hold it. A line that starts with `&` is PowerShell's and names it."""
    return {"type": "command", "command": command, "timeout": timeout,
            **({"shell": "powershell"} if command.startswith("& ") else {})}


def _renew(have: dict, command: str, timeout: int) -> None:
    have.pop("shell", None)
    have.update(entry(command, timeout))


def unstartable(have: dict | None) -> str | None:
    """Why this hook of Lunete's likely never starts on Windows, as a sentence; else None. Lines written before 26 Dec
    2026 spell paths with backslashes and quote for cmd: Git Bash and PowerShell can't run most of them."""
    command = have.get("command") if have else None
    if not _windows() or not isinstance(command, str):
        return None
    if not (re.match(r'\s*[^\s"\'&]*\\', command) or re.search(r'run_module\(\\"lunete', command)):
        return None
    return ("Its command is written in a way that Git Bash and PowerShell, which Claude Code uses on Windows, likely can't "
            "start: with Git Bash, Claude Code goes on and nothing is held; without Git Bash it blocks every shell call.")


def _join(rest: list[str]) -> str:
    if _windows():
        return windows_line(sys.executable, launcher(), rest)
    return shlex.join([sys.executable, "-Ic", launcher(), *rest])


def hook_limit(home: Path) -> int:
    """The longest the installed hook waits: Lunete's wait now, plus the hook's margin. It is written into the hook
    command, so a wait raised later in Settings can't outlive Claude Code's timeout (which lets the command run)."""
    return int(gate_hook.configured_wait(home)) + gate_hook.CLIENT_MARGIN_S


def hook_command(home: Path | None = None, limit: int | None = None) -> str:
    """The command Claude Code runs. When Lunete's data folder was chosen with $LUNETE_HOME at install, it carries
    `--home <folder>`, because Claude Code's own environment won't have the variable (and a `VAR=value` prefix would
    not work on Windows)."""
    argv = ["gate", "check"]
    if home is not None and env("HOME"):
        argv += ["--home", str(Path(home).expanduser().resolve())]
    if limit is not None:
        argv += ["--limit", str(int(limit))]
    return _join(argv)


def notify_command(home: Path | None = None) -> str:
    """The permission-prompt hook's command: `gate notify`, with `--home` on the same terms as `gate check`."""
    argv = ["gate", "notify"]
    if home is not None and env("HOME"):
        argv += ["--home", str(Path(home).expanduser().resolve())]
    return _join(argv)


def hook_timeout(home: Path) -> int:
    return int(gate_hook.configured_wait(home)) + TIMEOUT_EXTRA_S


def _not_json(name: str):
    """NaN and Infinity are Python's, not JSON's: Claude Code can't read a file that holds them either."""
    raise ValueError(f"{name} is not allowed")


def _look(path: Path) -> dict:
    """The settings in a file that is only looked at, at a start for example. It may come from a stranger's project: a device or
    a pipe, which may never end, isn't opened, a file over LOOK_MOST isn't read whole, and one with more than LOOK_ENTRIES isn't
    checked. A link to a regular file is fine."""
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            raise InstallError(f"{path} isn't a regular file, so Lunete didn't read it")
    except OSError:
        pass  # `_read` says why
    data = _read(path, LOOK_MOST)[1]
    events = data["hooks"].values() if isinstance(data.get("hooks"), dict) else ()
    groups = [g for event in events if isinstance(event, list) for g in event]
    if max(len(groups), sum(len(_commands(g)) for g in groups)) > LOOK_ENTRIES:
        raise InstallError(f"{path} has more than {LOOK_ENTRIES} hook entries, so Lunete didn't check it")
    return data


def _read(path: Path, most: int | None = None) -> tuple[str | None, dict]:
    """(text or None when the file doesn't exist, parsed settings). Raises InstallError for what can't be edited safely, and for
    a file of more than `most` bytes."""
    try:
        with path.open("rb") as f:
            raw = f.read() if most is None else f.read(most + 1)
        if most is not None and len(raw) > most:
            raise InstallError(f"{path} is larger than {most >> 20} MB, so Lunete didn't read it")
        text = raw.decode("utf-8")  # not read_text: that turns the file's CRLF into LF
    except FileNotFoundError:
        return None, {}
    except (OSError, UnicodeDecodeError) as e:
        raise InstallError(f"{path} can't be read ({e}); fix its permissions and run this again") from None
    if not text.strip():
        return text, {}
    try:
        data = json.loads(text, parse_constant=_not_json)
    except ValueError as e:
        raise InstallError(f"{path} isn't valid JSON ({e}); Lunete won't edit a file it can't read. "
                           "Fix it (or move it aside) and run this again") from None
    except RecursionError:
        raise InstallError(f"{path} is nested too deep to read; fix it (or move it aside) and run this again") from None
    if not isinstance(data, dict):
        raise InstallError(f"{path} should hold one JSON object, not {type(data).__name__}; fix it and run this again")
    return text, data


def _groups(data: dict, path: Path, create: bool = False, event: str = "PreToolUse") -> list:
    hooks = data.get("hooks")
    if hooks is None:
        if not create:
            return []
        hooks = data["hooks"] = {}
    if not isinstance(hooks, dict):
        raise InstallError(f'"hooks" in {path} should be an object; fix it and run this again')
    pre = hooks.get(event)
    if pre is None:
        if not create:
            return []
        pre = hooks[event] = []
    if not isinstance(pre, list):
        raise InstallError(f'"hooks.{event}" in {path} should be a list; fix it and run this again')
    return pre


def _commands(group) -> list[str]:
    inner = group.get("hooks") if isinstance(group, dict) else None
    return [h["command"] if isinstance(h, dict) and isinstance(h.get("command"), str) and h["command"]
            else f"({h.get('type', 'hook')})" if isinstance(h, dict) else "(hook)"
            for h in inner] if isinstance(inner, list) else []


def _is_ours(h, pattern: re.Pattern = HOOK_RE) -> bool:
    return isinstance(h, dict) and isinstance(h.get("command"), str) and bool(pattern.search(h["command"]))


def _tangled(matcher: str) -> bool:
    """Whether trying this matcher could take very long: a project's file can hold one made for that. An upper bound of the ways
    to try it on a tool's name (20 letters), from its repeats, groups and alternatives; a repeated group has no such bound."""
    if re.search(r"\)\s*[*+?{]|\(\?[^:=!]", matcher):
        return True
    repeats, groups = len(re.findall(r"[*+?{]", matcher)), matcher.count("(")
    if repeats > 3 or groups > 10:
        return True
    return math.comb(20 + repeats, repeats) * ((matcher.count("|") / groups + 1) ** groups if groups else 1) > 2_000  # Lunete's own: about 1,200


def matches_bash(matcher, tool: str = "Bash") -> bool:
    """Whether a PreToolUse matcher covers the Bash tool, or another named `tool` (docs: empty or * is all; letters, digits, _ - space , | is
    an exact list; anything else is an unanchored regular expression). One
    that could take very long isn't tried and counts as not covering it, like one that can't be read."""
    if matcher in (None, "", "*"):
        return True
    if not isinstance(matcher, str):
        return False
    if re.fullmatch(r"[A-Za-z0-9_\- ,|]*", matcher):
        return tool in [m.strip() for m in re.split(r"[|,]", matcher)]
    if _tangled(matcher):
        return False
    try:
        return re.search(matcher, tool) is not None
    except re.error:
        return False


def others_on_bash(data: dict, path: Path) -> list[str]:
    """Commands of other hooks that also run before Bash, in the words of what they are."""
    found = []
    for g in _groups(data, path):
        if isinstance(g, dict) and matches_bash(g.get("matcher")):
            found += [c for c, h in zip(_commands(g), g.get("hooks") or [], strict=False) if not _is_ours(h)]
    return found


def installed(data: dict, path: Path, event: str = "PreToolUse") -> dict | None:
    """Lunete's own entry for this event (the approvals hook, or with "Notification" the permission-prompt one): the
    first that runs, else the first that can start, else the first."""
    pattern = NOTIFY_RE if event == "Notification" else HOOK_RE
    ours = [h for g in _groups(data, path, event=event) if isinstance(g, dict) and isinstance(g.get("hooks"), list)
            for h in g["hooks"] if _is_ours(h, pattern)]
    able = [h for h in ours if missing_part(h) is None] or ours
    return next((h for h in able if event == "Notification" or _group_of(data, path, h)[1] is None), able[0] if able else None)


def _group_of(data: dict, path: Path, have: dict) -> tuple[dict | None, str | None]:
    """The group that holds this approvals hook, and its matcher as JSON when that leaves Bash out."""
    for g in _groups(data, path):
        if isinstance(g, dict) and isinstance(g.get("hooks"), list) and any(h is have for h in g["hooks"]):
            return g, None if matches_bash(g.get("matcher")) else json.dumps(g.get("matcher"), ensure_ascii=False)
    return None, None


def missed_shells(data: dict, path: Path, have: dict | None) -> str | None:
    """The shell tools that the approvals hook's matcher leaves out though it covers Bash, as a sentence; else None."""
    group, off = _group_of(data, path, have) if have is not None else (None, None)
    if group is None or off:
        return None
    missed = [t for t in gate_hook.SHELLS if not matches_bash(group.get("matcher"), t)]
    if not missed:
        return None
    return (f"Its matcher is {json.dumps(group.get('matcher'), ensure_ascii=False)}, so these shell tools may not be held: "
            f"{', '.join(missed)} (PowerShell is Claude Code's on Windows, exec is Devin CLI's).")


def gaps(data: dict, path: Path, have: dict | None) -> list[str]:
    """What an approvals hook that runs still leaves open in this file, one sentence each: an earlier install."""
    if have is None or _group_of(data, path, have)[1]:
        return []
    found = [missed] if (missed := missed_shells(data, path, have)) else []
    try:
        skill = installed(data, path, SKILL_EVENT)
    except InstallError:
        skill = None
    if skill is None or missing_part(skill) or unstartable(skill):
        found.append(SKILLS_OFF)
    return found


def _missed_words(data: dict, path: Path, have: dict | None) -> str | None:
    """The gaps as the page shows them, with the command where `gate install` closes one (a matcher of the person's own
    stays as it is, so the command would not help there)."""
    found = gaps(data, path, have)
    if found and (SKILLS_OFF in found or _group_of(data, path, have)[0].get("matcher") == "Bash"):
        found.append(f"Run `{repair_command(path)}`.")
    return " ".join(found) or None


def _claude_path() -> str | None:
    """The `claude` on the PATH; never one that lies in the current folder, which a project could have put there."""
    found = shutil.which("claude")
    if not found or not os.path.isabs(found) or os.path.dirname(found) == os.getcwd():
        return None
    return found


def claude_version() -> tuple[int, int, int] | None:
    """The version that `claude --version` reports; None when there is no such program or it can't be read."""
    program = _claude_path()
    if program is None:
        return None
    try:
        said = subprocess.run([program, "--version"], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL).stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    m = re.match(r"\s*(\d+)\.(\d+)\.(\d+)", said or "")
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def never_run(data: dict, path: Path, have: dict | None) -> str | None:
    """Why Claude Code doesn't run the approvals hook that this settings file has, as a sentence; None when it does."""
    if have is None:
        return None
    if data.get("disableAllHooks") is True:
        return 'This file has "disableAllHooks": true, so Claude Code runs no hook. Take that line out.'
    if why := unstartable(have):
        return why
    if matcher := _group_of(data, path, have)[1]:
        return f"Its matcher is {matcher}, so Claude Code doesn't run it before Bash commands."
    return None


def _finds_lunete() -> bool:
    """Whether `-m lunete` works for this Python in any folder. It asks this same Python, away from the current folder."""
    look = "import importlib.util, sys; sys.exit(importlib.util.find_spec('lunete') is None)"
    clean = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    try:
        return subprocess.run([sys.executable, "-c", look], cwd=Path(sys.executable).anchor or None, env=clean, timeout=10,
                              stdin=subprocess.DEVNULL, capture_output=True).returncode != 1
    except (OSError, ValueError, subprocess.SubprocessError):
        return True  # it can't be told


# The launcher's last folder, as `launcher` writes it: the one that Lunete was loaded from.
FOLDER_RE = re.compile(r"""\] \+ \[("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')\]; """
                       r"""(?:import runpy(?:, site; sys\.path\.append\(site\.getusersitepackages\(\)\))?; )?runpy\.run_module""")


ISOLATED_RE = re.compile(r"-[bBdEiOPqRsSuvx]*I\w*")  # Python's -I, alone or as in -Ic: one whole word
# A command that starts Lunete's hook, wherever it stands in a shell line; quotes and backslashes are out by then (`_flat`).
RUNS_RE = re.compile(r"(?:(?<!\S)-m\s*lunete|\brun_module\(lunete\b[^)]*\)|(?<![\w.-])lunete(?:\.exe|/__main__\.py)?)"
                     r"\s+gate\s+(?:check|notify)(?![\w-])")
OLD_LAUNCHER_LINE = ("A Lunete hook in this file is from an earlier version, or typed by hand: a file in your project named like one of "
                     "Python's own (types.py, for example) can stop it, and then risky commands run unasked. `gate install` replaces it.")


def old_launcher(*hooks: dict | None) -> bool:
    """Whether one of these hooks of Lunete's starts Python without `-I`, so that a project file can still be loaded in
    place of a module it needs: every hook written before 25 Dec 2026, and `-m lunete`."""
    found = [(h["command"], HOOK_RE.search(h["command"]) or NOTIFY_RE.search(h["command"])) for h in hooks if h is not None]
    return any(m is not None and not _isolated(command[:m.start()]) for command, m in found)


def _isolated(before: str) -> bool:
    """Whether the Python started here has -I, from the command up to Lunete's name (with the launcher's code, up to -c).
    Nothing but further options of Python's may follow it: an -I of a wrapper (`xargs -I {}`, `env -I`) has the program after
    it. It reads word by word, once: a project's file can hold a line made to keep one long pattern busy for hours."""
    code = list(re.finditer(r"\s-[A-Za-z]*c(?=\s)", before))
    found = value = False  # value: this word belongs to the -X or -W before it
    for word in (before[:code[-1].end()] if code else before).split()[1:]:
        if value:
            value = False
        elif ISOLATED_RE.fullmatch(word):
            found = True
        elif found:
            found, value = len(word) > 1 and word[0] == "-", word in ("-X", "-W")
    return found


def _flat(command: str) -> str:
    return re.sub(r"""\\*["']""", "", command.replace("\\\n", " ")).replace("\\", "/").replace(",", " ")  # a Python list's commas too


def runs_old(command: str) -> bool:
    """Whether a hook of Lunete's that a project file can stop is started anywhere in this shell line or script."""
    flat = _flat(command)
    return any(not _isolated(flat[:m.start()]) for m in RUNS_RE.finditer(flat))


# One word of a shell line: quoted parts, and characters that neither end nor redirect a command.
_WORD = r"""(?:"(?:\\.|[^"\\])*"|'[^']*'|[^ \t\r\n;&|<>"'`])+"""
# A hook's command as Lunete writes it, in any version, or as its docs had people type it: a program, -c or -Ic with the
# launcher's code (or -m lunete), then `gate check` or `gate notify` with at most --home and --limit.
OWN_RE = re.compile(rf"""\s*(?:& )?{_WORD}[ \t]+(?:-I?c[ \t]+(?P<code>{_WORD})|-m[ \t]+lunete)[ \t]+gate[ \t]+(?:check|notify)"""
                    rf"""(?:[ \t]+--(?:home|limit)(?:=|[ \t]+){_WORD})*\s*""")
HOME_RE = re.compile(rf"""(?:^|\s)--home(=|\s+)({_WORD})""")


def lunetes_own(command: str) -> bool:
    """Whether writing this hook's command anew loses nothing: no redirect, second command, wrapper or option of the
    person's own stands in it."""
    m = OWN_RE.fullmatch(command)
    if m is None:
        return False
    code = m.group("code")
    return code is None or (code.lstrip("\"'").startswith("import sys") and code.rstrip("\"'").endswith("alter_sys=True)"))


def _unquote(word: str) -> str:
    if _windows():
        return word[1:-1] if len(word) > 1 and word[0] == word[-1] and word[0] in "\"'" else word
    try:
        return "".join(shlex.split(word))
    except ValueError:
        return word


def _home_of(command: str) -> str | None:
    """The data folder written into a hook's command (`--home`), if there is one."""
    found = HOME_RE.search(command)
    return _unquote(found.group(2)) if found else None


def _names_one_folder(folder: str, word: str | None = None) -> bool:
    """Whether this is one and the same folder wherever the hook runs: a full path, and in a command (`word`, as it is
    spelled there) nothing that the shell would fill in."""
    fixed = os.path.isabs(folder) or _windows() and ntpath.isabs(folder)
    literal = word is None or not _windows() and word == shlex.quote(folder)  # as Lunete itself writes it
    return fixed and (literal or not set(word) & set("$`*?[]{}%" if _windows() else "$`*?[]{}"))


def _data_given(command: str, data: dict) -> tuple[str | None, bool]:
    """The data folder this hook's command is pointed at (its --home, else a LUNETE_HOME set in front of the command or
    under "env" in the settings file; None for the usual one), and whether that is certain. `gate check` takes the first
    --home and passes over --home=X, `gate notify` takes the last and reads both, and a relative folder is another one in
    each project: none of these is certain, nor is a command with parts that Lunete didn't write."""
    homes = HOME_RE.findall(command)
    if homes:
        given = _unquote(homes[0][1])
        return given, (lunetes_own(command) and len(homes) == 1 and homes[0][0] != "="
                       and _names_one_folder(os.path.expanduser(given), homes[0][1]))
    block = data.get("env") if isinstance(data.get("env"), dict) else {}
    for name in ENV_NAMES["HOME"]:
        if m := re.search(rf"(?:^|\s){name}=({_WORD})\s*", command):
            given = _unquote(m.group(1))
            return given, (m.start() == 0 and lunetes_own(command[m.end():]) and _names_one_folder(given, m.group(1)))
        if isinstance(block.get(name), str) and block[name]:
            return block[name], lunetes_own(command) and _names_one_folder(block[name])
    return None, lunetes_own(command)


def _moves(was: str, new: str, data: dict, added: bool = False) -> tuple[str, str | None] | None:
    """What to say when this hook may ask another data folder once it is written anew (or, with `added`, when a hook that
    is new here may ask another one than the approvals hook, which stays), and its folder now when that is certain. None
    when it is the same one, and when both commands leave the folder to the same settings."""
    (old_home, sure), (new_home, new_sure) = _data_given(was, data), _data_given(new, data)
    named = [any(re.search(rf"(?:^|\s)(?:--home|{name}=)", c) for name in ENV_NAMES["HOME"]) for c in (was, new)]
    same = _folder(old_home) == _folder(new_home) and new_sure
    if not any(named) or same and (sure or not lunetes_own(was)):  # added parts are refused by themselves
        return None
    hook = "approvals" if added else "old"
    then = f"the {'one this adds' if added else 'new one'} uses {new_home or 'the usual folder'}."
    if old_home is None and sure:
        return (f"The {hook} hook names no data folder: it uses the usual one, or the one in LUNETE_HOME if Claude Code was started "
                f"with that; {then}"), None
    if sure:
        return f"The {hook} hook {'uses' if added else 'used'} Lunete's data in {old_home}; {then}", _folder(old_home)
    return f"Lunete can't tell which data folder the {hook} hook uses; {then} That hook's command: {was}", None


def _folder(given: str | None) -> str:
    """One spelling per data folder, so that two can be compared."""
    return os.path.normcase(os.path.realpath(os.path.expanduser(given or os.path.join("~", ".lunete"))))


def _source(command: str) -> str | None:
    """The folder the hook's launcher loads Lunete from, when it can be read."""
    m = FOLDER_RE.search(command)
    if m is None:
        return None
    try:
        return ast.literal_eval(m.group(1)) if m.group(1)[0] == "'" else json.loads(m.group(1))
    except (ValueError, SyntaxError):
        return None


def _scripts(command: str) -> list[str]:
    """The text of the small files that this shell line names by a full path: a script of the person's own may start Lunete's
    hook. It only reads them, and a file named through a variable or a relative path isn't found."""
    try:
        words = shlex.split(command, posix=not _windows())
    except ValueError:
        words = []
    texts = []
    for word in dict.fromkeys([*words, *_flat(command).split()]):
        file = os.path.expanduser(word.strip("\"'();"))
        try:
            if os.path.isabs(file) and os.path.isfile(file) and os.path.getsize(file) <= 65536:
                texts.append(Path(file).read_text(encoding="utf-8"))
        except (OSError, ValueError):  # not a text, or not ours to read
            continue
    return texts


def _left(data: dict, path: Path, removing: bool = False) -> list[str]:
    """What to say of every older hook of Lunete's that stays in this file, not only the one `installed` picks: those it
    recognises, and those inside another shell line, which it can't change without guessing."""
    known, inside = [], []
    for event, pattern in (("PreToolUse", HOOK_RE), ("Notification", NOTIFY_RE), (SKILL_EVENT, HOOK_RE)):
        for g in _groups(data, path, event=event):
            for h in g["hooks"] if isinstance(g, dict) and isinstance(g.get("hooks"), list) else []:
                if _is_ours(h, pattern):
                    known += [h["command"]] if old_launcher(h) else []
                elif isinstance(h, dict) and isinstance(h.get("command"), str) and any(map(runs_old, [h["command"], *_scripts(h["command"])])):
                    inside.append(h["command"])
    said = []
    if known and not removing:
        said.append(f"{path} still has an older hook of Lunete's beside the one `gate install` looks after, and it stays as it is. "
                    "A file in your project can stop it. Take this entry out of the file: " + "; ".join(known))
    if inside:
        said.append(f"{path} has an entry that seems to run a hook of Lunete's from inside another command or a script. `gate "
                    + ("remove` can't take it out, so it stays. " if removing else
                       "install` can't renew it, so it stays as it is. A file in your project may stop it, and while it works, both "
                       "hooks ask. The hook that `gate install` writes does the same work. ")
                    + "If the entry only mentions Lunete, leave it. If it runs Lunete's hook, take it out of the file: "
                    + "; ".join(inside))
    return said


def _argv(command: str) -> list[str]:
    """The hook command's words, as `hook_command` joined them; [] when they can't be told."""
    if not _windows():
        try:
            return shlex.split(command)
        except ValueError:
            return []
    m = re.match(r"""\s*(?:&\s*'((?:[^']|'')+)'|"([^"]+)"|(\S+))\s+(-\S+)\s*(.*)""", command, re.S)
    if not m:  # older lines were joined by list2cmdline: quotes inside a word are \\"
        return []
    return [(m.group(1) or "").replace("''", "'") or m.group(2) or m.group(3), m.group(4), m.group(5).replace('\\"', '"')]


def missing_part(have: dict | None) -> str | None:
    """The path this hook of Lunete's needs and that isn't there: its Python, or the folder its Lunete was in. None when
    both are there, and also when it can't be told (a program found relative to the project, a variable, a wrapper script).
    It only looks: the hook may come from a project's file, so nothing named in it is run."""
    command = have.get("command") if have else None
    return _once(command, lambda: _missing_part(command)) if isinstance(command, str) else None


def _missing_part(command: str) -> str | None:
    argv = _argv(command)
    if len(argv) < 3 or argv[1] not in ("-Ic", "-c", "-m"):  # -c: hooks from before 25 Dec 2026
        return None
    program = os.path.expanduser(argv[0])
    if "$" in program or "%" in program:
        return None
    if os.path.isabs(program):
        if not (os.path.isfile(program) and os.access(program, os.X_OK)):
            return program
    elif "/" in program or "\\" in program:
        return None
    elif shutil.which(program) is None:
        return program
    if argv[1] == "-m" and argv[2].split()[:1] == ["lunete"] and os.path.abspath(shutil.which(program) or program) == os.path.abspath(sys.executable):
        return None if _once(None, _finds_lunete) else f"the package lunete for {program}"
    m = FOLDER_RE.search(argv[2]) if argv[1] in ("-Ic", "-c") else None
    if m is None:
        return None
    try:
        folder = ast.literal_eval(m.group(1)) if m.group(1)[0] == "'" else json.loads(m.group(1))
    except (ValueError, SyntaxError):
        return None
    package = os.path.join(folder, "lunete")
    return None if os.path.isfile(os.path.join(package, "__main__.py")) else package


def _indent(text: str | None) -> int | str:
    m = re.search(r"^([ \t]+)\S", text or "", re.M)
    return m.group(1) if m else 2


def _own_eol(new: str, text: str | None) -> str:
    """New JSON (its strings hold no raw line break) with the line ending most lines of the file have."""
    return new.replace("\n", "\r\n") if text and text.count("\r\n") * 2 > text.count("\n") else new


def _dump(data: dict, text: str | None) -> str:
    new = re.sub("[\ud800-\udfff]", lambda m: f"\\u{ord(m[0]):04x}", json.dumps(data, indent=_indent(text), ensure_ascii=False))  # half a pair: as an escape
    return _own_eol(new + ("\n" if text is None or text.endswith("\n") else ""), text)


def _splice(text: str | None, data: dict) -> str | None:
    """The settings with the new "hooks" key added at the end of the object and every other byte left alone, so the
    diff shows only the hook. None when it isn't that simple (the file has no object to extend, or has "hooks" already);
    the result is checked to parse to exactly `data`."""
    if text is None or not text.rstrip().endswith("}"):
        return None
    ind = _indent(text)
    block = json.dumps({"hooks": data["hooks"]}, indent=ind, ensure_ascii=False)
    member = block[block.index("\n") + 1:block.rindex("\n")]
    body = text.rstrip()
    head = body[:-1].rstrip()
    if head.endswith("{"):
        return None
    out = head + _own_eol(",\n" + member + "\n}", text) + text[len(body):]
    try:
        return out if json.loads(out) == data else None
    except ValueError:
        return None


def _unsplice(text: str, hooks: dict, data: dict) -> str | None:
    """The reverse of `_splice`: the text without the "hooks" member that `install` added at the end, every other byte
    left alone. `hooks` is what the file holds now, `data` the settings without it. None when the member isn't there as
    `install` wrote it; the result is checked to parse to exactly `data`."""
    if "hooks" in data:
        return None
    block = json.dumps({"hooks": hooks}, indent=_indent(text), ensure_ascii=False)
    member = _own_eol(",\n" + block[block.index("\n") + 1:block.rindex("\n")], text)
    if text.count(member) != 1:
        return None
    out = text.replace(member, "")
    try:
        return out if json.loads(out) == data else None
    except ValueError:
        return None


def _diff(path: Path, before: str | None, after: str) -> str:
    return "".join(difflib.unified_diff((before or "").splitlines(True), after.splitlines(True),
                                        f"{path} (now)", f"{path} (after)", n=2))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _state(home: Path) -> dict:
    try:
        st = json.loads((home / STATE).read_text(encoding="utf-8"))
        return st if isinstance(st.get("installs"), dict) else {"installs": {}}
    except (OSError, ValueError, AttributeError):
        return {"installs": {}}


def _save_state(home: Path, st: dict) -> None:
    from .auth import write_private
    write_private(home / STATE, json.dumps(st, indent=2))


def _try_save_state(home: Path, st: dict) -> str | None:
    """Why Lunete's own note of the installs couldn't be saved, or None. The settings file is written by then, so this is
    said and is no reason to fail."""
    try:
        _save_state(home, st)
    except OSError as e:
        return f"Lunete couldn't save its own note of this ({home / STATE}: {e})."
    return None


def _write(path: Path, data: bytes) -> None:
    """Atomically, keeping the file's permissions. A symlinked settings file (a dotfiles link) stays a link:
    the new content goes to the file it points at."""
    if path.is_symlink():
        path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        try:
            os.replace(tmp, path)
        except PermissionError:
            was = os.stat(path).st_mode & 0o777
            if was & 0o200:
                raise
            # Windows won't replace a read-only file. Lift the flag for the swap, owner only: the new file carries `mode`.
            os.chmod(path, 0o600)
            try:
                os.replace(tmp, path)
            except BaseException:
                try:
                    os.chmod(path, was)  # the old file stays read-only, as it was
                except OSError:
                    pass
                raise
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


READ_ONLY = "{} is read-only. Lunete changes it all the same, and it stays read-only."


def _read_only(path: Path) -> bool:
    return path.exists() and not path.stat().st_mode & 0o222


def _quote(arg: str) -> str:
    return subprocess.list2cmdline([arg]) if os.name == "nt" else shlex.quote(arg)


def _home_option() -> str:
    """` --home <folder>` when Lunete's data folder was chosen by hand: a new terminal may not have the variable."""
    return f" --home {_quote(str(Path(own).expanduser().resolve()))}" if (own := env("HOME")) else ""


def repair_command(path: Path) -> str:
    """The `gate install` that mends the hook in this settings file, typed anywhere. `python3` is spelled out in full when
    the one on the PATH isn't the one this Lunete runs on (the Linux app has its own)."""
    start = me()
    if start == "python3 -m lunete" and os.path.abspath(shutil.which("python3") or "") != os.path.abspath(sys.executable):
        start = f"{_quote(sys.executable)} -m lunete"
    try:
        usual = path.resolve() == default_settings_path().resolve()
    except (OSError, RuntimeError):
        usual = False
    return f"{start} gate install" + ("" if usual else f" --settings {_quote(str(path))}") + _home_option()


def _remove_command(path: Path) -> str:
    """The `gate remove` that acts on this settings file: a bare one acts on the default file only."""
    usual = path.resolve() == default_settings_path().resolve()
    return f"{me()} gate remove" + ("" if usual else f" --settings {_quote(str(path))}") + _home_option()


def renew_command(path: Path) -> str:
    """One line that renews the old hooks in this file, typed in any terminal; there is no moment without a hook. The file is
    always named, because that terminal may lack CLAUDE_CONFIG_DIR, and a Lunete that isn't on the PATH is started from its
    own folder, where `-m lunete` finds it."""
    start = repair_command(path).split(" gate install", 1)[0]
    step = f"{start} gate install --settings {_quote(str(path))}{_home_option()}"
    if start == "lunete":
        return step
    # Windows PowerShell 5 has no `&&`
    return f"cd {_quote(str(Path(__file__).resolve().parents[1]))}" + (", then " if os.name == "nt" else " && ") + step


def install(path: Path, home: Path, *, yes: bool = False, dry_run: bool = False, confirm=None, out=print,
            user_settings: Path | None = None) -> int:
    """0 done (or already so), 1 refused or not confirmed."""
    path, home = Path(path), Path(home)
    try:
        text, data = _read(path)
        have, have_notify = installed(data, path), installed(data, path, "Notification")
        have_skill = installed(data, path, SKILL_EVENT)
        before_renewal = [(h, h["command"], (h.get("timeout"), limit_of(h))) for h in (have, have_notify, have_skill) if h is not None]
        gone, gone_notify, gone_skill = missing_part(have), missing_part(have_notify), missing_part(have_skill)
        stale, stale_notify, stale_skill = unstartable(have), unstartable(have_notify), unstartable(have_skill)
        # Those that start and run Lunete, but without -I, so a project file can stop them: written anew as well
        old, old_notify, old_skill = (old_launcher(h) and not (g or s) for h, g, s in (
            (have, gone, stale), (have_notify, gone_notify, stale_notify), (have_skill, gone_skill, stale_skill)))
        version = claude_version() if have_skill is None else None
        add_skill = version is not None and version >= SKILL_SINCE
        if have_skill is None and not add_skill:
            found = f"is {'.'.join(map(str, version))}" if version else "couldn't be asked its version"
            out(f"Commands written into a skill or slash command (!`command` lines) aren't held: the hook for them needs "
                f"Claude Code 2.1.332 or later, and `claude` on your PATH {found}. After updating, run this again.")
        if data.get("disableAllHooks") is True:
            out(f'{path} has "disableAllHooks": true. Claude Code runs no hook, so nothing is held until you take that line out.')
        group, matcher = _group_of(data, path, have) if have is not None else (None, None)
        # "Bash" is what earlier versions wrote. Any other matcher that covers Bash is the person's own and stays.
        narrow = group is not None and group.get("matcher") == "Bash"
        if matcher and not gone:
            out(f"The approvals hook in {path} has the matcher {matcher}, so Claude Code doesn't run it before Bash commands. "
                "This gives it the matcher for every shell tool.")
        elif narrow:
            out(f"{missed_shells(data, path, have)} This widens the matcher.")
        change = bool(matcher) or narrow
        if change:
            if len(group["hooks"]) == 1:
                group["matcher"] = gate_hook.MATCHER
            else:  # hooks of the person's own stand beside it, and theirs keep their matcher
                group["hooks"] = [h for h in group["hooks"] if h is not have]
                _groups(data, path).append({"matcher": gate_hook.MATCHER, "hooks": [have]})
        if have is not None and have_notify is not None and not (gone or gone_notify or gone_skill or stale or stale_notify
                                                                or stale_skill or old or old_notify or old_skill or change
                                                                or add_skill):
            if left := _left(data, path):
                out("Not repaired: " + "\n".join(left))
                _say_off(home, user_settings, out)
                return 1
            out(f"Already installed in {path}; nothing to change.")
            if missed := missed_shells(data, path, have):
                out(missed)
            if have.get("timeout") != hook_timeout(home) or over_limit(have, gate_hook.configured_wait(home)):
                out(f"Its timeout is {have.get('timeout')} s; Lunete's wait now needs {hook_timeout(home)} s. "
                    "Run `gate remove`, then `gate install`, to update it.")
            _say_off(home, user_settings, out)
            return 0
        others = others_on_bash(data, path) if have is None else []
        first = "hooks" not in data
        if have is None:
            _groups(data, path, create=True).append({"matcher": gate_hook.MATCHER, "hooks": [
                entry(hook_command(home, hook_limit(home)), hook_timeout(home))]})
        elif gone:
            out(f"The approvals hook in {path} can't start: {gone} is gone, so it holds nothing. This puts a working one in "
                "its place. If that is on a drive that isn't connected now, you can connect it instead.")
            _renew(have, hook_command(home, hook_limit(home)), hook_timeout(home))
        elif stale:
            out(f"The approvals hook in {path} is replaced. {stale}")
            _renew(have, hook_command(home, hook_limit(home)), hook_timeout(home))
        elif old:
            _renew(have, hook_command(home, hook_limit(home)), hook_timeout(home))
        elif have_notify is None and not change:
            out("The approvals hook is already there; this adds the one for permission prompts.")
        if have_notify is None:
            _groups(data, path, create=True, event="Notification").append({"matcher": NOTIFY_MATCHER, "hooks": [
                entry(notify_command(home), NOTIFY_TIMEOUT_S)]})
        elif gone_notify or stale_notify or old_notify:
            if gone_notify and not gone:
                out(f"The hook for permission prompts can't start: {gone_notify} is gone. This puts a working one in its place.")
            _renew(have_notify, notify_command(home), NOTIFY_TIMEOUT_S)
        if add_skill or gone_skill or stale_skill or old_skill:
            line, limit = hook_command(home, hook_limit(home)), hook_timeout(home)
            if add_skill:
                out("This adds a hook for the commands written into skills and slash commands.")
                have_skill = {}
                _groups(data, path, create=True, event=SKILL_EVENT).append({"matcher": SKILL_MATCHER, "hooks": [have_skill]})
            elif gone_skill:
                out(f"The hook for commands in skills can't start: {gone_skill} is gone. This puts a working one in its place.")
            elif stale_skill:
                out(f"The hook for commands in skills in {path} is replaced. {stale_skill}")
            _renew(have_skill, line, limit)
            have_skill["onFailure"] = "block"  # a hook that fails must not run a skill's command (the page's advice)
        after = (_splice(text, data) if first else None) or _dump(data, text)
        renewed = [(was, h["command"]) for h, was, _ in before_renewal if h["command"] != was]
        waits = [(what, a, b) for h, was, limits in before_renewal if h["command"] != was
                 for what, a, b in zip(("timeout", "--limit"), limits, (h.get("timeout"), limit_of(h)), strict=True)
                 if a is not None and a != b]
        moved = [move for was, new in renewed if (move := _moves(was, new, data))]
        if have is not None and all(h is not have or h["command"] == was for h, was, _ in before_renewal):
            beside = [h["command"] for h in (installed(data, path, "Notification") if have_notify is None else None,
                                             have_skill if add_skill else None) if h is not None]
            moved += [move for new in beside if (move := _moves(have["command"], new, data, added=True))]
        added_to = [was for was, _ in renewed if not lunetes_own(was)]
        left = _left(data, path)
    except InstallError as e:
        out(f"Nothing changed. {e}.")
        return 1
    if old or old_notify or old_skill:
        out(OLD_LAUNCHER_LINE)
    for line in dict.fromkeys(line for line, _ in moved):
        out(line)
    for was in added_to:
        out(f"A hook's command here has parts that Lunete didn't write, and the new one drops them. It was: {was}")
    for what, a, b in dict.fromkeys(waits):
        out(f"The old hook's {what} was {a} s; the new one has {b} s.")
    for a, b in dict.fromkeys((_source(was), _source(new)) for was, new in renewed):
        if a and b and _folder(a) != _folder(b) and os.path.isfile(os.path.join(a, "lunete", "__main__.py")):
            out(f"The old hook ran the Lunete in {a}; the new one runs the one in {b}.")
    if plugin := other_gate(home, path, user_settings or user_settings_path()):
        out(other_gate_line(plugin))
    out(f"This is the change to {path}:" + ("" if text is not None else " (the file doesn't exist yet; it will be made)"))
    out(_diff(path, text, after).rstrip("\n"))
    if others:
        out("Another hook already runs before Bash commands: " + "; ".join(others).encode("utf-8", "backslashreplace").decode())  # half a pair
        out("Both will run, one after another; if they disagree, a deny beats an ask, and an ask beats an allow.")
    if _read_only(path):
        out(READ_ONLY.format(path))
    if dry_run:
        out("Dry run: nothing was written.")
        return 0
    if yes and (moved or added_to):
        old_folders = {folder for _, folder in moved}
        unsure = None in old_folders
        why = " or ".join(w for w, on in (("renew a hook when it can't tell that the data folder stays the same", unsure),
                                          ("move a hook to another data folder, or add one that asks another", moved and not unsure),
                                          ("drop what was added to a hook's command", added_to)) if on)
        out(f"Nothing was written: --yes doesn't {why}. To write this change, run `gate install` without --yes in a terminal "
            "and answer y.")
        if unsure:
            out("The right data folder is the one your running Lunete uses. If that isn't the new hook's, add `--home` and that folder, "
                "written out in full.")
        elif moved and len(old_folders) == 1:
            keep = repair_command(path).removesuffix(_home_option())
            out(f"To keep the data folder the hook has now, run `{keep} --home {_quote(old_folders.pop())}`.")
        return 1
    if not yes and not (confirm and confirm("Write this change? [y/N] ")):
        out("Nothing was written. " + ("To write it, run this in a terminal and answer y." if moved or added_to
                                       else "Run again with --yes to write it."))
        return 1
    backup, made_dir, wrote = None, not path.parent.exists(), False
    try:
        gate.ensure_token(home)
        before = path.read_bytes() if path.exists() else None
        if before != (None if text is None else text.encode("utf-8")):  # Claude Code writes this file too
            out(f"Nothing changed. {path} was changed while this waited for your answer. Run this again to see the change to the file as it is now.")
            return 1
        if before is not None:
            stamp, n = time.strftime("%Y%m%d-%H%M%S"), 1
            backup = path.with_name(f"{path.name}.lunete-backup-{stamp}")
            while backup.exists():  # never over an earlier backup (one `remove` may still restore from)
                backup, n = path.with_name(f"{path.name}.lunete-backup-{stamp}-{n}"), n + 1
            with os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
                f.write(before)
            os.chmod(backup, path.stat().st_mode & 0o777 | 0o600)  # "env" can hold keys: open to nobody the file isn't open to
        _write(path, after.encode("utf-8"))
        wrote = True
    except OSError as e:  # a folder or file that refuses the write: say so, and leave no backup of a change that wasn't made
        if backup is not None and not wrote:
            try:
                backup.unlink()
            except OSError:
                pass
        out(f"Nothing changed. {path} can't be written ({e}); fix its permissions and run this again.")
        return 1
    st = _state(home)
    rec = st["installs"].get(str(path.resolve()))
    if not before_renewal:  # a file that held an older hook of Lunete's is no original for `remove` to bring back
        st["installs"][str(path.resolve())] = {"after_sha256": _sha(path.read_bytes()), "backup": str(backup) if backup else None,
                                               "existed": text is not None, "made_dir": made_dir, "at": time.time()}
    elif rec is not None and before is not None and _sha(before) == rec.get("after_sha256"):
        rec["after_sha256"] = _sha(path.read_bytes())  # still only Lunete's changes: `remove` can still restore the original
    unsaved = _try_save_state(home, st)
    repaired = (gone or gone_notify or gone_skill or stale or stale_notify or stale_skill or old or old_notify or old_skill
                or change)
    done = "Written, but not repaired" if left else "Repaired" if repaired else "Installed"
    out(f"{done}. {'Backup: ' + str(backup) + '. ' if backup else ''}Undo it with `{_remove_command(path)}`.")
    for line in left:
        out(line)
    if unsaved:
        out(unsaved + " The hooks work. `gate remove` will take them out and leave the rest of the file, but not bring the backup back by itself.")
    out("Claude Code normally reloads a changed settings file in running sessions; Lunete can't see whether one has.")
    _say_off(home, user_settings, out)
    return 1 if left else 0


def remove(path: Path, home: Path, *, dry_run: bool = False, out=print) -> int:
    path, home = Path(path), Path(home)
    try:
        text, data = _read(path)
        if all(installed(data, path, event) is None for event in ("PreToolUse", "Notification", SKILL_EVENT)):
            out(f"Lunete's hooks aren't in {path}; nothing to remove.")
            for line in _left(data, path, removing=True):
                out(line)
            return 0
        st = _state(home)
        rec = st["installs"].get(str(path.resolve()))
        # Exactly as `install` left it: the original comes back byte for byte, or the file goes if install made it.
        untouched = rec is not None and _sha(path.read_bytes()) == rec.get("after_sha256")
        backup = Path(rec["backup"]) if untouched and rec.get("backup") else None
        if untouched and backup is not None and backup.is_file():
            restore: bytes | None = backup.read_bytes()
        elif untouched and not rec["existed"]:
            restore = None
        else:
            untouched = False
            was = copy.deepcopy(data["hooks"])
            for event, pattern in (("PreToolUse", HOOK_RE), ("Notification", NOTIFY_RE), (SKILL_EVENT, HOOK_RE)):  # edit out ours and nothing else
                groups = _groups(data, path, event=event)
                if not groups:
                    continue
                emptied = []  # groups our removal left empty; a group the user left empty on purpose stays
                for g in groups:
                    if isinstance(g, dict) and isinstance(g.get("hooks"), list):
                        kept = [h for h in g["hooks"] if not _is_ours(h, pattern)]
                        if not kept and g["hooks"]:
                            emptied.append(g)
                        g["hooks"] = kept
                left = [g for g in groups if not any(g is e for e in emptied)]
                if left:
                    data["hooks"][event] = left
                else:
                    del data["hooks"][event]
            if "hooks" in data and not data["hooks"]:
                del data["hooks"]
            restore = (_unsplice(text, was, data) or _dump(data, text)).encode("utf-8")
        stays = _left(json.loads(restore) if restore and restore.strip() else {}, path, removing=True)
    except InstallError as e:
        out(f"Nothing changed. {e}.")
        return 1
    if restore is None:
        out(f"{path} was made by `gate install` and holds nothing else: it will be deleted.")
    else:
        out(f"This is the change to {path}:")
        out(_diff(path, text, restore.decode("utf-8", "replace")).rstrip("\n"))
    if restore is not None and _read_only(path):
        out(READ_ONLY.format(path))
    if dry_run:
        out("Dry run: nothing was written.")
        return 0
    try:
        if restore is None:
            (path.resolve() if path.is_symlink() else path).unlink()  # a link stays as the user made it
        else:
            _write(path, restore)
    except OSError as e:
        out(f"Nothing changed. {path} can't be written ({e}); fix its permissions and run this again.")
        return 1
    if restore is None and rec.get("made_dir"):  # `install` made the folder (a project's .claude): leave no empty one behind
        try:
            path.parent.rmdir()  # only an empty folder goes
            out(f"Also removed the empty folder {path.parent}, which `gate install` made.")
        except OSError:
            pass
    st["installs"].pop(str(path.resolve()), None)
    unsaved = _try_save_state(home, st)
    out("Removed Lunete's hooks. " + ("The file is exactly as it was before `gate install`." if untouched else
                                     "Everything else in the file is as you left it."))
    for line in stays:
        out(line)
    if unsaved:
        out(unsaved + " The hooks are out all the same.")
    return 0


LIMIT_RE = re.compile(r"(?:^|\s)--limit\s+(\d+)(?:\s|$)")


def limit_of(have: dict | None) -> int | None:
    """The `--limit` written into an installed hook's command; None for a hook installed before the limit existed."""
    m = LIMIT_RE.search(have["command"]) if have and isinstance(have.get("command"), str) else None
    return int(m.group(1)) if m else None


def over_limit(have: dict | None, wait: float) -> bool:
    """True when Lunete's wait (plus the margin) is longer than the limit the installed hook was given."""
    limit = limit_of(have)
    return limit is not None and wait + gate_hook.CLIENT_MARGIN_S > limit


def timeout_short(have: dict, wait: float) -> bool:
    """True when the installed hook's own time limit isn't longer than Lunete's wait plus a margin (a hook that times out
    lets the command through, so this is worth saying)."""
    return not (isinstance(have.get("timeout"), int | float) and have["timeout"] > wait + gate_hook.CLIENT_MARGIN_S)


UNSEEN = ("Lunete can't see: other projects' settings (run `gate status` inside one); a session started with --settings, "
          "--bare, --safe-mode or another CLAUDE_CONFIG_DIR; policies your organization sends from the claude.ai console or "
          "device management; a folder you haven't trusted yet (no hook runs there until you do); what a running session has "
          "loaded (Claude Code normally reloads a changed settings file).")


def _why_not(data: dict, path: Path, have: dict, wait: float) -> str | None:
    """Why this entry of Lunete's doesn't hold every risky command, or None when it does."""
    if gone := missing_part(have):
        return f"the hook in {path} can't start, because {gone} is gone. To change: run `{repair_command(path)}`."
    if why := unstartable(have):
        return f"the hook in {path} likely can't start. {why} To change: run `{repair_command(path)}`."
    if matcher := _group_of(data, path, have)[1]:
        return f"the hook in {path} has the matcher {matcher}, which leaves Bash out. To change: run `{repair_command(path)}`."
    # `async` and `asyncRewake` run a hook beside the command; `if` runs it for some commands only (hooks page).
    if extra := [k for k in ("async", "asyncRewake", "if") if have.get(k)]:
        return (f"the hook in {path} has \"{', '.join(extra)}\", so it doesn't hold every command. To change: take that "
                "out of that file.")
    # Killed at its time limit before it has answered, a hook lets the command run. It answers once Lunete's wait (plus
    # the margin) or its own --limit is over, whichever is first.
    limit, timeout = limit_of(have), have.get("timeout")
    answers = wait + gate_hook.CLIENT_MARGIN_S if limit is None else min(wait + gate_hook.CLIENT_MARGIN_S, limit)
    if isinstance(timeout, int | float) and timeout < answers:
        return (f"the hook in {path} has a time limit of {timeout} s, too short for Lunete to answer. To change: run "
                "`gate remove`, then `gate install`.")
    return None


def _held_in(folder: Path, user_file: Path, home: Path) -> tuple[bool | None, str]:
    """Whether a session started in `folder` runs the approvals hook, from the settings files it reads, lowest first:
    yours, the project's, the project's local one (the repository root's last), then your organization's
    (code.claude.com/docs/en/settings, /settings-reference and /hooks, read 26 Dec 2026). Reads only."""
    root = _repository_root(folder)
    managed = managed_settings_files()
    files = [user_file, folder / ".claude" / "settings.json", folder / ".claude" / "settings.local.json",
             *([root / ".claude" / "settings.local.json"] if root else []), *managed]
    read, unread = {}, []
    for f in files:
        try:
            read[f] = _look(f)
        except (InstallError, OSError, RuntimeError) as e:
            unread.append(f"{f} can't be read ({e}). To change: repair that file.")
    hooks, broken = [], []
    wait = gate_hook.configured_wait(home)
    for f, data in read.items():
        try:
            ours = [h for g in _groups(data, f) if isinstance(g, dict) and isinstance(g.get("hooks"), list)
                    for h in g["hooks"] if _is_ours(h, HOOK_RE)]
            faults = [_why_not(data, f, h, wait) for h in ours]
            if None in faults:  # one entry that holds is enough, wherever it stands
                hooks.append(f)
            elif faults:
                broken.append(faults[0])
        except InstallError as e:
            unread.append(f"{e}. To change: repair that file.")
    # Only the organization's own settings can switch off a hook that stands in them.
    ours_managed = any(f in managed for f in hooks)
    last: dict[str, tuple[bool, Path]] = {}
    for f, data in read.items():
        if "disableAllHooks" in data and (f in managed or not ours_managed):
            last["disableAllHooks"] = (data["disableAllHooks"] is True, f)
        if f in managed and not ours_managed:
            if "allowManagedHooksOnly" in data:
                last["allowManagedHooksOnly"] = (data["allowManagedHooksOnly"] is True, f)
            if (lock := data.get("strictPluginOnlyCustomization")) is not None:
                last["strictPluginOnlyCustomization"] = (lock is True or isinstance(lock, list) and "hooks" in lock, f)
        env_block = data.get("env")
        for name in ("CLAUDE_CODE_SAFE_MODE", "CLAUDE_CODE_SIMPLE"):
            if isinstance(env_block, dict) and name in env_block:
                last[name] = (str(env_block[name]) == "1", f)
    off = []
    for key, (on, f) in last.items():
        if not on:
            continue
        change = ("only your organization's administrator can change that file." if f in managed
                  else f"take \"{key}\" out of that file.")
        if key.startswith("CLAUDE_CODE_"):
            unread.append(f"{f} sets {key}=1 under \"env\", which can start Claude Code without hooks. To change: {change}")
        else:
            off.append(f"{f} has \"{key}\", so Claude Code doesn't run this hook. To change: {change}")
    if not hooks:
        off += broken or [f"no approvals hook is in the settings files a session here reads. To change: run "
                          f"`{me()} gate install`."]
    if off:
        return False, f"Commands: NOT held in {folder}. Why: " + " Also: ".join(off)
    if unread:
        return None, f"Commands: can't tell whether they are held in {folder}. Why: " + " Also: ".join(unread)
    return True, f"Commands: held in {folder} by the hook in {hooks[0]}, as far as the settings files show."


def holding(home: Path, user_file: Path, folders=None, answering: bool = True) -> tuple[bool | None, list[str]]:
    """(held, the lines that say so) for the folders Lunete knows: those given, or the current one, and those of the
    projects `gate install` wrote to. False as soon as one of them isn't held, None when one can't be told."""
    if folders is None:
        folders = [Path.cwd()]
    known = [Path(f) for f in folders]
    known += [p.parent.parent for p in map(Path, _state(home)["installs"]) if p.parent.name == ".claude"
              and p.parent.parent.is_dir() and p != user_file and p.parent.parent != user_file.parent.parent]
    seen = [_held_in(f, user_file, home) for f in dict.fromkeys(known)]
    verdicts, lines = [v for v, _ in seen], [line for _, line in seen]
    if not answering:
        verdicts.append(False)
        lines.insert(0, "Commands: NOT held now. Why: Lunete isn't answering, so Claude Code takes over (it asks, or "
                        f"refuses where it can't ask). To change: start it with `{me()} watch <folder>`.")
    held = False if False in verdicts else None if None in verdicts else True
    return held, [*lines, UNSEEN]


def _say_off(home: Path, user_settings: Path | None, out) -> None:
    """After `gate install`: when the hook is in place and commands still aren't held, say so."""
    held, lines = holding(home, user_settings or user_settings_path())
    if held is not True:
        for line in lines[:-1]:
            if not line.startswith("Commands: held"):
                out(line)


@_one_look
def state(path: Path, home: Path, user_settings: Path | None = None, wait: float | None = None, folders=None) -> dict:
    """What Settings shows, read only: is the hook in this settings file, what Lunete waits, is the key there, and is
    another tool also holding commands. Never writes anything and never contains the key itself."""
    path, home = Path(path), Path(home)
    try:
        data = _look(path)
        have = installed(data, path)
        gone, off = missing_part(have), never_run(data, path, have)
        hook = "broken" if gone or off else "installed" if have else "not installed"
        have_running = None if hook == "broken" else have
    except InstallError:
        have, hook, gone, off, have_running, data = None, "unknown", None, None, None, {}
    try:
        old = old_launcher(have_running, installed(data, path, "Notification"))
    except InstallError:  # only the other hook's entry can't be read: what is known of this one stands
        old = old_launcher(have_running)
    wait = gate_hook.configured_wait(home) if wait is None else wait  # the running Lunete's own wait, when it says it
    shown = str(path)
    if shown.startswith(str(Path.home()) + os.sep):
        shown = "~" + shown[len(str(Path.home())):]
    # "broken": it can't start (`missing`), or Claude Code never runs it (`never_run`)
    held, held_lines = holding(home, user_settings or user_settings_path(), folders)
    return {"hook": hook, "missing": gone, "never_run": off, "held": held, "held_lines": held_lines,
            "repair": repair_command(path) if hook == "broken" and (gone or data.get("disableAllHooks") is not True) else None,
            "old": OLD_LAUNCHER_LINE if old else None,  # the words of `gate status`
            "missed": _missed_words(data, path, have_running),
            "settings_file": shown, "timeout": have.get("timeout") if have else None,
            "timeout_short": bool(have) and timeout_short(have, wait), "wait_seconds": int(wait),
            "limit": limit_of(have), "wait_over_limit": over_limit(have, wait),
            "key": len(gate.read_token(home)) >= 40, "other_gate": other_gate(home, path, user_settings or user_settings_path()),
            "custom_home": bool(env("HOME"))}


def _old_notice(file: Path, home: Path, user_settings: Path | None = None) -> str | None:
    """The words about an old hook in this settings file, with the line that renews it; None when there is none."""
    old = state(file, home, user_settings)["old"]
    return old and (old.split(" `gate install` replaces it.", 1)[0].replace("in this file", f"in {file}")
                    + f" To renew it, run this in a terminal and answer y: {renew_command(file)}")


@_one_look
def warn_old_hook(path: Path, home: Path, alerter, out=print, folder: Path | None = None) -> None:
    """At a start: somebody who only updated would not learn that the hook in Claude Code's settings file still has the old
    fault, because such a hook ends before it can ask Lunete anything. It looks in that file, in those of the watched project
    (`folder`) and in those `gate install` wrote to; the disk isn't searched for more. Reads the files, never writes them."""
    files = [path]
    try:
        files += [folder / ".claude" / name for name in ("settings.json", "settings.local.json")] if folder else []
        files += map(Path, _state(home)["installs"])
        once: dict[Path, Path] = {}
        for file in files:
            once.setdefault(file.resolve(), file)
        files = list(once.values())
    except (OSError, RuntimeError):  # a link that leads back to itself
        pass
    for file in files:
        try:
            old = _old_notice(file, home)
        except Exception:  # noqa: BLE001, S112 -- a notice must never keep Lunete from starting
            continue
        if old:
            out(f"  note: {old}")
            # Lunete's own words and paths: `redact` would take a long folder name for a secret and the command would not run
            alerter.raise_("medium", "security", "Renew the approvals hook", old, masked=True,
                           fingerprint="gate-old-hook" + ("" if file == path else f":{file}"))


def managed_settings_files() -> list[Path]:
    """The organization's settings files Claude Code reads on this system, the drop-in folder's too (docs, 24 Dec 2026)."""
    base = Path({"darwin": "/Library/Application Support/ClaudeCode",
                 "win32": r"C:\Program Files\ClaudeCode"}.get(sys.platform, "/etc/claude-code"))
    try:
        parts = sorted((base / "managed-settings.d").glob("*.json"))
    except OSError:
        parts = []
    return [base / "managed-settings.json", *parts]


def _repository_root(folder: Path) -> Path | None:
    """The main checkout's root (a worktree's `.git` file points back to it), where Claude Code keeps the local
    settings file for a session started anywhere inside."""
    for root in (folder, *folder.parents):
        git = root / ".git"
        try:
            if git.is_dir():
                return root
            if git.is_file():
                gitdir = (root / git.read_text(encoding="utf-8").partition("gitdir:")[2].strip()).resolve()
                return gitdir.parents[2] if gitdir.parent.name == "worktrees" else root
        except (OSError, UnicodeDecodeError, IndexError):
            return root
    return None


def broken_line(path: Path, gone: str) -> str:
    """What `status` says of a hook that can't start, in whichever settings file it is."""
    return (f"It holds nothing until it is repaired: Claude Code runs risky commands as if approvals were off. Repair it with "
            f"`{repair_command(path)}`. (If {gone} is on a drive that isn't connected now, connecting it is enough.)")


def hooked_elsewhere(path: Path, home: Path, user_settings: Path) -> tuple[list[Path], list[tuple[Path, str]], list[str]]:
    """Besides `path`: the settings files that hold the approvals hook, among those Claude Code reads for a session
    started in the current folder and those `gate install` wrote to; those whose hook can't start or never runs, with why;
    then why any of them couldn't be checked."""
    here = Path.cwd()
    root = _repository_root(here)
    files = [user_settings, here / ".claude" / "settings.json", here / ".claude" / "settings.local.json",
             *([root / ".claude" / "settings.local.json"] if root else []), *managed_settings_files(),
             *map(Path, _state(home)["installs"])]
    seen, found, broken, unknown = set(), [], [], []
    try:
        seen.add(path.resolve())
    except (OSError, RuntimeError):  # a link that leads back to itself (Python before 3.13 raises); `status` has said so
        pass
    for file in files:
        try:
            if file.resolve() in seen:
                continue
            seen.add(file.resolve())
            data = _look(file)
            if have := installed(data, file):
                if gone := missing_part(have):
                    broken.append((file, f"{gone} is gone. {broken_line(file, gone)}"))
                elif off := never_run(data, file, have):
                    broken.append((file, off if unstartable(have) else off + " It holds nothing until then."))
                else:
                    found.append(file)
        except InstallError as e:
            unknown.append(str(e))
        except (OSError, RuntimeError) as e:
            unknown.append(f"{file} can't be read ({e})")
    return found, broken, unknown


@_one_look
def status(path: Path, home: Path, out=print, user_settings: Path | None = None) -> int:
    path, home = Path(path), Path(home)
    try:
        data = _look(path)
        have = installed(data, path)
        gone, off = missing_part(have), never_run(data, path, have)
    except InstallError as e:
        out(f"Hook: unknown. {e}.")
        have, gone, off, fallback_unknown = None, None, None, True
    else:
        fallback_unknown = False
        if gone:
            out(f"Hook: broken in {path}. The program it starts is gone: {gone}")
            out("  " + broken_line(path, gone))
            have = None  # the rest of this is about a hook that runs
        elif off:
            out(f"Hook: broken in {path}. {off}")
            gap = "" if unstartable(have) else " It holds nothing until then: Claude Code runs risky commands as if approvals were off."
            repair = "" if data.get("disableAllHooks") is True else f" Repair it with `{repair_command(path)}`."
            if gap or repair:
                out(" " + gap + repair)
            have = None
        else:
            out(f"Hook: {'installed in ' + str(path) if have else 'not installed in ' + str(path)}"
                + (f" (timeout {have.get('timeout')} s)" if have else "") + ("" if have else "; `gate install` adds it"))
        for gap in gaps(data, path, have) if have else []:
            narrow = gap != SKILLS_OFF and _group_of(data, path, have)[0].get("matcher") == "Bash"
            out(f"  Warning: {gap[0].lower()}{gap[1:]}" + (f" `{repair_command(path)}` widens it." if narrow else
                                                          f" Here: `{repair_command(path)}`." if gap == SKILLS_OFF else ""))
        wait = gate_hook.configured_wait(home)
        port = gate_hook.server_port(home)
        for line in holding(home, user_settings or user_settings_path(),
                            answering=bool(port and gate_hook.answers(port)))[1]:
            out("  " + line)
        if have and timeout_short(have, wait):
            out(f"  Warning: the hook's timeout is not longer than Lunete's wait ({int(wait)} s) plus a margin. A hook that "
                "times out lets the command through. Run `gate remove`, then `gate install`.")
        if have and limit_of(have) is None:
            out("  Warning: this hook has no time limit of its own (it was installed before hooks had one), so a longer wait "
                "can outlive Claude Code's timeout. Run `gate remove`, then `gate install`.")
        try:
            notify, unread = installed(data, path, "Notification"), None
        except InstallError as e:
            notify, unread = None, e
        out("Permission prompts: " + (f"unknown. {unread}" if unread else
                                      f"not reported; {lost} is gone. `gate install` repairs the hook" if (lost := missing_part(notify))
                                      else "reported to Lunete (Review > Waiting on you)" if notify
                                      else "not reported; `gate install` adds the hook"))
        if old_launcher(have, notify):
            out("  Warning: " + OLD_LAUNCHER_LINE)
        if have and over_limit(have, wait):
            out(f"  Warning: Lunete's wait ({int(wait)} s) is longer than the limit this hook was installed with "
                f"({limit_of(have)} s). The hook gives up at its limit, and Claude Code takes over before you can answer. "
                "Run `gate remove`, then `gate install`.")
    mine = user_settings or user_settings_path()
    elsewhere, broken, unknown = hooked_elsewhere(path, home, mine)
    for file in elsewhere:
        out(f"  Also installed in {file}: commands of the sessions that read it are still held.")
        if old := _old_notice(file, home, mine):
            out(f"  Warning: {old}")
    for file, why in broken:
        out(f"  Also broken in {file}: {why}")
    for why in unknown:
        out(f"  Hook: unknown in another file. {why}.")
    falls = " fall back to Claude Code's own prompt (or be refused in auto and bypass modes)."
    if have:
        fallback = " Risky commands will" + falls
    elif elsewhere:
        fallback = f" The hook is in {', '.join(map(str, elsewhere))}, so risky commands held there will" + falls
    elif gone or off or broken:
        fallback = " It holds nothing even then, until the hook is repaired."
    elif have is None and not fallback_unknown and not unknown:
        fallback = (" No Lunete hook in the settings files checked (yours, this folder's, your organization's and those "
                    "`gate install` wrote to). A hook in another project's file would still hold commands there.")
    else:
        fallback = ""
    if plugin := other_gate(home, path, mine):
        out("Note: " + other_gate_line(plugin))
    port = gate_hook.server_port(home)
    out("Lunete: " + (f"answering on port {port}" if port and gate_hook.answers(port) else
                      f"not answering; `{me()} watch <folder>` starts it.{fallback}"))
    out("Key: " + ("present" if len(gate.read_token(home)) >= 40 else "missing (made by `gate install` or the next `watch`)"))
    return 0
