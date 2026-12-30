<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/alexb-joat/lunete/main/docs/img/banner-dark.svg">
  <img alt="Lunete: see what you and your AI helper are doing" src="https://raw.githubusercontent.com/alexb-joat/lunete/main/docs/img/banner-light.svg" width="720">
</picture>

**A live, plain-English map of your project and everything your AI coding helper does in it.**

[![ci](https://github.com/alexb-joat/lunete/actions/workflows/ci.yml/badge.svg)](https://github.com/alexb-joat/lunete/actions/workflows/ci.yml)
[![codeql](https://github.com/alexb-joat/lunete/actions/workflows/codeql.yml/badge.svg)](https://github.com/alexb-joat/lunete/actions/workflows/codeql.yml)
![python](https://img.shields.io/badge/python-3.10%2B-3776AB)
![dependencies](https://img.shields.io/badge/dependencies-0-5fd6ae)
[![license](https://img.shields.io/badge/license-FSL--1.1--ALv2-blue)](https://github.com/alexb-joat/lunete/blob/main/LICENSE)

<sub><i>Lunete: in Chrétien de Troyes' <i>Yvain</i>, the damsel who gets the hero out of a trap and back to where he belongs. Called Hlidskjalv until 0.4.</i></sub>

</div>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/alexb-joat/lunete/main/docs/img/live-dark.png">
  <img alt="The Activity view: a changed .bashrc on top with a Mark seen button, one sentence that sums up the session, the files changed, and an activity log that lists every command." src="https://raw.githubusercontent.com/alexb-joat/lunete/main/docs/img/live-light.png" width="880">
</picture>

## What you get

| View | |
|---|---|
| **Activity** | An unseen risky step on top, one sentence on what happened, the files changed this session (or in the last 7 days, when Lunete has earlier history) and the commands and save points; every AI step and edit is one click away |
| **Replay** | Every session is saved on your computer; scrub through it step by step, or press Recap for all of it in ten seconds or less |
| **Details** | Click anything for the whole story: why a model was picked, tokens, cost, what each part of a command does |
| **Review** | What waits for a person, things you didn't do yourself: risky commands an AI ran, startup files that changed, refused requests, spending caps |
| **Nodes** | The programs working with Lunete on this computer (Trioditis, Ninshubur, Euboulia, Ollama), each a circle that opens into its services, with the lines showing what travels between them and a switch to start or stop a service after a preview |
| **Log** | Every change to Lunete's items, newest first: who made it (you, an AI or a connector), what changed, why and when; with approvals on, every Allow and Deny too |
| **Dashboard** | Everything your work leans on, one row each in four lanes: the programs on this computer, your agents' tools and MCP servers, outside services (model providers, your Claude plan, GitHub Actions) and your team. Each row says ok, slow, down or no data, with up to three numbers and the last hour as a line. See [Dashboard](https://github.com/alexb-joat/lunete/blob/main/docs/guide.md#dashboard) |
| **Approvals** | Off until you run `python3 -m lunete gate install`: a risky command Claude Code is about to run waits at the top of Review for your Allow or Deny, 5 minutes by default. See [Approvals](https://github.com/alexb-joat/lunete/blob/main/docs/approvals.md) |

Made for people who are new to coding and work with an AI helper in VS Code. Lunete **watches**, and never changes your project's files. Besides watching it does two things, each only when you switch it on: start or stop a background service on the Nodes tab, after a preview, and hold a risky command from Claude Code until you allow or deny it. A real terminal inside the page is there if you want it (`--terminal`).

## Start in 2 minutes

You need Python 3.10 or newer, and nothing else. With Git, your commits show up too.

```bash
python3 -m pip install lunete
python3 -m lunete watch ~/projects/my-app
```

Give it the path of one project folder of yours, not your whole home folder. Your browser opens at `http://127.0.0.1:8788`. The first time, a window asks two things (your department, which picks the tabs you start with, and a look), then a short tour shows you around. Leave the terminal running while you work. **Ctrl+C** stops it and saves the session for Replay.

- **pip stops with `externally-managed-environment`** (many Linux distributions): install with `pipx install lunete`, start with `lunete watch ~/projects/my-app`, and type `lunete` wherever these pages or Lunete's own page say `python3 -m lunete`. No `pipx` yet: install your system's `pipx` package, run `pipx ensurepath` once and open a new terminal.
- **Windows:** `py -3 -m pip install lunete`, then `py -3 -m lunete watch C:\Users\you\projects\my-app`. Type `py -3` wherever these pages or Lunete's own page say `python3`.
- **To upgrade:** `python3 -m pip install -U lunete` (or `pipx upgrade lunete`), then stop the running Lunete with Ctrl+C and start it again: until then the old version keeps running. If you use approvals, also run `python3 -m lunete gate install` once, with the same `--settings` and `--home` as before. It shows what changes in the hook and asks first ([After updating Lunete](https://github.com/alexb-joat/lunete/blob/main/docs/approvals.md#after-updating-lunete)). To go back to 0.8.4 or earlier, run `python3 -m lunete gate remove` before you install the older version ([Going back](https://github.com/alexb-joat/lunete/blob/main/docs/approvals.md#going-back-to-an-older-version)).
- **To hold risky commands from Claude Code:** keep Lunete running with its page open, type `python3 -m lunete gate install` in a second terminal, then start a new Claude Code session. [A one-minute check](https://github.com/alexb-joat/lunete/blob/main/docs/approvals.md#other-programs) shows whether it holds.
- **To remove Lunete:** first `python3 -m lunete gate remove` if you use approvals, `python3 -m lunete autostart disable` if it starts at login, and delete the shell hook's lines from your shell's startup file if you added them. Then `python3 -m pip uninstall lunete` (or `pipx uninstall lunete`). What it saved stays in `~/.lunete` until you delete that folder. If you used approvals, copies named `settings.json.lunete-backup-…` stay beside Claude Code's settings; they can hold keys you keep there, so delete them once all is well.
- **On Linux, in a window of its own:** you can build a package that opens Lunete without a browser and brings its own Python. How to build, start, update and remove it: [the Linux app](https://github.com/alexb-joat/lunete/blob/main/app/README.md).
- **From a clone, without installing:** `git clone https://github.com/alexb-joat/lunete.git && cd lunete && python3 -m lunete watch ~/projects/my-app`. Run every later `python3 -m lunete` command from that folder too.
- **Port 8788 is taken:** Lunete says so and names a free port. Add it to the command, for example `--port 8789`.

**What shows up.** File changes and commits need no setup. Two more kinds of step do:

- **Commands you type in a terminal:** add the [shell hook](https://github.com/alexb-joat/lunete/blob/main/docs/guide.md#your-terminal-commands) once, then open a new terminal. It records what you type in any folder, in a file on your computer.
- **AI steps:** use Claude Code in the same folder, or send your AI helper through Trioditis. See [AI steps and cost](https://github.com/alexb-joat/lunete/blob/main/docs/guide.md#ai-steps-and-cost).

## Privacy

- **Local only:** it listens on `127.0.0.1` and makes no outbound connection unless you set one up.
- **Nodes looks at this computer only:** to see what is running it asks `systemctl --user` (Linux, read only) and sends HTTP requests to a few ports on `127.0.0.1` and `localhost`; nothing it reads there leaves your computer.
- **Your project's file contents are never saved or sent:** only names and line counts; secret-looking files aren't read, and common forms of secrets in commands are masked. A saved command is kept as text, so one that writes a file holds what it writes, and the last line a failed command printed can be saved too, both masked the same way. When a startup file such as `.bashrc` changes, its changed lines (masked) are kept in the alert.
- **Read-only:** it never runs anything from your project, if you start it from outside the project and give the folder's path (Python can load files from the folder you start it in); Git runs with hooks and signature checks off and fetches nothing from a remote.
- **Approvals stay on this computer:** a held command goes from Claude Code's hook to the Lunete on `127.0.0.1` only, signed with a key only you can read (the key itself is never sent); nothing leaves the computer.
- **The Dashboard reads names and counts:** Agents' tools reads tool names, never their inputs or outputs. Teammates see four counts from your Dashboard, never which rows. Its one network call, `gh run list` for GitHub Actions, runs only for the repo folders you list in `runs.remote_repos`; with none listed it makes none.

## Known limits

- **One folder per run,** and up to 5,000 files in it (build and library folders and `.claude/worktrees/` are skipped first; past that the page says how many were left out).
- **AI steps come from three places only:** [Trioditis](https://github.com/alexb-joat/trioditis)'s log, Claude Code's own transcripts, including those of sessions working in the folder's worktrees under `.claude/worktrees/`, and Codex CLI's own session logs (no cost: they don't give one). A helper that talks to a model provider directly shows its edits and commands, but not its AI steps or cost.
- **Approvals hold shell commands from Claude Code, on this computer, at danger level only** (Grok Build and Devin CLI load the same hook, [untried](https://github.com/alexb-joat/lunete/blob/main/docs/approvals.md#other-programs)): not what a script does once it runs, not Edit or Write, not Codex or Copilot CLI, and nothing goes to a phone. A command that only mentions a risky one inside quotes, like a search pattern, is held too. When Lunete can't answer, Claude Code asks you in its terminal, or refuses; a hook that fails to run lets the command through. Do not rely on any of this on Windows yet. The rest is in [Approvals](https://github.com/alexb-joat/lunete/blob/main/docs/approvals.md#known-limits).
- **Upgrading from Hlidskjalv 0.4 on Windows without symlink rights:** settings and history stay in `~/.hlidskjalv` instead of moving to `~/.lunete`. Everything still works.

## More

[Guide](https://github.com/alexb-joat/lunete/blob/main/docs/guide.md) (AI steps and cost, Review, Nodes, Log, Dashboard, terminal, customizing, start at login) · [Approvals](https://github.com/alexb-joat/lunete/blob/main/docs/approvals.md) · [Pairing and sync](https://github.com/alexb-joat/lunete/blob/main/docs/pairing-and-sync.md) · [Security](https://github.com/alexb-joat/lunete/blob/main/docs/security.md) · [Changelog](https://github.com/alexb-joat/lunete/blob/main/CHANGELOG.md) · [Contributing](https://github.com/alexb-joat/lunete/blob/main/CONTRIBUTING.md) · Report a vulnerability via [SECURITY.md](https://github.com/alexb-joat/lunete/blob/main/SECURITY.md)

[Functional Source License 1.1, with the Apache License 2.0 as its future licence (FSL-1.1-ALv2)](https://github.com/alexb-joat/lunete/blob/main/LICENSE). Copyright 2026 Alex Bubnov.

You may use, change and share Lunete for any purpose except a Competing Use: offering it to others in a commercial product or service that competes with it (LICENSE has the exact terms). Use inside a company is allowed. Two years after a version is released, that version is also yours under the Apache License 2.0. The FSL is source-available, not open source by the OSI definition. The releases from v0.5.0 until the change to the FSL came out under the GNU AGPL-3.0-or-later and keep it ([CHANGELOG](https://github.com/alexb-joat/lunete/blob/main/CHANGELOG.md) marks the change); the earlier Hlidskjalv releases (v0.3.0, v0.4.0) remain under MIT.

**Name:** the licence's Trademarks section grants no right to the name "Lunete". If you distribute a modified version, give it a name of its own and don't present it as the original or as endorsed by this project; you may still say it is based on Lunete. [NOTICE](https://github.com/alexb-joat/lunete/blob/main/NOTICE) says the same.

Not affiliated with VS Code, Cline, Anthropic, OpenAI or Ollama.
