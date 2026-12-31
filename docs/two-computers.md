# A one-day team test

Lunete is a page on your own computer that shows your Claude Code sessions. Its team view lets you and a teammate see when the other's has been stuck for ten minutes (a usage limit, an API error). What travels: your name, the project folder's name (you can hide it), the kind of stop, when, a limit's reset time, "I'll help" and "I know" answers, and four counts from your Lunete Dashboard (never which rows). No prompts, code or paths.

**You need:** Linux or macOS, Python 3.10 or newer, Claude Code, a folder you and your teammate already share (Syncthing, Dropbox, Drive, Nextcloud), and from them a team passphrase. Your teammate joins first.

**Needs Lunete 0.8.3 or newer, on both computers.** A † marks what was not tried: it was rehearsed with two installs on one Linux computer, a script copying the files, a made-up stop, and no clicks in a browser.

1. **Install** † (a guess: under a minute). First look whether this computer already has Lunete data, and write the answer down, because uninstalling at the end depends on it:
   ```bash
   ls -d ~/.lunete ~/.hlidskjalv ~/.arcade
   ```
   "No such file or directory" three times means there is none. Then:
   ```bash
   python3 -m venv ~/lunete-venv && ~/lunete-venv/bin/pip install lunete
   ~/lunete-venv/bin/lunete --version
   ```
   You should see 0.8.3 or higher. If not, stop and tell your teammate.
2. **Start it** on the project where you use Claude Code, and leave that terminal open (a few seconds):
   ```bash
   ~/lunete-venv/bin/lunete watch ~/projects/my-app
   ```
   You should see `Lunete is watching …`, and your browser opens the page †. Only Claude Code sessions in this folder are shared. If the page asks you to pair (prove it is you), run `~/lunete-venv/bin/lunete pair --open` † in a second terminal.
3. **Wait for your teammate's file** (as long as your sync program takes †):
   ```bash
   ls /path/to/shared/folder
   ```
   Go on when you see a `lunete-team-….json` file.
4. **Join** † in **Settings → Team**: the folder's full path, the passphrase, your name, then **Join** (a few seconds). You should see the team view **on**, and `1 heard from in the last half hour.`
   - "No teammate's file is in this folder": press **Go back** and wait. Don't start a new team.
   - "wrong passphrase": check it with your teammate.
   - "A teammate already uses the name": pick another.
5. **Work as usual.** Keep Lunete running and your clock set automatically.
   - A teammate's stop appears under **Review → Waiting on your team** † once it is ten minutes old, plus up to 30 seconds, plus sync time. Press **I'll help**, then actually message them: you can't answer or restart anything on their computer.
   - Your own stop is under **Review** too, with "Your team sees this". **I know, no help needed** tells them you have it.
   - No stops all day is possible, and then the list stays empty.
   - A computer whose Lunete has been off for half an hour drops off the list.

**Write down during the day:** for each stop, when it happened, when the other person saw it, and whether an offer of help came and helped; anything wrong or missing; errors word for word; any step here that did not match your screen.

**Leave and uninstall**

1. **Settings → Team → Leave the team** †, and confirm. Your file is removed from the shared folder; your teammate's stays.
2. Press **Ctrl+C** in Lunete's terminal.
3. If you ran `gate install` or `autostart enable` for this test, undo it with `~/lunete-venv/bin/lunete gate remove` or `~/lunete-venv/bin/lunete autostart disable`, before step 4. If you added the shell hook, delete its lines from your shell's startup file.
4. Remove the program (your project, Claude Code's files and Lunete's data stay):
   ```bash
   rm -rf ~/lunete-venv
   ```
5. **Only if your look before installing found no Lunete data:** remove what Lunete saved during the test, its settings and sessions. If it found any, or you don't know, skip this step: `~/.lunete` then holds your earlier sessions and settings too, and perhaps Trioditis's files, and deleting it can't be undone.
   ```bash
   rm -rf ~/.lunete
   ```

More detail: [Pairing and sync](pairing-and-sync.md#team-view).
