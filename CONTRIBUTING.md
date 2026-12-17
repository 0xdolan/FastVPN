# Contributing

## Setting up

```bash
uv sync
uv run pytest
```

The tests need no root, network, account, or OpenVPN. Pull requests run them on Python 3.12, 3.13, and 3.14.

Before you open a pull request:

- Add a test for what you changed.
- Add a line under `[Unreleased]` in [CHANGELOG.md](CHANGELOG.md) if users will notice the change.
- If you changed a command, update [docs/commands.md](docs/commands.md). A test checks that every documented command is valid.
- If you changed what a command prints, redraw the pictures with `uv run scripts/screenshots.py`. It uses made-up data. Never add a screenshot of a real connection.
- Never include `.env`, `.ovpn` files, or logs. For a bug report, use `fastvpn report`.

## Branches

| Branch | Holds | Changes arrive |
| --- | --- | --- |
| `develop` | Work for the next release | By pull request. Maintainers can also push directly |
| `main` | Released code | Only by pull request, once the tests pass |

Start your branch from `develop`, and open your pull request into `develop`. GitHub suggests `main`, so change the base branch.

## Versions

FastVPN uses [Semantic Versioning](https://semver.org):

| Change | Example | Version |
| --- | --- | --- |
| Breaks commands, options, JSON fields, exit codes, or settings | Removing an option | Major: 3.0.0 |
| Adds something | A new command | Minor: 2.1.0 |
| Fixes something | A bug fix | Patch: 2.0.1 |

The version is set only in `pyproject.toml`. Tags are the version with a `v` in front, such as `v2.1.0`.

## Releasing

For maintainers. Using 2.1.0 as the example:

1. On `develop`, set the version. This also updates `uv.lock`:

   ```bash
   uv version --bump minor      # or major, or patch
   ```

2. In `CHANGELOG.md`, add `## [2.1.0] - YYYY-MM-DD` below `## [Unreleased]`, so the unreleased notes fall under it. Update the links at the end of the file. In `README.md`, update the version in the `uv tool install` command.

3. Check it, then open a pull request from `develop` into `main`. Merge it with a merge commit, not a squash, so the branches stay in step:

   ```bash
   uv run pytest
   uv run scripts/release_notes.py v2.1.0
   ```

4. Tag `main` and push the tag:

   ```bash
   git switch main && git pull
   git tag -a v2.1.0 -m "FastVPN 2.1.0"
   git push origin v2.1.0
   ```

The [release workflow](.github/workflows/release.yml) then checks that the tag is on `main` and matches the version and changelog, runs the tests, and publishes a GitHub release with the changelog text, the packages, and their checksums. If a check fails, nothing is published.

A version such as `2.1.0rc1` is published as a pre-release.

> [!IMPORTANT]
> Never move or reuse a published tag. If a release is broken, publish a new patch version.

To check that a downloaded file was built by this repository:

```bash
gh attestation verify fastvpn-2.1.0-py3-none-any.whl --repo 0xdolan/FastVPN
```

This needs GitHub CLI 2.49 or newer.
