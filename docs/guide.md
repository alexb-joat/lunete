# Guide

Everything Lunete shows and how to tune it. Pairing and sync have [their own page](pairing-and-sync.md); how it's secured is in [Security](security.md).

[← Back to the README](../README.md)

[The views](#the-views) · [Study](#study) · [AI steps and cost](#ai-steps-and-cost) · [Review](#review) · [Nodes](#nodes) · [Your terminal commands](#your-terminal-commands) · [Terminal in the page](#terminal-in-the-page) · [Make it yours](#make-it-yours) · [Start at login](#start-at-login)

---

## The views

| View | What it does |
|---|---|
| **Activity** | The files changed this session (newest first, with lines added and removed) and an activity log of everything that happens, with "Careful" badges on risky commands |
| **Replay** | Every session is saved on your computer (`~/.lunete/sessions`, the last 50; `--keep` to change); scrub through it step by step |
| **Learn** | Hover over or click the Learn icon for its sub-tabs. **Approve or deny**: your AI helper asks to run commands, and you say yes or no before a timer runs out. **Save point rescue**: fix a project's history in a few Git moves. **Treasure hunt**: find a hidden note with `ls`, `cd`, `cat`, `grep`, `find` and `head` in pretend files. **Token budget**: give each task the cheapest model that can do it. Plus the command decoder and badges. A cleared level is worth 25 XP once; nothing in the games touches your files or the network |
| **Study** | Log the time you give what you're learning and see this week against your target (see [Study](#study)) |
| **Details** | Click anything for every detail: why a model was picked, tokens, cost, what each piece of a command does. Plus where your tokens and money go |
| **Review** | What waits for a person, things you didn't do yourself (see [Review](#review)) |
| **Terminal** | Optional: a real shell in the project folder (see [Terminal in the page](#terminal-in-the-page)) |
| **Nodes** | The programs working with Lunete on this computer as circles, what travels between them, and a switch for each service you may start or stop (see [Nodes](#nodes)) |

Hover over anything for an explanation. **Help** (the question mark next to Settings) has the tour again, the keyboard shortcuts, what each view does and the command decoder. Open the page without a running Lunete and it shows a demo session with example data, so you can try every view and the customization (kept in your browser).

## Study

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="img/study-dark.png">
  <img alt="The Study view: a form to log a session, two study lines with this week's time against a weekly target, eight weeks of small bars, a score chart and a course's pieces, and the list of logged sessions." src="img/study-light.png" width="640">
</picture>

Log the time you give whatever you're learning (a language, a course, a stretch of practice) and see this week against a target you set. Example data in the picture.

- **A line** is one thing you're learning, with a weekly target such as `5h`. Add one on the page (*Add a study line*) or from the command line.
- **Log a session:** pick the line, type the time (`25m`, `1h30m` or plain minutes), change the day if it wasn't today, add a note if you like, and press Enter. A line with check dates also takes a score from 0 to 10; a line with pieces lets you say which piece the time went to; a link is optional.
- **Each line shows** this week's time against its target ("done for this week" once it's met), today's time, the last eight weeks as small bars, scores over time with the check dates as dashed lines, and each piece's hours against its estimate with a done tick.
- **Change anything:** edit or delete a session (Undo brings a deleted one back), or change a target with *change* under the line.
- **Your data in a file:** *Download CSV* saves every session with its day, line, minutes, score, piece, note and link.

There are no streaks and no points: a missed day costs nothing.

Sessions stay on this computer, in `~/.lunete/graph/personal.db`. Sync never sends them: the sync code can't open that file, and a test fails if it ever could. Seeing and changing them needs a paired browser (see [Pairing](pairing-and-sync.md)).

From the command line:

```bash
python3 -m lunete study add-line Spanish --week 5h --check 2026-12-18
python3 -m lunete study add-line "Statistics course" --week 3h --piece "Distributions=3-5h" --piece "Regression=8-10h"
python3 -m lunete study log Spanish 25m --note "podcast on a walk"
python3 -m lunete study list
python3 -m lunete study target Spanish 6h
python3 -m lunete graph check
```

`add-line --dry-run` prints what it would write and writes nothing. Every change, from the page or the command line, goes into a change log; `graph check` replays that log and checks that it gives exactly what the page shows (read-only).

## AI steps and cost

Show which model handled each AI step, what it cost, and where your tokens and money go. Works with Trioditis and, read-only, with Claude Code's own transcripts.

If your AI helper talks to models through [Trioditis](https://github.com/alexb-joat/trioditis), Lunete shows which route and model handled each step, whether it ran locally (free, private) or in the cloud, the tokens used and, if you add prices, the cost:

```bash
python3 -m lunete watch ~/projects/my-app --trioditis-log ~/trioditis/logs/decisions.jsonl
```

For costs, copy `prices.example.json` to `~/.lunete/prices.json` and fill in each cloud model's price per million tokens from the provider's pricing page, or let Trioditis 0.4+ write it from a sourced price list: `python -m trioditis prices import provider-facts.json`. A model whose price rises with the prompt size carries a `long_context` tier, and Lunete prices it the way Trioditis does: above the threshold, the tier's prices apply to the whole call.

If you also use the [Claude Code](https://claude.com/claude-code) CLI in the same folder, its AI steps show up too — read-only, from its own session transcripts (`~/.claude/projects/...`), not from Trioditis. Model and token counts only, never prompt or response text. Since Claude Code runs on your subscription rather than per-token billing, those steps are labeled "subscription" instead of a dollar cost.

Claude Code sessions working in one of the folder's git worktrees under `.claude/worktrees/` (background agents and `claude --worktree` sessions keep them there) show up too, each step labeled with its worktree's name, for example **worktree kit-picker**. So you can follow a run that works on its own while you do something else.

Each AI step names the program that sent it (Trioditis 0.4+ records it from the request's `User-Agent` or `X-Trioditis-Client` header), and a step no model answered says why: **over budget** (stop: raise the cap or add a local model) or **rate-limited · retry in N s** (wait: every model tried said "too many requests", and the program was told how long to wait).

The **Details** tab explains each AI step in full: Trioditis's reasons for the route and model, models it skipped (busy, down, rate-limited or over your spending cap), tokens in, cached and out, and cost. Its cost-efficiency panel totals spend per model and points at the cheapest next step, for example a route that keeps sending routine prompts to a paid model.

Details also shows, read-only:

- **Spending caps:** today's and this month's cloud spend against Trioditis's caps (from `~/.lunete/metrics.db` and `budget.json`), and cloud calls that had no price so the caps couldn't count them.
- **Claude Code usage:** per session in this project and its worktrees: turns, tokens in, how much of that was re-read earlier context, tokens out, the largest context of any one turn, and how many commands the AI ran. Sessions past a threshold you choose are flagged "long": starting fresh for a new task is the biggest saving on a plan.
- **By tool:** with Trioditis 0.4+, calls and cloud spend today and this month per program that sent them (for example a coding helper, a batch job, `curl`). The same numbers on the command line: `python -m trioditis usage --since month --by client`.
- **Providers:** per cloud provider, spend against its own cap, the rate limits it last reported (requests and tokens left, when they refill) and, where Trioditis has an account adapter (OpenRouter; Anthropic and OpenAI organizations with an admin key), your balance or this month's bill as the provider sees it.
- **Claude plan:** an estimate of your Claude subscription use in the same windows as the official meter (a 5-hour window that starts with your first message, and 7 days), split by model family. It's counted from Claude Code's transcripts on this computer, across all projects. It is not the official percentage: Anthropic doesn't publish how the caps are counted, and use in the claude.ai apps or on other machines shares the limits but leaves no transcripts here. You can enter the weekly reset time from the official panel once (Settings → Watching) to anchor the week.
- **Local models for this computer:** Trioditis's hardware report (`~/.lunete/hardware.json`): how much memory a model may use, which installed models fit, and per route a suggestion with its reasons and the `config.yaml` change.

### Connect VS Code to Trioditis (Cline)

[Cline](https://marketplace.visualstudio.com/items?itemName=saoudrizwan.claude-dev) is a free, open-source AI coding helper for VS Code that asks before every edit and command. Point it at Trioditis (API Provider *OpenAI Compatible*, base URL `http://127.0.0.1:8787/v1`, model `route/code`) and every step it takes shows up here: route, model, tokens, cost, and which models were skipped and why. The full recipe, including the local-model context setting that keeps a small model from "forgetting" the task, is in [Trioditis's README](https://github.com/alexb-joat/trioditis/blob/main/docs/vscode-cline.md).

### The panel in the terminal

```bash
python3 -m lunete status
```

prints the Claude plan windows, Trioditis spend against its caps (and per provider), the last-reported rate limits, account balances, unread alerts and whether both services run: the same numbers as Details, without a browser. Run it from the project folder for that project's windows.

<img alt="The Details view: cost efficiency tips, a timeline of events and a per-model table of calls, tokens and cost." src="img/details-dark.png" width="640">

## Review

<img alt="The Review view: a changed .bashrc and a request Trioditis refused, grouped by severity." src="img/alerts-dark.png" width="640">

The **Review** view (flag icon, formerly Alerts) collects things you didn't do yourself, most severe first, with an unread count on the icon:

| Source | What raises an alert |
|---|---|
| **Commands the AI ran** | A risky shell command an AI agent ran in this project on its own (from Claude Code's transcripts): `rm -rf`, `curl … \| sh`, `sudo`, `git push --force`, printing `.env`… The command shows up in the activity log either way, marked "run by AI". Lunete itself raises the alert (one per command), so it's kept with the others and `lunete status` counts it. |
| **Security** | Changes to what can run as root or how a browser pairs: root allowed or forbidden in the terminal, two-factor switched on or off, a root-capable shell opened. Always on. |
| **Sync** | Settings that arrived from another computer, sync set up or switched off, a sync that stopped working. Always on. |
| **Refused access** | Requests Lunete turned away (another website, another host name, a wrong password or second-factor code, an ended session, a used pairing link) and requests Trioditis refused for a wrong or missing API key (from its `logs/security.jsonl`). |
| **Persistence changes** | Something set itself up to run later: login items (systemd user units, launchd agents, `~/.config/autostart`, `environment.d`, the Windows Startup folder, Run keys for you and for every user, Scheduled Tasks), `crontab`, system-wide jobs and services (`/etc/crontab`, `/etc/cron.d`, `/etc/systemd/system`; `/Library/LaunchAgents` and `/Library/LaunchDaemons` on macOS), shell startup files (`.bashrc`, `.zshrc`…), SSH `authorized_keys` (fingerprints only, never keys), `~/.ssh/config` (`ProxyCommand`, `LocalCommand`), Git settings (`~/.gitconfig`, `~/.config/git/config` and this project's `.git/config`: hooksPath, fsmonitor, sshCommand…) and this project's Git hooks. Only changes after Lunete starts count; its own login item is marked "expected". A place Lunete may not read is skipped, never reported as emptied. |
| **Spend and limits** | A spending cap (global or per provider) 75% used or reached, or a provider rate limit used up, from the same data Details shows. Once per period. |
| **sudo and logins** | `sudo`, `su`, `pkexec` and `doas` use and failures, SSH logins and new login sessions, from the system journal (Linux, for members of the `adm` or `systemd-journal` group). |

Alerts are kept in `~/.lunete/alerts.jsonl` (readable only by you), so they survive restarts. Mark them seen one by one or all at once. Pick the view (grouped by severity, the default; timeline; compact), filter and search; in Settings → Watching → Review switch sources on or off, choose from which severity a pop-up appears, and turn on browser notifications or a sound. Each severity wears the theme's status colour. Secrets in commands and file changes are masked before they're shown or saved.

## Nodes

The Nodes tab shows the programs that work with Lunete on this computer, and what travels between them. Each program is a **node**: a circle with its name and its state. Ninshubur is the larger circle in the middle; Euboulia, Lunete, Trioditis and Ollama sit around it; Public web, Claude Code and Cloud models are drawn dashed because they are outside this computer. The picture is not fixed: a node appears only when Lunete finds it here (its service exists, or its port answers with data), and a line appears only when both of its ends do. Lunete's own node is always there.

**States.** A circle shows its state as a shape and a word, never colour alone: a dot is *on*, a square *stopped*, a triangle *needs a look* (a service failed, is restarting, or is running but its port doesn't answer) and a ring *can't see* (Lunete can't tell, for example the browser extension, which lives in your browser).

**Open a circle** (click it, or press Enter or Space on it) and it opens in place into a card: its services with their state, a switch for each, a few numbers where Lunete can read them, and `Open ›` where the node has a page of its own. Esc or a second click folds it back. Several can be open at once; **Open all** and **Fold all** do every node, and the page remembers which were open. On a narrow screen (under 1,120 px) the circles become a list that opens downward, with each link written as a sentence under its node.

**The lines.** An arrow shows which way something travels; a dashed line is by hand, only when you ask. Hover over or focus a line's label to see where Lunete found the link, in which program's code or settings. A link Lunete can't find in code or configuration is not drawn.

**How Lunete sees what is running.**
- *Services (Linux):* it asks `systemctl --user show` (read only) about a short fixed list of units: the ones for Lunete, Trioditis, Ninshubur and Euboulia, and Ollama's system service. On Windows and macOS, or where there is no user systemd, the page says "can't see services on this system" and has no switches; nodes whose ports answer still appear.
- *Ports:* it sends an HTTP request to `127.0.0.1` and counts the port as up only when the answer has data. A bare connection proves nothing, so it isn't used.
- Each read has a one-second limit, is reused for a few seconds, and never holds up the page. Where a value can't be read, the card says so in words instead of showing a number.

**Switches.** A switch starts or stops one service with `systemctl --user start` or `stop`. It always asks first: the question says what stops and what else it touches (from the lines above), and nothing happens until you press **Turn off** (or **Turn on**). **Keep on** (or **Keep off**), or Esc, closes the question and changes nothing. Afterwards Lunete reads the unit back and tells you what systemd says now, not what it hoped for.
- A change needs a paired browser and a request from the page itself, like [restarting Lunete](#make-it-yours); if you set up an authenticator-app code, the confirming press asks for a fresh one.
- Every switch leaves a line in [Review](#review), marked as expected (it is your own change, so it raises no notification and doesn't count as unread), so there is a record of what you did.
- The unit comes from Lunete's own list of nodes, never from the request, so a switch can't start anything else.
- **Locked switches** are drawn dashed with the reason beside them: Lunete's own service (turning it off would close this page) and system services such as Ollama (they need `sudo`, which Lunete doesn't use).

**Nodes › Ninshubur.** **Open** on Ninshubur's card shows Ninshubur's own page inside Lunete's frame, under Lunete's header and nav; its `Nodes ›` link brings you back with the same circles open. Start that page with `ninshubur serve` (it listens on `127.0.0.1:8790`). If Lunete can't reach it, the view says so and shows the command instead of an empty frame. If the page runs on another port, set `nodes.ninshubur_url` in `~/.lunete/settings.json` (`http://127.0.0.1:<port>/` or `localhost`; anything else is ignored).

## Your terminal commands

A small hook records commands typed in the project, by you or by your AI helper in VS Code's terminal, into the activity log:

```bash
python3 -m lunete hook bash >> ~/.bashrc          # macOS (zsh): hook zsh >> ~/.zshrc
```

On Windows (PowerShell):

```powershell
if (!(Test-Path $PROFILE)) { New-Item -Force $PROFILE | Out-Null }
py -3 -m lunete hook powershell | Add-Content $PROFILE
```

Open a new terminal afterwards. Commands are written to `~/.lunete/commands.log` (readable only by you). **Start a command with a space** to keep it out (in bash, when `HISTCONTROL` has `ignorespace` or `ignoreboth`, as on Ubuntu; the zsh and PowerShell hooks always skip it). Secrets that slip into commands (`API_KEY=…`, tokens, passwords in URLs) are masked before they are shown or saved. To remove the hook, delete the lines between `# --- Lunete` and `# --- end Lunete ---` in that file.

## Terminal in the page

```bash
python3 -m lunete watch ~/projects/my-app --terminal
```

(or switch it on in Settings). The **Terminal** tab then runs your normal shell in the project folder, as you. Commands typed there land in the activity log like any other (with the shell hook installed). A shell in a web page can do anything you can, so it's off by default and locked down when on:

- Only Lunete's own page can connect. Other websites are refused by an Origin check, and other users or programs on the computer by the session token (see [Pairing](pairing-and-sync.md)).
- At most four shells at a time; each one is closed when its tab disconnects.
- **Root (sudo) is off by default, Linux only.** The shell gets the kernel's no-new-privileges flag, so sudo and other setuid programs can't elevate, however Lunete was started. Settings → Watching → "Root in the terminal" switches it on: it needs a pairing password, is refused while sudo works without a password on this computer, asks for a fresh two-factor code when one is set up, and raises an alert. The login service keeps its sandbox either way: when Lunete runs sandboxed, the shell is started through your user service manager (`systemd-run --user --pty`) instead of as a child of the service, which is the path the sandbox deliberately leaves open. sudo then asks for your password as usual, and each sudo use shows up in Alerts via the system log. On macOS the shell can always use sudo (the launch agent has no such flag); on Windows the option doesn't exist.

The terminal display is [xterm.js](https://xtermjs.org/) (MIT), shipped unmodified in `lunete/static/vendor/` with its npm checksums. Linux and macOS use a pty. Windows 10 (1809) and later use ConPTY with PowerShell; that part is **experimental**: it's tested on Windows CI, not yet on a Windows desktop.

## Make it yours

The first time you open it, a short setup asks how it should look; skip it and everything stays at sensible defaults. Change anything later in **Settings** (the gear icon):

- **Look:** six fixed themes, three families each in light and dark, every one with its own colours, type, motion and corners; light, dark or follow the system; text size, density, animations (off, or your system's reduce-motion setting, keeps the page still) and higher contrast (grey text at 7:1 and the edges of controls at 4.5:1 on their backgrounds).
- **Layout:** the icon navigation at the top, bottom, left or right, with or without names; which views to show, in what order, and which one opens first.
- **Features and sources:** the in-page terminal, levels and XP, Trioditis's log, Claude Code, and folders to leave out of watching. Up to 5,000 files are watched (build and library folders, and Claude Code's worktree copies under `.claude/worktrees/`, are skipped already); past that the page says how many were left out, and *Skip folders* in Settings → Watching brings a big project back under the cap. Each source polls on its own thread, so a slow one (a huge folder, a sluggish system journal) never holds the others back; a source that hasn't answered for 30 seconds shows a "stalled" pill next to the source chips.
- **Your settings:** export, import, reset, or run the setup again.

Activity starts with the last seven days of earlier sessions (up to 3000 events), so a restart doesn't wipe the activity log, and lifetime XP is kept in `~/.lunete/progress.json` even after old sessions are pruned.

Settings are saved in `~/.lunete/settings.json` and checked on every change. Changing them needs a paired browser (see [Pairing](pairing-and-sync.md)).

## Start at login

Optional. Nothing starts at login unless you run the command yourself.

```bash
python3 -m lunete autostart enable ~/projects/my-app   # watch this folder from now on
python3 -m lunete autostart status                     # what starts, how, since when
python3 -m lunete autostart disable                    # remove it again
python3 -m lunete password                             # then pair any browser by typing it (Settings > Pairing)
```

**Autostart policy.** What it does, exactly:

- Nothing starts at login unless you ran `autostart enable` yourself. Only that command line installs or removes the login item; the page can show it (Settings → This computer: the command, its safety settings, since when it runs, its recent log) but never changes it.
- Linux: a systemd *user* unit, `~/.config/systemd/user/hlidskjalv.service` (the 0.4 name, kept so a login item installed before keeps working). No root. It runs as you with: files only you can read (`UMask=0077`), no privilege gain for it or anything it starts (`NoNewPrivileges`, so `sudo` doesn't work in the in-page terminal), a 2 GB memory cap, and a restart after crashes but not after you stop it. macOS: a launchd agent in `~/Library/LaunchAgents`. Windows: a hidden Scheduled Task for your user, no admin rights.
- It uses your system Python (Lunete needs nothing else), listens on `127.0.0.1` only, and starts with `--no-open`: no browser pops up at login.
- The in-page terminal stays off at login unless you switched it on in Settings.
- Logs: `journalctl --user -u hlidskjalv -f` (Linux), `~/.lunete/lunete.log` (macOS).
