"""User-facing errors and the exit codes they map to."""

from __future__ import annotations

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_AUTH = 3
EXIT_CONNECT = 4
EXIT_INTERRUPTED = 130


class FastVPNError(Exception):
    """A problem the command can explain and exit on."""

    def __init__(self, message: str, code: int = EXIT_ERROR, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.hint = hint


class AuthError(FastVPNError):
    """The VPN server rejected the username or password."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message, EXIT_AUTH, hint=hint)


class ConnectError(FastVPNError):
    """OpenVPN started but the tunnel did not come up."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message, EXIT_CONNECT, hint=hint)
