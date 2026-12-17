"""Find and stop OpenVPN processes that FastVPN does not supervise."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from fastvpn.errors import FastVPNError
from fastvpn.logs import clean_text
from fastvpn.vpn.openvpn import sudo_binary


def openvpn_processes(proc: Path = Path("/proc")) -> list[dict[str, object]]:
    """List processes whose executable name is openvpn, read from /proc."""
    found: list[dict[str, object]] = []
    for entry in proc.iterdir() if proc.is_dir() else ():
        if not entry.name.isdigit():
            continue
        try:
            if (entry / "comm").read_text().strip() != "openvpn":
                continue
            arguments = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue  # It exited, or it is hidden from us.
        words = [clean_text(item.decode("utf-8", "replace")) for item in arguments if item]
        config = words[words.index("--config") + 1] if "--config" in words[:-1] else ""
        found.append({"pid": int(entry.name), "config": config})
    return sorted(found, key=lambda item: int(str(item["pid"])))


def kill_openvpn(pids: list[int], *, force: bool) -> None:
    """Signal ``pids``, after checking again that each one is OpenVPN."""
    running = {item["pid"] for item in openvpn_processes()}
    targets = [str(pid) for pid in pids if pid in running]
    if not targets:
        return
    command = ["/bin/kill", "-KILL" if force else "-TERM", *targets]
    if os.geteuid() != 0:
        command.insert(0, sudo_binary())
    if subprocess.run(command, check=False).returncode != 0:
        raise FastVPNError("Could not stop OpenVPN. sudo may have refused.")
