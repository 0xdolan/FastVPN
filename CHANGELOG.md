# Changelog

All notable changes to FastVPN. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.0.1] - 2026-12-16

### Changed

- Python 3.15 is tested and is the default for development. Python 3.12 is still the oldest supported version.
- The README installs FastVPN with `uv tool install`, which needs no alias or PATH line.

### Fixed

- Country flags in GNOME Terminal, Ptyxis, Terminator, and Tilix, which showed two boxed letters. `fastvpn setup` and `fastvpn doctor --fix` install a small flag font for them.

## [2.0.0] - 2026-12-16

See "Upgrading from 1.x" in the README before you update.

### Added

- Credentials and defaults in `.env`, with a template in `.env.example`.
- `setup`, `reconnect`, `ping`, `ip`, `show`, `logs`, `report`, and `paths` commands.
- Background connections (`-b`), and `--fastest`, `--random`, and `--first` to choose a server.
- Places without quotes, such as `fastvpn connect new york`.
- Flag, city code, and country code of the server, such as `🇲🇽 Queretaro (QRO), Mexico (MX)`.
- JSON, CSV, and plain output, and documented exit codes.
- Private, rotating text and JSON logs, with usernames and passwords removed.
- `doctor --online` and `doctor --fix`.

### Changed

- New profiles go in `profiles/`. Existing `tcp/` and `udp/` folders still work.
- `fetch` and `import` update installed profiles unless you add `--keep-existing`.
- `disconnect` no longer needs `sudo`.

### Removed

- `credentials.txt` and credential profiles.
- The `--credentials`, `--profile`, `--no-auth`, `--config-dir`, `--query`, `--pick`, and `--ovpn-arg` options, `connect -f`, `import --dest` and `--force`, and the `version` and `download` commands.

### Security

- Credentials reach OpenVPN over a private socket, never in its arguments or in a temporary file.
- Profiles that could run programs or read files are refused, and root never opens a profile file.
- IPv6 is blocked while connected, unless you allow it.
- Downloads accept only HTTPS, and archives cannot write outside the profiles folder.

## [1.0.0] - 2026-09-22

### Added

- The `fastvpn` command, which replaces the original connection script, to list, fetch, import, and connect profiles.

[Unreleased]: https://github.com/0xdolan/FastVPN/compare/v2.0.1...HEAD
[2.0.1]: https://github.com/0xdolan/FastVPN/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/0xdolan/FastVPN/releases/tag/v2.0.0
[1.0.0]: https://github.com/0xdolan/FastVPN/tree/bf0521b
