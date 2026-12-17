<p align="center">
  <img src="docs/assets/logo.svg" alt="FastVPN" width="340">
</p>

<p align="center">A safe, friendly command line for FastVPN and OpenVPN profiles on Linux.</p>

```bash
fastvpn setup                  # once: credentials, server list, checks
fastvpn connect de --fastest   # the quickest server in Germany
fastvpn disconnect
```

<p align="center">
  <img src="docs/assets/screenshots/status.svg" alt="fastvpn status: connected to Frankfurt, Germany, with IPv4 through the VPN and IPv6 blocked" width="560">
</p>

This is an unofficial tool. FastVPN and its logo belong to their owner, who does not provide or endorse this project.

- **Credentials stay in `.env`.** They go to OpenVPN over a private socket, never on a command line or in a log.
- **Profiles are checked before root sees them.** One that could run a program or read a file is refused.
- **Easy to connect.** Name a country, a city, or a profile, or pick from a table.
- **Useful logs.** One format for people, one JSON format for tools, both with secrets removed.
- **Works in scripts.** JSON, CSV, and plain output, with stable exit codes.

More detail: [all commands](docs/commands.md) · [security](docs/security.md) · [troubleshooting](docs/troubleshooting.md) · [changelog](CHANGELOG.md)

The screenshots show example data, not a real account or connection. IP addresses and usernames are covered.

## Install

You need Linux, OpenVPN 2.5 or newer, `sudo`, and [uv](https://docs.astral.sh/uv/getting-started/installation/). FastVPN runs on Python 3.12 or newer, and uv downloads Python if you don't have it.

```bash
sudo apt install openvpn git      # Debian, Ubuntu. Use your own package manager elsewhere
uv tool install git+https://github.com/0xdolan/FastVPN
fastvpn setup
```

`fastvpn setup` asks for your VPN username and password, downloads the server list, and checks that everything works. After that, go to [Connect](#connect).

The install puts `fastvpn` on your PATH, so it works from any folder. If your shell can't find it, run `uv tool update-shell` and open a new terminal.

| To | Run |
| --- | --- |
| Update, after reading the [changelog](CHANGELOG.md) | `uv tool upgrade fastvpn` |
| Remove | `uv tool uninstall fastvpn` |

Your `.env` and profiles stay in the folders that `fastvpn paths` shows.

### From a copy of the code

Use this to change the code, or to keep `.env` and the profiles in the same folder as the code:

```bash
git clone https://github.com/0xdolan/FastVPN.git ~/FastVPN
uv tool install --editable ~/FastVPN
fastvpn setup
```

To update, run `git -C ~/FastVPN pull`, then `uv tool install --reinstall --editable ~/FastVPN`.

If you added a `fastvpn` alias or PATH line to `~/.zshrc` or `~/.bashrc` for an earlier version, delete it.

## Set up by hand

Skip this if you ran `fastvpn setup`, which does the same three steps.

**1. Credentials.** Use the VPN username and password from your FastVPN account.

```bash
fastvpn creds set                 # asks, hides the password, writes .env as 0600
```

Or, in a copy of the code, copy the template and edit it:

```bash
cp .env.example .env && chmod 600 .env
```

```ini
FASTVPN_USERNAME=your-username
FASTVPN_PASSWORD='your password'
```

Use single quotes if a value has spaces or `#`. Git ignores `.env`.

**2. Server profiles.** Download the current list, or import the zip files you downloaded yourself.

```bash
fastvpn fetch                                  # TCP and UDP, from the provider
fastvpn import                                 # serverListTCP.zip and serverListUDP.zip in this folder
fastvpn import ~/Downloads/serverListTCP.zip   # any zip, folder, or .ovpn file
```

**3. Check.**

```bash
fastvpn doctor
```

## Connect

```bash
fastvpn connect                    # choose from a table
fastvpn connect germany            # a country, by name or code
fastvpn connect new york           # a city
fastvpn connect us miami -p udp    # country and city, UDP only
fastvpn connect de --fastest       # time the matches and use the quickest
fastvpn connect us --random        # any match
fastvpn connect de --fastest -b    # return to the shell once connected
fastvpn connect NCVPN-DE-Berlin-TCP.ovpn
```

Without `-b`, a live panel stays open and Ctrl+C disconnects. With `-b`, the VPN keeps running:

```bash
fastvpn status            # server, addresses, routing, traffic
fastvpn status --watch
fastvpn ip                # the address websites see
fastvpn reconnect         # the last server again
fastvpn disconnect        # no sudo needed
```

The server is shown with its flag, FastVPN's short name for the city, and the country code, such as `🇩🇪 Frankfurt (FRA), Germany (DE)`.

GNOME Terminal, Ptyxis, Terminator, and Tilix cannot draw flag emoji. For them, `fastvpn setup` installs a small flag font in `~/.local/share/fonts`. If you have already set up, run `fastvpn doctor --fix`. Then close every window of the terminal and open it again.

To compare servers before you connect, use `fastvpn ping`:

<img src="docs/assets/screenshots/ping.svg" alt="fastvpn ping: a table of locations, quickest first" width="620">

Shortcuts: `fastvpn -t` (random TCP), `fastvpn -u` (random UDP), `fastvpn -f NAME` (one profile). Add `-b` to any of them.

OpenVPN needs root to create the tunnel, so `sudo` may ask for your **login** password. That is not your VPN password.

> [!WARNING]
> FastVPN has no kill switch. Traffic stays in the tunnel while OpenVPN reconnects by itself, but if OpenVPN stops, your normal connection comes back.

## Commands

| Command | Short | What it does |
| --- | --- | --- |
| `connect [target]` | `up`, `c` | Connect to a country, city, or profile |
| `disconnect` | `down`, `d` | Stop the VPN |
| `reconnect` | | Connect to the last server again |
| `status` | `st` | Server with flag and short names, addresses, routing, and traffic |
| `ip` | | Public IP address |
| `list [text]` | `ls`, `search` | List and filter profiles |
| `show PROFILE` | | One profile and its safety check |
| `ping [text]` | | Time locations and rank them |
| `fetch` | `update` | Download or update the server lists |
| `import [path]` | | Import a `.ovpn` file, folder, or zip |
| `setup` | | Guided first run |
| `creds show`, `set`, `lock` | `credentials` | Manage the credentials in `.env` |
| `doctor` | `check` | Find problems and explain them |
| `logs` | | Read or follow the logs |
| `report` | | A redacted report to share |
| `paths` | | Every file and folder in use |
| `help [command]` | | Help for a command |

Run `fastvpn` alone for an overview. Every option, with examples, is in [docs/commands.md](docs/commands.md).

These options work with every command, before or after its name:

| Option | Meaning |
| --- | --- |
| `--format table\|json\|csv\|plain` | Output format |
| `--env-file FILE` | Use another env file, for example a second account |
| `--root DIR` | Use another folder for `profiles/` and `.env` |
| `--dry-run` | Show what would happen and change nothing |
| `--no-color` | No colour (`NO_COLOR` also works) |
| `-v`, `-q` | More detail, or less |

## Settings

Besides the credentials, `.env` can hold defaults. Command-line options win.

| Key | Values | Meaning |
| --- | --- | --- |
| `FASTVPN_PROTOCOL` | `tcp`, `udp`, `any` | Protocol for `connect` |
| `FASTVPN_COUNTRY` | name or code | Used when you name no place |
| `FASTVPN_CITY` | part of a name | Used when you name no place |
| `FASTVPN_IPV6` | `block` (default), `allow` | IPv6 while connected |

Credentials come from the first of these that applies:

1. `--ask`, typed for one connection
2. `--env-file FILE`
3. `FASTVPN_USERNAME` and `FASTVPN_PASSWORD` in the environment, always as a pair
4. The file named by `FASTVPN_ENV_FILE`
5. `.env` in the project folder
6. `~/.config/fastvpn/.env`

For a second account, keep a second file:

```bash
fastvpn creds set --env-file ~/FastVPN/work.env
fastvpn connect de --env-file ~/FastVPN/work.env
```

## Logs and help with problems

<img src="docs/assets/screenshots/doctor.svg" alt="fastvpn doctor: a table of checks, all passed" width="700">

```bash
fastvpn doctor --online            # also tests DNS, the download site, and a server
fastvpn logs                       # the last 50 lines
fastvpn logs -f                    # follow
fastvpn logs --session last        # only the last connection
fastvpn report -o report.txt       # redacted, for a bug report
```

<img src="docs/assets/screenshots/logs.svg" alt="fastvpn logs: a connection step by step, with addresses and the username covered">

Logs are in `~/.local/state/fastvpn/logs/`, readable only by you. Common problems and their fixes are in [docs/troubleshooting.md](docs/troubleshooting.md).

## Scripts

```bash
fastvpn connect de --fastest -b -q || exit 1
fastvpn status --format json | jq -r .connected
fastvpn status --format json | jq -r .session.server.city_code    # QRO
fastvpn list --country us --format csv > us.csv
```

| Exit code | Meaning |
| --- | --- |
| 0 | Success. For `status`: connected |
| 1 | Error, nothing found, or not connected |
| 2 | Wrong usage, or a choice is needed |
| 3 | Username or password rejected |
| 4 | Connection failed |
| 130 | Interrupted |

## Folders

```text
FastVPN/
├── .env                 your credentials (ignored by Git)
├── .env.example         the template
├── profiles/            tcp/, udp/, imported/ (ignored by Git)
├── docs/                commands, security, troubleshooting
│   └── assets/          logo and screenshots
├── src/fastvpn/
│   ├── cli/             commands, help, and output
│   ├── vpn/             OpenVPN process, management socket, sessions
│   ├── audit.py         profile safety check
│   ├── envfile.py       .env reader and writer
│   ├── credentials.py   where credentials come from
│   ├── fetch.py         downloads and imports
│   ├── flags.py         country flags
│   ├── logs.py          redacted logs
│   └── assets/          the flag font and its license
├── scripts/             release notes, screenshots, and the flag font
├── tests/
└── .github/             tests and releases on GitHub
```

Outside a checkout, profiles go in `~/.local/share/fastvpn` and credentials in `~/.config/fastvpn/.env`. `fastvpn paths` shows what is in use.

## Upgrading from 1.x

- **Credentials:** `credentials.txt` and credential profiles are no longer read. Run `fastvpn creds set`, then delete the old files.
- **Profiles:** existing `tcp/` and `udp/` folders still work. New ones go in `profiles/`.
- **Unchanged:** `-t`, `-u`, `-f`, and `FASTVPN_ROOT`.

| 1.x | 2.0 |
| --- | --- |
| `--credentials FILE`, `--profile NAME` | `--env-file FILE` |
| `--no-auth` | Removed. The profile decides |
| `--ovpn-arg ARG` | `connect TARGET -- ARG` |
| `--query TEXT`, `connect -f NAME` | `connect TEXT`, `connect NAME` |
| `--pick` | `connect` with no options |
| `download` | `fetch` |
| `import --force` | The default. Use `--keep-existing` to keep old files |
| `import --dest DIR`, `--config-dir DIR` | `--root DIR` |
| `fastvpn version` | `fastvpn --version` |

## Development

```bash
uv sync
uv run pytest
```

## License

[GPL-3.0-or-later](LICENSE). The flag font is made from Google's Noto Color Emoji and keeps its own license, the [SIL Open Font License 1.1](src/fastvpn/assets/FastVPNFlags-LICENSE.txt).
