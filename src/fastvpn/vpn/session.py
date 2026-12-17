"""Run one supervised OpenVPN session.

The supervisor is an ordinary process of yours. It holds a lock while the
session is alive, answers OpenVPN over the management socket, writes the logs,
and keeps ``session.json`` current. OpenVPN itself is the only part with root.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import resource
import secrets
import signal
import subprocess
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from fastvpn.credentials import Credentials
from fastvpn.errors import AuthError, ConnectError, FastVPNError
from fastvpn.logs import log
from fastvpn.models import AppPaths, Server
from fastvpn.paths import private_directory, write_private
from fastvpn.vpn.management import Event, ManagementClient
from fastvpn.vpn.processes import openvpn_processes

STATE_LABELS = {
    "STARTING": "Starting OpenVPN",
    "CONNECTING": "Connecting",
    "RESOLVE": "Looking up the server",
    "TCP_CONNECT": "Opening a TCP connection",
    "WAIT": "Waiting for the server",
    "AUTH": "Securing the connection",
    "AUTH_PENDING": "Waiting for approval",
    "GET_CONFIG": "Requesting settings",
    "ASSIGN_IP": "Assigning an address",
    "ADD_ROUTES": "Adding routes",
    "CONNECTED": "Connected",
    "RECONNECTING": "Reconnecting",
    "EXITING": "Disconnecting",
    "DISCONNECTED": "Disconnected",
}
_HINTS = (
    (r"RESOLVE|Cannot resolve host", "The server name did not resolve. Check your internet connection and DNS."),
    (r"refused|timed out|TCP: connect to|unreachable", "The server did not answer. Try another: fastvpn connect --fastest"),
    (r"TLS Error|TLS handshake failed|certificate", "The secure handshake failed. Refresh the profiles with fastvpn fetch, or try --protocol tcp"),
    (r"Cannot (open|ioctl) TUN|TUNSETIFF|Operation not permitted", "The tunnel device could not be created. It needs root and the tun kernel module."),
)


@dataclass
class SessionInfo:
    id: str
    pid: int
    server: dict[str, Any]
    background: bool
    state: str = "STARTING"
    started_at: float = field(default_factory=time.time)
    connected_at: float | None = None
    openvpn_pid: int | None = None
    tunnel_ip: str = ""
    remote_ip: str = ""
    remote_port: str = ""
    bytes_in: int = 0
    bytes_out: int = 0
    reconnects: int = 0
    ipv6_blocked: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SessionInfo:
        known = {key: data[key] for key in cls.__dataclass_fields__ if key in data}
        return cls(**known)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_STOP_SECONDS = 15
Listener = Callable[[SessionInfo, str | None], None]


def _socket(paths: AppPaths) -> Path:
    return paths.runtime_dir / "openvpn.sock"


def _info_file(paths: AppPaths) -> Path:
    return paths.runtime_dir / "session.json"


def _lock(paths: AppPaths) -> int | None:
    """Take the session lock, or return None when a supervisor holds it."""
    private_directory(paths.runtime_dir)
    flags = os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW
    fd = os.open(paths.runtime_dir / "session.lock", flags, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    return fd


def _read_info(paths: AppPaths) -> SessionInfo | None:
    try:
        return SessionInfo.from_dict(json.loads(_info_file(paths).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None


def _forget(paths: AppPaths) -> None:
    _info_file(paths).unlink(missing_ok=True)
    _socket(paths).unlink(missing_ok=True)


def _answers(paths: AppPaths) -> bool:
    if not _socket(paths).exists():
        return False
    try:
        ManagementClient.connect(_socket(paths), timeout=0).close()
    except ConnectError:
        return False
    return True


def _alive(pid: int | None) -> bool:
    """A frozen OpenVPN refuses its socket, so the process has to be checked too."""
    return pid is not None and any(item["pid"] == pid for item in openvpn_processes())


def current_session(paths: AppPaths) -> tuple[SessionInfo | None, bool]:
    """Return the running session and whether its supervisor is alive.

    The lock decides, not the process id, so a reused id is never mistaken for
    a session. OpenVPN without a supervisor is found by its socket or process.
    """
    if not paths.runtime_dir.is_dir():
        return None, False
    fd = _lock(paths)
    if fd is None:
        return _read_info(paths) or SessionInfo("unknown", 0, {}, False), True
    try:
        info = _read_info(paths)
        if _answers(paths) or (info is not None and _alive(info.openvpn_pid)):
            return info or SessionInfo("unknown", 0, {}, True), False
        _forget(paths)
        return None, False
    finally:
        os.close(fd)


def stop_session(paths: AppPaths, *, timeout: float = 20.0) -> SessionInfo | None:
    """Stop the running session without root. Return it, or None if there was none."""
    info, supervised = current_session(paths)
    if info is None:
        return None
    log.session = info.id
    log.info("session.stop", "Disconnect requested", supervised=supervised)
    if supervised:
        if info.pid < 2:
            raise FastVPNError("A connection is still starting. Try again in a moment.")
        try:
            os.kill(info.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    else:
        client = ManagementClient.connect(_socket(paths))
        client.send("signal SIGTERM")
        client.poll(2)
        client.close()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if current_session(paths)[0] is None:
            return info
        time.sleep(0.2)
    raise FastVPNError("OpenVPN did not stop in time.", hint="Try: fastvpn disconnect --force")


class Session:
    def __init__(
        self,
        paths: AppPaths,
        server: Server,
        credentials: Credentials,
        *,
        background: bool = False,
        listener: Listener | None = None,
    ) -> None:
        self.paths = paths
        self.credentials = credentials
        self.info = SessionInfo(secrets.token_hex(4), os.getpid(), server.to_dict(), background)
        self.listener = listener
        self.recent: deque[str] = deque(maxlen=60)
        self.stop_requested = False
        self._auth_failed = False
        self._fatal: str | None = None
        self._client: ManagementClient | None = None
        self._lock_fd: int | None = None

    # Lifecycle

    def start(self, command: list[str], config: str) -> None:
        """Start OpenVPN. sudo may ask for a password on the terminal."""
        socket_path = _socket(self.paths)
        if len(os.fsencode(socket_path)) > 100:
            raise FastVPNError(f"The runtime path is too long for a socket: {self.paths.runtime_dir}")
        existing, _ = current_session(self.paths)
        self._lock_fd = _lock(self.paths) if existing is None else None
        if self._lock_fd is None:
            raise FastVPNError("A VPN session is already running.", hint="Use --replace, or run: fastvpn disconnect")
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))  # No crash dump may contain the password.
        _forget(self.paths)
        log.session = self.info.id
        server = self.info.server
        self.info.ipv6_blocked = "--block-ipv6" in command
        log.info(
            "session.start", "Starting OpenVPN", profile=server["filename"], protocol=server["protocol"],
            background=self.info.background, credentials=self.credentials.source, command=" ".join(command),
        )
        self._save()
        try:
            self._launch(command, config)
            self._client = ManagementClient.connect(socket_path)
        except BaseException:
            self._abort(socket_path)
            raise
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(number, self._on_signal)
        for line in ("pid", "state on", "log on all", "bytecount 2", "hold off", "hold release"):
            self._client.send(line)

    def _launch(self, command: list[str], config: str) -> None:
        environment = {key: value for key, value in os.environ.items() if not key.startswith("FASTVPN_")}
        try:
            done = subprocess.run(
                command, input=config.encode(), stdout=subprocess.PIPE, env=environment, check=False
            )
        except OSError as exc:
            raise ConnectError(f"Could not run {command[0]}: {exc.strerror}") from exc
        output = [log.scrub(line) for line in done.stdout.decode("utf-8", "replace").splitlines() if line.strip()]
        for line in output:
            log.debug("openvpn", line)
        if done.returncode != 0:
            detail = next((line for line in reversed(output) if "error" in line.lower()), output[-1] if output else "")
            log.error("session.launch_failed", detail or "OpenVPN did not start", exit_code=done.returncode)
            raise ConnectError(
                f"OpenVPN did not start (exit {done.returncode}). {detail}".strip(),
                hint=_hint([detail]) or "If sudo refused, check your password. Details: fastvpn logs --session last",
            )

    def _abort(self, socket_path: Path) -> None:
        """Do not leave OpenVPN behind when startup is interrupted."""
        if socket_path.exists():
            try:
                client = ManagementClient.connect(socket_path, timeout=0)
                client.send("signal SIGTERM")
                client.poll(2)
                client.close()
            except ConnectError:
                pass
        self._finish()

    def wait_connected(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while self.info.state != "CONNECTED":
            self._pump(0.5)
            if self._ended():
                self._raise_failure()
            if self.stop_requested:
                self.stop()
                raise KeyboardInterrupt
            if time.monotonic() >= deadline:
                self.stop()
                log.error("session.timeout", f"No connection after {timeout:g} seconds")
                raise ConnectError(
                    f"No connection after {timeout:g} seconds.",
                    hint=_hint(list(self.recent)) or "Try another server: fastvpn connect --fastest",
                )

    def run(self) -> None:
        """Supervise until OpenVPN exits or a stop is requested."""
        while not self._ended():
            if self.stop_requested:
                self.stop()
                return
            self._pump(0.5)
        self._raise_failure()

    def stop(self) -> None:
        if self._client is not None and not self._client.closed:
            self._client.send("signal SIGTERM")
            deadline = time.monotonic() + _STOP_SECONDS
            while not self._client.closed and time.monotonic() < deadline:
                self._pump(0.5)
            if not self._client.closed:
                log.error("session.stuck", f"OpenVPN did not exit within {_STOP_SECONDS} seconds", pid=self.info.openvpn_pid)
                self._finish(forget=False)  # Keep the socket, so disconnect --force can find it.
                return
        self._finish()

    def detach(self) -> int:
        """Move supervision to a background process. Return its process id."""
        ready, announce = os.pipe()
        child = os.fork()
        if child:
            os.close(announce)
            os.read(ready, 1)
            os.close(ready)
            assert self._client is not None and self._lock_fd is not None
            self._client.close()
            os.close(self._lock_fd)
            return child
        status = 1
        try:
            os.setsid()
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
            null = os.open(os.devnull, os.O_RDWR)
            for fd in (0, 1, 2):
                os.dup2(null, fd)
            self.listener = None
            self.info.pid = os.getpid()
            self._save()
            os.write(announce, b"1")
            os.close(announce)
            self.run()
            status = 0
        except FastVPNError as exc:
            log.error("session.failed", str(exc))
        except BaseException as exc:
            log.error("session.crashed", f"{type(exc).__name__}: {exc}")
        finally:
            os._exit(status)

    # Internals

    def _on_signal(self, _number: int, _frame: object) -> None:
        self.stop_requested = True

    def _ended(self) -> bool:
        return self._client is None or self._client.closed

    def _raise_failure(self) -> None:
        stopped = self.info.state == "EXITING" and self.info.connected_at and not self._fatal
        self._finish()
        if self._auth_failed:
            log.error("session.auth_failed", "The server rejected the username or password")
            raise AuthError(
                "The server rejected the username or password.",
                hint="Check them in your .env, or run: fastvpn creds set",
            )
        if stopped:
            return  # Another process asked OpenVPN to stop.
        detail = self._fatal or (self.recent[-1] if self.recent else "no output")
        log.error("session.lost", detail)
        raise ConnectError(
            f"OpenVPN stopped: {detail}",
            hint=_hint([detail, *self.recent]) or "Details: fastvpn logs --session last",
        )

    def _finish(self, *, forget: bool = True) -> None:
        if self._lock_fd is None:
            return
        if self._client is not None:
            self._client.close()
        duration = round(time.time() - self.info.connected_at) if self.info.connected_at else 0
        log.info(
            "session.end", "Session ended", seconds=duration, bytes_in=self.info.bytes_in,
            bytes_out=self.info.bytes_out, reconnects=self.info.reconnects,
        )
        if forget:
            self.info.state = "DISCONNECTED"
            _forget(self.paths)
        os.close(self._lock_fd)
        self._lock_fd = None

    def _save(self) -> None:
        write_private(_info_file(self.paths), json.dumps(self.info.to_dict()).encode())

    def _pump(self, timeout: float) -> None:
        assert self._client is not None
        for event in self._client.poll(timeout):
            self._handle(event)

    def _handle(self, event: Event) -> None:
        assert self._client is not None
        line: str | None = None
        if event.kind == "state":
            self._on_state(event.fields)
        elif event.kind == "bytes" and len(event.fields) == 2:
            self.info.bytes_in, self.info.bytes_out = (int(value) for value in event.fields)
            self._save()
        elif event.kind == "password":
            self._on_password(*event.fields)
        elif event.kind == "auth-failed":
            self._auth_failed = True
        elif event.kind == "hold":
            self._client.send("hold release")
        elif event.kind == "fatal":
            self._fatal = log.scrub(event.text)
            log.error("openvpn.fatal", event.text)
        elif event.kind == "error":
            log.warning("openvpn.command", event.text)
        elif event.kind == "log":
            line = log.scrub(event.text)
            flags = event.fields[0]
            level = "error" if "F" in flags else "warning" if set(flags) & {"W", "N"} else "debug"
            log.write(level, "openvpn", event.text, {})
            self.recent.append(line)
        elif event.kind == "reply" and "pid=" in event.text:
            value = event.text.rpartition("=")[2]
            self.info.openvpn_pid = int(value) if value.isdigit() else None
            self._save()
        if self.listener is not None:
            self.listener(self.info, line)

    def _on_state(self, fields: tuple[str, ...]) -> None:
        padded = [*fields, *[""] * 6]
        name, detail, tunnel, remote, port = padded[1:6]
        if name == "RECONNECTING":
            self.info.reconnects += 1
        if name == "CONNECTED":
            self.info.connected_at = self.info.connected_at or time.time()
            self.info.tunnel_ip, self.info.remote_ip, self.info.remote_port = tunnel, remote, port
        self.info.state = name
        self._save()
        level = "warning" if name == "RECONNECTING" else "info"
        log.write(level, "session.state", STATE_LABELS.get(name, name), {
            "state": name, "detail": detail or None, "tunnel_ip": tunnel or None, "remote_ip": remote or None,
        })

    def _on_password(self, realm: str, wants: str) -> None:
        assert self._client is not None
        if realm == "Auth" and wants == "username":
            self._client.send_credentials(realm, self.credentials.username, self.credentials.password)
            return
        self._fatal = f"The profile asks for an unsupported secret: {realm}"
        self._client.send("signal SIGTERM")


def _hint(lines: list[str]) -> str | None:
    text = "\n".join(lines)
    return next((hint for pattern, hint in _HINTS if re.search(pattern, text)), None)
