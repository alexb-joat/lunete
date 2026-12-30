# Approvals

Lunete can stop a risky command before Claude Code runs it, and wait for you to say yes or no. It is **off until you switch it on**. This page says what it holds, what you see, what happens when nobody answers, and what it does not cover.

[← Back to the README](../README.md)

[Switch it on and off](#switch-it-on-and-off) · [What gets held](#what-gets-held) · [What you see and do](#what-you-see-and-do) · [When nobody can answer](#when-nobody-can-answer) · [The wait](#the-wait) · [After updating Lunete](#after-updating-lunete) · [The Log](#the-log) · [Another tool that holds commands](#another-tool-that-holds-the-same-commands) · [Other programs](#other-programs) · [Known limits](#known-limits) · [Privacy](#privacy)

---

## Switch it on and off

Approvals work through entries in Claude Code's settings file (`~/.claude/settings.json`): *hooks*, small commands Claude Code runs at set moments. One runs before every shell command and holds the risky ones. A second does the same for the commands written into a skill or slash command (the lines that start with `` ! ``), which Claude Code runs without the first; it needs Claude Code 2.1.332 or later. The last runs when a permission prompt has waited about six seconds and writes it down, so Review can list it. Lunete never writes that file from the page. You do it with three commands:

```bash
python3 -m lunete gate install    # show the change, ask, back up the file, then write the hooks
python3 -m lunete gate remove     # take out Lunete's hooks, and only those
python3 -m lunete gate status     # is it in, does Lunete answer, is the key there
```

- **`gate install`** prints the exact change to the settings file first and asks `Write this change? [y/N]` (or add `--yes` to answer yes up front; [some changes](#after-updating-lunete) still need a typed `y`). On yes it saves a copy next to the file (`settings.json.lunete-backup-<date>-<time>`), then writes the hooks. If the file already has Lunete's hook from an earlier version, it widens a matcher that is only `Bash` to every shell tool, adds what else is missing, and shows that change. **After updating Lunete, run `gate install` once** (with the same `--settings` and `--home`, if you gave them): until then Claude Code's PowerShell tool, Devin CLI's shell and the commands in skills may not be held, and `gate status` and Settings say so. It also replaces a hook installed by 0.8.4 or earlier, which a file in your project such as `types.py` can stop. It writes the hook for skills only when the `claude` on your `PATH` says it is 2.1.332 or later, because an older one would warn at every start; if you use another Claude Code (the one inside an editor extension, say), check its version too. To only look, add `--dry-run`: it shows the change and writes nothing. Claude Code reads its hooks when a session starts, so a session already running may need a restart.
- **`gate remove`** takes out only Lunete's entries. If nothing else in the file changed since `gate install`, the file comes back exactly as it was, byte for byte. If you changed it since, Lunete removes its entries and keeps every value as you left it, but the layout of the file (line breaks, spaces, how a number or a letter is written) may change. `--dry-run` shows the change first. The copies named `settings.json.lunete-backup-…` stay beside the file. They can hold keys you keep in your settings, so delete them once all is well.
- **`gate status`** says whether the hooks are in the file and can start, whether Lunete answers right now, and whether the key is there. Its **Commands:** line says whether commands are held in the folder you run it in, held, NOT held or can't tell, with the reason, the file and what to change: a project's or your organization's settings can switch the hook off (`disableAllHooks`, `allowManagedHooksOnly`, `strictPluginOnlyCustomization`). Settings shows the same for the watched folder. It reads settings files and changes none for this; what it can't see (another session's flags, policies sent from a server) it names.

**Before you uninstall Lunete, run `gate remove`.** Otherwise the hooks stay in the file and point to a program that is gone: they hold nothing, and Claude Code goes on as if approvals were off. The hook for skills is written the other way round: when it can't start, Claude Code should refuse the commands in skills. If that happened, `gate status` from another Lunete says **Hook: broken**, names what is gone and gives the one command that repairs it, and so does Settings. That command is `gate install`, which puts a working hook in the old one's place after showing you the change. If the program is only on a drive that isn't connected, connect it instead. A hook you edited to start through a variable or a script of your own can't be judged, so it is never called broken.

All three take `--settings FILE` if your Claude Code settings are somewhere else (by default `settings.json` in `$CLAUDE_CONFIG_DIR`, or `~/.claude`). Settings → Watching → Approvals in the page shows the same state and the same three commands, to copy.

## What gets held

Only commands at the **danger** level, and only commands run by a shell tool: Claude Code's Bash, PowerShell and Monitor, the `` ! `` lines of a skill or slash command, and the ones listed under [Other programs](#other-programs). These 29 kinds:

| The command | In plain words |
|---|---|
| `rm` with its recursive and force flags (`rm -rf`, `rm -fr`, `rm --recursive --force`…) | Deletes files and folders for good. There's no recycle bin. |
| `Remove-Item … -Recurse` (PowerShell) | Deletes a folder and everything in it. |
| `rd /s` or `rmdir /s` (Windows) | Deletes a folder and everything in it. |
| `sudo` | Runs as administrator: it can change anything on the computer. Only approve it if you know why it's needed. |
| `curl`, `wget`, `iwr` or `Invoke-WebRequest` piped into a shell (`sh`, `bash`, `zsh`, `dash`, `ksh`, `fish`, also by path like `/bin/sh` or through `env` or `sudo`) or `iex`, or run by one as `bash <(curl …)`, `source <(curl …)` or `sh -c "$(curl …)"` | Downloads a script and runs it straight away, unseen. |
| `git push --force` (or `-f`, a flag group with `f` like `-fu`, or a `+` on the branch: `+main`) | Overwrites history on GitHub. Other people's work can be lost. |
| `git reset --hard` (anywhere after `reset`: `git reset HEAD~1 --hard`) | Throws away every unsaved change. |
| `git clean -f` (or `-fd`, `-d -f`, `--force`) | Deletes files Git isn't tracking, which may include your work. |
| `chmod` with a mode that lets every user write: `777`, `0777`, `666`, `a+w`, `a+rwx`, `o+w`… | Lets every user on the computer change these files. |
| `--privileged` (a container) | Gives a container full control of your computer. |
| A database client (`psql`, `mysql`, `mariadb`, `sqlite3`, `mongosh`, `cqlsh`, `sqlcmd`, `clickhouse-client`) with `DROP TABLE`, `DROP DATABASE`, `DROP SCHEMA`, `DROP KEYSPACE`, `DROP VIEW` or `DROP MATERIALIZED VIEW`, `TRUNCATE`, `DELETE FROM`, `UPDATE … SET`, or MongoDB's `drop`, `dropDatabase`, `dropCollection`, `deleteMany` or `remove` | Deletes or rewrites data in a database. Lunete can't tell a test database from the real one. |
| `dropdb`, `mysqladmin drop`, `redis-cli flushall` or `flushdb` | Deletes or rewrites data in a database. Lunete can't tell a test database from the real one. |
| `artisan migrate:fresh`, `migrate:reset`, `db:wipe` (Laravel) | Deletes or rewrites data in a database. Lunete can't tell a test database from the real one. |
| `rails` or `rake` `db:drop`, `db:reset`, `db:purge` | Deletes or rewrites data in a database. Lunete can't tell a test database from the real one. |
| `manage.py flush`, `reset_db` (Django) | Deletes or rewrites data in a database. Lunete can't tell a test database from the real one. |
| `prisma migrate reset`, `prisma db push --force-reset` or `--accept-data-loss`, `drizzle-kit push --force`, `db:drop` or `schema:drop` (Sequelize, TypeORM), `supabase db reset`, `flyway clean`, `liquibase drop-all`, `alembic downgrade base` | Deletes or rewrites data in a database. Lunete can't tell a test database from the real one. |
| `terraform`, `tofu`, `terragrunt`: `destroy`, `apply -auto-approve` or `-destroy`, `state rm`, `workspace delete` | Destroys or changes real infrastructure without asking again. |
| `pulumi destroy` or `stack rm`, `cdk destroy`, `vagrant destroy`, `serverless remove`, `nomad job stop -purge`, Ansible `state=absent` | Destroys or changes real infrastructure without asking again. |
| `aws`: `s3 rm`, `s3 rb`, `s3 sync --delete`, `delete…` and `terminate…` actions | Deletes or destroys something outside this computer, such as a server, a bucket or a project. |
| `gcloud`, `gsutil`, `az`, `fly`, `doctl`, `vercel`, `railway`, `wrangler`, `firebase`, `supabase`: `delete`, `destroy`, `remove`, `rm`, `rb`, `purge` | Deletes or destroys something outside this computer, such as a server, a bucket or a project. |
| `heroku` `reset`, `destroy`, `delete`; `firebase …:disable`; `gh` `repo`, `release`, `secret` … `delete` | Deletes or destroys something outside this computer, such as a server, a bucket or a project. |
| `kubectl delete` (not a single pod) and `kubectl drain` | Deletes or destroys something outside this computer, such as a server, a bucket or a project. |
| `helm uninstall` or `delete` | Deletes or destroys something outside this computer, such as a server, a bucket or a project. |
| `curl`, `wget` or `gh api` with the `DELETE` method | Deletes or destroys something outside this computer, such as a server, a bucket or a project. |
| A GraphQL mutation that deletes or destroys, sent with `curl` or `gh api` | Deletes or destroys something outside this computer, such as a server, a bucket or a project. |
| `docker compose down -v`, `docker volume rm` or `prune`, `docker system prune --volumes` | Deletes Docker volumes: the data in them, such as a database, is gone. |
| `git restore` (not `--staged` alone) | Throws away work that isn't committed. Git can't bring it back. |
| `git checkout -- <path>`, `git checkout .`, `git checkout -f` | Throws away work that isn't committed. Git can't bring it back. |
| `git switch -f` or `--discard-changes`, `git stash drop` or `clear`, `git worktree remove --force` | Throws away work that isn't committed. Git can't bring it back. |

**Not held, by choice or not yet:** a push to `main` or `master`, deleting a remote branch (`git push --delete`) or mirroring over it (`--mirror`, `--prune`), `git branch -D`, `rails db:schema:load`, `kubectl delete pod`, other `DROP`s (`DROP INDEX`, `DROP USER`, `ALTER TABLE … DROP COLUMN`), MongoDB's `deleteOne`, `findOneAndDelete` and `bulkWrite`, deletes written inside a command (`python -c` with `rmtree`, `find -delete`, `rsync --delete`), and anything a script does: Lunete does not read the script a command runs.

The check reads a command as written and again the way the shell reads it (quotes, backslashes and line continuations taken out, and the options git takes before its subcommand, like `git -C dir`, `git --git-dir dir` or `git -P`), so `r''m -rf x` is held too. A value that comes from a command, `$(…)` or backticks, counts as one word. Known gaps: a value of such an option isn't read in full when it holds a `$(…)` with a bracket in quotes or more than five deep, an unquoted `${…}` with a space inside, an escaped quote mark together with a space, two spaces in a row after a backslash, or an escaped space right before `add`, `clean`, `push`, `reset` or a hyphen. The command is then not held. Other spellings that are not held: a download run as `. <(curl …)`, `bash < <(curl …)`, `eval "$(curl …)"` or `iex (iwr …)`, or piped through another program or word first (`curl … | gunzip | sh`, `curl … | nohup bash`); a `;` or `&` before the flag of a git command, in quotes or as in `git push 2>&1 --force`; `git.exe`; shortened PowerShell switches (`Remove-Item -r`); and flags in braces (`rm -{r,f}`). Nor are these: a git alias that hides the risky part (`git -c alias.p='push --force' p`, or one saved with `git config` first), `git push --mirror`, and a forced push set with `git -c remote.origin.push=+main`; long flags cut short (`git reset --har`, `git clean --forc`, `rm --recurs --forc`); `rm` written with a code or with `${IFS}` for its spaces (`$'\x72m' -rf x`, `rm${IFS}-rf${IFS}x`); a download with a `|` in its address (`curl 'https://x.test/?a=1|2' | sh`), one piped into a shell in brackets (`curl … | (bash)`, `curl … | { bash; }`), after a redirection (`| >log sh`), after `env` with an option that takes a value (`| env -u X sh`) or after a setting such as `A+=1` or `A=x\|y`; and a download saved to a file first and run later (`curl -o f …; sh f`). The page's risk marks (in Review and the Command decoder) read a command the same way. A command longer than 20,000 characters is held without being read, with the reason "Too long for Lunete to check": checking it would take too long, and a hook that runs out of time lets the command through. A call too big for Lunete to take (over 64 KB) gets no card, risky or not: what happens then is under [When nobody can answer](#when-nobody-can-answer).

A card too long to show has the command's beginning and end, with how many characters are left out between them. Some commands are made so that the check of their masks would take minutes. Lunete doesn't wait for that: every secret stays masked, and when a mask may hide something the command runs, the card says how many characters are hidden and the command can only be denied there.

Every other command runs as before, with no wait and no network. **Caution** commands (printing a `.env` file, `git add .`, installing a package, typing a key into a command) are not held: they run, and show in [Review](guide.md#review) afterwards, as they did before approvals.

## What you see and do

When a held command is asked about, **Review** shows it at the top, under **Waiting on you**:

- the command, with secrets masked, and what it means in plain words. When text in the command was hidden, a line under it says so. A mask covers one word of the command and none of the commands after it. It takes no line end. Of a pasted private key, runs of 40 or more key characters are masked, counted from the first letter or digit, and no shorter line is hidden for being in the key, whatever program is named, because a short line could be a command that runs. So a key's short last line shows. A full line of a key can show too, if it has a `/` in it: when the key's BEGIN or END line is missing and other words stand before the line, as with one `echo` per line, and when masking it would hide what the command is held for. A path of 40 or more characters among a key's lines is masked too, because it looks like one of them. Elsewhere a long path is shown, except a name in it of 40 or more characters; a bare key with a `/` in it can look like a path, and then it shows too. The Log masks both. A character you can't see (one that turns the text around, for example) shows as its code, such as ⟨U+202E⟩;
- the project it is for, and the rule that held it;
- for a forced delete, **what it would delete**: the names, how many items and how big, measured without running anything. When that can't be told from the command (a variable, a script it loads, a `cd` that may not have run), the card says so and names nothing;
- **Allow** and **Deny** buttons, and a box for an optional reason on Deny that Claude reads.

Press **A** to allow or **D** to deny the card that has your focus, unless you switched the single-key shortcuts off in Settings → Appearance. **Deny** tells Claude you refused, with your reason if you wrote one.

The cards hold still for your mouse. While the pointer is on them, a card that ends (its wait ran out, or it was answered on another screen) leaves a blank, *This one is no longer waiting*, and new cards join at the bottom; the list closes up when the pointer leaves. The buttons of a card that has just come or moved stay off for 0.7 seconds. So a late click or a double click on a resting mouse doesn't answer the next command. With the pointer elsewhere, or on a touch screen, cards move up as before and only the 0.7 seconds protect you.

**Allow** means *Lunete won't stop it*. Claude Code's own checks still apply, so it may still be refused (for example its guard against deleting the folder you're working in).

If you set up an authenticator-app code ([Pairing and sync](pairing-and-sync.md)), **Allow** asks for a fresh code; **Deny** never does. A browser that isn't paired gets no waiting cards and no buttons, though it can still see commands in Activity: pair it first.

The session is paused until you answer. Claude Code runs a session's hooks one after another, so a second risky command reaches Lunete only after the first is answered (the card says "Next in this session, waiting behind the one above" once it does), and the harmless commands after it wait too.

**Each wait is announced once**, by the project's name (and the worktree's, when it is one): a line at the bottom of the page unless Review is open, and your computer's notification and a short sound if you switched those on in Settings → Watching. Click the notification to open the card; it goes away once the command is answered. It names the project and why the command is held, never the command itself. Several commands that start to wait together get one notification with their count, which goes away once all of them are answered. After that nothing counts down, repeats or puts a number on the tab. The alert comes from the page, so a Lunete page must be open.

**Other waits are announced once as well**, from a paired Lunete page on any tab: a question after a minute, a stopped session after two, a permission prompt as soon as the list has it. The line and the notification give the session's name and the reason, never the question or what Claude Code wrote, and both go when the list shows the wait has ended. A wait answered sooner is never announced, nor is a subagent's stop. With *Stalled agents* switched off, only questions are.

Sessions that wait for you somewhere else are listed below the cards, one row each, and the heading counts every waiting session (**3 sessions wait for you**). Lunete can't answer or restart those: answer it where the session runs, in VS Code or a terminal.

A row is headed by the session's name: the one you gave it (`claude -n`, `/rename`), else the title Claude Code wrote for it, else its short id. It names the project only when that isn't the folder you watch. **Copy the command to reopen it** copies `claude --resume` with the session's id, for when you closed its window; it works from any folder. If the session is still open somewhere, go there instead: with two windows on one session, messages can go missing. The name is masked like a command, and neither the name nor the command is shared with your team.

Three kinds of row:

- A **question** Claude asked in a session and is waiting on: the row shows the question.
- **Waiting on a permission answer**: Claude Code asked for permission (to run a tool, or a sandboxed command's network request) and the prompt has waited about six seconds; a prompt you answer sooner never shows. Claude Code tells nobody when a prompt is answered, so a session leaves the list when its transcript shows the next prompt, tool result or turn, and a long command you allowed stays listed until it finishes. Each prompt also raises one *Stalled agents* alert. This needs the hook for permission prompts (`gate install` adds it).
- **Stopped:** Claude Code stopped the session on its own (a usage limit, the API out of reach, another API error it gave up on) and nobody has moved on since; the row gives the reset time Claude Code gives for a limit, and **What Claude Code wrote** opens its own words. It does nothing until you send a message in it, so once the limit resets or the connection is back, continue it there. A session leaves the list when its transcript shows a new prompt or turn, and a session untouched for a day was left, not waiting. Subagents aren't listed; their stop shows as a *Stalled agents* alert.

**After an Allow**, the line under the cards says how the command ended, within a few seconds of its end:

| The line says | What happened |
|---|---|
| It ran, and Claude Code reported no error | It finished. A command that hides its own failure (`… \| tail`, `… ; true`) looks the same. |
| It ran and failed, with the exit code and the last line it printed | It started and ended with an error. |
| It didn't run | Claude Code's own checks, or you in its terminal prompt, refused it after your Allow, or Claude Code skipped the call. |
| It was stopped | Somebody interrupted it. |
| It went on in the background | Lunete doesn't see how it ends. |
| How it ended isn't known | Claude Code gave an error that doesn't say whether the command ran (another hook's refusal, for example). |

If the session is closed or its computer goes down before the command ends, no result is ever written: the line keeps saying only that you allowed it, and Lunete stops looking after a day.

If the session then asks for **the same command again** after it failed, the new card says that you allowed it before and how it failed, so you can tell a retry from a first try.

## When nobody can answer

If Lunete isn't running, has no page open, doesn't accept the hook's key, doesn't answer in time, or hits an error, the hook never lets the command through. That holds only for a hook that runs: a hook that can't start (its Lunete or its Python is gone, for example) or that crashes while starting lets the command through, because Claude Code carries on after a failed hook. Two exceptions block instead: the hook for commands in skills, and, on Windows without Git Bash, any hook that can't start. What happens to a held command depends on the mode Claude Code is in:

| Claude Code's mode | What happens to the held command |
|---|---|
| `default`, `acceptEdits`, `plan` | Claude Code asks you in its own terminal prompt, with Lunete's reason in it. Where nobody can be asked (a headless `claude -p`), it is refused. |
| `auto`, `bypassPermissions`, `dontAsk`, and any mode Lunete doesn't recognise | Refused, with "nobody could approve this; start Lunete or run it yourself". With no page open the reason says which address to open, and to run the command again. |

`auto` is refused on purpose: in that mode Claude Code's own classifier would answer a question meant for you, and it was measured letting `rm -rf` through.

For a command written into a skill or slash command there is no terminal prompt: in every mode it is not run, and the skill loads without its output.

**With no Lunete page open the command doesn't wait**, because nobody would see it. A page on your phone or on another computer counts as open while it is connected, and so does one that isn't paired yet. A page that is only reloading, or a Lunete that has just started, gets 15 seconds to come back. Once a page has been open during the wait, the command keeps its whole wait, also if you then close the page or your phone locks. A phone that dropped off the network can count as open for some minutes more, and then the command waits as usual.

## The wait

A held command waits **5 minutes** by default. Change it in Settings → Watching → Approvals (from 10 seconds to 30 minutes), or `approvals.wait_seconds` in `~/.lunete/settings.json`. When it runs out, the table above applies.

The hook's own time limit is written into Claude Code's settings when you install it, so a **longer** wait only takes effect after:

```bash
python3 -m lunete gate remove
python3 -m lunete gate install
```

`gate status` and Settings both warn when the wait is longer than the installed hook allows. A shorter wait works without reinstalling.

## After updating Lunete

Run `python3 -m lunete gate install` once, with the same `--settings` and `--home` as before. It shows the change and asks, and it renews an older hook in one write, so there is no moment without a hook. A session already running may need a restart.

`--yes` writes nothing in three cases: the new hook would ask another data folder than the old one (or than the approvals hook beside it); Lunete can't tell which folder the old hook asks (`--home=FOLDER`, a relative folder, two `--home`, a `$` or a backtick); or something you added to the hook's command would be lost (a redirect, a second command, a wrapper). It shows the change and says how to go on; to write it, run without `--yes` and answer `y`. A time limit you set by hand is replaced, and `gate install` says so.

`Repaired.` means that Lunete found no older hook of its own left in that file. If one is left, for example a second entry you copied or one inside another shell command (`sh -c '…'`) or a script of yours, `gate install` prints it, says `not repaired` and asks you to take it out. It can't find a script named by a relative path or a variable, and it looks only at that one settings file.

Until you do this, a hook installed by 0.8.4 or earlier still brings its card for Bash commands, but a file in your project such as `types.py` can stop it: then there is no card, and the command runs.

In Review, the alert **A request with a wrong approval key was refused** means that something on this computer asked Lunete without the right signature.

## Going back to an older version

To go back to 0.8.4 or earlier, take the hooks out with the version you have now, before you change it:

```bash
python3 -m lunete gate remove
python3 -m pip install lunete==0.8.4
```

Then restart Lunete, and run `python3 -m lunete gate install` again if you want approvals. The order matters: 0.8.4 doesn't know the hook for commands in skills, so its own `gate remove` leaves that one in the file although it says that it removed Lunete's hooks. If you gave `--settings` when you installed the hooks, give it here too.

## The Log

Every outcome is a row in the **Log**, with who decided: **You** for an Allow or Deny, **no answer** when nobody did, **not known** when no answer was saved. A row has the command (masked), the rule that held it and, for a Deny, your reason. The outcomes are *Allowed*, *Denied*, *went unanswered*, *came while no page was open*, *was withdrawn* (the hook stopped waiting) and *no answer was saved* (Lunete stopped before an answer, or couldn't write the Log; that row appears at Lunete's next start, and can't say whether you answered or whether the command ran). A row also says it was asked by Claude Code, with the AI mark. For an Allow it also says how the command ended (**After your Allow**), once that is known. If the Log can't be saved (a full disk, say), your answers still count and Review shows the alert **The Log can't save what you allow or deny**. Only a paired browser sees these rows.

## Another tool that holds the same commands

If another plugin or hook on your computer also holds risky Bash commands, Claude Code runs both and **both will ask for the same command**, at the same time. Use one. `gate install` tells you when another hook already runs before Bash commands in Claude Code's settings. If you list a plugin's name in `approvals.other_gates` in `~/.lunete/settings.json` (for example `"approvals": {"other_gates": ["my-guard"]}`, the part before `@`), `gate install`, `gate status` and Settings tell you whenever that plugin is switched on, print its name and the command that turns it off (`claude plugin disable <name>`), and say to pick one: turn that tool off, or take Lunete's hook out with `gate remove`. The list is empty until you fill it, so Lunete knows no other tool by itself. Lunete only reads these files and never changes the other tool.

## Other programs

Grok Build (formerly Cursor) and Devin CLI load hooks from Claude Code's settings file by default, so installing Lunete's hook for Claude Code puts it in front of them too. **What this table says about them comes from their documentation and source, read on 25 December 2026. Lunete has not been run in either.**

| Program | Shell tools held | If the hook crashes or is killed |
|---|---|---|
| Claude Code | `Bash`, `PowerShell`, `Monitor` | the command runs |
| [Grok Build, terminal](https://docs.grok.com/build/features/hooks) | `run_terminal_command`, `run_terminal_cmd`, `bash`, `monitor` | the command runs |
| [Grok Build, Agents Window](https://docs.grok.com/build/agents-window/reference/third-party-hooks) | `Shell` | the command runs |
| [Devin CLI](https://docs.devin.ai/cli/extensibility/hooks/overview) | `exec` | the command runs |
| Codex CLI, Copilot CLI and every other program | **nothing** | |

Grok Build and Devin CLI can't be relied on to ask you in the terminal, so where Claude Code would ask (nobody answers in Lunete), they are refused instead. Grok Build's third-party import setting and Devin's `read_config_from` setting can switch the loading off; then nothing is held there.

**Check it in one minute**, in each program you use, with Lunete running and its page open. Ask the program to run this exact command, which deletes nothing because the folder does not exist:

```bash
rm -rf lunete-hold-check-no-such-folder
```

In a PowerShell tool, use `Remove-Item lunete-hold-check-no-such-folder -Recurse`. A card must appear in Lunete. Press **Deny**: the program must report that the command was refused. If there is no card, or the command runs anyway, Lunete is not holding commands there.

## Known limits

Lunete reads the command an agent hands to a shell tool, not what that command goes on to do: a script, a Makefile, an `npm` or git hook, or anything the program runs by itself can delete files without a card, and so can the agent's file editor. It is a safety net for ordinary mistakes, not a sandbox.

- **Shell tools only.** Claude Code's Edit and Write tools are not held. Text typed into a shell that is already open (Devin's `write_to_process`) isn't checked either.
- **Not every program.** See [Other programs](#other-programs).
- **Windows.** Not tried on a real Windows computer. Do not rely on approvals there yet: if the hook command fails to start, the command runs.
- **PowerShell is read by the same rules as Bash.** `Remove-Item … -Recurse` is held, but the same delete written as `del`, `rd`, `rmdir`, `ri` or `erase` with `-Recurse`, with a shortened `-r` or `-Rec`, piped into `Remove-Item`, or split over lines with a backtick is not. Most other PowerShell commands that do harm are not held either.
- **A shell from an MCP server** is known only by its name. If the name contains shell, bash, terminal, exec or command and the call has a `command` (or `cmd`), as text or as a list, it goes through the same rules. If Lunete can't read which command it runs, it isn't held, and Claude Code shows one line saying so. The same goes for a part of the call: a `cmd` beside a different `command`, a `command` that is neither text nor a list beside a `cmd`, `args` that isn't a list of text, or a `script`, is not checked. If the command is held for the rest, the card says which part Lunete can't read; if it isn't held, that one line says so. Other fields are not looked at, and nothing says so. A shell with another name is not seen at all.
- **No teammate can answer for you.** The [team view](pairing-and-sync.md#team-view) doesn't show held commands, and only a browser paired with your own Lunete can allow or deny them.
- **One computer.** The hook finds the Lunete on the same computer, on `127.0.0.1`. Nothing is sent to your phone; a page you have open there shows the wait like any other.
- **A command that only mentions a risky one is held too.** The rules read the text of the command, not what it would do: `grep -rn "git reset --hard" docs/` is held, because the words are in it. Deny it, or run it yourself.
- **Dangerous in other ways, not held:** the 29 kinds above are a safety net, not a guarantee. A command that does the same harm in another way is not held.
- **A long question line.** The waiting list shows what Claude asked and waits on. A waiting question that is followed in its session's transcript by a single line longer than 1 MiB is not listed.

- **How it ended comes from the transcript.** Lunete reads it in the session's own file under `~/.claude/projects`, so it needs no second hook. A command with no result there after 24 hours stays without one, and so does one you allowed more than a day before updating to the first version that looks for it. "The same command again" is remembered until Lunete restarts. A command written into a skill has no tool call in the transcript, so its line never says how it ended.

## Privacy

- The hook sends the command only to the Lunete on this computer (`127.0.0.1`); nothing leaves the computer. Lunete masks the secrets it recognizes before showing or saving it; a password right after `-p`, `-a` or `-u` can stay readable.
- The hook and Lunete share a key in `~/.lunete/gate-token`, readable only by you. The key itself is never sent: the hook signs each request with it and Lunete signs each answer, and an answer without the right signature is not believed.
- Lunete keeps the masked commands and their outcomes in `~/.lunete/gate.jsonl`, with the session's id, its folder, Claude Code's mode and the reason you type at Deny. For a command you allowed that failed, that includes its exit code and the last line it printed, masked and cut to 200 characters. What a command printed when it worked is not kept.
