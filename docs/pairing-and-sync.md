# Pairing and sync

Watching needs nothing. Changing something (settings, the terminal) needs a paired browser; sync keeps your settings the same on every computer, and the team view shows your team's stopped agents.

[← Back to the README](../README.md)

---

## Pairing a browser

Watching needs nothing. Anything that **changes** something (settings, the terminal) needs a paired browser. Pairing gives the browser a **session** that ends after a period without activity (Settings → Pairing, 4 hours by default; using the page extends it). A browser pairs in one of two ways:

- **Password.** Set one with `python3 -m lunete password` (or, once paired, in Settings → Pairing), then type it in Settings → Pairing of any browser on this computer. It is stored as a salted hash in `~/.lunete/password` (readable only by you); five wrong tries in ten minutes lock it for a minute, and every wrong try shows up in Alerts.
- **Two-factor (optional).** Settings → Pairing → Two-factor adds a code from an authenticator app (Aegis, Google Authenticator, 1Password, …) to the password: scan the QR code or type the key, confirm with one code, and save the eight recovery codes (each works once). From then on pairing with the password also asks for a code, and a *fresh* code (within ten minutes) is asked for before a root-capable shell opens or a security setting changes. The secret lives in `~/.lunete/totp.json` (readable only by you); wrong codes count towards the same lock-out. `python3 -m lunete 2fa setup | status | off` does the same from the terminal, and `off` is the emergency exit if the phone is gone and the recovery codes too. The one-time link does not ask for a code: it already needs your user account on this computer.
- **Sign in with GitHub or Google (optional).** An alternative to the password for browsers on this computer, with that provider's own protections (its two-factor, its recovery) in front. It is not an account system: you link your identity once, from a paired browser, and from then on a browser pairs by signing in there; anything but the linked account is refused and raises an alert. A sign-in counts as a second factor. It needs the internet, and an OAuth application registered under your own name, because there is no Lunete server to hold one:
  - *GitHub:* Settings → Developer settings → OAuth Apps → New OAuth App (any name and URL; the callback is unused), then **enable Device Flow** in the app's settings and copy the **Client ID**.
  - *Google:* in [Google Cloud Console](https://console.cloud.google.com/) create a project, set up the OAuth consent screen (External; it stays in "Testing", which allows up to a hundred accounts and shows an "unverified app" notice), then Credentials → Create OAuth client ID → **TVs and Limited Input devices**, and copy the client ID and the client secret (Google treats it as public for installed apps).
  - Paste them in Settings → Pairing → "Sign in with GitHub or Google", or run `python3 -m lunete sso configure github <client id>`, then link your account there (`sso link github`). Each sign-in tells the provider that you use Lunete; the client id, secret and linked identity live in `~/.lunete/sso.json`, readable only by you, never synced.
- **Forgot the password, lost the phone?** There is no reset email, because there is no account server. The recovery is the computer itself: `python3 -m lunete password` sets a new password without the old one, `python3 -m lunete pair --open` pairs a browser once with a link, and `python3 -m lunete 2fa off` switches two-factor off. Settings → Pairing → "Forgot your password?" shows the same three commands.
- **One-time link.** The link Lunete opens at start pairs that browser automatically. For a Lunete started with `--no-open` or at login: `python3 -m lunete pair` prints a link (add `--open` to open it). Links work **once** and expire after 10 minutes, so a copied link is worthless.

Sessions are stored hashed in `~/.lunete/web-sessions.json` and survive restarts. The same page is also at `http://lunete.localhost:8788/` in Chrome, Edge and Firefox, which resolve `*.localhost` by themselves; Safari asks the system instead, so on a Mac add `127.0.0.1 lunete.localhost` to `/etc/hosts` first (or stay with `127.0.0.1`). Each address pairs separately. The owner key in `~/.lunete/owner.key` never leaves your files; `python3 -m lunete pair --rotate` replaces it and ends every session at once. "Log out" in Settings → Pairing ends the session of that browser only.

Changes must also come from Lunete's own page (Origin check) and be JSON, so other websites can't send them. Settings are saved in `~/.lunete/settings.json`.

## Sync between your computers

Settings → Sync keeps your settings the same on every computer you use, without an account server. The copy lives in a place you own:

- **a folder** that Dropbox, Google Drive, OneDrive, Nextcloud or Syncthing already keep in sync, or
- **a private GitHub Gist**, with a fine-grained personal access token that has *Gists: read and write* (kept in `~/.lunete/sync.json`, readable only by you, never synced).

The copy is one file, `lunete-sync.json`. Until a later release it is written twice, the second time as `hlidskjalv-sync.json`, the name Lunete 0.5 reads, so a computer not yet upgraded keeps syncing; each read takes whichever of the two was written last.

Before anything leaves the computer it is encrypted with a passphrase you choose (ChaCha20-Poly1305 as in RFC 8439, key from scrypt), so the carrier only ever sees ciphertext; the same passphrase joins the other computers. Settings follow the newest copy, with an alert telling you so. Machine-specific settings (the Trioditis log path, root in the terminal, the first-start flag, the repo folders the Runs tab reads GitHub Actions for) stay local. Pairing, passwords, second-factor secrets, sessions, alerts, activity and Study sessions from an earlier version never travel. Sync pushes shortly after a change and pulls every five minutes; `python3 -m lunete sync status | now` does the same from the terminal. Nobody can recover a forgotten passphrase: the copy is then unreadable and you start afresh.

## Team view

Settings → Team shows your team's stopped agents under Review → **Waiting on your team**, so nobody stays stuck alone: an agent on a usage limit, one that gave up on an API error, or one waiting on a permission prompt (that last kind only from a computer where [`gate install`](approvals.md#switch-it-on-and-off) has added its hook). There is no server and no account. Each computer writes one file, `lunete-team-<random id>.json`, into a folder your team already shares (Syncthing, Google Drive, Dropbox or Nextcloud), and reads everyone else's.

- **Joining.** Everyone picks the same folder and the same team passphrase (8+ characters), plus the name the team will see. The first person to join starts the team; the passphrase must open the files already there. Each file is sealed like the sync copy (ChaCha20-Poly1305, key from scrypt), and its readable header holds only the random id and the time, so the folder's carrier sees no names or projects.
- **Whose stops.** Claude Code sessions in the project folder your Lunete watches, its worktrees under `.claude/worktrees/` included. A session in another folder isn't shared.
- **What travels.** A stop reaches the team only once it has lasted ten minutes, so one you answer quickly never does. For each: your name, the project folder's name (Settings → Team can hide it: the team then sees "a project"), the kind of stop, since when, the reset time of a limit, and your "I know". Your file also carries four counts from your [Dashboard](guide.md#dashboard) for its Team lane: the worst state and how many rows are down, slow and in all, never which rows. Prompts, paths, session ids, error text, commands, cost and activity never travel.
- **Helping.** *I'll help* on a teammate's stop shows on everyone's list ("Mei is helping"), and the button is gone for the others so people don't pile on; press *Stop helping* to take it back. On your own stops, Review says whether the team sees it yet and who offered to help, and *I know, no help needed* tells the team you have it. Nobody can answer a prompt or restart a session on another computer: help happens between people.
- **Timing.** Lunete writes its file within 30 seconds of a change and every five minutes anyway; how soon teammates see it depends on how fast the folder syncs. A computer not heard from for half an hour (its Lunete is off) drops off the list.
- **Leaving.** *Leave the team* removes this computer's file from the folder and its settings from `~/.lunete/team.json`; everyone else's files stay.
- **Known limit.** Anyone with the passphrase can write a file under any name. Share it only with the team, and choose a new folder and passphrase when someone leaves.
