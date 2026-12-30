# Changelog

## 0.8.5 (2026-12-27)

Patch: fixes security and privacy faults in Approvals, Git history, masking, sign-in and sync, adds more held commands and tools, and Lunete gets its own window for Linux.

**Security**

- Approvals: PowerShell, Monitor, the shells of Grok Build and Devin CLI, shells from MCP servers known by their name, and the `!` lines of skills and slash commands are held too. Only Claude Code's Bash tool was. Of a call to an MCP server Lunete reads `command` or `cmd`, as text or a list of text, and `args` as a list of text. A `cmd` beside a different `command`, another shape of `command` beside a `cmd`, another shape of `args`, or a `script` is not checked: the card says so, or one line in Claude Code when the command isn't held. Grok Build and Devin CLI are untried, and the hook for skills needs Claude Code 2.1.332 or later. Run `gate install` once after updating.
- Approvals on Windows: the hook's command was written so that Git Bash and PowerShell, which Claude Code uses there, likely couldn't start it, and commands may not have been held. `gate install` writes a form meant for both to start. Not tried on a real Windows computer.
- Approvals: a project's own files can't take the place of the hook's Python. A `types.py` in the project, or a `types.py` or `lunete/` folder on a `PYTHONPATH` that named it, could stop the hook, and the command then ran. Run `gate install` once after updating: until then a hook installed earlier keeps the fault. That one run shows the change and replaces the hook. `gate install --yes` writes nothing when the new hook would ask another data folder, when Lunete can't tell which one the old hook asks, or when something you added to its command would be lost. `Repaired.` is printed only when Lunete finds no older hook of its own left in the file, also not inside another shell command or a script that the command names by its full path. `gate status` in a project, and Lunete's start for the project it watches and those `gate install` wrote to, name an old hook in the project's own settings file.
- Approvals: a long command could make the check so slow that the hook timed out and the command ran unasked. The check now stops after 20 seconds and the command is asked about or refused (on Windows the check has no such limit).
- Approvals: `gate status` and Settings have a line that says whether commands are held in this folder, and why not: a project's or your organization's settings can switch hooks off. In a project it checks no settings file that is over 1 MB, has more than 500 hook entries or isn't a regular file (a pipe or a device, also through a link), and says so. Lunete's start doesn't wait for this check: the note about an old hook can come after the page opens.
- Terminal: a shell ends with the session it was opened under, on Log out, on `pair --rotate` and when the session runs out. It kept running. A program that ignores the hang-up signal, or was started with `nohup`, `setsid`, `tmux` or `disown`, can still outlive it.
- Settings: the alert switches (except notification and sound), the session length, the in-page terminal, the approval wait and the list of other approval tools stay on each computer, and with two-factor on, changing them asks for a fresh code. A copy from another computer could change them.
- Sync: whether Claude Code and Codex are watched is each computer's own choice. Sync no longer sends it or takes it from a copy, also not from one that an older Lunete wrote. A shared copy could switch watching off on another computer.
- On Linux, another user of the computer can no longer pair with a code read from the list of running programs. A proxy or forwarder in front of Lunete is seen as whoever runs it. Lunete run as root, and WSL2's mirrored network, pair with a password.
- Approvals, Review and Activity: the lines of a pasted private key are masked, also when the key is indented, quoted, numbered or cut off at its start or end. In a command, only runs of 40 or more key characters (letters, digits, `+`, `/`, `-` and `_`, counted from the first letter or digit) are masked, as in 0.8.4, and no mask takes a line end. So a key's short last line shows there, because it can't be told from a short command that runs. The approval card can also hide or show too much: a path of 40 or more characters is masked like a line of the key when it stands between the BEGIN and END line, or starts a line where one of the two is missing. When one of those two lines is missing, a key line with a `/` in it shows if other words stand before it, as with one `echo` per line. And lines with a `/` show when masking them would hide what the command is held for, or when the key has no BEGIN and END line at all, as in a PuTTY `.ppk` file. In other text a short last line is masked too, but can still show: one of small letters only, and any short one when the END line is cut off and either more text follows or the BEGIN line is cut off too, or when each line starts with a file name, as `grep -r` writes it.
- Approvals: `gate status` and Settings say when the hook can't start because its Lunete or its Python is gone (after `pip uninstall`, for example), that it holds nothing until then, and which command repairs it. `gate install` puts a working hook in its place. Both used to say it was installed while no command was held.
- Approvals: `gate status` and Settings also call the hook broken when Claude Code never runs it: its matcher was changed so that it leaves out Bash, the file has `"disableAllHooks": true`, or a hook written by hand can't start because its program is gone, or because Lunete's own Python can't find Lunete. `gate install` repairs the first and the last. A hand-written hook that runs another Python without Lunete still reads as installed. The repair command names your data folder when you chose one, and `gate install --home` takes it.
- Approvals: the backup that `gate install` makes of Claude Code's settings has the same permissions as the settings file. Other accounts on the computer could read it, also when they could not read the file itself, and its `env` can hold keys. A backup made earlier keeps its permissions: `chmod 600 ~/.claude/settings.json.lunete-backup-*` closes it.
- Approvals, Review and Activity: a mask no longer hides other commands. In `grep 'API_KEY=' .env && other-command && echo 'done'` or `TOKEN=x;other-command`, what followed the name was shown as *•••*, so you could allow a command you had not seen. A mask now ends with the shell word it starts in, also inside `bash -c '…'`, `eval`, `ssh host '…'`, a pipe into a shell and a here-document. Alerts in Review about a changed file or a `sudo` command are masked the same way. The rules always read the whole command. What a command is held for stays readable, also as the value of a name such as `apiKeyHelper`: only a secret inside it is masked. In a few rare spellings a mask can still cover a command that no rule holds.
- Secrets that stayed readable are masked: in a list (`"api_key": ["…"]`), in an object (`"secret": {"value": "…"}`), in a pair (`("password", "…")`), and a password with a `/` in a web address.
- Names that only say something about a secret (`token_limit`, `token_url`, `password_file`) keep their value readable, and in `http://host:80?to=me@example.org` the host is no longer taken for a password.
- Approvals: the card shows a long path in full. A path of 40 or more letters, digits, hyphens and slashes was shown as *•••*, also when it was the folder a command would delete. A single name that long is still masked, and so is the path in Activity, Review and the Log. A bare key with a `/` in it can look like a path and then shows on the card.
- Approvals, Review, Activity and the Log: characters you can't see in a command show as their code, such as ⟨U+202E⟩, and the card says so. So do those in the project's or the worktree's name, on the card and in the alert. One of them could make a command that deletes `gpj.sotohp` read `photos.jpg`.
- Approvals: more spellings of commands that were already risky are held. Options before git's subcommand no longer hide it: a value after a space (`git --git-dir dir reset --hard`, and the same for `--work-tree`, `--namespace`, `--config-env`, `--attr-source` and `--shallow-file`), `-p`, `-P`, `--no-optional-locks`, `--no-lazy-fetch`, `--no-advice` and the options for pathspecs. Neither does a value with an escaped or partly quoted space (`git -C my\ dir push --force`), or one that comes from a command (`git -C $(dirname "$f") push --force`); the docs name the spellings that are still missed. A download piped into a shell with `|&` is held as with `|`. The page's risk marks follow.
- Masking hides more passwords in what Lunete shows and saves: `redis://:password@host`, a password with an `@` in a URL, and quoted names as in JSON or Python (`"password": "…"`, also token, secret and API key, with escaped quotes inside). A long line written to slow the masking down now slows it far less.
- Git history: a repository you got from someone else, with its `.git` folder, could make Lunete start a program or connect to another computer when a new commit appeared. Lunete's Git commands no longer start programs the repository names or fetch from a remote. In a partial clone, a commit whose old contents aren't on this computer reads `+0 −0` for its lines, though lines did change, and a file it renamed and edited counts as two. In a clone made without old folders (`--filter=tree:0`) it can read `0 files` too.
- A late click or a double click is much less likely to answer a command you didn't mean. When a card in Review ended by itself, or right after you answered it, the next one moved up and its Allow was under your pointer, so a late click or a double click allowed a command you hadn't read. Now nothing moves while the pointer is on the cards, and the buttons of a card that has just come or moved stay off for 0.7 seconds. With the pointer elsewhere, or on a touch screen, a card can still move up; its buttons are off for 0.7 seconds, not longer.
- System log alerts (Linux): a `sudo`, SSH or login entry raises its alert when its command holds a byte that isn't text or a Unicode line break, and when it is too long for `journalctl` to hand over (the alert then says how to read it). These raised none. Nor did any later entry, until Lunete's next start, when the log held no such entry as Lunete started or the newest one spoke of missing permissions.
- A paired browser can no longer replace the authenticator app without switching two-factor off first, which takes a code.
- A damaged or unreadable `totp.json` no longer switches two-factor off. It stays on and no code matches; `lunete 2fa off` removes it.
- With a damaged `totp.json`, only wrong passwords led to the one-minute lock, so the page told a right password from a wrong one. Now both lock after five tries.
- A `totp.json` whose secret is empty, or zeros only, counts as damaged. `lunete 2fa status` called it "ON (authenticator app)", and Lunete accepted its codes, which anyone can compute; pairing still took the password.
- `lunete sso unlink` now applies to the running Lunete at once, and a sign-in confirmed before the unlink doesn't pair.
- `lunete pair --rotate` also cancels pairing links that haven't been used yet.
- Sessions, fresh second-factor codes and pairing codes no longer last longer by the time the clock was set back. After a restart of Lunete, an idle session's time can start again.
- A GitHub token with a line break in it is refused without being repeated in the error.

**Added**

- Approvals hold 19 more kinds of commands: ones that drop or rewrite data in a database, destroy infrastructure or things in a cloud, delete Docker volumes, or throw away uncommitted work with `git restore`, `checkout`, `switch -f`, `stash drop` or `worktree remove --force`. The docs list each, and what is still not held.
- Lunete in its own window, for Linux: `app/` builds a `.deb` with the window, a Python of its own and Lunete. It shows the Lunete that is running, or starts one and stops it when the window closes. The packaged Python reads code from its own folders only, so a `lunete` installed with `pip install --user` can't take its place. Not part of the PyPI package; build it as [app/README.md](app/README.md) says. To change the project, use Settings → This computer → **Pick another folder**, or type `lunete-app <folder>`.
- `lunete watch --until-stdin-closes`: Lunete stops when the program that started it is gone.
- Approvals: after you press Allow, Review and the Log say how the command ended: it ran, it failed (with the exit code and the last line it printed, masked), it was refused after all, it was stopped, or it went on in the background. When the session asks for the same command again after a failure, the card says so. Lunete reads this in the session's own transcript, so there is nothing to reinstall. Before, Allow was the last thing you heard.
- Settings → Appearance can switch the single-key shortcuts off: the number keys, `?` and `/`, and also A and D, which allow or deny the approval card that has the focus. The buttons then stop showing the two letters.
- Approvals: when text in a command was hidden because it looks like a password or a key, a line under it on the card now says what the ••• stands for.

**Changed**

- Approvals: with no Lunete page open, a risky command no longer waits out the full five minutes. It is refused at once, or asked about in the terminal where Claude Code can ask, and the reason gives the address to open before running it again. A page on a phone counts, and one that is only reloading gets 15 seconds.
- Approvals: a command that starts to wait is announced once, with the project's name and the worktree's (several that start together are announced as a count): a line on the page, and your computer's notification and the sound if they are switched on. A click opens its card, and the notification goes away once every command it stands for is answered. Before, a waiting command said nothing outside Review.
- A tab comes in from the side it is on, and the light under the open tab glides over to it. Dialogs, Settings and the Help menu open out of the button you pressed. Clicks count from the first moment, and Settings > Appearance > Animations or your computer's reduced-motion setting switches all of it off.
- Nodes: a circle springs open into its card, and the card's words are laid out from the start instead of wrapping anew on the way. Pointing at a node, or reaching it with the keyboard, keeps the lines it has and fades the others.
- Dashboard: the last-hour lines draw themselves in when you open the tab, once. A row whose state changed springs its mark, and nothing else moves when a new reading comes. The row you point at has the strong line and the other lines fade.
- Replay: **Recap** plays the whole session in ten seconds or less, however long it was. It takes the place of 8×. The slider glides between events and a changed file glides to its new place in the list. With motion off, Recap goes straight to how the session ended.

**Fixed**

- Review: a command shows its runs of spaces and the indentation of its later lines as they are; a run of more than 40 is counted instead. A run between words showed as one space.
- Review: the line of a command waiting behind another is readable in light mode.
- Approvals: the card of a very long command (up to about 64,000 characters, fewer in other alphabets) shows its beginning and its end, with how much is left out, and says so. It showed the beginning only.
- Review: a screen reader hears when a command starts to wait, the card is described by the whole command, and focus stays on the page after Allow or Deny.
- A shown command is one Tab stop, so one Tab leads on to Allow and Deny; the arrow keys move between its words.
- In a window 520 px high or less, such as a zoomed one, the header no longer covers what has the focus, high-contrast mode shows which view and option are chosen, and screen readers find only views in the view bar.
- Approvals: the card of a forced delete no longer names a folder that may be the wrong one. In `test -d x && cd sub; rm -rf data` it named `sub/data`, also when the `cd` had not run and `data` was deleted. The same goes for a folder or home that `eval`, `source` or `export HOME=` can change. When Lunete can't tell what a forced `rm -rf` would take, the card now says that; it said nothing. Other deletes get no such line.
- Approvals: the card says when a command may delete more than it lists. In `rm -rf build && nice -n 5 rm -rf keep` it listed `build` alone, as if that were all. It also says so for a delete inside `find`, `xargs`, `bash -c` or `git clean`, among others.
- Approvals: a command that was waiting when Lunete stopped shows in the Log after the next start, as *No answer was saved for a command*. It was missing there, although Claude Code may have asked you about it in the terminal. The row looks the same when you did answer but the disk was full, and it says that Lunete can't tell the two apart.
- Approvals: when the Log can't be saved (a full disk, or a file Lunete may not write), Review shows an alert. The answers went through and were missing from the Log without a word.
- Approvals: `gate install` and `gate remove` keep Windows line endings (CRLF) in Claude Code's settings file. They turned each one into LF, and the change they showed didn't say so.
- Approvals: when the disk fills up during `gate install` or `gate remove`, after Claude Code's settings were written, the command says what it did and where the backup is. It ended in a Python error.
- Approvals: `gate install` works when Claude Code's settings hold half of an emoji written as an escape (`\ud800`) beside other hooks. It ended in a Python error and changed nothing. In the command of another Bash hook, which it prints, the escape shows instead of a `?`.
- Approvals: the card gives the time at which it measured what a delete would take. It said *measured now*, also when it had waited for half an hour.
- Approvals: pointing at **Allow** or **Deny** no longer covers a card. The hint lay over the lines that say what the command does, or over the next card's command. What it said is on the card itself.
- Approvals: when the working folder's path is longer than 500 characters, the card says that it can't tell what a delete would take. It could measure another folder, with the same path up to that point.
- Choosing a section in Settings keeps the keyboard on its button.
- Nodes says when it couldn't refresh the states, and from what time those you see are. It kept the old ones with no word on the view.
- The Details timeline says which day an event is from, as the Log does. An event from three days ago read as a time today.
- The Log follows what happens while it is open: an answered or finished command appears, when an approval event arrives or you return to the page. The rows you have stay in place, and a bare time gets its day after midnight.
- "Mark seen" reaches your other tabs at once, and another browser or computer when you return to it. They kept the red badge and the "needs you" row until a reload.
- Activity and Details no longer call up to 7 days of earlier history "this session". Where the page holds events from before this Lunete started, it says "in the last 7 days".
- The alert search box keeps the keyboard after a pause and when an alert arrives. The next letters were lost and a digit changed tabs.
- Details no longer redraws itself under you while a session runs. The search box keeps the keyboard, an open event stays open, and only the timeline, the totals and what changed are updated.
- Review no longer closes "What Claude Code wrote" or drops the keyboard's place every 20 seconds. A row is redrawn only when what it says has changed, and keeps what you opened.
- A tab left open from before you paired again no longer unpairs the browser: its refused request took away the new tab's session.
- When Lunete doesn't answer as the page opens on your computer, the page says that your project isn't connected and keeps trying. After 30 seconds it showed the made-up example, and kept it although Lunete came back.
- Commands with Hebrew, Arabic and other right-to-left names read in the order the shell takes them. On the approval card a move could show its two names swapped.
- A weekly reset time entered more than a week ahead no longer shows an empty weekly window that starts in the future.
- A `#` or `?` in the path of Trioditis's folder no longer shows the spending caps as not connected, or creates an empty file beside the folder.
- With an `--interval` above 30 seconds, a source waiting for its next poll is no longer shown as stalled.
- A command you refused in Codex is no longer listed as run.
- The plan windows count an answer once when its transcript line was copied into another session's file.
- With `assume_unpriced_usd` set, spend and cap alerts count the calls without a price at that amount, as Trioditis does. Before, Lunete could show $0 while Trioditis was already skipping cloud calls.
- A `budget.json` or `prices.json` saved with a byte order mark is read as Trioditis reads it, not as missing. When Trioditis would refuse either file, Lunete says that cloud calls are held and why, in an alert and in `lunete status`, instead of showing the default caps.
- A spending cap that stays reached or close, and a rate limit that stays used up, raises one alert instead of one every five minutes, and is not repeated after a restart. A changed cap alerts again when it is reached.
- Signing in with GitHub or Google: when five sign-ins were started and not finished, the page says how many minutes until the next one can start, and how to pair without waiting. It said "wait a minute" for up to 15 minutes.
- Two-factor: setting it up while it is already on, from a tab opened earlier, says that it is on and how to turn it off. It said "that code didn't match" and raised an alert about a wrong code.
- Two-factor: turning it off when it is off already, from a tab opened earlier, no longer says "wrong code" or raises an alert. `lunete 2fa off` no longer says it is off when its file couldn't be removed.
- Two-factor: a double press on **Confirm** no longer closes the window with the recovery codes, which are shown only once, and closing it while **Confirm** is still under way opens it again with them. While they are shown, a click beside the window doesn't close it either; **Done**, the cross and Escape do.
- Notices ("Not paired: …", "Couldn't start: …") show in front of an open dialog instead of behind it, and a long one stays long enough to read.
- A damaged `totp.json`: `lunete 2fa status`, `lunete 2fa setup`, Lunete's start and its log now name the file and `lunete 2fa off`. The page's "wrong password or code" says to run `lunete 2fa status` on this computer, in the same words whether the file is damaged or not.
- Keyboard: on Nodes, a new reading no longer drops the focus, not even while a switch asks whether you are sure. Closing a dialog opened from the Help menu puts the focus back on Help.
- A program whose request Lunete refuses now gets the refusal and its reason. On Windows the connection could be reset first (`WinError 10053`), so the answer was lost: Lunete closed the connection with the request's body still unread. It now reads that body and drops it, at most 64 KiB and for no longer than the read timeout.
- Lunete starts without asking the network for this computer's name. Python's web server does that by itself, and on GitHub's Macs it took more than 30 seconds before the page answered.
- Terminal: closing a tab whose shell left a program running in a session of its own could, rarely, keep that terminal's place taken for as long as the program ran, and only so many terminals can be open. It comes from the same Python bug ([python/cpython#161712](https://github.com/python/cpython/issues/161712)) as the one fixed for approvals in 0.8.4.
- Sync: a change made on a computer whose clock is behind is no longer ignored by the others when it replaces a copy that computer hadn't pulled yet.
- Sync: a restart with nothing changed sends nothing, so it can't replace a newer change from another computer, and the first start of a new version looks at the copy before it sends.
- Sync goes on after the computer's clock is set back. A refused or unreachable Gist is asked again after a minute, not every few seconds. A full disk no longer stops syncing or the team view for good, and a damaged sync key switches sync off with an alert.
- Sync setup, sign-in setup and pairing answer in words when given odd input, or when GitHub's or Google's answer is cut off, instead of failing.
- Pairing works, and Lunete starts, when the file of paired sessions is damaged. A password too long to pair with is refused when you set it. A damaged `sso.json` means sign-in is not set up.
- A provider sign-in ends with an error instead of waiting for ever when saving it fails, and too many started at once are refused.
- Dashboard: *calls, last hour* counts the last hour only. With two sessions in use when Lunete started, one of them days old, its old calls counted too, and an MCP server that failed days ago could show as down.
- Dashboard: two repos whose folders have the same name each get their own GitHub Actions row, named with the folder above (`client/app CI`, `work/app CI`), and their own trend line. They shared one row, so a failing repo could be hidden behind a passing one. A folder listed twice shows once.
- Nodes: switching off a service that takes more than 10 seconds says it *is stopping*, and one that ended with an error says it stopped and how it ended. Both read *systemctl couldn't stop* it, on the page and in the Log.
- Dashboard: a program's own figure called `memory`, `CPU` or `restarts` has a trend line of its own. It shared one with Lunete's figure of that name, and the line jumped between the two.
- `lunete autostart enable` says when the system refused, and ends with an error code. So does `disable` on Windows; on Linux it says when the running service couldn't be stopped. Without systemd, `enable` left its file behind and went on to *Pair a browser*, and `disable` said *off* when Windows had refused to remove the task.
- Two Lunetes on one computer (two projects on two ports): *Leave the team*, *Sync off* and *hide project names* in one window now hold in the other. The other one used to write the old choice back within five minutes. Restart both after the update.
- Team view with two Lunetes on one computer: teammates see the stops of both projects. They saw only the one that wrote last, and an *I know* from one window was dropped by the other.
- Pairing with two Lunetes on one computer: a browser paired in one window stays paired after a restart, and one signed out in one window is not signed in again by the other.
- Sync: a setting you just changed no longer jumps back when an older copy from another computer arrives, also after days without the shared folder. Both computers need this version for it to always hold.
- Sync: a computer with an older Lunete no longer sends its settings over a newer version's copy that it can't read in full; it asks you to update it, also in Settings → Sync. Lunete 0.8.4 and earlier still do send, so update every computer.
- Sync: a computer that disconnects and connects again takes up the newest copy instead of sending its older settings over it. When a copy can't be saved here, for example because the disk is full, it is tried again until it works.
- Before you update from 0.8.4 or earlier, let sync finish: a setting changed there and not sent yet can be lost at the update.
- Sync: a computer that can't read the shared copy waits and tries again, and Settings → Sync says so. It used to send its own settings over that copy, which could undo a change made elsewhere.
- Sync: a mistake in a hand-edited `settings.json` no longer sends the default settings to all your computers. The settings as last synced apply, and nothing is sent until the file is repaired; Settings → Sync names the place.
- Sync: connecting a computer that then fails, for example because the folder is read-only, leaves its settings as they were. They used to be replaced by the copy's without a word.
- Sync: settings that arrive are not sent straight back, which could undo the next change on the computer they came from. *Other computers* therefore says when each one *last sent something*.
- Team view: teammates read the name of the project folder your Lunete watches, as the docs say. For a session in a worktree or a subfolder they read that folder's name, which can name a branch or a client.
- Sync: two different settings changed on two computers within five minutes both stay when the first change has reached the shared copy the second computer reads. The later copy used to put the other one back, without a word on the computer that sent it. A program that carries the folder, such as Syncthing or Dropbox, can be slower than that: then one of the two changes is still lost.
- `lunete sync now` in a terminal: the running Lunete and its open page take up the settings it brought. They kept the old ones until the next change or restart.
- Team view: *I'll help* stays when the teammate's computer sleeps for more than half an hour. It goes when the stop is over, or after a day without word from that computer.
- Team view: a stop of yours no longer says *Your team sees this* while your file can't be written into the team folder.
- Sync: after you start again with a new passphrase, a computer that still has the old one says so and leaves the new copy alone. It could overwrite it, and only the other computer showed an error.
- Sync: the address of Ninshubur on Nodes stays on its computer. It replaced the one on your other computers.
- Sync: a renamed computer is listed once under *Other computers*, and one where sync was switched off leaves the list.
- Sync: joining a copy that a newer Lunete wrote, with settings this version doesn't know, is refused in words and leaves the copy alone. It said *Sync set up* and replaced the other computer's settings.

**Upgrading**

- Run `python3 -m lunete gate install` once: it also replaces a hook installed by 0.8.4 or earlier, and shows the change first. Until then an installed hook keeps the faults above and doesn't hold the newly covered tools.
- A `safe.directory` set through `GIT_CONFIG_COUNT` no longer reaches Lunete's Git commands; set it in your Git configuration file.

**Docs**

- Pairing and sync, and Approvals, say that no teammate can answer a held command for you: the team view never shows one, and only a browser paired with your own Lunete can allow or deny it. This was already so; tests now keep it so.
- The docs say what they left out: the shell hook records commands from every folder and saves them as typed; anyone on the same computer can read the activity without pairing; changed lines of startup files are kept in alerts; Lunete shows Claude Code's commands with their descriptions, session titles and questions; some forms of passwords in commands aren't masked; and it should be started from outside the project. The demo from a clone, which didn't open, is no longer mentioned.

## 0.8.4 (2026-12-24)

Patch: Activity and Review show what needs you first, Codex CLI's steps show in Activity, sync no longer skips a change, and the first start says what went wrong and what to type.

**Security**

- A new login item, git hook or cron file whose name isn't valid UTF-8 raises its alert. It raised none, and the changes found after it in the same look were lost with it.
- Team view: a pipe, or a link to a device, left in the shared folder under a team file's name is skipped. Someone who can write to that folder could have made the team view and Join wait forever, or fill this computer's memory.
- Sync through a folder: a pipe, or a link to a device, left there under the copy's name is now an error that names the file, and so is a copy over 8 MB. Someone who can write to that folder could have made sync wait forever, or fill this computer's memory.

**Added**

- Review → *Waiting on you*: each session that waits on a question, a permission or after a stop is headed by its name (the one you gave it, else the title Claude Code wrote), and *Copy the command to reopen it* copies the `claude --resume` line that opens it again when its window is closed. Before, a row had only the first eight characters of the session's id, and said to answer in VS Code even when the session ran in a terminal.
- Codex CLI: its AI steps (model and tokens) and the commands it ran in the watched folder show in Activity, Replay and Details, read from its own session logs in `~/.codex/sessions`, and a risky command it ran raises an alert in Review. Before, someone working with Codex saw only their file changes. On by default; switch it off in Settings → Watching → Sources. Approvals, *Waiting on you* and the Dashboard still cover Claude Code only.

**Changed**

- Activity shows what needs you first. An unseen risky step (high or critical) is a row on top with **Mark seen**, the same seen mark as Review's. One sentence replaces the seven counters. Commands one agent ran in a row share a heading, every command line still shown. AI steps and file edits are behind **Show every step**; the sources, the model strip, the counters and the explanations are behind **Sources, models and counts**. Before, the screen led with an intro, a hint, six source chips and four empty counters.
- Review counts the sessions that wait (*3 sessions wait for you*) and lists them as one list, then the things to look at. The filters and every earlier alert are under **All alerts and filters**. Before, it said no command was waiting above sessions that did wait, and repeated the same instruction and a session id on every card.

**Fixed**

- Sync: a computer still on 0.8.3 applies settings from a newer one. It refused all of them over the new Codex switch.
- Approvals: with a disk or network mount that hung, a risky `rm` waiting for your answer could be held for as long as the mount stayed hung, and not show up in Review. It comes from a Python bug ([python/cpython#161712](https://github.com/python/cpython/issues/161712)) in Python 3.13 and some 3.14 releases, met rarely and most likely on Windows. Lunete now waits for the `rm` preview in a way the bug doesn't reach.
- `lunete watch` on a port that is taken says so and gives the command with a free port. It ended in a traceback and left an empty session in Replay. A port that needs administrator rights, or a number that is no port, gets a message too.
- `lunete watch` on a folder that doesn't exist says that. It said to pick a project folder and not your whole home folder; a file got the same words.
- The commands Lunete prints in the terminal match how you started it: `lunete …` after a pipx install, `py -3 -m lunete …` on Windows. They always said `python3 -m lunete`, which finds nothing after a pipx install.
- `lunete pair` prints a link only when Lunete itself answers. It gave one when any other program held the port, or when Lunete had never been started for you.
- With no browser to open (a server, a container), `lunete watch` says how to pair one.
- The tip about recording terminal commands gives the guide's address. It named a file that an installed Lunete doesn't have.
- `lunete gate status` no longer says that risky commands fall back to Claude Code's prompt while its own file has no hook. It also names every other settings file that holds the hook (yours, this folder's, your organization's and those `gate install` wrote to), so a project's hook isn't missed.
- `lunete autostart enable --dry-run <folder>`, the order the guide shows, works on Python 3.10 and 3.11 too. It ended in *unrecognized arguments*.
- `lunete watch --help` says what the folder is and states every default, and `lunete` alone names the command to start with.
- Sync: a change that another computer saved in the same instant as your last copy, by the two clocks, is no longer skipped. Windows' clock moves in steps of about 16 ms.
- A force push is described as what it does: it replaces what is on GitHub with your copy. Before, it read "Uploads your save points to GitHub".
- An alert whose text holds one of Unicode's own line breaks (U+2028, U+2029, U+0085) is kept in the alert history. It was left out whenever the history was read back.
- A project with a named pipe in it (made with `mkfifo`) can be watched. `lunete watch` never got as far as its page there, and a pipe made later stopped the file log and the map. The pipe is listed like a file whose lines aren't counted.

**Docs**

- README: what to type after a pipx install, on Windows and from a clone; what to do when the port is taken; and which steps show up only after a setup (your terminal commands, AI steps).

## 0.8.3 (2026-12-23)

Patch: fixes sign-in, sync and the team view: a recovery code works once, two computers with the same name exchange their settings, and Join asks before it starts a new team.

**Security**

- Signing in: a second-factor or recovery code sent several times at the same moment counts once. Each copy was accepted before, and two recovery codes used together could leave one of them unused.
- Signing in: the lock after five wrong tries also holds for tries sent at the same moment. Thirty wrong passwords sent together were all checked before.
- Sync and team view: a link left in the shared folder is no longer written through. Someone who can write to that folder could have had Lunete overwrite another of your files with its encrypted copy.

**Fixed**

- A seventh tab of the same Lunete loads. The tabs of one browser now share one live connection; before, each held its own, and a browser allows six. When the tab holding it is closed or put to sleep, another takes over within about eight seconds. A browser that can't share keeps one connection per tab.
- `lunete graph check` names the damaged change, or the missing table, in a damaged store. It ended in a traceback on the damage it is there to find; `graph rebuild` now leaves the view as it was when the log can't be replayed.
- Two Lunete programs starting at the same moment on a new computer both open the store. One of them could fail with *database is locked*, and one stopped halfway left a store that no longer opened.
- Start at login, Linux: `autostart enable` with another folder or port takes effect at once. The running Lunete kept the old ones until the next login, while the command said *on*.
- Start at login, Linux: a folder with `%`, `$`, a quote or a backslash in its name works. systemd read *100%done* as one of its own codes, and Lunete was started on a folder that doesn't exist.
- Start at login: `autostart status` no longer fails when a system tool prints text that isn't UTF-8.
- Signing in: a code typed with full-width or another script's digits is read. It ended in a dropped connection before.
- Signing in keeps working when `web-sessions.json` or `totp.json` holds damaged values: a damaged session is dropped, and a damaged second-factor file refuses codes instead of ending in an error.
- Signing in: setting the computer's clock back no longer lengthens the one-minute lock by the same amount.
- Sync: two computers with the same name (two *MacBook-Pro*, say) exchange their settings. Each took the other's copy for its own, so settings never arrived and nothing said so. The second one to join is now shown as *MacBook-Pro 2*.
- Settings → Sync says what stays readable in the copy: this computer's name, when it was written, and an id (new, it tells two computers with one name apart). It said that whoever carries the file sees only encrypted text, but the name and the time were always readable.
- Sync: a shared folder that is away (an unplugged drive, a cloud folder that isn't mounted) shows as *not working*. It read as synced a moment ago.
- Sync: a copy that can't be written stays *not working* until it can. The error came and went every fifteen seconds.
- Sync: a setup that fails sets nothing up, and a sync that was already on goes on. Before, the page showed the failed one as on until the next restart.
- Sync: a computer that only started, or sent your own settings back, no longer raises *Settings arrived* and reloads the page.
- Sync: a shared folder typed without its full path is kept as the full path, so it is still found when Lunete starts from another folder.
- A damaged `sync.json` no longer stops Lunete from starting: sync is off and an alert says why. A file in the shared folder that isn't text gets a message instead of a dropped connection.
- Team view: Join asks before it starts a new team when the folder's team files can't be read, and says how many; they may still be arriving. It started a second team without a word.
- Team view: a Join that can't write its files leaves you in the team you were in, or in none. The page showed a team that was never joined, and your old file was already gone.
- Team view: a folder typed as *~someone*, with no such user on this computer, gets a message instead of a dropped request.
- Follow the sun, in the far north and south: on the days when polar night or midnight sun begins or ends, the page could wear the wrong half for up to 48 hours (Tromsø wore Dawn through two days of polar night in January). It now wears the half the sun is in.
- Settings → Appearance → Look → Place: every city is found with a plain keyboard. *lodz*, *diyarbakir* and *xi'an* found nothing before, and 98 of the 5,931 names needed letters or marks of their own.
- The same field always shows the place in force. A city typed but not picked used to stay in it while the page followed another, and *Use coordinates* and *Pick a city* showed what the window opened with, not what was picked since.
- Nodes and the Dashboard: a program whose health reply can't be read loses only its own figures. Before, a reply nested thousands of levels deep, or an endless number from Ninshubur's page, left both views empty.
- A request nested thousands of levels deep gets an error reply instead of a dropped connection.
- Usage: a cap of $0 in Trioditis's `budget.json` says that cloud models are skipped. It said *Under the cap* while Trioditis was holding every cloud call.
- Usage and the cost alerts keep working when a hand-edited `budget.json` has a `providers` part of the wrong shape: before, the page's caps failed to load and the cap alerts stopped without a word. A cap of `Infinity` or `NaN`, which Trioditis never holds a call against, now reads *No cap*.
- Usage: a damaged line in a Claude Code transcript costs only that line, not the whole session table.
- Team view: a teammate left out because a computer's clock is ahead is now said so, by name, in Settings → Team, with what to do. Before, they were missing without a word.
- Team view: when your clock runs more than half an hour ahead, every teammate looked switched off. Settings → Team now names those whose old-looking file keeps changing and says a clock is wrong; it takes about ten minutes to tell.
- Team view, Review and stall alerts: a project in a longer folder path keeps its name. A path of 40 or more letters, digits, hyphens and slashes was taken for a key and masked whole, so teammates saw *•••* for the project.
- Team view: once the shared folder is back, this computer writes its file at the next look (30 s). Settings → Team went on saying *not working* for up to five minutes.
- Team view: leaving while the shared folder is away no longer says this computer's file was removed; it says it stayed.
- Team view: a shared folder typed without its full path is kept as the full path. It was kept as typed, so a Lunete started from another folder (at login, say) no longer found it.
- Team view: a shared folder that is gone shows as *not working* in Settings → Team as soon as you open it, and the message says what to do.
- Team view: a stopped session whose log line has no readable time keeps one place in the list. Before, each line Claude Code wrote after the stop made it look like a new stop.

**Changed**

- Team view: pressing Join on a folder with no teammate's file asks first, because it starts a new team. Before, it started one without a word, which couldn't see a team whose file hadn't synced yet.
- Team view: Join refuses a name a teammate already uses and asks for another. Before, the team could end up with two people shown under one name. When the name is in a file not written to for half an hour, it says which file, in case it is your own from an earlier setup.

**Docs**

- Pairing and sync says which stops the team sees: Claude Code sessions in the watched folder, and permission prompts only with the gate hook installed.
- Pairing and sync: if a teammate already started the team, wait for their file to arrive before joining.
- Pairing and sync: a teammate whose computer's clock is far off is left out of your list, and Settings → Team says so when it is ahead.
- Releases soak again: the released version runs three days in the maintainer's use alongside the release, and nothing waits for it ([RELEASING.md](RELEASING.md)).

## 0.8.2 (2026-12-19)

Patch: adds the Dashboard, and the Dawn and Dusk look with Follow the sun and a brightness slider in place of the six themes, and Approvals holds more ways of writing a risky command.

**Added**

- Dashboard (key 8): everything your work leans on in one view, one row each in four lanes: the programs on this computer, your agents' tools (Claude Code's own tools and each MCP server), outside services (each model provider Trioditis calls, your Claude plan's 5-hour and weekly windows, and GitHub Actions for the repo folders you list in `runs.remote_repos`) and your team. Each row says ok, slow, down or no data (and, when it isn't OK, why and when it last was), up to three numbers (all of them on hover) and the last hour of its first number as a line. Lunete takes a reading every 10 s and keeps the hour in memory only. Agents' tools reads tool names, never their inputs or outputs. GitHub Actions is read with `gh run list` at most once every two minutes per folder, and with no folder listed nothing is sent. The folder list stays on this computer: Sync doesn't carry it to your others. The Engineering and Operations starts from the first visit show it as their last tab; the other five department starts hide it. Details in the [guide](docs/guide.md#dashboard).
- A program can put its own figures on its Dashboard row and its Nodes card: add `numbers` (`[{label, value, unit}]`) to the JSON its health address answers. Bad entries are dropped one by one; the [guide](docs/guide.md#your-own-numbers-on-a-row) has the rules.
- The Dashboard's Team lane: with the team view on, one row per teammate's computer heard from in the last half hour, with the worst state on their Dashboard and how many of their rows are down or slow, so the whole team sees when something everyone leans on fails. Your Lunete adds the same four counts to your sealed team file. Teammates see four counts from your Dashboard, never which rows.
- Follow the sun (Settings → Appearance → Look): Lunete wears Dawn from sunrise and Dusk from sunset at the place you pick, a city from the 5,931 cities that ship with Lunete or coordinates you type. The times are worked out on your computer, and nothing is looked up online. The switch cross-fades over less than a second (not at all with animations off), a day when the sun doesn't rise or set there stays on Dusk or Dawn, and until a place is set the mode matches the computer. The city list is made from GeoNames data (CC BY 4.0), credited under Place.
- Brightness (Settings → Appearance → Look): a slider from 0 to 100% dims or lifts the background and panels, with 50% as the standard look. Text and the edges of controls keep their contrast at every position, with Higher contrast off or on; the edges lighten or darken with the slider where they need to, so Dusk goes a little brighter than the edges alone allowed.
- The header says which half the page wears, Dawn or Dusk, and how it was chosen (*by the sun* or *matches the computer*); a click opens Settings. Under it, a sky strip draws today's sunrise, sunset and now for your place, with the sun on its arc by day and a moon after sunset. Until a place is set the strip is a band of colour.

**Changed**

- One pair of themes, Dawn (light) and Dusk (dark), replaces the six themes (Graphite, Ledger and Tide, each light and dark). The pair shares one type, Alegreya Sans with Geist Mono for commands and code, and the other five faces no longer ship. One control in Settings → Appearance → Look picks Dawn, Dusk, Match the computer or Follow the sun, and the first visit offers Dawn, Dusk or Follow the sun. An older settings file loads as it is: light is Dawn, dark is Dusk, and the theme's name is dropped. Brightness starts at 50%.

**Fixed**

- Nodes and the Dashboard: a timer whose last run failed (Euboulia's daily catalog check, Trioditis's nightly fit, Ninshubur's explorer) now needs a look and says *last run failed* with the reason. Before, the row read ok because the timer itself was waiting for its next run.
- Approvals: commands that hide a risky part behind quotes, a continued line or git's `-C` option (`r''m -rf x`, `rm "-rf" x`, `git -C dir push --force`) are now held. A command longer than 20,000 characters is held without being read, so it can't keep the check busy past Claude Code's hook timeout.
- Approvals: the hook gives up at its limit even when a reply trickles in; a request with an out-of-range time stamp or a broken character no longer stays pending for good; `lunete gate install` and `remove` explain a settings file they can't write instead of printing a traceback; the preview shows nothing rather than the wrong folder after a failing `cd` or a `..` after a link.
- Approvals: more ways of writing the held commands are held: `git push -fu` and `git push origin +main`, `git reset HEAD~1 --hard`, `git clean -d -f` and `git clean --force`, and any `chmod` mode that lets every user write (`0777`, `666`, `a+rwx`, `o+w`). A `git push`, `reset` or `clean` is read to the end of its own command, so a `-f` in a later command after `&&` no longer holds it.
- Approvals: a download run by any shell is held: piped into `dash`, `ksh` or `fish`, into a shell by path (`/bin/sh`) or through `env` or `sudo`, or run as `bash <(curl …)`, `source <(curl …)` or `sh -c "$(curl …)"`. Before, only a pipe into `sh`, `bash` or `zsh` by bare name was held.
- The page's risk marks (Review, the Command decoder) read a command the way the shell does, like the approval gate: `r''m -rf x`, `rm "-rf" x` and `git -C dir push --force` are marked too. Before, the page read only the command as written.
- Review → *Waiting on you*: a stop that a resumed session copied into its new transcript is listed once, under the transcript touched last, and the team view counts it once.
- Team view: one damaged file in the team folder no longer hides every teammate and stops this computer's own file from being written. Out-of-range stop times and control characters in a teammate's names are left out, and a clock set back no longer pauses this computer's heartbeat.
- The permission-prompt hook stays silent and exits cleanly on input nested too deep or a closed input, instead of showing a traceback in Claude Code.
- Windows: `lunete gate install` and `remove` edit a read-only Claude Code settings file and leave it read-only, as on other systems. Before, Windows refused to replace the file, and the command said it couldn't be written and changed nothing.
- Windows: when two sessions wait on a permission prompt at the same moment, Review lists both and each raises its alert. Before, one hook's line could land on top of the other's, and that prompt was neither listed nor alerted.

## 0.8.1 (2026-12-16)

Patch: adds *Stalled agents* alerts and the team view, so an agent stopped on a usage limit, an API error or a permission prompt no longer waits unseen, for you or your team, and moves Lunete to the FSL-1.1-ALv2 licence.

**Added**

- *Stalled agents* alerts: when a Claude Code session in the watched project stops on its own (a usage limit, the API out of reach, an API error it gave up on), Review raises one alert with the reason and, for a usage limit, the reset time. On by default; switch it off in Settings like the other alert sources.
- Review → *Waiting on you* lists those stopped sessions under *Stopped on a limit or an error*, with the reset time for a limit, until a new prompt moves them on; *Nothing is waiting for you* no longer shows while a question or a stopped session waits.
- Review → *Waiting on you* lists sessions where Claude Code waits on a permission prompt, under *Waiting on a permission answer*, and each prompt raises one *Stalled agents* alert. `gate install` now adds a second hook for this (a Notification hook on permission prompts, which writes one masked line to `~/.lunete/permission-prompts.jsonl` and makes no network call); on a settings file that already has the Bash hook it adds only the new one, with its diff. `gate remove` takes both out, and `gate status` names both.
- Team view (Settings → Team): your team's stopped agents under Review → *Waiting on your team*, through a folder the team already shares (Syncthing, Drive, Dropbox, Nextcloud) and sealed with a team passphrase, with no server. A stop travels once it has lasted ten minutes, with only your name, the project folder's name (can be hidden), the kind of stop, since when and the reset time. *I'll help* shows on everyone's list so people don't pile on; *I know, no help needed* on your own stop tells the team you have it. Details in [Pairing and sync](docs/pairing-and-sync.md#team-view).

**Changed**

- Lunete is now under the Functional Source License 1.1 with the Apache License 2.0 as its future licence (FSL-1.1-ALv2), from this version on: anyone, companies included, may use, change and share it, except to offer it to others as a competing commercial product or service, and each version becomes Apache-2.0 two years after its release. Earlier releases from v0.5.0 on stay under the GNU AGPL-3.0-or-later. Every source file of the project's own code starts with two SPDX lines, the licence and the copyright holder, and a test keeps new files covered. The licence grants no right to the name, so [NOTICE](NOTICE) asks that a modified version take a name of its own.

**Fixed**

- Settings → Sync and Team: the passphrase box is now the same size as the boxes around it (it drew shorter and unstyled). Once you're connected, the folder keeps the size and place of the box you typed it into, and the *on* chip is the width of its word instead of a bar across the row.
- Commands no longer stop on Windows when their output goes into a pipe or a file and holds a character the Windows code page has no room for, such as a user folder named in Cyrillic: that character prints as *?*. `gate status` stopped this way after its first line once the permission-prompt hook was in.

**Docs**

- Contributions need the contributor agreement in [CLA.md](CLA.md), ticked once in the first pull request.
- Version numbers before 1.0: every release is a patch (0.8.1, 0.8.2, …), new features included; the middle number moves only for a milestone named in advance, and a breaking change waits for one ([RELEASING.md](RELEASING.md)).
- Releases skip the three-day soak until the maintainer uses Lunete every day: without that use it would only watch an idle service ([RELEASING.md](RELEASING.md)).

## 0.8.0 (2026-12-13)

Minor: adds *Git: this folder only*, so a folder inside a bigger repository can list only its own commits, and fixes the Git source for folders inside a repository.

**Added**

- *Git: this folder only* in Settings → Watching: when the folder you watch sits inside a bigger repository, list only the commits that change it.

**Fixed**

- Watching a folder inside a Git repository (a package in a monorepo) now shows the repository's commits and branch switches. Before, it showed none unless `.git` was in the watched folder itself.
- A commit message that isn't UTF-8 no longer stops the Git source, and a tag with the same name as your branch no longer shows as a branch switch.
- A file whose name isn't valid UTF-8 now shows on the map instead of stopping the live view's updates.
- AI steps are no longer lost when a log line holds a Unicode line separator or a field of the wrong type, or when a log can't be read for a moment.
- A source keeps polling when its error output is closed, when one event can't be sent, or when the system clock is set back; a hung source still shows "stalled".
- The Log page loads even when a damaged change holds an id of the wrong type.
- A waiting question is still found when a later line only mentions the question tool by name.
- A setting you add to `~/.lunete/settings.json` by hand while Lunete runs (such as `approvals.other_gates`, which has no switch on the page) is no longer dropped by the next save from Settings.
- Closing or reloading a Lunete tab while it loads no longer prints a long `BrokenPipeError` traceback in the terminal or the service log. Real errors still print theirs.

## 0.7.0 (2026-12-03)

Minor: adds Approvals, so Lunete can hold a risky Claude Code command until you say yes or no.

**Added**

- **Approvals: Lunete can hold a risky Claude Code command until you say yes or no.** It is off until you switch it on with `python3 -m lunete gate install`, which shows the exact change to Claude Code's settings file before it writes and saves a backup. `python3 -m lunete gate remove` takes out only Lunete's entry, and `gate status` says whether it is on and whether Lunete answers. Lunete still only watches until you do. Read [Approvals](docs/approvals.md) first.
- **Review has a "Waiting on you" section.** A held command shows with its secrets masked, what it means in plain words, the rule that held it and, for a forced delete, what it would delete. Allow or Deny, with a reason on Deny that Claude reads; the keys A and D answer the card in focus, and Allow asks for a fresh authenticator code when two-factor is on. Allow means Lunete won't stop it: Claude Code's own checks still apply.
- **Only dangerous commands are held** (a forced recursive delete, `sudo`, a download piped into a shell, a forced push, `git reset --hard`, `git clean -f`, `chmod 777`, `--privileged`). Caution-level commands still run and show in Review afterwards.
- **When nobody can answer** (Lunete is closed, the wait runs out, something fails) the command is never silently run: by Claude Code's permission mode, it either asks you in its own terminal prompt or is refused. The wait is 5 minutes by default, changed in Settings, Approvals; a longer wait needs `gate remove` and `gate install` again.
- **Every outcome is a row in the Log,** with who decided. The hook signs each request and Lunete signs its reply, so another program on this computer can't answer for you; after updating Lunete from an earlier build, run `gate remove` and `gate install` again, or the old hook's request is refused with the alert "A request with a wrong approval key was refused".
- **If another tool also holds risky commands,** put its plugin name in `approvals.other_gates` in `~/.lunete/settings.json`: `gate install`, `gate status` and Settings then say when it is on, because both would ask for the same command. The list starts empty.

**Changed**

- **Hint text in text boxes is easier to read:** it uses each theme's muted text colour at full strength (at least 5.4:1 in all six themes, Firefox and WebKit), and the reason box on a held command looks like the other fields.
- **The starting tour has seven steps:** a new one points at "Waiting on you". The tour puts the page back on the tab you began on.

**Docs**

- [RELEASING.md](RELEASING.md) says when a release is made and which number it gets: a minor only when a named milestone is finished, a patch only for a bug someone hit or a security fix, and the number read off these headings. The release workflow checks it on every tag.

## 0.6.0 (2026-12-01)

- **Lunete is on PyPI:** `python3 -m pip install lunete` (or `pipx install lunete`), then `python3 -m lunete watch <folder>`. A clone still works as before.
- **A Log tab: who changed what, and why.** Every change to Lunete's items, newest first, with who made it (you, an AI with its model when recorded, or a connector), what changed in words, the reason given and when. Refused changes stay listed with the reason, never their contents. Filter by People, AI or Connectors; older changes load 50 at a time. Reading the log changes nothing. Log sits after Nodes on the bar and is part of the Engineering, Data and analytics, IT and security, Operations, Finance and Legal and compliance starts; a layout saved before gets it at the end, shown.
- **One mark for who did something:** the same person or AI mark (with the agent and its model) on AI commands and steps in Activity and Replay, the "By" line in Details, alerts in Review, rows in the Log and in Nodes. It replaces the "run by AI" chip.
- Fixed on a phone: with the tab bar at the bottom, every tab fits a 320 px screen (icons only, as on the top bar), instead of the first tab sliding off the left edge.
- Fixed for keyboard users: in Activity's changed files, the row you're on keeps its focus when another file changes, instead of focus falling back to the page.

- **Live is now Activity, Alerts is now Review:** same tabs, plainer names, on the bar, in the tour and in the docs. Old `#live` and `#alerts` links open them; a saved layout keeps its order, hidden tabs and the tab it opens on.
- **Learn and Study have left Lunete.** The tab bar is Activity, Replay, Details, Terminal, Review and Nodes. The command decoder stays: Help → Command decoder. The `lunete study` command is gone. Study sessions you logged stay in `~/.lunete/graph/personal.db`, untouched, and `lunete graph check` still verifies them; Learn levels you finished stay in `progress.json` and in a sync copy. A settings file or synced copy that names Learn or Study still loads, without them.
- **A first visit that asks your department:** on a fresh Lunete the working page opens with one window in the middle. It asks your department, then the look (the six themes; a pick shows on the page behind), then says "You're set, enjoy your work session!". Engineering, Data and analytics, IT and security, Operations, Finance, Legal and compliance and Learning and development get their own start (their tabs first, in their order, and Learning and development opens on Replay); the other nine get the general start with every tab. Nothing is locked: a hidden tab is one switch away under Settings → Layout, and **Close** or Esc at any step keeps what you picked and leaves a page you can work in. Settings → Appearance → **Department and look** shows the department, previews what applying its start would switch before it does, and opens the window again. This replaces the old "Make it yours" setup and Settings' "Run setup again". New setting `profile.department`; a settings file without it loads as before.
- **The page fits any window:** checked from 320 × 568 to 2560 × 1440 in Firefox and WebKit, with the first-visit window open and without it: no sideways scroll, no cut-off text, the window centred. With tab names switched on, the top bar now wraps to a second row when it is wider than the screen, and shows icons only on a phone, instead of running the names over each other.
- **Refusals and broken answers say so:** an AI step that Trioditis turned down itself (too large, unknown model or route; logged by the Trioditis release after 0.9.2) shows **refused** and the status, with the reason under "Why it was refused"; an answer whose stream broke off halfway (Trioditis 0.9.0+) shows **broke off**. Before, both read "failed" with no reason, and a step no model answered still said "Trioditis picked this model".
- Fixed in the Nodes tab: a circle still growing in no longer draws a broken line in WebKit.
- **Levels and XP have left Lunete:** the level in the top bar, the XP toasts and the switch in Settings are gone. Sync now carries settings only; XP and Learn levels an older Lunete put in a sync copy are carried back as they are, so a computer still on that version loses nothing. `~/.lunete/progress.json` is no longer read; you can delete it.
- **Activity's heading reads Activity** instead of Live.
- **Explanations work on a touch screen:** the first tap on a changed file, a log entry, a chip or a piece of a command shows what it is, and a second tap opens its details (or closes a plain explanation); a tap elsewhere closes it. Before, a phone skipped the explanation and opened the details at once, and a tap on a chip showed nothing at all, in Chromium and in Safari's WebKit alike. On a screen without hover, the page, the tour and Details say "tap" where a mouse reads "hover over" or "click".
- **Six themes replace the colour settings:** Graphite, Ledger and Tide, each light and dark, each with its own colours, type, motion and corners. Settings → Appearance shows them as six cards, each drawn in its own theme; a pick sets the theme and light or dark at once, and **Match the computer** keeps the theme and follows your computer's light or dark. The palettes, colour wheel, brightness, corner radius, font list and gradient or particle backgrounds are gone: a saved palette, colour, font or background is no longer read, and Lunete opens in Graphite in the light, dark or system mode you had.
- **Access dials:** text size (16 px for new installs; a size you saved before is kept), density, animations, and a new **Higher contrast** switch that darkens or lightens grey text to at least 7:1 and the edges of buttons and fields to 4.5:1 in every theme, keeping their hue.
- **A reload keeps the theme from the first frame:** the page no longer flashes another theme or face while it starts.
- **Fonts ship with Lunete:** the six faces the themes use (Golos Text, Fira Code, Commissioner, Martian Mono, Geologica, Geist Mono, all under the SIL Open Font License, licences beside them) are bundled. The page fetches nothing from Google Fonts any more, and its CSP no longer names any font or style host but Lunete itself.
- **Changed files replace the live map:** Activity (formerly Live) no longer draws every file of the project as a tile. It lists only the files created, edited or deleted this session, newest first, with the full name, its folder, the lines added and removed, and when. A row glows when it changes; click it (or Enter) for its history in Details, which now also names the file's folder. Long names wrap instead of being cut at any text size; more than 12 files fold behind **Show all**.
- **Alerts wear the theme's colours:** the colour per severity in Settings → Watching is gone, with the colour wheel. Critical, high, medium and info take the theme's status colours, so they stay readable in all six themes; a saved colour is dropped.
- **One drawn icon set and a new logo:** every icon in Lunete (the tabs, activity entries, alert severities, node states and buttons) now comes from one set drawn on a 24 px grid with a 1.5 px outline, so they read as one family in all six themes. Emoji and typed marks (✓, ×, ▸, ●, 🔒) are gone; each status mark has its own shape and its word beside it, so it reads without colour, and file tags are letters (`LIC`, `JSON`) or a drawn page or padlock. The logo is Earthshine, a cut crescent moon, in the top bar, the browser tab and the README.
- A settings copy synced from an older Lunete still applies; its old look settings and alert colours are dropped.
- **Nodes tab:** the programs working with Lunete on this computer (Trioditis, Ninshubur, Euboulia, Ollama; Public web, Claude Code and Cloud models drawn outside) as circles, Ninshubur larger in the middle. Click or press Enter on a circle and it opens in place into a card with its services, their state and a switch each; the lines between them say what travels and, on hover or focus, where Lunete found each link. Open all / Fold all, Esc folds, and a stacked list on a narrow screen. See [Nodes](docs/guide.md#nodes) in the guide.
- **Switches ask first:** starting or stopping a service shows what else it touches, then Turn off / Keep on; the result is read back from `systemctl`. Lunete's own unit and system units (Ollama) are locked. A change needs a paired browser (and a fresh code if you use an authenticator app), and leaves a line in Alerts, marked as expected.
- **Nodes › Ninshubur:** **Open** on Ninshubur's card frames `ninshubur serve` under Lunete's header and nav, with a plain empty state when it isn't running. The address is the `nodes.ninshubur_url` setting (default `http://127.0.0.1:8790/`, this computer only); Lunete's CSP gains a `frame-src` for that one origin.
- **Lunete now reads local ports:** the Nodes tab sends HTTP requests to `127.0.0.1` and `localhost` and runs `systemctl --user show`, and nothing else; no outbound connection is added.
- **Worktrees in the Live log:** AI steps and commands of Claude Code sessions working in the folder's git worktrees under `.claude/worktrees/` (background agents, `claude --worktree`) now show up, each labeled with its worktree, for example **worktree kit-picker**. Before, only sessions in the folder itself did.
- **Details shows the worktree:** an AI step or command from a worktree has a Worktree row in Details.
- **Usage counts worktree sessions:** Details → Claude Code usage includes the sessions of the folder's worktrees; the Claude plan estimate counts each turn once, as before.
- **A risky command an agent runs in a worktree** raises the same alert as one in the folder itself.
- **The map leaves worktrees out:** `.claude/worktrees/` holds full copies of the project, so the live map skips it; on a generated 3,000-file test project, one worktree used to push 1,001 of the project's own files past the 5,000-file cap. Their sessions still show in the Live log.
- **Trioditis's own folder:** spend, caps, provider accounts, the hardware report and model prices are read from where Trioditis 0.9.1 keeps them: `$TRIODITIS_HOME`, else `~/.trioditis`, else `~/.lunete` for an install that hasn't run `trioditis migrate`. Until now Lunete read them through the links `trioditis migrate` left in `~/.lunete`, and would have shown nothing once those links go. Alerts, `lunete status` and the page's tips name the folder the files are really in. Lunete's own files stay in `~/.lunete`.
- Details draws the "Local models for this computer" panel when a hand-edited `hardware.json` has no `budget`: it leaves out the usable-memory line and the rule instead of failing.
- The tour's first step names every view on the bar, Terminal included.

**Lunete's own names on the wire, the old ones kept for one release**
- **Pairing:** the page sends its session as `X-Lunete-Key`. The server still takes `X-Hlidskjalv-Key`, so a tab left open across the upgrade stays paired; when a request carries both, the new one decides (one request is one guess, never two).
- **This browser's settings** (the pairing session, the look, the open tab) are kept under `lunete.` keys. The first start after the upgrade copies, once, every `arcade.` key that has no `lunete.` twin, so you stay paired; the `arcade.` keys stay, so going back to 0.5 finds them.
- **Sync:** the copy is `lunete-sync.json`. Every push also writes it as `hlidskjalv-sync.json`, so a computer still on 0.5 keeps syncing, and each read takes whichever of the two was written last. Upgrade every computer before the release that stops writing the old name.
- **Login item:** `autostart enable` installs `lunete.service` (Linux), `io.github.lunete.watch` (macOS) and the `Lunete` scheduled task (Windows). One that 0.5 installed (`hlidskjalv.service`, `io.github.hlidskjalv.watch`, `Hlidskjalv`) keeps running: `autostart status` and Settings → This computer show it as it is, with the one command that moves it, keeping its folder and port: `python3 -m lunete autostart enable`. The old item is removed only once the new one answers on its port, and is started again if the new one doesn't come up. `--dry-run` lists each step and the file it writes, and changes nothing; `disable` removes both names; Alerts file the move as Lunete's own; the Nodes tab shows the 0.5 unit as its own locked row while it is installed. See [Start at login](docs/guide.md#start-at-login).
- **Old names now say so:** the `HLIDSKJALV_*` and `ARCADE_*` environment variables, `python3 -m hlidskjalv` and the `hlidskjalv` command still work, and print one line the first time they're used in a run, for example `lunete: warning: HLIDSKJALV_HOME is deprecated and will be removed; rename it to LUNETE_HOME (same value)`. Shell hooks you installed before keep working as they are.

## 0.5.1 (2026-11-27)

- **Fixed:** with an authenticator app switched on, a change refused for a missing second-factor code (the password, sign-in links, turning sync on or off, the root toggle) went ahead anyway: the refusal was sent, but the change still ran. It now stops at the refusal. The change still needed a paired browser, so only the second check failed, not the first. Upgrade if you use a second factor.

## 0.5.0 (2026-11-24)

**Study: what you're learning, against a weekly target**
- A **Study** tab next to Learn. Log a session in a few seconds: the line, the time (`25m`, `1h30m`), the day, a note; a 0–10 score on lines with check dates, the piece it went to on lines with pieces, and an optional link. Enter saves.
- Each line shows this week against its target ("done for this week" once it's met), the last eight weeks, scores with the check dates marked, and each piece's hours against its estimate. Edit or delete a session (with Undo), change a target, download everything as CSV. No streaks and no points: a missed day costs nothing.
- From the command line: `lunete study add-line` (with `--dry-run`), `log`, `list` and `target`. See [Study](docs/guide.md#study) in the guide.
- Sessions stay on this computer, in `~/.lunete/graph/personal.db`, and are never synced.
- Every change, from the page or the command line, goes into a change log. `lunete graph check` replays it and checks it gives what the page shows; `lunete graph rebuild` rebuilds the view from the log.

**Hlidskjalv is now Lunete**
- The repository moved to [github.com/alexb-joat/lunete](https://github.com/alexb-joat/lunete); the old address redirects there, and the Help menu's links point at the new one.
- The program, the command and the Python package are called `lunete` (`python3 -m lunete watch <folder>`). The `hlidskjalv` command and `python3 -m hlidskjalv` still start Lunete for this release (the second with a one-line note), so login items installed by 0.4 keep running.
- Settings and history move once from `~/.hlidskjalv` to `~/.lunete`, and a link is left at the old path, so shell hooks you installed before keep recording. If no link can be made (Windows without symlink rights), nothing moves and the old folder is used.
- Environment variables are `LUNETE_HOME`, `LUNETE_PORT` and `LUNETE_TRIODITIS_LOG`; the `HLIDSKJALV_*` and `ARCADE_*` names still work for this release.
- Unchanged, so nothing has to be set up again: paired browsers, the sync copy (`hlidskjalv-sync.json`), and the login item Autostart installed (`hlidskjalv.service`, `io.github.hlidskjalv.watch`, the `Hlidskjalv` scheduled task).

**Learn is games now**
- Four games in place of the five text levels: Approve or deny (6 levels), Save point rescue (8), Treasure hunt (6) and Token budget (5). Each cleared level is worth 25 XP once; levels finished before still count. Four new badges.
- Hovering over or clicking Learn opens its sub-tabs (keyboard: ↓ on the Learn tab); each has its own address, such as `#learn/hunt`.

**Lighter**
- The README fits on one screen, and the documentation is three pages: [Guide](docs/guide.md), [Pairing and sync](docs/pairing-and-sync.md) and [Security](docs/security.md).
- A starting tour: a spotlight on each part of the page with a short note, six steps, once per browser, after the first-start setup. Esc or Skip ends it; Help starts it again.
- **Help** next to Settings: the tour, keyboard shortcuts, what each view does, the command decoder, the guide and where to report a problem.
- Settings has five sections instead of ten: Appearance, Watching, Pairing, Sync and This computer. Same controls, regrouped; the old section names still open the right one.

**Fixed**
- `lunete pair` checks that Lunete is running before it prints or opens a link. Before, after a stop it opened an "Unable to connect" page; now it says how to start Lunete.
- Two saves of the same file at the same moment (for example two password changes) could make one of them fail. Each save now has its own temporary file, and saves take turns.

## 0.4.0 (2026-10-30)

**Trioditis 0.4 on the page**
- Each AI step names the program that sent it, and a step no model answered says why: **over budget** (stop) or **rate-limited · retry in N s** (wait). No cost chip, "budget → local" chip or fallback count where they don't apply, and no model called "none" in the cost table.
- Details → **By tool**: calls and cloud spend today and this month per program.
- Long-context price tiers, priced the way Trioditis prices them.
- The ribbon shows the latest AI step even when it was logged before the page opened.

**Security**
- Sign-in with GitHub or Google calls https addresses only.
- A large synced gist is fetched only from `gist.githubusercontent.com`, never from whatever address a reply names.

**Engineering**
- Browser tests in CI: a live Hlidskjalv driven in Firefox and WebKit (`tests/e2e`), failing on any console error, CSP violation or request that leaves the dashboard's origin.
- ruff in CI (pyflakes, bugbear, import order, pyupgrade, bandit security rules). The linter and Playwright are hash-pinned development tools; Hlidskjalv itself still needs only the standard library.

## 0.3.0 (2026-10-14)

First public release. Earlier versions were private and named Workflow Arcade.

**Security**
- The page's script lives in its own file and runs under `script-src 'self'`; an injected inline script is blocked.
- No outbound request on a default start. Web fonts load only after you pick one in Settings.
- Terminal shells start through a single-threaded exec stub, not `preexec_fn` in a threaded server.
- Pairing with a password, sessions that end after idle time, optional two-factor authentication, optional sign-in with GitHub or Google (device flow).
- Root in the terminal only as an explicit opt-in.
- Hardened program lookups, request timeouts and query parsing; what CodeQL flagged is fixed or dismissed with a written reason.
- Checksums for the vendored libraries, checked by a test.

**Dashboard**
- Live map, Replay, Learn, Details, Terminal and Alerts views; Claude Code steps alongside your files, commands and Git history.
- Alerts for things you didn't do yourself (AI commands, refused access, persistence, system log entries, cost).
- Provider spend, balances, rate limits, spending caps from Trioditis and a Claude plan estimate.
- Encrypted sync of settings, XP and Learn progress between computers, with no server of its own.
- Customization: palettes, colour wheel, brightness, fourteen fonts, layout; first-start setup.
- Autostart at login on Linux, macOS and Windows; an experimental Windows terminal (ConPTY).

**Reliability**
- Event ring buffer with monotonic ids, a gap flag and a boot stamp; the page reloads its state when it falls behind and waits for a restarting server.
- One poll thread per source, with health on `/api/state`; stalled sources show on the page.
- File watcher with bounded memory, exact-or-net diffs, a stable cap and `skip_dirs`.
- Activity and XP kept across restarts.

**Other**
- Renamed from Workflow Arcade.
- CI on Linux, macOS and Windows (two Windows generations), Python 3.10 and 3.13; CodeQL and dependency review. Intermittent tests fixed at their cause.
- Short README with screenshots; reference moved to `docs/`.

## Before 0.3.0 (private)

- 0.1 (2026-10-06): game-like live map of your coding workflow.
