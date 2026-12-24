# Lunete in its own window

A small program around the Lunete in this repository: it opens the same page in a window of its own, with no browser running. Linux first. The `lunete` package on PyPI doesn't include it.

## Build and install

Python 3.11 or newer, Rust, and on Debian or Ubuntu:

```
sudo apt install libwebkit2gtk-4.1-dev build-essential
python3 app/package.py
sudo apt install ./app/bundle/lunete_0.8.4_amd64.deb
```

`package.py` downloads one file, a 30 MB Python, and checks it against a fixed hash. `--dry-run` says what it would do. The bundled Python reads code from its own folders only, so another `lunete` installed on the computer can't take its place.

The package is 23 MB, 83 MB installed, for 64-bit Intel and AMD computers. It was installed on a bare Ubuntu 24.04, where `apt` added 345 system packages for the window (879 MB with the app); a desktop has most of them already.

## What it does

- **A Lunete is running already:** the window shows that one. Closing the window leaves it running.
- **None is running:** it starts one in the folder Lunete last watched, or asks for a folder the first time. Closing the window stops it.
- **Port 8788 is taken by another program:** it uses the next free one, up to 8797.
- **A Lunete the app started stops by itself:** it is started again on the same port. If that happens twice within a minute, the app says so and closes. One that was running already is not started again: close the window and open it once more.
- **Opened a second time:** the first window comes forward.

The window is paired through the same one-time link as `python3 -m lunete pair`. The page can't reach the app: it defines no commands for it. Links to other sites open in your browser, downloads go to your downloads folder and never replace a file.

To keep Lunete watching after the window closes, make it start at login, with your project's folder:

```
/usr/lib/lunete/python/bin/python3 -m lunete autostart enable <folder>
```

**Settings → Start at login** shows the command as `python3 -m lunete …`; the package puts no `lunete` in the system's `python3`, so use the path above.

The app itself makes no network calls beyond `127.0.0.1`. What it keeps: `app.log` (what the Lunete it started printed), `app.lock` and `app.sock` in Lunete's data folder, and the page's own settings in `~/.local/share/io.github.alexb-joat.lunete`.

## Remove it

If you turned on Start at login or approvals with the app's own Python, turn them off first, because they run it by its path:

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
