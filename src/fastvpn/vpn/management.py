"""Client for OpenVPN's management interface on a private unix socket."""

from __future__ import annotations

import select
import socket
import time
from dataclasses import dataclass
from pathlib import Path

from fastvpn.errors import ConnectError
from fastvpn.logs import clean_text

_MAX_BUFFER = 1024 * 1024


@dataclass(frozen=True)
class Event:
    """``kind`` is state, bytes, password, auth-failed, hold, log, fatal, reply, error, or other."""

    kind: str
    text: str = ""
    fields: tuple[str, ...] = ()


class ManagementClient:
    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._buffer = b""
        self.closed = False

    @classmethod
    def connect(cls, path: Path, *, timeout: float = 5.0) -> ManagementClient:
        deadline = time.monotonic() + timeout
        while True:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                sock.settimeout(5)
                sock.connect(str(path))
                return cls(sock)
            except OSError as exc:
                sock.close()
                if time.monotonic() >= deadline:
                    raise ConnectError(f"OpenVPN's control socket did not answer: {exc.strerror or exc}") from None
                time.sleep(0.1)

    def send(self, command: str) -> None:
        if "\n" in command or "\r" in command:
            raise ValueError("management commands are single lines")
        try:
            self._sock.sendall(command.encode() + b"\n")
        except OSError:
            self.closed = True

    def send_credentials(self, realm: str, username: str, password: str) -> None:
        self.send(f"username {quote(realm)} {quote(username)}")
        self.send(f"password {quote(realm)} {quote(password)}")

    def poll(self, timeout: float) -> list[Event]:
        """Wait up to ``timeout`` seconds and return what arrived."""
        if self.closed:
            return []
        try:
            ready, _, _ = select.select([self._sock], [], [], timeout)
            if not ready:
                return []
            chunk = self._sock.recv(64 * 1024)
        except OSError:
            chunk = b""
        if not chunk:
            self.closed = True
            return []
        self._buffer += chunk
        *lines, self._buffer = self._buffer.split(b"\n")
        if len(self._buffer) > _MAX_BUFFER:
            self._buffer = b""
        return [parse_line(line.decode("utf-8", "replace")) for line in lines if line.strip()]

    def close(self) -> None:
        self._sock.close()


def quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def parse_line(raw: str) -> Event:
    line = clean_text(raw)
    if line.startswith(">"):
        kind, _, rest = line[1:].partition(":")
        if kind == "STATE":
            return Event("state", rest, tuple(rest.split(",")))
        if kind == "BYTECOUNT":
            return Event("bytes", rest, tuple(rest.split(",")))
        if kind == "LOG":
            return _log_event(rest)
        if kind == "PASSWORD":
            realm = rest.split("'")[1] if rest.count("'") >= 2 else ""
            if rest.startswith("Verification Failed"):
                return Event("auth-failed", rest, (realm,))
            if rest.startswith("Need"):
                return Event("password", rest, (realm, "username" if "username" in rest else "password"))
            return Event("other", "")  # Auth-Token lines hold a live secret, so drop the text.
        if kind == "HOLD":
            return Event("hold", rest)
        if kind == "FATAL":
            return Event("fatal", rest)
        return Event("other", line)
    if line.startswith("ERROR:"):
        return Event("error", line.removeprefix("ERROR:").strip())
    if line.split(",", 1)[0].isdigit():  # History printed by "log on all".
        return _log_event(line)
    return Event("reply", line)


def _log_event(text: str) -> Event:
    parts = text.split(",", 2)
    if len(parts) < 3:
        return Event("log", text, ("",))
    return Event("log", parts[2], (parts[1],))
