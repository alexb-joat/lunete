# Lunete in its own window

A small program around the Lunete in this repository: it opens the same page in a window of its own, with no browser running. It is for Linux only, on 64-bit Intel and AMD computers. The `lunete` package on PyPI doesn't include it, and there is no ready-made package to download: you build it from a clone.

## Build and install

You need Python 3.11 or newer and Rust 1.92 or newer (`rustc --version`; when your system's is older, [rustup.rs](https://rustup.rs) has a newer one). Get the code with `git clone https://github.com/alexb-joat/lunete.git && cd lunete`, then on Debian or Ubuntu:

```
sudo apt install libwebkit2gtk-4.1-dev build-essential
python3 app/package.py
sudo apt install ./app/bundle/lunete_0.8.4_amd64.deb
```

`package.py` downloads one file, a 30 MB Python, and checks it against a fixed hash. `--dry-run` says what it would do. Build it on the computer it is for, or on one with the same system: the package needs the system libraries of the one it was built on. The bundled Python reads code from its own folders only, so another `lunete` installed on the computer can't take its place.

The package is 23 MB, 83 MB installed. It was installed on a bare Ubuntu 24.04, where `apt` added 345 system packages for the window (879 MB with the app); a desktop has most of them already.

## Start and update

Open **Lunete** from your applications menu, or type `lunete-app` in a terminal. `lunete-app ~/projects/my-app` opens it on that project; `lunete-app --help` says the same in short.

To update, close the window, then in the clone run `git pull` and `python3 app/package.py`, and install the new file with the same `apt` command. If Lunete starts at login with the app's own Python, restart that one too: `systemctl --user restart lunete`. Your settings, pairing and saved sessions stay.

## What it does

- **A Lunete is running already:** the window shows that one. Closing the window leaves it running.
- **None is running:** it starts one in the folder Lunete last watched, or asks for a folder the first time. Closing the window stops it.
- **Another project:** Settings → This computer → **Pick another folder**, or `lunete-app <folder>`, also while the window is open. Lunete stops and starts again in that folder, and Replay keeps what it recorded. If it can't start there, it goes back to the project before. A Lunete that was running before the window keeps its project, and the app says how to change it.
- **Port 8788 is taken by another program:** it uses the next free one, up to 8797.
- **A Lunete the app started stops by itself:** it is started again on the same port. If that happens twice within a minute, the app says so and closes. One that was running already is not started again: close the window and open it once more.
- **Opened a second time:** the first window comes forward, and changes to the folder you gave, if you gave one.

The window is paired through the same one-time link as `python3 -m lunete pair`. The page can't reach the app: it defines no commands for it. The one thing the page can cause is the folder question: **Pick another folder** is a link the window takes instead of following it, and nothing changes until you answer. Links to other sites open in your browser, downloads go to your downloads folder and never replace a file.

To keep Lunete watching after the window closes, make it start at login, with your project's folder:

```
/usr/lib/lunete/python/bin/python3 -m lunete autostart enable <folder>
```

**Settings → Start at login** shows the command as `python3 -m lunete …`, and so do the rest of the page and the docs. The package puts no `lunete` in the system's `python3`, so type `/usr/lib/lunete/python/bin/python3 -m lunete` instead, for `gate install` too.

The app itself makes no network calls beyond `127.0.0.1`. What it keeps: `app.log` (what the Lunete it started printed), `app.lock` and `app.sock` in Lunete's data folder, and the page's own settings in `~/.local/share/io.github.alexb-joat.lunete`.

## With a Lunete from pip or pipx as well

Both use the same data folder, `~/.lunete`: settings, pairing and saved sessions are shared. If the other one is running, at login for example, the window shows that one, in its version.

Approvals and Start at login keep running the Lunete that installed them. Before you uninstall the one from pip or pipx, take its hooks and login item out with it, then put the app's hooks in:

```
python3 -m lunete gate remove          # with pipx: lunete gate remove
python3 -m lunete autostart disable    # with pipx: lunete autostart disable
/usr/lib/lunete/python/bin/python3 -m lunete gate install
```

**Don't skip `gate remove`.** A hook whose Lunete is gone holds nothing: Claude Code goes on as if approvals were off, until `gate install` from another Lunete repairs it (`gate status` says when a hook is broken).

## Remove it

If you turned on Start at login or approvals with the app's own Python, turn them off first, because they run it by its path, and a hook that is left behind holds nothing:

```
/usr/lib/lunete/python/bin/python3 -m lunete autostart disable
/usr/lib/lunete/python/bin/python3 -m lunete gate remove
sudo apt remove lunete
```

The package changes nothing in your home folder when it goes, so your data stays: `~/.lunete` and the page's settings named above.

## Work on it

```
cd app
cargo test -p lunete-app-core     # what it decides, against a stand-in Lunete: about 7 s
LUNETE_APP_PYTHON=python3 PYTHONPATH="$PWD/.." LUNETE_HOME=/tmp/lunete-try LUNETE_PORT=8799 cargo run
```

`core/` decides, `src/main.rs` is the window. `tests/test_app_contract.py` checks that the real Lunete keeps what the app relies on.
