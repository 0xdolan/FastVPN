"""Locate OpenVPN and build the command that starts it."""

from __future__ import annotations

import os
import pwd
import re
import shutil
import stat
import subprocess
from pathlib import Path

from fastvpn.errors import FastVPNError

_TRUSTED_PATH = "/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/sbin:/usr/local/bin"
_DNS_SCRIPTS = ("/etc/openvpn/update-systemd-resolved", "/etc/openvpn/update-resolv-conf")
MINIMUM_VERSION = (2, 5)
NATIVE_DNS_VERSION = (2, 7)

# Pass-through arguments may tune OpenVPN but not replace what FastVPN controls.
_RESERVED = ("management", "config", "daemon", "auth-user-pass", "askpass", "log", "syslog", "cd", "chroot")


def find_openvpn(explicit: str | None = None) -> Path:
    if explicit:
        path = Path(explicit).expanduser().absolute()
        if not path.is_file() or not os.access(path, os.X_OK):
            raise FastVPNError(f"The OpenVPN binary is not executable: {explicit}")
        return path
    found = shutil.which("openvpn", path=_TRUSTED_PATH) or shutil.which("openvpn")
    if not found:
        raise FastVPNError(
            "OpenVPN is not installed.",
            hint="Debian/Ubuntu: sudo apt install openvpn   Fedora: sudo dnf install openvpn   Arch: sudo pacman -S openvpn",
        )
    return Path(found)


def openvpn_version(binary: Path) -> tuple[int, int, int] | None:
    try:
        done = subprocess.run([str(binary), "--version"], capture_output=True, text=True, check=False, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.match(r"OpenVPN (\d+)\.(\d+)(?:\.(\d+))?", done.stdout)
    return (int(match[1]), int(match[2]), int(match[3] or 0)) if match else None


def root_controlled(path: Path) -> bool:
    """True when only root can change ``path`` or swap it for something else."""
    resolved = path.resolve()
    for item in (resolved, *resolved.parents):
        info = item.stat()
        if info.st_uid != 0 or stat.S_IMODE(info.st_mode) & 0o022:
            return False
    return True


def needs_sudo(*, forced: bool, disabled: bool) -> bool:
    return not disabled and (forced or os.geteuid() != 0)


def sudo_binary() -> str:
    found = shutil.which("sudo", path=_TRUSTED_PATH)
    if found is None:
        raise FastVPNError("sudo was not found. Run this as root, or pass --no-sudo to try without it.")
    return found


def dns_arguments(version: tuple[int, int, int] | None) -> list[str]:
    """OpenVPN 2.7 applies pushed DNS itself. Older versions need the distribution's script."""
    if version is None or version >= NATIVE_DNS_VERSION:
        return []
    script = dns_script()
    if script is None:
        return []
    return ["--script-security", "2", "--up", script, "--down", script, "--down-pre"]


def dns_script() -> str | None:
    for script in _DNS_SCRIPTS:
        if os.access(script, os.X_OK) and root_controlled(Path(script)):
            return script
    return None


def check_extra(extra: list[str]) -> None:
    for item in extra:
        name = item.removeprefix("--")
        if item.startswith("--") and any(name == word or name.startswith(f"{word}-") for word in _RESERVED):
            raise FastVPNError(f"{item} is managed by FastVPN and cannot be passed through.")


def build_command(
    *,
    binary: Path,
    socket: Path,
    sudo: bool,
    block_ipv6: bool,
    version: tuple[int, int, int] | None,
    extra: list[str],
) -> list[str]:
    """Build the OpenVPN command. The profile arrives on stdin, credentials over ``socket``."""
    check_extra(extra)
    if sudo and not root_controlled(binary):
        raise FastVPNError(
            f"{binary} can be changed by users other than root, so it will not be run with sudo.",
            hint="Install OpenVPN from your distribution, or check the owner and mode of that path.",
        )
    command = [sudo_binary()] if sudo else []
    command += [
        str(binary),
        # Defaults a profile may override: move on from dead hosts quickly.
        "--connect-timeout", "15",
        "--connect-retry", "2", "30",
        "--config", "stdin",
        "--daemon", "fastvpn",
        "--management", str(socket), "unix",
        "--management-client-user", pwd.getpwuid(os.getuid()).pw_name,
        "--management-query-passwords",
        "--management-hold",
        "--management-log-cache", "300",
        "--auth-nocache",
        "--auth-retry", "none",
        "--verb", "3",
    ]
    if block_ipv6:
        # The documented recipe: route IPv6 into the tunnel, then refuse it there.
        command += [
            "--ifconfig-ipv6", "fd15:53b6:dead::2/64", "fd15:53b6:dead::1",
            "--redirect-gateway", "ipv6",
            "--block-ipv6",
        ]
    return command + dns_arguments(version) + extra
