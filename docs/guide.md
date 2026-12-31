# Guide

Everything Lunete shows and how to tune it. Pairing and sync have [their own page](pairing-and-sync.md); how it's secured is in [Security](security.md).

[← Back to the README](../README.md)

[The views](#the-views) · [AI steps and cost](#ai-steps-and-cost) · [Review](#review) · [Nodes](#nodes) · [Dashboard](#dashboard) · [Your terminal commands](#your-terminal-commands) · [Terminal in the page](#terminal-in-the-page) · [Make it yours](#make-it-yours) · [Start at login](#start-at-login)

The commands here start with `python3 -m lunete`. Installed with pipx, type `lunete` instead; on Windows, `py -3 -m lunete`; from a clone, run them in the clone's folder; with only the [Linux app](../app/README.md), `/usr/lib/lunete/python/bin/python3 -m lunete`.

---

## The views

| View | What it does |
|---|---|
| **Activity** | What needs you first: an unseen risky step on top with **Mark seen**, one sentence on what happened, the files changed this session, or in the last 7 days when Lunete has earlier history (newest first, with lines added and removed) and the commands and save points, with "Careful" on risky commands. **Show every step** adds AI steps and file edits; **Sources, models and counts** holds the sources, the last model and the counters |
| **Replay** | Every session is saved on your computer (`~/.lunete/sessions`, the last 50; `--keep` to change); scrub through it step by step, or press **Recap** for all of it in ten seconds or less |
| **Details** | Click anything for every detail: why a model was picked, tokens, cost, what each piece of a command does. Plus where your tokens and money go |
| **Review** | What waits for a person, things you didn't do yourself (see [Review](#review)) |
| **Terminal** | Optional: a real shell in the project folder (see [Terminal in the page](#terminal-in-the-page)) |
| **Nodes** | The programs working with Lunete on this computer as circles, what travels between them, and a switch for each service you may start or stop (see [Nodes](#nodes)) |
| **Log** | Every change to Lunete's items, newest first: who made it (you, an AI or a connector), what changed, why and when (see [Log](#log)) |
| **Dashboard** | Everything your work leans on, one row each in four lanes (programs on this computer, agents' tools, outside services, your team): whether it is ok, slow or down, up to three numbers and the last hour as a line (see [Dashboard](#dashboard)) |

Hover over anything for an explanation; on a touch screen, tap it, and tap again for every detail. **Help** (the question mark next to Settings) has the tour again, the keyboard shortcuts, what each view does and the command decoder. The single-key shortcuts (1 to 9 open the views, ? lists the shortcuts, / searches the alerts, A and D allow or deny the approval card that has the focus) can be switched off in Settings, Appearance.

Learn and Study have left Lunete. Study sessions logged with an earlier version stay in `~/.lunete/graph/personal.db`, untouched, and `python3 -m lunete graph check` still verifies that file (read-only).

## AI steps and cost

Show which model handled each AI step, what it cost, and where your tokens and money go. Works with Trioditis and, read-only, with Claude Code's own transcripts.

If your AI helper talks to models through [Trioditis](https://github.com/alexb-joat/trioditis), Lunete shows which route and model handled each step, whether it ran locally (free, private) or in the cloud, the tokens used and, if you add prices, the cost:

```bash
python3 -m lunete watch ~/projects/my-app --trioditis-log ~/trioditis/logs/decisions.jsonl
```

Lunete reads Trioditis's files (`prices.json`, `budget.json`, `metrics.db`, `hardware.json`, `accounts.json`) from Trioditis's own folder, found the way Trioditis 0.9.1 finds it: `$TRIODITIS_HOME` if set, else `~/.trioditis` if it exists, else `~/.lunete` while it still holds them (an install that hasn't run `trioditis migrate` yet), else `~/.trioditis`. Lunete only reads them; it never moves them.

For costs, save [`prices.example.json`](https://github.com/alexb-joat/lunete/blob/main/prices.example.json) as `prices.json` in that folder (`~/.trioditis/prices.json` on a new install) and fill in each cloud model's price per million tokens from the provider's pricing page, or let Trioditis 0.4+ write it from a sourced price list: `python -m trioditis prices import provider-facts.json`. A model whose price rises with the prompt size carries a `long_context` tier, and Lunete prices it the way Trioditis does: above the threshold, the tier's prices apply to the whole call. With `assume_unpriced_usd` set in `budget.json`, a cloud call without a price counts at that amount in today's and this month's spend, as it does against Trioditis's caps.

If you also use the [Claude Code](https://claude.com/claude-code) CLI in the same folder, its AI steps show up too — read-only, from its own session transcripts (`~/.claude/projects/...`), not from Trioditis. Never your prompts or Claude's answers. Lunete does show the commands Claude ran with its one-line description of each, the session's title, and a question it is waiting on. Since Claude Code runs on your subscription rather than per-token billing, those steps are labeled "subscription" instead of a dollar cost.

If you use [Codex CLI](https://github.com/openai/codex) in the folder, its AI steps and the commands it ran show up as well, read-only, from its own session logs (`~/.codex/sessions`, or under `CODEX_HOME`): the model, the token counts and the command, masked like a typed one; never a prompt, an answer or a command's output. A risky command Codex ran raises the same alert in [Review](#review) as one Claude Code ran. The log gives no price, so the cost stays unknown. Not covered for Codex: *Waiting on you*, *Stalled agents*, approvals, the Dashboard and the usage table, which read Claude Code only. Codex doesn't document this format; Lunete's reader was checked against files from Codex 0.180.0. Switch it off in Settings → Watching → Sources.

Claude Code sessions working in one of the folder's git worktrees under `.claude/worktrees/` (background agents and `claude --worktree` sessions keep them there) show up too, each step labeled with its worktree's name, for example **worktree kit-picker**. So you can follow a run that works on its own while you do something else.

Each AI step names the program that sent it (Trioditis 0.4+ records it from the request's `User-Agent` or `X-Trioditis-Client` header), and a step no model answered says why: **over budget** (stop: raise the cap or add a local model) or **rate-limited · retry in N s** (wait: every model tried said "too many requests", and the program was told how long to wait).

The **Details** tab explains each AI step in full: Trioditis's reasons for the route and model, models it skipped (busy, down, rate-limited or over your spending cap), tokens in, cached and out, and cost. Its cost-efficiency panel totals spend per model and points at the cheapest next step, for example a route that keeps sending routine prompts to a paid model.

Details also shows, read-only:

- **Spending caps:** today's and this month's cloud spend against Trioditis's caps (from its `metrics.db` and `budget.json`), and cloud calls that had no price so the caps couldn't count them.
- **Claude Code usage:** per session in this project and its worktrees: turns, tokens in, how much of that was re-read earlier context, tokens out, the largest context of any one turn, and how many commands the AI ran. Sessions past a threshold you choose are flagged "long": starting fresh for a new task is the biggest saving on a plan.
- **By tool:** with Trioditis 0.4+, calls and cloud spend today and this month per program that sent them (for example a coding helper, a batch job, `curl`). The same numbers on the command line: `python -m trioditis usage --since month --by client`.
- **Providers:** per cloud provider, spend against its own cap, the rate limits it last reported (requests and tokens left, when they refill) and, where Trioditis has an account adapter (OpenRouter; Anthropic and OpenAI organizations with an admin key), your balance or this month's bill as the provider sees it.
- **Claude plan:** an estimate of your Claude subscription use in the same windows as the official meter (a 5-hour window that starts with your first message, and 7 days), split by model family. It's counted from Claude Code's transcripts on this computer, across all projects. It is not the official percentage: Anthropic doesn't publish how the caps are counted, and use in the claude.ai apps or on other machines shares the limits but leaves no transcripts here. You can enter the weekly reset time from the official panel once (Settings → Watching) to anchor the week.
- **Local models for this computer:** Trioditis's hardware report (its `hardware.json`): how much memory a model may use, which installed models fit, and per route a suggestion with its reasons and the `config.yaml` change.

### Connect VS Code to Trioditis (Cline)

[Cline](https://marketplace.visualstudio.com/items?itemName=saoudrizwan.claude-dev) is a free, open-source AI coding helper for VS Code that asks before edits and commands by default. Point it at Trioditis (API Provider *OpenAI Compatible*, base URL `http://127.0.0.1:8787/v1`, model `route/code`) and every step it takes shows up here: route, model, tokens, cost, and which models were skipped and why. The full recipe, including the local-model context setting that keeps a small model from "forgetting" the task, is in [Trioditis's README](https://github.com/alexb-joat/trioditis/blob/main/docs/vscode-cline.md).

### The panel in the terminal

```bash
python3 -m lunete status
```

prints the Claude plan windows, Trioditis spend against its caps (and per provider), the last-reported rate limits, account balances, unread alerts and whether both services run: the same numbers as Details, without a browser. Run it from the project folder for that project's windows.

<img alt="The Details view: cost efficiency tips, a timeline of events and a per-model table of calls, tokens and cost." src="img/details-dark.png" width="640">

## Review

<img alt="The Review view: nothing is waiting, and two things to look at, a changed .bashrc and a request Trioditis refused, each with a Mark seen button." src="img/alerts-dark.png" width="640">

The top of Review lists the sessions that wait for you, then the unseen things to look at, each with **Mark seen**. The filters, the sources and everything already seen are under **All alerts and filters**.

The **Review** view (flag icon, formerly Alerts) collects things you didn't do yourself, most severe first, with an unread count on the icon:

| Source | What raises an alert |
|---|---|
| **Commands the AI ran** | A risky shell command an AI agent ran in this project on its own (from Claude Code's transcripts and Codex's session logs): `rm -rf`, `curl … \| sh`, `sudo`, `git push --force`, printing `.env`… The command shows up in the activity log either way, with the AI mark (see [Who did it](#who-did-it)). Lunete itself raises the alert (one per command), so it's kept with the others and `lunete status` counts it. |
| **Stalled agents** | A Claude Code session in this project stopped on its own and waits for you: a usage limit (with the reset time Claude Code gives), the API out of reach, its context refilling faster than it could compact, or another API error it gave up on. From Claude Code's transcripts, one alert per stop. A subagent's stop is listed here too and pops nothing up: Claude is told, not you, and the session goes on or stops on its own. Also a permission prompt nobody answered for about six seconds, once [`gate install`](approvals.md#switch-it-on-and-off) has added its hook, one alert per prompt. |
| **Security** | Changes to what can run as root or how a browser pairs: root allowed or forbidden in the terminal, two-factor switched on or off, a root-capable shell opened. Always on. |
| **Sync** | Settings that arrived from another computer, sync set up or switched off, a sync that stopped working; the team view switched on, left, or not working. Always on. |
| **Refused access** | Requests Lunete turned away (another website, another host name, a wrong password or second-factor code, an ended session, a used pairing link) and requests Trioditis refused for a wrong or missing API key (from its `logs/security.jsonl`). |
| **Persistence changes** | Something set itself up to run later: login items (systemd user units, launchd agents, `~/.config/autostart`, `environment.d`, the Windows Startup folder, Run keys for you and for every user, Scheduled Tasks), `crontab`, system-wide jobs and services (`/etc/crontab`, `/etc/cron.d`, `/etc/systemd/system`; `/Library/LaunchAgents` and `/Library/LaunchDaemons` on macOS), shell startup files (`.bashrc`, `.zshrc`…), SSH `authorized_keys` (fingerprints only, never keys), `~/.ssh/config` (`ProxyCommand`, `LocalCommand`), Git settings (`~/.gitconfig`, `~/.config/git/config` and this project's `.git/config`: hooksPath, fsmonitor, sshCommand…) and this project's Git hooks. Only changes after Lunete starts count; its own login item is marked "expected". A place Lunete may not read is skipped, never reported as emptied. |
| **Spend and limits** | A spending cap (global or per provider) 75% used or reached, or a provider rate limit used up, from the same data Details shows. Once per period and cap (a changed cap alerts again when reached), restarts included. Also when `budget.json` or `prices.json` can't be used, so Trioditis holds cloud calls. |
| **sudo and logins** | `sudo`, `su`, `pkexec` and `doas` use and failures, SSH logins and new login sessions, from the system journal (Linux, for members of the `adm` or `systemd-journal` group). |

With [approvals](approvals.md) switched on, Review also has a **Waiting on you** section at the top: a risky command Claude Code is about to run waits there for your Allow or Deny, 5 minutes by default. It is off until you run `python3 -m lunete gate install`.

With the [team view](pairing-and-sync.md#team-view) set up (Settings → Team), Review also lists **Waiting on your team**: teammates' agents that have been stopped for ten minutes, each with *I'll help*, and a team note on each of your own stops with *I know, no help needed*.

Alerts are kept in `~/.lunete/alerts.jsonl` (readable only by you), so they survive restarts. Mark them seen one by one or all at once. Pick the view (grouped by severity, the default; timeline; compact), filter and search; in Settings → Watching → Review switch sources on or off, choose from which severity a pop-up appears, and turn on browser notifications or a sound. Each severity wears the theme's status colour. Secrets in commands and file changes are masked before they're shown or saved.

## Nodes

The Nodes tab shows the programs that work with Lunete on this computer, and what travels between them. Each program is a **node**: a circle with its name and its state. Ninshubur is the larger circle in the middle; Euboulia, Lunete, Trioditis and Ollama sit around it; Public web, Claude Code and Cloud models are drawn dashed because they are outside this computer. The picture is not fixed: a node appears only when Lunete finds it here (its service exists, or its port answers with data), and a line appears only when both of its ends do. Lunete's own node is always there.

**States.** A circle shows its state as a shape and a word, never colour alone: a dot is *on*, a square *stopped*, a triangle *needs a look* (a service failed, is restarting, or is running but its port doesn't answer) and a ring *can't see* (Lunete can't tell, for example the browser extension, which lives in your browser).

**Open a circle** (click it, or press Enter or Space on it) and it opens in place into a card: its services with their state, a switch for each, a few numbers where Lunete can read them, and `Open ›` where the node has a page of its own. Esc or a second click folds it back. Several can be open at once; **Open all** and **Fold all** do every node, and the page remembers which were open. On a narrow screen (under 1,120 px) the circles become a list that opens downward, with each link written as a sentence under its node.

**The lines.** An arrow shows which way something travels; a dashed line is by hand, only when you ask. Hover over or focus a line's label to see where Lunete found the link, in which program's code or settings. A link Lunete can't find in code or configuration is not drawn.

**How Lunete sees what is running.**
- *Services (Linux):* it asks `systemctl --user show` (read only) about a short fixed list of units: the ones for Lunete, Trioditis, Ninshubur and Euboulia, and Ollama's system service. On Windows and macOS, or where there is no user systemd, the page says "can't see services on this system" and has no switches; nodes whose ports answer still appear.
- *Ports:* it sends an HTTP request to `127.0.0.1` and counts the port as up only when the answer has data. A bare connection proves nothing, so it isn't used.
- Each page read has a one-second limit and each `systemctl` call ten; answers are reused for a few seconds, and no read holds up the page. Where a value can't be read, the card says so in words instead of showing a number.

**Switches.** A switch starts or stops one service with `systemctl --user start` or `stop`. It always asks first: the question says what stops and what else it touches (from the lines above), and nothing happens until you press **Turn off** (or **Turn on**). **Keep on** (or **Keep off**), or Esc, closes the question and changes nothing. Afterwards Lunete reads the unit back and tells you what systemd says now, not what it hoped for.
- A change needs a paired browser and a request from the page itself, like [restarting Lunete](#make-it-yours); if you set up an authenticator-app code, the confirming press asks for a fresh one.
- Every switch leaves a line in [Review](#review), marked as expected (it is your own change, so it raises no notification and doesn't count as unread), so there is a record of what you did.
- The unit comes from Lunete's own list of nodes, never from the request, so a switch can't start anything else.
- **Locked switches** are drawn dashed with the reason beside them: Lunete's own service (turning it off would close this page) and system services such as Ollama (they need `sudo`, which Lunete doesn't use).

**Nodes › Ninshubur.** **Open** on Ninshubur's card shows Ninshubur's own page inside Lunete's frame, under Lunete's header and nav; its `Nodes ›` link brings you back with the same circles open. Start that page with `ninshubur serve` (it listens on `127.0.0.1:8790`). If Lunete can't reach it, the view says so and shows the command instead of an empty frame. If the page runs on another port, set `nodes.ninshubur_url` in `~/.lunete/settings.json` (`http://127.0.0.1:<port>/` or `localhost`; anything else is ignored).

## Log

The **Log** view (list icon) shows every change to Lunete's items, newest first. Each row says who made it, what changed, why (the reason given with the change, when there is one) and when: the time today, the day and time before that.

- **Who** is a person ("You" when it was you), an AI with its name and model when the change records them, a connector (the program that brought the item in, such as `git`) or Lunete itself.
- **What** is said in words: "created task “Fix the cart total”", "changed due, title on …", "moved … from todo to done". A change to fields names the fields, not what they now hold.
- **Refused changes stay in the log** with a red edge and the reason Lunete gave. The row says what was tried, never what the refused change contained. Today every change an AI tries on its own is refused, so AI rows are refused attempts.
- **Changes by** filters the list: Everyone, People, AI or Connectors. **Show older changes** reads the next 50.

Reading the log changes nothing: the view and its address (`GET /api/log`, open to this computer only, like the other read-only views) only read `~/.lunete/graph/personal.db` and, for a paired browser, the approvals in `~/.lunete/gate.jsonl`. Before anything was written there the view says nothing has changed yet.

### Who did it

One mark says who did something, the same everywhere it appears: a person icon with "You", or the AI icon with "AI", the agent and its model (for example "AI · Claude Code · claude-opus-5-5"). Hover over it for the details. It is on the commands an AI ran and the AI steps in Activity and Replay, on the "By" line in Details, on alerts in Review (a risky command an AI ran; a switch, two-factor or root change you made on the page), on rows in the Log, and in Nodes (Claude Code's card, and the "by hand" line of the legend). File changes don't say who made them, so they carry no mark.

## Dashboard

The **Dashboard** view puts everything your work leans on in one place, one row each, with its state on the row. With the tabs in their default order, the key `8` opens it (the number keys open the tabs you show, in their order). The Engineering and Operations starts from the first visit show it as their last tab; the other five departments with a start of their own hide it, and Settings → Appearance → Layout shows it again.

**A row** has a status mark and a word for its state, the tool's name, up to three numbers and a line of the last hour of its first number. A row that isn't OK says why and when it was last OK. Hover over a row (or tap it once on a touch screen) for what it is and all of its numbers, not only the first three. A row for a program on this computer opens that program's card on [Nodes](#nodes): click it, or press Enter on it.

**States.** Each state has its own mark, so they differ by shape, not only by colour:
- *ok:* it answers and nothing is wrong.
- *slow:* it works, but something needs watching: a service is starting or restarting, an MCP server's last call failed or one of its calls has waited over a minute, a provider's last call failed, a rate limit is used up or a spending cap is reached, a session here couldn't reach the API, or the last CI run on main was cancelled or waits for an approval.
- *down:* it doesn't work: a service stopped or failed, or runs but its page doesn't answer, an MCP server or a provider failed its last 3 calls, a usage limit stopped a session here, or the last CI run on main failed.
- *no data:* nothing has answered yet, or there is nothing to count (a provider with no calls in the last hour, no Claude Code turns this week).

The header counts the rows that need a look, and each lane does the same for its own rows.

**The four lanes.**
- **On this computer:** each program [Nodes](#nodes) finds here, with Lunete's own page last. Its numbers: memory, CPU and restarts from `systemctl --user show`, Trioditis's requests and errors in the last hour from its `metrics.db` (opened read only), the program's own figures (see [Your own numbers on a row](#your-own-numbers-on-a-row)) and, on Lunete's row, how long its own read took.
- **Agents' tools:** the tool calls Claude Code's agents made in the last hour in the folder Lunete watches, read from Claude Code's transcripts: one row for Claude Code's own tools (Bash, Read, Edit and the rest) and one for each MCP server. Its numbers: calls and failed calls in the last hour, and the median wait from a call to its answer (which includes any time it waited for your permission). Claude Code's own tools stay *ok* when a call fails, because a failed command is not a broken tool. It needs Claude Code switched on in Settings → Watching → Sources.
- **Outside services:** each model provider Trioditis sends calls to (calls and errors in the last hour, spent today and this month, and the credit left where Trioditis knows it), your Claude plan's 5-hour and weekly windows (turns counted from Claude Code's transcripts on this computer, as in Details, and when the 5-hour window resets), and GitHub Actions for the repo folders you list (below).
- **Team:** only while the [team view](pairing-and-sync.md#team-view) is on. One row per teammate's computer heard from in the last half hour, with the worst state on their Dashboard and how many of their rows are down or slow, read from the team folder every 30 s.

**GitHub Actions.** To see a repo's last CI runs, add its folder to `~/.lunete/settings.json` and restart Lunete. If the file isn't there yet, make it with just this in it; if it is, add the `"runs"` part inside its outer braces:

```json
{"runs": {"remote_repos": ["~/code/my-project"]}}
```

Up to 10 folders, each a full path (`~` is fine). The Settings page has no field for this yet. Lunete runs `gh run list` in each folder, in the background and at most once every two minutes per folder, and shows how many of the last 5 runs failed, how many are running and how long the last run on main took. Two folders of the same name show with the folder above them (`client/app CI`, `work/app CI`). It needs the [GitHub CLI](https://cli.github.com/) installed and logged in (`gh auth login`); the row says so when it isn't. This is the only network call the Dashboard makes, and it makes none while the list is empty.

**History.** Lunete takes one reading of everything every 10 s for as long as it runs, so the lines already have history when you open the view; each line keeps the last hour. The history lives in memory only and is gone when Lunete stops. The page fetches each new reading only while the view is open and the window visible.

### Your own numbers on a row

A program in Nodes can show its own figures on its Dashboard row and on its Nodes card: add `numbers` to the JSON its health address answers (the address Lunete already asks, such as Ninshubur's `/healthz` or Trioditis's `/health`):

```json
{"ok": true, "numbers": [{"label": "jobs waiting", "value": 3}, {"label": "queue age", "value": 1.5, "unit": "min"}]}
```

Each entry is checked on its own, and a bad one is dropped while the rest still show: `label` is text of 1 to 40 characters, `value` a number of 0 or more (not `true` or `false`), `unit` optional text of up to 12 characters. Lunete reads up to 8 entries. They come before memory, CPU and restarts on the row, so the first one draws the line (on Trioditis's row, its requests and errors in the last hour come first). Anything else in the answer is ignored.

**Privacy.** Agents' tools reads tool names, never their inputs or outputs. Teammates see four counts from your Dashboard, never which rows: the worst state, how many rows are down, how many are slow and how many there are in all, over every lane but Team. They travel in the sealed team file, so only while the team view is on.

## Your terminal commands

A small hook records every command typed in that shell, in any folder, by you or by your AI helper in VS Code's terminal. The activity log shows the ones typed in the project you watch:

```bash
python3 -m lunete hook bash >> ~/.bashrc          # macOS (zsh): hook zsh >> ~/.zshrc
```

On Windows (PowerShell):

```powershell
if (!(Test-Path $PROFILE)) { New-Item -Force $PROFILE | Out-Null }
py -3 -m lunete hook powershell | Add-Content $PROFILE
```

Open a new terminal afterwards. If Lunete is running, [Review](#review) shows an alert that your shell startup file changed: that is this line, added by you. Commands are written to `~/.lunete/commands.log` (readable only by you). **Start a command with a space** to keep it out (in bash, when `HISTCONTROL` has `ignorespace` or `ignoreboth`, as on Ubuntu; the zsh and PowerShell hooks always skip it). The file holds your commands as typed, secrets included. Lunete masks common forms of secrets (`API_KEY=…`, tokens, passwords in URLs) when it reads the file, before it shows them or saves them anywhere else. To remove the hook, delete the lines between `# --- Lunete` and `# --- end Lunete ---` in that file.

**To stop recording,** delete those lines from the same startup file and open a new terminal. Uninstalling Lunete does not do it: the hook works without Lunete and goes on writing.

## Terminal in the page

```bash
python3 -m lunete watch ~/projects/my-app --terminal
```

(or switch it on in Settings). The **Terminal** tab then runs your normal shell in the project folder, as you. Commands typed there land in the activity log like any other (with the shell hook installed). A shell in a web page can do anything you can, so it's off by default and locked down when on:

- Only Lunete's own page can connect. Other websites are refused by an Origin check, and other users or programs on the computer by the session token (see [Pairing](pairing-and-sync.md)).
- At most four shells at a time; each one is closed when its tab disconnects.
- **Root (sudo) is off by default, Linux only.** The shell gets the kernel's no-new-privileges flag, so sudo and other setuid programs can't elevate, however Lunete was started. Settings → Watching → "Root in the terminal" switches it on: it needs a pairing password, is refused while sudo works without a password on this computer, asks for a fresh two-factor code when one is set up, and raises an alert. The login service keeps its sandbox either way: when Lunete runs sandboxed, the shell is started through your user service manager (`systemd-run --user --pty`) instead of as a child of the service, which is the path the sandbox deliberately leaves open. sudo then asks for your password as usual, and sudo use shows up in Review via the system log, if your user may read that log (the `adm` or `systemd-journal` group). On macOS the shell can always use sudo (the launch agent has no such flag); on Windows the option doesn't exist.

The terminal display is [xterm.js](https://xtermjs.org/) (MIT), shipped unmodified in `lunete/static/vendor/` with its npm checksums. Linux and macOS use a pty. Windows 10 (1809) and later use ConPTY with PowerShell; that part is **experimental**: it's tested on Windows CI, not yet on a Windows desktop.

## Make it yours

The first time you open it, one window over the working page asks your department, then the look, and ends with "You’re set, enjoy your work session!". A department only puts its tabs first and hides the rest, and they are one switch away in Settings; close the window and every tab stays. Settings, Appearance, "Department and look" opens it again. Change anything later in **Settings** (the gear icon):

- **Look:** one pair of themes, Dawn (light) and Dusk (dark), sharing their type (Alegreya Sans, with Geist Mono for commands and code), motion and corners. *Light and dark* picks Dawn, Dusk, Match the computer or Follow the sun. *Brightness* dims or lifts the background and panels from 0 to 100%, where 50% is the standard look; text and the edges of controls keep their contrast at every position. Then text size, density, animations (off, or your system's reduce-motion setting, keeps the page still) and higher contrast (grey text at 7:1 and the edges of controls at 4.5:1 on their backgrounds). The header names the half the page wears, and a click on it opens Settings.
- **Follow the sun:** Dawn from sunrise, Dusk from sunset, at the place you set under *Place*: a city from the 5,931 cities that ship with Lunete, or a latitude and longitude you type. Sunrise and sunset are worked out on your computer, and nothing is looked up online. The switch cross-fades unless animations are off. On a day when the sun doesn't rise or set there, the page stays on Dusk or Dawn, and until a place is set the mode matches the computer. With a place set, the strip under the header draws today's sunrise, sunset and now. The city list is made from [GeoNames](https://www.geonames.org/) data (CC BY 4.0).
- **Layout:** the icon navigation at the top, bottom, left or right, with or without names; which views to show, in what order, and which one opens first.
- **Features and sources:** the in-page terminal, Trioditis's log, Claude Code, and folders to leave out of watching. Up to 5,000 files are watched (build and library folders, and Claude Code's worktree copies under `.claude/worktrees/`, are skipped already); past that the page says how many were left out, and *Skip folders* in Settings → Watching brings a big project back under the cap. A folder inside a bigger Git repository (a package in a monorepo) shows the repository's commits and branch switches; turn on *Git: this folder only* to list only the commits that change the folder. Branch switches, resets and rebases show either way. Each source polls on its own thread, so a slow one (a huge folder, a sluggish system journal) never holds the others back; a source that hasn't answered for 30 seconds (or three polls, if `--interval` makes that longer) shows a "stalled" pill next to the source chips.
- **Your settings:** export, import or reset.

Activity starts with the last seven days of earlier sessions (up to 3000 events), so a restart doesn't wipe the activity log.

Settings are saved in `~/.lunete/settings.json` and checked on every change. Changing them needs a paired browser (see [Pairing](pairing-and-sync.md)).

## Start at login

Optional. Nothing starts at login unless you run the command yourself.

```bash
python3 -m lunete autostart enable ~/projects/my-app   # watch this folder from now on
python3 -m lunete autostart enable --dry-run ~/projects/my-app   # each step and the file it writes; changes nothing
python3 -m lunete autostart status                     # what starts, how, since when
python3 -m lunete autostart disable                    # remove it again
python3 -m lunete password                             # then pair any browser by typing it (Settings > Pairing)
```

**Autostart policy.** What it does, exactly:

- Nothing starts at login unless you ran `autostart enable` yourself. Only that command line installs or removes the login item; the page can show it (Settings → This computer: the command, its safety settings, since when it runs, its recent log) but never changes it.
- Linux: a systemd *user* unit, `~/.config/systemd/user/lunete.service`. No root. It runs as you with: files only you can read (`UMask=0077`), no privilege gain for it or anything it starts (`NoNewPrivileges`, so `sudo` doesn't work in the in-page terminal unless you switch on "Root in the terminal"), a 2 GB memory cap, and a restart after crashes but not after you stop it. macOS: a launchd agent, `~/Library/LaunchAgents/io.github.lunete.watch.plist`. Windows: a hidden Scheduled Task named `Lunete` for your user, no admin rights.
- It uses your system Python (Lunete needs nothing else), or the Linux app's own when you enabled it with that one, listens on `127.0.0.1` only, and starts with `--no-open`: no browser pops up at login.
- The in-page terminal stays off at login unless you switched it on in Settings.
- Logs: `journalctl --user -u lunete -f` (Linux), `~/.lunete/lunete.log` (macOS).
- **A login item from Lunete 0.5** (`hlidskjalv.service`, `io.github.hlidskjalv.watch`, the `Hlidskjalv` scheduled task) keeps working. Settings → This computer and `autostart status` show it as it is, with the one command that moves it to the new name, keeping its folder and port: `python3 -m lunete autostart enable` (no folder needed; add `--dry-run` to see each step first). It writes the new item, stops the old one, which holds the port, but keeps it installed, starts the new one and waits until Lunete answers; only then does it remove the old one. If the new one doesn't come up, it is taken out again, the old one is started again, and the command says so. Run it in a terminal outside Lunete's page: the move restarts Lunete, which would end the in-page terminal, so it refuses there. Review files the change as Lunete's own. `autostart disable` removes both names.
