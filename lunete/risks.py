# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Risky shell commands, the server's copy of the page's RISKS table (static/app.js).

A test keeps the two identical: change one, change both. classify() runs on the raw command, so a
secret that redact() masks in the event still counts; the alert shows only the masked command.
"""

from __future__ import annotations

import re

# (pattern as written in app.js, ignore case, level, what it means)
RULES: list[tuple[str, bool, str, str]] = [
    # The flags of rm: anywhere later on the line, or right before a ; & | ) or ` when no other command has begun in between
    (r"\brm\b(?:(?=.*\s(?:-[^\Wr]*r\w*|--recursive)(?:\s|$))(?=.*\s(?:-[^\Wf]*f\w*|--force)(?:\s|$))"
     r"|(?=(?:[^;&|\n\"'\\]|\"[^\"]*\"|'[^']*'|\\[^\n]|>&|&>)*\s(?:-[^\Wr]*r\w*|--recursive)(?:[\s;&|)`]|$))"
     r"(?=(?:[^;&|\n\"'\\]|\"[^\"]*\"|'[^']*'|\\[^\n]|>&|&>)*\s(?:-[^\Wf]*f\w*|--force)(?:[\s;&|)`]|$)))", True, "danger",
     "Deletes files and folders for good. There's no recycle bin."),
    (r"remove-item\b.*-recurse", True, "danger", "Deletes a folder and everything in it."),
    (r"\b(rd|rmdir)(\s+\/s|\b[^;&|\n]*\s(\/{1,2}\w)*\/{1,2}s\b(?!\/\w{2}))", True, "danger", "Deletes a folder and everything in it."),
    (r"\bsudo\b", False, "danger", "Runs as administrator: it can change anything on the computer. Only approve it if you know why it's needed."),
    (r"\b(curl|wget|iwr|invoke-webrequest)\b[^|]*\|&?\s*(sudo\s+(-\S+\s+)*)?(([a-z_][a-z0-9_]*=(\"[^\"]*\"|'[^']*'|\\[^\n|]|[^\s\"'\\|])*\s+)*(\S*\/)?env\s+(-\S+\s+)*)?([a-z_][a-z0-9_]*=(\"[^\"]*\"|'[^']*'|\\[^\n|]|[^\s\"'\\|])*\s+)*(\S*\/)?((ba|z|da|k|mk|a)?sh|fish)\b"
     r"|\b((ba|z|da|k|mk|a)?sh|fish|source)\s+(-\S+\s+)*[\"']?[<$]\(\s*(curl|wget|iwr|invoke-webrequest)\b"
     r"|\|\s*iex\b", True, "danger",
     "Downloads a script and runs it straight away, unseen."),
    (r"\bgit\s+push\b[^;&|\n]*\s(--force\b|-\w*f|\+\S)", False, "danger", "Overwrites history on GitHub. Other people's work can be lost."),
    (r"\bgit\s+reset\b[^;&|\n]*\s--hard\b", False, "danger", "Throws away every unsaved change."),
    (r"\bgit\s+clean\b[^;&|\n]*\s(-\w*f|--force\b)", False, "danger", "Deletes files Git isn't tracking, which may include your work."),
    (r"\bchmod\s+(-\S+\s+)*([0-7]?[0-7]{2}[2367]|(\S*,)?[ug]*[ao][ugoa]*[+=][rwxXst]*w[rwxXst]*)\b", False, "danger",
     "Lets every user on the computer change these files."),
    (r"--privileged\b", False, "danger", "Gives a container full control of your computer."),
    (r"\b(cat|type|get-content|more|less|echo)\b.*\.env\b(?!\.example)", True, "caution",
     "Prints secret values on screen, where they can end up in logs or AI chats."),
    (r"\bgit\s+add\s+(\.|-A|--all)(\s|$)", False, "caution", "Adds everything. Check that .gitignore keeps .env and other secrets out."),
    (r"\b(pip3?|npm)\s+(install|i)\s+(?!-r\b)(?!-e\b)[a-z]", True, "caution",
     "Installs from the internet. Check the name is spelled exactly right: look-alike packages exist."),
    (r"\b(api[_-]?key|token|password|secret)\s*=", True, "caution",
     "Contains what looks like a secret. Keep keys in .env instead of typing them into commands."),
]
_COMPILED = [(re.compile(p, re.I if i else 0), level, text) for p, i, level, text in RULES]
SEVERITY = {"danger": "high", "caution": "medium"}  # as the page's RISK_SEV


MAX_CHECKED = 20_000  # characters; a longer command is held unread (see classify)
TOO_LONG = "Too long for Lunete to check, so it is held. Read it before you approve it."

# The shell takes quotes, backslashes and line continuations out of a word before it runs it, so `r''m -rf x` and
# `rm "-rf" x` are `rm -rf x`. The rules read the command as written and again as the shell would see it.
_CONTINUED = re.compile(r"\\\r?\n")
_DOLLAR_QUOTE = re.compile(r"\$(?=['\"])")  # $'..' and $".." are quotes too
_ESCAPED = re.compile(r"\\(.)", re.S)
# The options git 2.53 takes before its subcommand: `-C dir`, `-c a=b`, `--git-dir dir` or `--git-dir=dir`, `-P` and so on.
# `--exec-path` takes a value only after `=`. A value is a run of quoted parts, escaped spaces and other characters, as in
# `~/"my dir"` or `my\ dir`. Each part starts its own way, so a value has one reading (CodeQL js/redos on the page's copy, 19 Dec).
# In PowerShell a backslash is a plain character: in `git -C C:\ push` the value ends at the space, so an escaped space isn't
# followed by an option or by a subcommand the rules know.
_ARG = r"""(?:"[^"]*"|'[^']*'|\\[ \t](?![ \t-]|(?:add|clean|push|reset)\b)|\\(?!["'])|[^\s"'\\])+"""
_GIT_OPTIONS = re.compile(r"\bgit(?:[ \t]+(?:(?:-[Cc]|--shallow-file)[ \t]+" + _ARG
                          + r"|--(?:git-dir|work-tree|namespace|config-env|attr-source)(?:=|[ \t]+)" + _ARG + r"|--exec-path=" + _ARG
                          + r"|-[pP]|--(?:no-pager|paginate|bare|no-replace-objects|no-lazy-fetch|no-optional-locks|no-advice"
                          + r"|(?:no-)?literal-pathspecs|(?:no)?glob-pathspecs|icase-pathspecs)))+(?=[ \t])")

# What a command puts into a word, `$(…)` or backticks, is part of that word, whatever spaces the command holds. Such a command
# without another one inside; those around it follow in the next turns.
_COMMAND_INSIDE = re.compile(r"`[^`]*`|\$?\([^()]*\)")
_DEEPEST = 5


def _commands_as_words(cmd: str) -> str:
    for _ in range(_DEEPEST):
        shorter = _COMMAND_INSIDE.sub("_", cmd)
        if shorter == cmd:
            break
        cmd = shorter
    return cmd


# When the risky command itself stands in brackets or backticks, as in `(cd x && git -C $(…) push --force)`, the last text
# above has lost it. So the rules also read every step from the inside out: brackets without a backtick inside, then
# backticks (which don't nest), then the brackets around those.
_BRACKETS_INSIDE = re.compile(r"\$?\([^()`]*\)")
_BACKTICKS_INSIDE = re.compile(r"`[^`]*`")
_BRACKETS_AROUND = re.compile(r"\$?\([^()]*\)")


def _from_the_inside_out(cmd: str) -> list[str]:
    steps = []
    for rx in [_BRACKETS_INSIDE] * _DEEPEST + [_BACKTICKS_INSIDE] + [_BRACKETS_AROUND] * _DEEPEST:
        cmd = rx.sub("_", cmd)
        steps.append(cmd)
    return steps


def _as_the_shell_reads_it(cmd: str) -> str:
    cmd = _GIT_OPTIONS.sub("git", _DOLLAR_QUOTE.sub("", _CONTINUED.sub(" ", cmd)))
    cmd = _ESCAPED.sub(r"\1", cmd).replace("'", "").replace('"', "")
    return _GIT_OPTIONS.sub("git", cmd)


def classify(cmd: str) -> list[tuple[str, str]]:
    """[(level, meaning)] for every rule the command matches, in table order, on the command as written, as the shell
    reads it, and the same with each command inside it read as one word. A command longer than MAX_CHECKED is not
    read: some rules take time that grows with the square of the length, and a hook that runs out of time lets the
    command through. It is held instead."""
    if len(cmd) > MAX_CHECKED:
        return [("danger", TOO_LONG)]
    inner = {cmd, _commands_as_words(cmd), *_from_the_inside_out(cmd)}
    texts = {cmd, *map(_as_the_shell_reads_it, inner)}
    return [(level, text) for rx, level, text in _COMPILED if any(rx.search(t) for t in texts)]


def holds(found: list[tuple[str, str]]) -> bool:
    """Whether the approval gate holds a command with these matches: danger rules only. Caution rules (a secret in a
    command, `git add -A`, an install) still run, and still show in Review afterwards."""
    return any(level == "danger" for level, _ in found)


def severity(found: list[tuple[str, str]]) -> str | None:
    if not found:
        return None
    return SEVERITY["danger" if any(level == "danger" for level, _ in found) else "caution"]
