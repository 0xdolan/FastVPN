"""Latency probes, routing checks, and the public IP lookup."""

from __future__ import annotations

import ipaddress
import json
import re
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastvpn.audit import read_profile
from fastvpn.errors import FastVPNError
from fastvpn.logs import clean_text
from fastvpn.models import Server

IP_SERVICE = "https://ipinfo.io/json"
_SYSTEM_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
# Only used to ask the kernel which interface it would pick. Nothing is sent.
_ROUTE_PROBES = {4: "1.1.1.1", 6: "2606:4700:4700::1111"}


def measure(servers: list[Server], *, timeout: float = 2.0, attempts: int = 2) -> list[tuple[Server, float | None]]:
    """Time a TCP handshake to each location. Fastest first, unreachable last.

    UDP does not answer unauthenticated probes, so UDP locations are timed on
    TCP port 443 of the same host.
    """

    def probe(server: Server) -> tuple[Server, float | None]:
        remotes = read_profile(server.path).remotes
        best: float | None = None
        for remote in remotes[:attempts]:
            port = int(remote["port"]) if server.protocol == "tcp" and remote["port"] else 443
            started = time.perf_counter()
            try:
                # Resolve first, so DNS time does not count as latency.
                family, kind, proto, _name, address = socket.getaddrinfo(
                    remote["host"], port, type=socket.SOCK_STREAM
                )[0]
                with socket.socket(family, kind, proto) as sock:
                    sock.settimeout(timeout)
                    started = time.perf_counter()
                    sock.connect(address)
            except OSError:
                continue
            elapsed = (time.perf_counter() - started) * 1000
            best = elapsed if best is None else min(best, elapsed)
        return server, best

    if not servers:
        return []
    with ThreadPoolExecutor(max_workers=min(32, len(servers))) as pool:
        results = list(pool.map(probe, servers))
    return sorted(results, key=lambda item: (item[1] is None, item[1] or 0.0))


def route_device(version: int = 4) -> str | None:
    """The interface that internet traffic uses right now, or None without a route."""
    ip = shutil.which("ip", path=_SYSTEM_PATH)
    if ip is None:
        return None
    done = subprocess.run(
        [ip, f"-{version}", "-o", "route", "get", _ROUTE_PROBES[version]],
        capture_output=True, text=True, check=False, timeout=5,
    )
    match = re.search(r"\bdev (\S+)", done.stdout)
    if done.returncode != 0 or match is None or match.group(1) == "lo":
        return None
    return match.group(1)


def dns_servers(device: str) -> list[str] | None:
    """DNS servers systemd-resolved uses for ``device``. None when it is not in use."""
    tool = shutil.which("resolvectl")
    if tool is None or not Path("/run/systemd/resolve").is_dir():
        return None
    done = subprocess.run([tool, "dns", device], capture_output=True, text=True, check=False, timeout=5)
    if done.returncode != 0:
        return None
    return done.stdout.partition(":")[2].split()


def device_for_address(address: str) -> str | None:
    """The interface that owns ``address``; this is how the tunnel device is identified."""
    ip = shutil.which("ip", path=_SYSTEM_PATH)
    if ip is None or not address:
        return None
    done = subprocess.run([ip, "-o", "addr", "show"], capture_output=True, text=True, check=False, timeout=5)
    for line in done.stdout.splitlines():
        fields = line.split()
        if len(fields) > 3 and fields[3].split("/")[0] == address:
            return fields[1]
    return None


def check_routing(tunnel_ip: str) -> dict[str, object]:
    """Compare where traffic goes with where it should go. Sends no packets."""
    device = device_for_address(tunnel_ip)
    ipv6 = route_device(6)
    return {
        "device": device,
        "ipv4": "tunnel" if device and route_device(4) == device else "direct",
        "ipv6": "none" if ipv6 is None else "tunnel" if ipv6 == device else "direct",
        "dns": dns_servers(device) if device else None,
    }


def ipv6_enabled() -> bool:
    try:
        disabled = Path("/proc/sys/net/ipv6/conf/all/disable_ipv6").read_text().strip() != "0"
        return not disabled and bool(Path("/proc/net/if_inet6").read_text().strip())
    except OSError:
        return False


def public_ip() -> dict[str, str]:
    request = urllib.request.Request(IP_SERVICE, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.loads(response.read(64 * 1024))
        address = str(ipaddress.ip_address(payload["ip"]))
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as exc:
        raise FastVPNError(f"Could not look up the public IP: {getattr(exc, 'reason', exc)}") from None
    details = {key: clean_text(payload.get(key, "")) for key in ("city", "region", "country", "org")}
    return {"ip": address, **details}
