# Security

OpenVPN needs root to create a tunnel. FastVPN keeps everything else out of root's reach and treats downloaded profiles as untrusted.

## Credentials

- They are stored in `.env`, as plain text, readable only by you (`0600`). `connect` tightens the permissions if they are too open. Anyone who can run programs as you, or as root, can still read the file.
- They are never on a command line, in an environment variable given to OpenVPN, in a FastVPN log, or in a temporary file. OpenVPN asks for them over a private socket and is told not to keep the password in memory.
- `.env` is read as plain text. Nothing in it is expanded or run.
- `creds set` asks with the password hidden. No option accepts a password, because other users can see command lines.
- To store nothing, use `fastvpn connect --ask`.

Git ignores `.env`, `*.env`, the old `credentials.txt`, profiles, and zips. If a password was ever committed, change it: deleting the file does not remove it from the history.

## Profiles

An OpenVPN profile can tell OpenVPN to run programs, load plugins, or read and write files, all as root. So before every connection:

1. The profile is checked against a list of allowed settings. Anything else is refused, including scripts, plugins, and paths to files. Keys and certificates must be inside the profile.
2. The text that passed the check is sent to OpenVPN directly. Root never opens the file, so changing it after the check has no effect.

`fastvpn show NAME` gives the result of the check. `fetch` and `import` run it too, and save only profiles that pass. They also:

- accept only `https` addresses, including after a redirect;
- refuse archive entries that try to write outside the profiles folder, and files that are too large;
- replace files in one step, without following links.

The provider does not publish signatures for its lists, so you are trusting HTTPS and the provider's site.

## Running as root

- Only OpenVPN runs with `sudo`. FastVPN itself runs as you.
- `sudo` is used only with an OpenVPN program that other users cannot change.
- The control socket is in a private folder and accepts only your user. That is why disconnecting needs no `sudo`.
- Arguments after `--` go to OpenVPN as you wrote them, so use only ones you understand. Those that would replace the settings above are refused.

## What the VPN covers

- **IPv6** is blocked while connected, so it cannot bypass the tunnel. With `--ipv6 allow`, IPv6 may use your normal connection.
- **DNS** is set by OpenVPN's own helper. `fastvpn doctor` tells you if there is none, in which case DNS lookups may use your normal connection.
- **No kill switch.** Traffic stays in the tunnel while OpenVPN reconnects. If OpenVPN stops or is killed, your normal connection returns. If that would put you at risk, add firewall rules that allow only the tunnel.

## Logs

Log files are `0600` in a `0700` folder. Usernames and passwords are removed before writing, and control characters are escaped, so a server cannot forge log lines. Logs do hold the servers you used and the times.

OpenVPN also writes to the system journal, which FastVPN does not control. It can include your **username**, but not your password. Administrators of the computer can read it: `journalctl -t fastvpn`.

## Outside services

| Contacted | When |
| --- | --- |
| The VPN server | `connect`, `ping`, `--fastest`, `doctor --online` |
| `vpn.ncapi.io` (server lists) | `fetch`, `setup`, `doctor --online` |
| `ipinfo.io` | `ip` |

There is no telemetry.

## Reporting a problem

Please report security problems privately to the author listed in `pyproject.toml`, not in a public issue.
