# Releasing

What a Lunete version number means, and when a new one is made.

## When there is a release

- **Minor (and, from 1.0, major): when a milestone is finished.** The milestone is named before its work starts ("0.8.0: …"). Nothing ships just because time has passed or a few commits piled up.
- **Patch: only for a bug someone hit in a released version, or a security fix** ([SECURITY.md](SECURITY.md)). A privacy miss counts as a security fix, even when our own tests found it: data that reaches a place the docs promise it won't (the cloud, a log, a file, a third party). Other problems found by our own tests ship with the next milestone.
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

The strongest heading sets the grade, and the number must match it exactly: a patch can't add anything, and a minor must add or change something. Before 1.0 each grade moves down one place: breaking and minor changes both bump the middle number (0.7.0 → 0.8.0), and patches bump the last one.

## Every release entry

- The heading is `## X.Y.Z (YYYY-MM-DD)`. Its first line states the grade and its cause: `Minor: adds Approvals, …`
- Sections use only the headings above.
- The tag message is `Lunete X.Y.Z: <that first line>`.

## Steps (maintainer)

1. `python scripts/release_grade.py --next` prints the number `## Unreleased` needs, and why.
2. Set the version in both `lunete/__init__.py` and `pyproject.toml`. Rename `## Unreleased` to `## X.Y.Z (YYYY-MM-DD)` and write the grade line.
3. `python scripts/release_grade.py --tag vX.Y.Z` must print `OK`.
4. **Soak.** The release commit has run in the maintainer's daily use for at least three days, with no new crash, privacy or security failure or wrong view, and no such bug open ([TESTING.md](TESTING.md)). A security fix may skip the wait.
5. Merge through a PR with CI green. Then `git tag -a vX.Y.Z -m "Lunete X.Y.Z: …" && git push origin vX.Y.Z`.
6. `.github/workflows/release.yml` checks that the tag, both version fields and the changelog agree, and runs the same grade check. It builds the sdist and wheel with hash-pinned tools, installs the wheel in a clean venv, runs `--version` and checks that `graph check` writes nothing. Then it creates the GitHub release from the changelog section and attaches the files. A tag also publishes to PyPI by trusted publishing (no token exists), while the repository variable `PYPI_PUBLISH` is `true`. To dry-run it (build, check and print `--next`), run it by hand from the Actions tab.

## Releases before this policy

Before 3 December 2026, version numbers followed no written rule. `python scripts/release_grade.py --history` lists every past tag; entries before 0.7.0 are sorted by topic and can't be graded.
