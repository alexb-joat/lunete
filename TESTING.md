# Testing

How Lunete is checked before it ships, cheapest check first.

## Before every push

```bash
python3 scripts/check.py            # unit tests and Ruff
python3 scripts/check.py --full     # also the app's tests (needs Rust) and the browser tests in Firefox and WebKit (needs Playwright)
python3 scripts/check.py --dry-run  # lists the steps, runs nothing
```

These are the steps CI runs, on your machine, with one line per step and the end of the output for any that fails. The exit code is the number of failed steps. On a laptop the default run takes under a minute and a half (78 s on 4 December 2026). `tests/test_check_matches_ci.py` keeps the script in step with `.github/workflows/ci.yml`. If the page changed, run `--full` and look at the page yourself ([CONTRIBUTING.md](CONTRIBUTING.md), step 4).

To run it on every push: `git config core.hooksPath .githooks` once per clone. `git push --no-verify` skips it for one push.

CI then repeats these steps on every push to `main` and every pull request, on Linux, macOS and Windows, with CodeQL and dependency review. It also builds the Linux app's package (`app/`), which the script leaves to you: `python3 app/package.py`.

## Between releases

- **Daily use.** The maintainer runs `main` every day as their own live view. Errors in its log are collected every day, and each new one is tracked until it is fixed.
- **Bug hunts.** A hunt covers one area from the list below. Its plan is written before its tests: which inputs to try, and what counts as a bug. Each bug found gets a regression test in the commit that fixes it.

Severity, for issues and hunts: **high** means a crash, data loss, a privacy or security failure (file contents, prompts or secrets leaving the machine or reaching the page, a risky command passing the gate), or a silently wrong view. **Medium** means an error that has a workaround, or a 5xx response. **Low** means a warning or a cosmetic problem.

## Hunt areas

- **sources**: `sources.py`, `poller.py`, `changes.py`. Huge or binary files, renames and deletes during a scan, Git in odd states (detached, mid-rebase, no commits), a source that hangs or dies.
- **server**: `server.py`, `static/`. Clients that disconnect mid-stream, malformed requests, the CSP, many tabs at once, the page on a narrow screen.
- **auth**: `auth.py`, `sso.py`, `sync.py`. Pairing codes and sessions that expire or repeat, wrong passwords, a sign-in that is cancelled halfway.
- **gate**: `gate.py`, `gate_hook.py`, `gate_install.py`, `gate_preview.py`, `risks.py`. Risky commands the gate misses, safe ones it stops, a settings file it would damage, the page's and the server's risk lists disagreeing.
- **terminal**: `terminal.py`, `_ptyexec.py`, `conpty.py`, `programs.py`. Shells that exit, resize, unicode and control sequences, a program found outside the trusted folders.
- **graph**: `graph.py`, `ops.py`, `ids.py`, `personal.py`, `nodes.py`. Two writers at once, a corrupt or old store, clock skew, refused changes that must stay refused.
- **redaction**: `redact.py`. Secrets that slip through, ordinary text masked by mistake.
- **settings**: `settings.py`, `autostart.py`. Invalid or half-written settings files, login items on each system, an upgrade from the old name.
- **cost**: `usage.py`, `cost_alerts.py`, `alerts.py`. Missing or malformed usage files, caps at their edges, alerts sorted wrongly.

## Before a release

Nothing waits for a soak, a release included: the released version runs in the maintainer's use for three days alongside the work. See "Soak" in [RELEASING.md](RELEASING.md).
