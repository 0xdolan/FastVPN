# Commands

Every command and option, with examples. The same text is in the program: `fastvpn help`, `fastvpn help connect`, `fastvpn help options`.

<img src="assets/screenshots/overview.svg" alt="fastvpn help: every command, grouped" width="700">

[Options for every command](#options-for-every-command) · [Naming a server](#naming-a-server)

**Connection:** [connect](#connect) · [disconnect](#disconnect) · [reconnect](#reconnect) · [status](#status) · [ip](#ip)
**Servers:** [list](#list) · [show](#show) · [ping](#ping) · [fetch](#fetch) · [import](#import)
**Setup and troubleshooting:** [setup](#setup) · [creds](#creds) · [doctor](#doctor) · [logs](#logs) · [report](#report) · [paths](#paths)

## Options for every command

They can go before or after the command name.

| Option | Meaning |
| --- | --- |
| `--format table` | Coloured tables (default) |
| `--format json` | One JSON document. `logs` prints one object per line |
| `--format csv`, `plain` | Comma-separated with a header, or tab-separated. For commands that show rows |
| `--env-file FILE` | Read credentials and defaults from this file |
| `--root DIR` | Folder that holds `profiles/` and `.env` |
| `--dry-run` | Show what would happen and change nothing |
| `--no-color` | No colour. The `NO_COLOR` variable also works |
| `-v`, `--verbose` | More detail |
| `-q`, `--quiet` | No hints or progress |
| `-h`, `--help` | Help for the command |

`fastvpn --version` prints the version. Results go to standard output. Hints, progress, and errors go to standard error.

## Naming a server

`connect`, `show`, `list`, and `ping` read names the same way. `connect` and `show` first look for an exact profile name or `.ovpn` path. Otherwise, the first of these that matches anything is used:

1. A country name or code: `de`, `germany`, `usa`
2. A city: `berlin`, `new york`
3. The start of a country or city: `ger`
4. Text anywhere in the name: `virtual`
5. Separate words that must all match: `us miami`

These filters work with `connect`, `list`, and `ping`:

| Option | Meaning |
| --- | --- |
| `-c`, `--country NAME` | Country name or code. Repeat it for several |
| `--city NAME` | Part of a city name. Repeat it for several |
| `-p`, `--protocol tcp\|udp\|any` | Protocol |

## connect

Short names: `up`, `c`.

```bash
fastvpn connect                          # choose a country, then a city
fastvpn connect de --fastest
fastvpn connect new york -b
fastvpn connect -c us --city miami -p udp
fastvpn connect -c de -c nl --fastest    # the quickest of two countries
fastvpn connect ./my-server.ovpn
fastvpn connect https://example.com/my-server.ovpn
fastvpn connect de --ask                 # type credentials for this connection only
fastvpn connect nl --replace             # switch from the current server
fastvpn connect us --random --dry-run
fastvpn connect de -- --mute 20          # arguments after -- go to OpenVPN
```

| Option | Meaning |
| --- | --- |
| `--fastest` | Time the matches and use the quickest |
| `--random` | Use any match |
| `--first` | Use the first match in list order |
| `-b`, `--background` | Return to the shell once connected |
| `--replace` | Disconnect the current session first |
| `--ask` | Type the username and password. Nothing is saved |
| `--timeout SEC` | Give up if not connected by then. Default: 90 |
| `--ipv6 block\|allow` | Block IPv6 so it cannot bypass the VPN. Default: `block` |
| `--openvpn PATH` | OpenVPN program to use |
| `--sudo`, `--no-sudo` | Always or never use `sudo`. By default it is used unless you are root |

When several servers match, a terminal shows a table. Type a number, type text to narrow the list, or press Enter for the fastest. In a script, add `--fastest`, `--random`, or `--first`; otherwise the command stops with exit code 2.

**Shortcuts** need no command name:

```bash
fastvpn -t               # random TCP server
fastvpn -u -b            # random UDP server, in the background
fastvpn -f NCVPN-DE-Berlin-TCP
```

## disconnect

Short names: `down`, `d`. It does nothing, successfully, if you are not connected.

```bash
fastvpn disconnect
fastvpn disconnect --force     # kill OpenVPN if it does not respond (sudo)
fastvpn disconnect --all       # also stop OpenVPN that FastVPN did not start (sudo)
fastvpn disconnect --all -y    # without asking
```

> [!CAUTION]
> `--all` also stops other VPNs on this computer that use OpenVPN, such as one for work.

## reconnect

Connects to the last server again. It takes the same connection options as `connect`.

```bash
fastvpn reconnect
fastvpn reconnect -b
```

## status

Short name: `st`. Exit code 0 means connected, 1 means not connected.

```bash
fastvpn status
fastvpn status --watch            # until Ctrl+C
fastvpn status --format json
```

It shows the server with its flag and FastVPN's short names, such as `🇲🇽 Queretaro (QRO), Mexico (MX)`, then the addresses, time connected, and traffic. It also tells you whether IPv4 and IPv6 really go through the tunnel.

## ip

Shows the public address and its location. It asks `ipinfo.io`, so that service sees your address.

```bash
fastvpn ip
fastvpn ip --format json
```

## list

<img src="assets/screenshots/list.svg" alt="fastvpn list germany: a table of four profiles" width="640">

Short names: `ls`, `search`. Exit code 1 means no match.

```bash
fastvpn list
fastvpn list germany
fastvpn list virtual                   # servers hosted in another country
fastvpn list -c us -p udp --limit 10
fastvpn list --summary                 # count by country
fastvpn list --format csv > servers.csv
```

| Option | Meaning |
| --- | --- |
| `--summary` | Count profiles by country |
| `--limit N` | Maximum rows |

JSON output also has `city_code`, FastVPN's short name for the city, such as `BER`. It comes from the server address in the profile, and is `null` for profiles from elsewhere. Use it to read results: `connect` and the filters take country codes and city names, not city codes.

## show

One profile: location with its flag and short names, servers, and the result of the safety check. Exit code 1 means the profile would be refused.

```bash
fastvpn show NCVPN-DE-Berlin-TCP.ovpn
fastvpn show berlin tcp --verbose      # every server and setting
fastvpn show ./my-server.ovpn --format json
```

## ping

Times a TCP connection to each matching location and ranks them. Use it while disconnected: through the VPN, it measures from the VPN server.

```bash
fastvpn ping
fastvpn ping de
fastvpn ping --limit 0         # show every result. The default is 15
```

## fetch

Short name: `update`. Downloads profiles over HTTPS and checks each one before saving it.

```bash
fastvpn fetch                        # TCP and UDP
fastvpn fetch --source tcp           # or udp, or grouped (the default)
fastvpn fetch --prune
fastvpn fetch --dry-run
fastvpn fetch --url https://example.com/servers.zip
```

| Option | Meaning |
| --- | --- |
| `--source grouped\|tcp\|udp` | Which built-in list |
| `--url URL` | An `https` address of a zip or `.ovpn` file |
| `--keep-existing` | Do not update profiles that are already installed |
| `--prune` | Delete provider profiles that the new list no longer has. Your own files are kept |

## import

The same as `fetch`, for files you already have. With no path, it uses the server list zips in the project folder.

```bash
fastvpn import
fastvpn import ~/Downloads/serverListTCP.zip
fastvpn import ~/my-profiles/
fastvpn import office.ovpn
```

It takes `--keep-existing` and `--prune`.

## setup

Asks for credentials, installs profiles, and runs the checks. It is safe to run again.

```bash
fastvpn setup
fastvpn setup --yes      # accept the default answers
```

## creds

Short name: `credentials`. The password is never shown.

```bash
fastvpn creds                # the same as creds show
fastvpn creds show           # where credentials come from, and who can read the file
fastvpn creds set            # ask and save to .env
fastvpn creds lock           # make the env file private (0600)
fastvpn creds set --username alice --password-stdin < password.txt
fastvpn creds set --user     # save to ~/.config/fastvpn/.env
fastvpn creds set --env-file work.env
```

There is no option that takes the password itself, because other programs can read command lines.

## doctor

Short name: `check`. Checks OpenVPN, DNS setup, root access, credentials, file permissions, profiles, and logs.

```bash
fastvpn doctor
fastvpn doctor --online      # also DNS, the download site, and one VPN server
fastvpn doctor --fix         # repair file permissions, and install the flag font if needed
```

## logs

```bash
fastvpn logs                              # the last 50 lines
fastvpn logs -n 200
fastvpn logs -f                           # follow until Ctrl+C
fastvpn logs --session last --level warning
fastvpn logs --format json | jq .event
fastvpn logs --clear                      # delete every log file
```

| Option | Meaning |
| --- | --- |
| `-n`, `--lines N` | Lines to show. 0 shows all |
| `-f`, `--follow` | Keep printing new lines |
| `--level LEVEL` | Lowest level: `debug`, `info`, `warning`, `error` |
| `--session ID` | One session, or `last` |

## report

Checks and the last 200 log entries, with your VPN username, login name, home folder, computer name, and hardware addresses removed. Server names and IP addresses stay, because they help find the problem. Read it before you share it.

```bash
fastvpn report
fastvpn report -o report.txt
```

## paths

Every file and folder in use.

```bash
fastvpn paths
fastvpn paths --format json
```

## Environment variables

The credential and default keys in `.env` also work as environment variables. These choose folders:

| Variable | Meaning |
| --- | --- |
| `FASTVPN_ROOT` | The same as `--root` |
| `FASTVPN_ENV_FILE` | Env file to use. `--env-file` wins |
| `FASTVPN_CONFIG_HOME`, `FASTVPN_DATA_HOME`, `FASTVPN_STATE_HOME`, `FASTVPN_CACHE_HOME` | Replace the standard folders. The matching `XDG_` variables also work |
| `FASTVPN_RUNTIME_DIR` | Folder for the session file and socket |
| `NO_COLOR` | No colour |
