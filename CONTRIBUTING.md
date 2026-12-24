# Contributing

Thanks for helping. Lunete watches a person's computer and can open a shell, so the bar for changes is
"small, tested, and no new attack surface without a reason".

## Workflow

1. **Fork** the repo and create a branch: `git switch -c fix/short-description`.
2. **Set up:** nothing to install. The Python side is the standard library; you need Python 3.10 or newer.
3. **Make the change** and add tests in `tests/`. The page is `lunete/static/index.html` (markup and styles) and
   `lunete/static/app.js` (script). If you change a theme block in `index.html`, run `python3 tools/theme_contrast.py`:
   it rewrites the higher-contrast lines from it (`tests/test_theme_floors.py` checks every theme's contrast floors).
4. **Check** before pushing:
   ```bash
   python3 -m venv .venv && . .venv/bin/activate   # once: many Linux distributions refuse pip outside a venv
   pip install --require-hashes --no-deps -r requirements-dev.txt   # once: the ruff version CI runs
   python3 scripts/check.py    # CI's steps on your machine: unit tests and ruff (--full adds the app's and the browser tests)
   git config core.hooksPath .githooks   # once per clone: runs the check before every push
   ```
   If the page changed, run the browser tests too (Firefox and WebKit, as CI does):
   ```bash
   pip install --require-hashes --no-deps -r requirements-e2e.txt && python -m playwright install firefox webkit
   LUNETE_E2E=1 python -m unittest discover -s tests/e2e -t . -v
   ```
   and look at it yourself: `LUNETE_HOME=$(mktemp -d) python3 -m lunete watch <some folder> --no-open --port 8799`.
   If it changed what the README or guide pictures show, re-shoot them from sample data with
   `python tests/e2e/screenshots.py` (writes `docs/img/*.png`; pass a folder to compare first).
   [TESTING.md](TESTING.md) has how bugs are hunted between releases.
5. **Open a pull request**, fill in the template and tick the contributor agreement box (see below). CI, CodeQL and dependency review run automatically; for
   first-time contributors a maintainer approves the run first.

## Ground rules

- **No runtime dependencies.** A new package needs a strong reason and a discussion first. Vendored browser files go
  in `static/vendor/` with their source, version and license in its README, and their checksum in `SHA256SUMS`
  (the unit test fails until both match).
- **Network.** No outbound calls (telemetry, update checks, remote config) and nothing loaded from another site
  without a discussion first. A default boot must stay silent; a test checks it.
- **Page script.** No inline `<script>` and no inline event-handler attributes: the CSP is `script-src 'self'`.
- **Reading files.** Only names and line counts leave `sources.py`. Never read, log or store file contents or
  prompt text.
- **Secrets.** Never commit keys, owner keys, pairing links or real session files, not even in tests. If one slips
  into a pushed commit, rotate it: forks keep history even after you delete it.
- **Security issues** go to the Security tab ("Report a vulnerability"), not public issues.

## How contributions are licensed

- Lunete is under the [Functional Source License 1.1 (FSL-1.1-ALv2)](LICENSE), and your contribution is
  distributed under it.
- Code and documentation also need the [contributor agreement](CLA.md): you keep your copyright and give the maintainer
  a licence to use, distribute and sublicense what you contribute. Read it, then tick its box in your first pull
  request. It covers your later ones too.
- A pull request without the tick is not merged. Reporting a bug or suggesting a change in an issue needs no agreement.

## Style

Small functions, plain names, comments that say why. Match the code around you.

## Releasing (maintainer)

When a release is made, which number it gets and the steps are in [RELEASING.md](RELEASING.md). `scripts/release_grade.py` checks the number against the changelog, and the release workflow runs it on every tag.
