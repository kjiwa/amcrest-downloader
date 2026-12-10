# Contributing

## Setup and checks

```sh
uv run python -m unittest discover
uv run --extra gui python -m unittest discover
uv run --only-group dev ruff check
uv run --only-group dev ruff format --check
uv run sh tests/e2e.sh
```

The unit tests run `shellcheck` on every tracked `.sh` file and skip that check when it is
not installed. The desktop app tests run only with `--extra gui`. The end-to-end test runs
against a mock camera and needs `ffmpeg`.

A defect found in review is fixed with a test for its class, not only its instance.

## Demo

```sh
uv run sh scripts/record_demo.sh
```

Records `assets/demo.gif` against the mock camera. Needs `vhs` and `ffmpeg`. Re-record it
when CLI output changes.

```sh
uv run --extra gui python scripts/screenshot_gui.py
```

Writes `assets/gui.png` from the desktop app against the mock camera. Needs `ffmpeg`.
Retake it when the window changes.

## Releasing

```sh
gh extension install kjiwa/gh-cut
gh cut [--dry-run] <version>
```

`<version>` is bare (`0.3.0`, not `v0.3.0`). Run it on a clean, synced `main`.
[gh-cut](https://github.com/kjiwa/gh-cut) reads the version, bump, and checks from
`scripts/release-hooks.sh`. It runs the unit tests and the ruff checks (not the rest of
CI), opens a `release-<version>` PR with the `pyproject.toml` bump, waits for its checks,
and squash-merges it. GitHub signs the squash commit, so the release shows as Verified. It
then tags the merged commit and creates the GitHub release from the matching
`CHANGELOG.md` section, so the version needs a `## <version>` heading there before you run
it. The section lists user-visible changes only, as `Added:`, `Changed:`, and `Fixed:`
paragraphs. If the bump is already on `main`, it skips the PR and only tags and releases,
so a run that stopped after the merge can be repeated. `--dry-run` runs every check and
prints each mutating command instead of running it.

The release event triggers `publish.yml`, which re-runs `gh cut check`
(the tag, its title, and the `CHANGELOG.md` heading must all agree) before building
and publishing to PyPI.
