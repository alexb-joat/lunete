# Security

How Lunete is built to resist misuse, what it deliberately does not cover, and how to use it safely. To report a vulnerability, see [SECURITY.md](../SECURITY.md).

## Threat model

Lunete runs on your computer as you, watches one project folder, and serves a web page on `127.0.0.1`. It reads
file names and line counts, your Git history, terminal commands you chose to record, the logs of Claude Code, Codex
and Trioditis (commands, titles and counts among them, and a question Claude is waiting on, but not your prompts), and some system files to raise alerts. Optionally it opens a shell in the page. It has no
server of its own and no accounts. The design assumes:

- **Other websites can reach `127.0.0.1`.** Any page open in your browser can send requests to it. Defences: it
  binds `127.0.0.1` only; every request must carry a `Host` of this computer (`127.0.0.1`, `localhost` or
  `lunete.localhost` with the port), which stops DNS rebinding; changes need a paired browser's session key
  *and* an `Origin` of the page itself; the terminal's WebSocket checks the same. The old
  name `hlidskjalv.localhost` is still accepted for now. Refusals show up in Review, repeats within five minutes as one
  alert, unless you switched that kind of alert off.
- **Injected script is the main browser risk**, since a paired browser keeps a session key in localStorage. The page's
  script is a served file and the CSP is `script-src 'self'` without `'unsafe-inline'`, so an injected inline
  script or handler does not run. Styles still allow inline for now (a known gap, listed under [Scope and limits](#scope-and-limits)).
- **The terminal is a shell as you.** It is off unless started with `--terminal` or switched on in Settings, needs a
  paired browser, and on Linux starts with no-new-privileges so `sudo` cannot elevate unless you switch on
  "Root in the terminal" (which needs a password, is refused while passwordless sudo works, asks for a fresh
  two-factor code when one is set up, and raises an alert). Shells start through a small single-threaded stub, not
  `preexec_fn`. The flag travels on the command line, never the environment. A shell ends with the session it was
  opened under: on Log out, on `pair --rotate` and when the session runs out.
- **Pairing.** A browser pairs with a one-time link or a password (salted
  hash, rate limited, optional authenticator-app code and recovery codes) or an optional GitHub/Google device-flow
  sign-in. The owner key and password are readable only by you (`0600`). A link opened by Lunete is on the browser's
  command line, which other users of the computer can read. On Linux Lunete refuses its code over a direct connection
  from another user (root aside) and keeps it usable for you. A proxy or forwarder in front of Lunete is seen as
  whoever runs it. On macOS and Windows only single use and the 10-minute limit protect the code. Where Lunete can't
  match the browser to its own user (Lunete run as root, WSL2's mirrored network), pair with a password.
- **The Nodes tab starts and stops services, and asks this computer what is running.** It runs `systemctl --user show` to read, and
  `systemctl --user start` or `stop` only for a switch you confirm. The unit names come from a fixed list inside Lunete and the
  request carries ids, never a unit name; the command runs without a shell. A switch is a change, so it needs a paired browser, the
  page's own `Origin` and, when one is set up, a fresh authenticator-app code, and it leaves a line in Review, marked expected. Lunete's own unit and
  system units are locked. It reads local pages by HTTP to `127.0.0.1` and `localhost` only (one second; a redirect is not followed), and
  the page it frames is allowed by the CSP `frame-src` for the configured Ninshubur address alone.
- **Your project's file contents are never saved or sent.** Only names and line counts become events. When a startup file, a login item,
  the crontab, or the SSH or Git config changes while Lunete runs, the changed lines (masked) are kept in the Review alert. Files that look secret (`.env`,
  keys, `*secret*`, `*credential*`…) are not even read. Commands are masked for common forms of tokens, passwords and URLs with
  credentials before Lunete shows or saves them; some forms, such as `curl -u user:password`, are not caught. The shell hook's own file,
  `commands.log`, holds your commands as typed. Git runs with hooks, fsmonitor and signature checks switched off. Lunete's Git
  commands start no program that the repository's own settings name, and never fetch what a partial clone lacks. In such
  a clone a commit whose old contents aren't here reads `+0 −0` for its lines, though lines did change, and a file
  renamed and edited counts as two. In a clone made without old folders (`--filter=tree:0`) it can read `0 files` too,
  and a commit can be missing from a subfolder's own list.
- **Outbound connections are opt-in** and listed under [Outbound connections](#outbound-connections). A default install makes none.
- **Dependencies.** The Python side uses the standard library only. The browser side vendors four files
  from three packages (xterm.js and its stylesheet, its fit addon, qrcode-generator), copied unmodified from npm and checked against a committed checksum
  manifest by a unit test (`static/vendor/SHA256SUMS`). The four font files (Alegreya Sans in three weights and Geist Mono) ship with Lunete too (SIL Open Font License, each
  licence beside its font), checked the same way against `static/fonts/SOURCES.md`, so the page fetches no font from another site.
  Follow the sun's city list ships as well (`static/places/cities.tsv`, made from GeoNames data, CC BY 4.0, credited in
  `static/places/SOURCES.md`), and sunrise and sunset are worked out in the page, so Follow the sun asks no other site for anything. The place
  you set is kept with your other settings and leaves this computer only with them (settings sync, off until you set it up).
- **Autostart.** Nothing starts at login unless you run `autostart enable` yourself; the Linux unit runs as you with
  `NoNewPrivileges`, `UMask=0077` and a memory cap.
- **Compromised CI.** Workflows are read-only except for the jobs that must write: CodeQL uploads its results, and
  the release jobs create the release and publish to PyPI through trusted publishing, so no PyPI token exists. Actions are pinned to commit SHAs,
  nothing persists credentials, and CodeQL and dependency review run on every pull request.

## Outbound connections

There is no server of its own and no telemetry. These are the only connections the page or program can make, each to a service you chose, and a default install makes none:

| Connection | When | What leaves your computer |
|---|---|---|
| GitHub Gist (`api.github.com`; `gist.githubusercontent.com` for a large copy) | Only after you set up [Sync](pairing-and-sync.md#sync-between-your-computers) with a Gist | Your settings, encrypted on your computer first (plus, unread, any XP or Learn progress an older Lunete left in the copy). Readable beside them: this computer's name, when the copy was written, and an id that tells two computers with one name apart |
| GitHub or Google sign-in | Only after you set up [sign-in](pairing-and-sync.md#pairing-a-browser) | That you use Lunete, at each sign-in, via an OAuth app registered under your own name |
| GitHub Actions on the [Dashboard](guide.md#dashboard) (`gh run list`, through the GitHub CLI and its own login) | Only for the repo folders you list in `runs.remote_repos`, at most once every two minutes per folder | The GitHub CLI's request for that repo's last 5 runs, under your own `gh` login; Lunete doesn't read or keep the token |

Sync to a folder and the [team view](pairing-and-sync.md#team-view) make no connection themselves: they write sealed files into a folder you chose, and whatever already syncs that folder carries them. The team view's file holds your name and, for each stop that lasted ten minutes, the project folder's name (unless hidden), the kind of stop, since when, a limit's reset time and your "I know"; also your offers of "I'll help", and four counts from your Dashboard (the worst state and how many rows are down, slow and in all), never which rows.

## Scope and limits

What Lunete does not try to do, so you can plan around it:

- **A hostile local user or program running as you.** It can read `~/.lunete` like you can. Lunete is not a
  sandbox and does not claim to be.
- **Reading needs no pairing.** Any user or program on this computer can read the activity, the alerts and the saved sessions
  from the page's address. Pairing guards the approvals, the team view and every change.
- **Inline styles** in the CSP (see above) and the page's `style=""` attributes.
- **Passkeys (WebAuthn).** Verifying them needs ES256 signature checks, which the standard library lacks. The choice
  is between vendoring a verifier (with a checksum, reviewed) and staying with the password, an authenticator-app code
  and provider sign-in. Not built: this is a recorded decision, not an oversight.
- **Multi-user machines.** One owner key per user account; no per-user isolation inside one running instance.
- **Detection is pattern-based.** The alert rules for risky commands, persistence changes and secret-looking names
  are a safety net and will miss things.

## Operating checklist

- Pair with the one-time link (`python3 -m lunete pair`) or set a password; add two-factor if others use this
  computer.
- Leave "Root in the terminal" off unless you need it.
- Keep `~/.lunete` private (the program sets `0700`); do not sync it with a service you do not trust, because
  it holds the owner key and session records.
- If a pairing link or the owner key was ever pasted anywhere, run `python3 -m lunete pair --rotate`. That doesn't change
  recovery codes. If one of those was pasted, run `python3 -m lunete 2fa off` and then `python3 -m lunete 2fa setup`: you
  get a new key for your app and eight new codes.

## Browsers and systems

Lunete is one page of plain HTML, CSS and JavaScript with no build step. It needs a browser from 2023 or later:

| Browser | From | Notes |
|---|---|---|
| Chrome, Edge, Brave, Opera | 111 | |
| Firefox | 113 | ESR 115 and later included |
| Safari | 16.2 (macOS 11.7, 12.6, 13.1; iOS 16.2) | `lunete.localhost` needs a line in `/etc/hosts` (see [Pairing](pairing-and-sync.md#pairing-a-browser)); SVG icons are replaced by PNG ones automatically |

Older browsers still show the page, only with plainer colours (the derived shades fall back to fixed ones). The server side runs on Linux, macOS and Windows 10 (1809) or later with Python 3.10+, and CI runs the whole suite on all three.
