"""Read and write ``.env`` files.

The file is data. It is never sourced by a shell, nothing in it is expanded,
and error messages name the line and key but never the value.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

from fastvpn.errors import FastVPNError
from fastvpn.paths import private_directory, write_private

_KEY = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$", re.DOTALL)
_MAX_BYTES = 64 * 1024


@dataclass(frozen=True)
class EnvFile:
    path: Path
    mode: int
    values: dict[str, str] = field(repr=False)

    @property
    def private(self) -> bool:
        return self.mode & 0o077 == 0


def parse_env(text: str, path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for number, raw in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _KEY.match(line)
        if match is None:
            raise FastVPNError(f"{path} line {number} is not KEY=value.")
        try:
            values[match.group(1)] = _parse_value(match.group(2).strip())
        except ValueError as exc:
            raise FastVPNError(f"{path} line {number} ({match.group(1)}): {exc}.") from None
    return values


def _parse_value(text: str) -> str:
    if text[:1] not in {"'", '"'}:
        # A '#' only starts a comment after whitespace, so pass#word survives.
        return re.split(r"(?:^|\s+)#", text, maxsplit=1)[0]
    quote = text[0]
    out: list[str] = []
    index = 1
    while index < len(text):
        char = text[index]
        if quote == '"' and char == "\\" and text[index + 1 : index + 2] in {'"', "\\", "$"}:
            out.append(text[index + 1])
            index += 2
            continue
        if char == quote:
            rest = text[index + 1 :].strip()
            if rest and not rest.startswith("#"):
                raise ValueError("unexpected text after the closing quote")
            return "".join(out)
        out.append(char)
        index += 1
    raise ValueError("the closing quote is missing")


def format_value(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_@%+:,./=-]+", value):
        return value
    if "'" not in value:
        return f"'{value}'"
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$") + '"'


def read_env_file(path: Path) -> EnvFile:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
    except FileNotFoundError:
        raise FastVPNError(f"Env file not found: {path}") from None
    except OSError as exc:
        raise FastVPNError(f"Could not open {path}: {exc.strerror}") from None
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise FastVPNError(f"{path} is not a regular file.")
        if info.st_uid not in _trusted_owners():
            raise FastVPNError(f"{path} belongs to another user, so it is not trusted.")
        data = handle.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise FastVPNError(f"{path} is too large to be an env file.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise FastVPNError(f"{path} is not UTF-8 text.") from None
    return EnvFile(path=path, mode=stat.S_IMODE(info.st_mode), values=parse_env(text, path))


def _trusted_owners() -> set[int]:
    owners = {0, os.geteuid()}
    sudo_uid = os.environ.get("SUDO_UID", "")
    if os.geteuid() == 0 and sudo_uid.isdigit():
        owners.add(int(sudo_uid))
    return owners


def lock_env_file(path: Path) -> bool:
    """Set mode 0600. Return whether the mode changed."""
    if stat.S_IMODE(path.stat().st_mode) == 0o600:
        return False
    try:
        path.chmod(0o600)
    except OSError as exc:
        raise FastVPNError(f"Could not lock {path}: {exc.strerror}") from None
    return True


def update_env_file(path: Path, updates: dict[str, str]) -> None:
    """Set keys in place. Comments, order, and unrelated keys are preserved."""
    for key, value in updates.items():
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise FastVPNError(f"{key} must not contain line breaks or control characters.")
    path = path.resolve()
    if path.exists():
        read_env_file(path)  # Same ownership, type, and syntax checks as a normal read.
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    else:
        lines = ["# FastVPN settings. Keep this file private. See .env.example."]
        if not path.parent.is_dir():
            private_directory(path.parent)
    pending = dict(updates)
    result: list[str] = []
    for line in lines:
        match = _KEY.match(line.strip())
        if match and match.group(1) in updates:
            key = match.group(1)
            if key in pending:
                result.append(f"{key}={format_value(pending.pop(key))}")
            continue  # Drops later duplicates, which would otherwise win.
        result.append(line)
    result.extend(f"{key}={format_value(value)}" for key, value in pending.items())
    write_private(path, ("\n".join(result) + "\n").encode())
