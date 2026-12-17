"""Check the installation and say how to repair it."""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import socket
import stat
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

from rich.text import Text

from fastvpn.audit import read_profile
from fastvpn.catalog import load_servers
from fastvpn.cli.context import Context
from fastvpn.credentials import env_path, load_env, resolve_credentials, settings
from fastvpn.envfile import lock_env_file
from fastvpn.errors import EXIT_ERROR, EXIT_OK, FastVPNError
from fastvpn.fetch import SOURCES
from fastvpn.flags import font_installed, install_font, needs_font
from fastvpn.logs import log
from fastvpn.network import check_routing, ipv6_enabled, measure
from fastvpn.paths import private_directory
from fastvpn.vpn.openvpn import MINIMUM_VERSION, NATIVE_DNS_VERSION, dns_script, find_openvpn, openvpn_version, root_controlled, sudo_binary
from fastvpn.vpn.processes import openvpn_processes
from fastvpn.vpn.session import current_session

CHECK_COLUMNS = (("status", "Result"), ("name", "Check"), ("detail", "Detail"), ("fix", "What to do"))
Check = dict[str, str]


def _check(status: str, name: str, detail: str, fix: str = "") -> Check:
    return {"status": status, "name": name, "detail": detail, "fix": fix}


def doctor(ctx: Context, args: argparse.Namespace) -> int:
    if args.fix and not ctx.dry_run:
        _repair(ctx)
    checks = run_checks(ctx, online=args.online)
    failed = sum(item["status"] == "fail" for item in checks)
    warned = sum(item["status"] == "warn" for item in checks)
    for item in checks:
        if item["status"] in {"fail", "warn"}:
            log.write("error" if item["status"] == "fail" else "warning", "doctor.check", f"{item['name']}: {item['detail']}", {})
    rows, columns = checks, CHECK_COLUMNS
    if ctx.human:
        rows = [{**item, "detail": "\n→ ".join(filter(None, (item["detail"], item["fix"])))} for item in checks]
        columns = CHECK_COLUMNS[:3]
    ctx.records(rows, columns, title="FastVPN checks", empty="", payload={"ok": not failed, "checks": checks})
    if ctx.human:
        if failed:
            ctx.err.print(Text(f"{failed} problem(s) to fix, {warned} warning(s).", style="err"))
        else:
            ctx.note(f"Ready to connect. {warned} warning(s)." if warned else "Ready to connect.", "ok")
    return EXIT_ERROR if failed else EXIT_OK


def _repair(ctx: Context) -> None:
    path = env_path(ctx.paths, ctx.env_file)
    if path is not None and path.is_file() and lock_env_file(path):
        ctx.note(f"Locked {path} (0600)", "ok")
    for directory in (ctx.paths.state_dir, ctx.paths.log_dir, ctx.paths.runtime_dir):
        private_directory(directory)
    if needs_font():
        try:
            if install_font():
                ctx.note("Installed the flag font. Close every window of this terminal and open it again to see flags.", "ok")
        except (OSError, subprocess.SubprocessError) as exc:
            ctx.warn(f"Could not install the flag font: {exc}")


def run_checks(ctx: Context, *, online: bool = False) -> list[Check]:
    checks = [
        _check("ok" if sys.version_info >= (3, 12) else "fail", "Python", platform.python_version()),
        *_openvpn(), _privileges(), _tunnel_device(), *_credentials(ctx), _profiles(ctx), *_folders(ctx), _ipv6(ctx), *_flags(), *_session(ctx),
    ]
    return [*checks, *_online(ctx)] if online else checks


def _openvpn() -> Iterator[Check]:
    try:
        binary = find_openvpn()
    except FastVPNError as exc:
        yield _check("fail", "OpenVPN", str(exc), exc.hint or "")
        return
    version = openvpn_version(binary)
    text = ".".join(map(str, version)) if version else "unknown version"
    if version and version < MINIMUM_VERSION:
        yield _check("fail", "OpenVPN", f"{text} is too old", "Install OpenVPN 2.5 or newer")
    elif not root_controlled(binary):
        yield _check("fail", "OpenVPN", f"{binary} can be changed by non-root users", "Install it from your distribution")
    else:
        yield _check("ok" if version else "warn", "OpenVPN", f"{text} at {binary}")
    if version and version >= NATIVE_DNS_VERSION:
        yield _check("ok", "DNS setup", "handled by OpenVPN")
    elif script := dns_script():
        yield _check("ok", "DNS setup", script)
    else:
        yield _check("warn", "DNS setup", "no DNS script was found, so DNS may bypass the VPN", "Install openvpn-systemd-resolved, or OpenVPN 2.7")


def _privileges() -> Check:
    if os.geteuid() == 0:
        return _check("warn", "Root access", "running as root", "Run fastvpn as your own user. Only OpenVPN needs root")
    try:
        return _check("ok", "Root access", f"{sudo_binary()} starts OpenVPN")
    except FastVPNError as exc:
        return _check("fail", "Root access", str(exc), "Install sudo")


def _tunnel_device() -> Check:
    if Path("/dev/net/tun").exists():
        return _check("ok", "Tunnel device", "/dev/net/tun")
    return _check("fail", "Tunnel device", "/dev/net/tun is missing", "Run: sudo modprobe tun")


def _credentials(ctx: Context) -> Iterator[Check]:
    path = env_path(ctx.paths, ctx.env_file)
    try:
        login = resolve_credentials(ctx.paths, explicit=ctx.env_file)
    except FastVPNError as exc:
        yield _check("fail", "Credentials", str(exc), exc.hint or "")
    else:
        yield _check("ok", "Credentials", f"username and password from {login.path or login.source}")
    if path is not None and path.is_file():
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode & 0o077:
            yield _check("fail", "Env file access", f"other users can open it ({mode:03o})", "Run: fastvpn creds lock")
        else:
            yield _check("ok", "Env file access", f"only you ({mode:03o})")
        if _in_git(path):
            yield _check("fail", "Env file in git", f"{path.name} is tracked by git", f"Run: git rm --cached {path.name}   then change the password")
    for name in ("credentials.txt", "credentials.json"):
        if (ctx.paths.root / name).is_file():
            yield _check("warn", "Old credentials", f"{name} is no longer used and may hold a password", f"Move it to .env, then delete {name}")


def _in_git(path: Path) -> bool:
    git = shutil.which("git")
    if git is None:
        return False
    done = subprocess.run([git, "-C", str(path.parent), "ls-files", "--error-unmatch", "--", path.name], capture_output=True, check=False, timeout=10)
    return done.returncode == 0


def _profiles(ctx: Context) -> Check:
    servers = load_servers(ctx.paths)
    if not servers:
        return _check("fail", "Profiles", "none installed", "Run: fastvpn fetch   (or fastvpn import)")
    unsafe = [server.filename for server in servers if not read_profile(server.path).ok]
    if unsafe:
        more = f" and {len(unsafe) - 1} more" if len(unsafe) > 1 else ""
        return _check("warn", "Profiles", f"{len(unsafe)} of {len(servers)} fail the safety check: {unsafe[0]}{more}", "Run: fastvpn fetch")
    return _check("ok", "Profiles", f"{len(servers)} installed, all pass the safety check")


def _folders(ctx: Context) -> Iterator[Check]:
    for name, directory in (("Log folder", ctx.paths.log_dir), ("Runtime folder", ctx.paths.runtime_dir)):
        if not directory.exists():
            yield _check("info", name, f"{directory} is created when needed")
        elif directory.stat().st_uid != os.getuid() or stat.S_IMODE(directory.stat().st_mode) & 0o077:
            yield _check("fail", name, f"{directory} is not private to you", "Run: fastvpn doctor --fix")
        else:
            yield _check("ok", name, str(directory))
    if log.failure:
        yield _check("fail", "Log writing", log.failure, "Check free space and the owner of the log folder")


def _ipv6(ctx: Context) -> Check:
    try:
        choice = settings(load_env(ctx.paths, ctx.env_file)).get("FASTVPN_IPV6", "block").lower()
    except FastVPNError:
        choice = "block"
    if not ipv6_enabled():
        return _check("ok", "IPv6", "not in use on this computer")
    if choice == "allow":
        return _check("warn", "IPv6", "allowed, so it can bypass the VPN", "Remove FASTVPN_IPV6=allow")
    return _check("ok", "IPv6", "blocked while connected")


def _flags() -> Iterator[Check]:
    if needs_font() and not font_installed():
        yield _check("info", "Country flags", "this terminal needs a small font to show them", "Run: fastvpn doctor --fix")


def _session(ctx: Context) -> Iterator[Check]:
    info, supervised = current_session(ctx.paths)
    running = openvpn_processes()
    if info is None:
        yield _check("info", "Connection", "not connected")
        if running:
            pids = ", ".join(str(item["pid"]) for item in running)
            yield _check("warn", "Other OpenVPN", f"pid {pids} was not started by FastVPN", "Run: fastvpn disconnect --all")
        return
    if not supervised:
        yield _check("warn", "Connection", "OpenVPN runs without its supervisor", "Run: fastvpn reconnect")
    elif info.state != "CONNECTED":
        yield _check("info", "Connection", info.state.lower())
    else:
        routing = check_routing(info.tunnel_ip)
        leaks = [name for name, key in (("IPv4", "ipv4"), ("IPv6", "ipv6")) if routing[key] == "direct"]
        if leaks:
            yield _check("fail", "Connection", f"connected, but {' and '.join(leaks)} bypasses the VPN", "Run: fastvpn reconnect")
        else:
            yield _check("ok", "Connection", "connected, traffic goes through the VPN")


def _online(ctx: Context) -> Iterator[Check]:
    host = SOURCES["grouped"].split("/")[2]
    try:
        socket.getaddrinfo(host, 443)
        yield _check("ok", "DNS lookup", host)
    except OSError as exc:
        yield _check("fail", "DNS lookup", f"{host}: {exc}", "Check your internet connection and DNS")
        return
    request = urllib.request.Request(SOURCES["grouped"], method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            yield _check("ok", "Download site", f"HTTP {response.status}")
    except (urllib.error.URLError, OSError) as exc:
        yield _check("warn", "Download site", str(getattr(exc, "reason", exc)), "Use a zip from your account: fastvpn import FILE")
    servers = load_servers(ctx.paths)[:5]
    if servers:
        server, latency = measure(servers)[0]
        if latency is None:
            yield _check("fail", "VPN servers", "no answer from 5 servers", "A firewall may block them")
        else:
            yield _check("ok", "VPN servers", f"{server.location} answered in {latency:.0f} ms")
