# Releasing

What a Lunete version number means, and when a new one is made.

## When there is a release

- **Before 1.0: when the maintainer calls a release, and every release is a patch** (0.8.1, 0.8.2, …), new features included. The middle number moves only when a milestone named before its work started is finished, and the entry's first line names it: `Minor (milestone: Runs board): …`. A breaking change waits for such a milestone, so a patch never breaks a `~=` pin.
- **From 1.0: minor and major when a milestone is finished; a patch only for a bug someone hit in a released version, or a security fix** ([SECURITY.md](SECURITY.md)). A privacy miss counts as a security fix, even when our own tests found it: data that reaches a place the docs promise it won't (the cloud, a log, a file, a third party). Other problems found by our own tests ship with the next milestone.
- **Never for docs alone.** The README on GitHub is always current; the PyPI page catches up at the next release.

Between releases, finished work is on `main` and listed under `## Unreleased` in the [CHANGELOG](CHANGELOG.md).

## Which number

[Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html), read off the changelog's section headings:

| Heading | Grade |
|---|---|
| Breaking (something people rely on removed, renamed or given a new meaning) | major |
| Added, Changed, Deprecated, Removed | minor |
| Fixed, Security, Dependencies | patch |
| Docs, Known, Upgrading | none: a release with only these isn't made |

From 1.0, the strongest heading sets the grade, and the number must match it exactly: a patch can't add anything, and a minor must add or change something. Before 1.0 the headings only tell you what changed: the number is a patch unless the release finishes a named milestone (above), and a Breaking entry is refused until one is named.

## Every release entry

- The heading is `## X.Y.Z (YYYY-MM-DD)`. Its first line states the grade and its cause: `Patch: adds Approvals, …`, or for a milestone `Minor (milestone: Approvals): adds Approvals, …`
- Sections use only the headings above.
- The tag message is `Lunete X.Y.Z: <that first line>`.

## Steps (maintainer)

1. `python scripts/release_grade.py --next` prints the number `## Unreleased` needs, and why.
2. Set the version in both `lunete/__init__.py` and `pyproject.toml`. Rename `## Unreleased` to `## X.Y.Z (YYYY-MM-DD)` and write the grade line.
3. `python scripts/release_grade.py --tag vX.Y.Z` must print `OK`.
4. **Soak.** Skipped for now: a soak needs the maintainer to use Lunete every day, and it isn't in daily use yet, so a release ships on the tests, CI and bug hunts, with no crash, privacy or security bug or wrong view left open. Once Lunete is in daily use, the soak starts when the maintainer says "release": from then the release commit runs in the maintainer's daily use for at least three days, with no new crash, privacy or security failure or wrong view, and no such bug open ([TESTING.md](TESTING.md)). Only a change to code that runs starts the three days over; docs, tests, CI, licence text, the changelog and comments don't. Nothing soaks between releases. A security fix may skip the wait.
5. Merge through a PR with CI green. Then `git tag -a vX.Y.Z -m "Lunete X.Y.Z: …" && git push origin vX.Y.Z`.
6. `.github/workflows/release.yml` checks that the tag, both version fields and the changelog agree, and runs the same grade check. It builds the sdist and wheel with hash-pinned tools, installs the wheel in a clean venv, runs `--version` and checks that `graph check` writes nothing. Then it creates the GitHub release from the changelog section and attaches the files. A tag also publishes to PyPI by trusted publishing (no token exists), while the repository variable `PYPI_PUBLISH` is `true`. To dry-run it (build, check and print `--next`), run it by hand from the Actions tab.

## Releases before this policy

Before 3 December 2026, version numbers followed no written rule. From 3 to 14 December an Added or Changed entry bumped the middle number before 1.0 too, which gave 0.7.0 and 0.8.0; `--history` grades every tag by today's rule, so it marks those two as over. `python scripts/release_grade.py --history` lists every past tag; entries before 0.7.0 are sorted by topic and can't be graded.
