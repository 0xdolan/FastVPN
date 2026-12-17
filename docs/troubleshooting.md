# Troubleshooting

Start here:

```bash
fastvpn doctor --online
fastvpn logs --session last
```

## Common problems

| What you see | What to do |
| --- | --- |
| `fastvpn: command not found` | `uv tool update-shell`, then open a new terminal |
| No flag next to the country, or two boxed letters | `fastvpn doctor --fix`, then close every window of the terminal and open it again. GNOME Terminal, Ptyxis, Terminator, and Tilix cannot draw flag emoji, so this installs a small font for them in `~/.local/share/fonts` |
| An old version runs | `uv tool upgrade fastvpn`, then `fastvpn --version`. If it is still old, `type fastvpn` shows whether an alias is in the way |
| No credentials found | `fastvpn creds set` |
| Username or password rejected (exit code 3) | Use the VPN username and password from your FastVPN account. Then `fastvpn creds set`. `fastvpn creds show` tells you which file is used |
| The password has `#`, quotes, or spaces | Put it in single quotes in `.env`, or let `fastvpn creds set` write it |
| The wrong account is used | `FASTVPN_USERNAME` in your shell wins over `.env`. Check with `fastvpn creds show` |
| No VPN profiles are installed | `fastvpn fetch` |
| No profile matches | `fastvpn list --summary` shows what there is |
| The profile was refused | `fastvpn show NAME` gives the reason. Run `fastvpn fetch` for a fresh copy |
| `sudo` asks for a password | It wants your login password, not the VPN one |
| Already connected | `fastvpn disconnect`, or add `--replace` |
| The connection times out (exit code 4) | Try `--fastest`, or the other protocol: `-p tcp` often works where UDP is blocked |
| OpenVPN did not stop | `fastvpn disconnect --force` |
| Letters or boxes instead of a flag | Install an emoji font, such as `sudo apt install fonts-noto-color-emoji`, and reopen the terminal. Some terminals cannot show flags |
| Connected, but names do not resolve | See [DNS](#dns) |
| Connected, but some sites fail | See [IPv6](#ipv6) |

## DNS

`fastvpn doctor` has a "DNS setup" line. If it reports a problem on Debian or Ubuntu with an OpenVPN older than 2.7:

```bash
sudo apt install openvpn-systemd-resolved
```

Then reconnect. While connected, `resolvectl status` should list DNS servers for the tunnel.

## IPv6

IPv6 is blocked while connected, and most sites then use IPv4. If a network or service needs IPv6, `fastvpn connect de --ipv6 allow` leaves it on. IPv6 traffic may then bypass the VPN.

## Is my traffic using the VPN?

```bash
fastvpn status    # look at the routing lines
fastvpn ip        # should show the VPN's country
```

A "virtual" server is hosted in a different country from its label, so some services show another location.

## Logs

Both files hold the same entries, in `~/.local/state/fastvpn/logs/`:

| File | For |
| --- | --- |
| `fastvpn.log` | Reading |
| `fastvpn.jsonl` | Tools. One JSON object per line |

Each file is rotated at 2 MB and four older copies are kept. Every JSON entry has the same fields:

| Field | Meaning |
| --- | --- |
| `ts` | Time, with the time zone |
| `level` | `debug`, `info`, `warning`, or `error` |
| `event` | What happened, for example `command.failed`, `session.timeout`, or `openvpn` |
| `run` | One run of the program |
| `session` | One connection, or `null` |
| `pid` | Process number |
| `message` | Text |
| `data` | Details, such as an exit code |

```bash
# Failures, newest last
fastvpn logs -n 0 --level error --format json | jq -r '[.ts, .event, .message] | @tsv'
```

OpenVPN's own messages are included. They are also in the system journal, even if FastVPN was stopped: `journalctl -t fastvpn`.

## Asking for help

```bash
fastvpn report -o report.txt
```

The report has the checks and the last 200 log entries, with your VPN username, login name, home folder, and computer name removed. Server names and IP addresses stay. Read it before you share it.
