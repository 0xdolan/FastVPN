"""Private, redacted logs for people and for tools.

Every event is written twice: ``fastvpn.log`` is readable text and
``fastvpn.jsonl`` has one JSON object per line. Both are 0600 inside a 0700
directory. Several processes may write at once, so each write takes a lock,
rotates if needed, and appends.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any

from fastvpn.errors import FastVPNError
from fastvpn.paths import private_directory

LEVELS = ("debug", "info", "warning", "error")
TEXT_NAME = "fastvpn.log"
JSON_NAME = "fastvpn.jsonl"
MAX_BYTES = 2 * 1024 * 1024
BACKUPS = 4

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f  ‪-‮⁦-⁩]")
_PATTERNS = (
    (re.compile(r"(auth-token(?:-user)?)[ ,=]+[^\s,']+", re.IGNORECASE), r"\1 [redacted]"),
    (re.compile(r"(password\s+\"[^\"]*\"\s+).*", re.IGNORECASE), r"\1[redacted]"),
    (re.compile(r"(PASSWORD=)\S+"), r"\1[redacted]"),
    (re.compile(r"(://)[^/\s@]+@"), r"\1[redacted]@"),
)


def clean_text(value: object) -> str:
    """Drop control characters, so remote text cannot forge lines or drive the terminal."""
    return _CONTROL.sub(" ", str(value)).rstrip()


class EventLog:
    def __init__(self) -> None:
        self.directory: Path | None = None
        self.run = secrets.token_hex(4)
        self.session: str | None = None
        self.failure: str | None = None
        self._secrets: dict[str, str] = {}

    def configure(self, directory: Path) -> None:
        self.directory = directory
        self.failure = None
        self.session = None
        self._secrets = {}

    def redact(self, secret: str, replacement: str = "[redacted]") -> None:
        """Mask ``secret`` in everything logged from now on."""
        if len(secret) < 3:
            return  # Masking one or two characters would shred unrelated text.
        escaped = secret.replace("\\", "\\\\").replace('"', '\\"')
        self._secrets[secret] = replacement
        self._secrets[escaped] = replacement

    def scrub(self, value: object) -> str:
        text = clean_text(value)
        for secret in sorted(self._secrets, key=len, reverse=True):
            text = text.replace(secret, self._secrets[secret])
        for pattern, replacement in _PATTERNS:
            text = pattern.sub(replacement, text)
        return text

    def debug(self, event: str, message: str, **fields: Any) -> None:
        self.write("debug", event, message, fields)

    def info(self, event: str, message: str, **fields: Any) -> None:
        self.write("info", event, message, fields)

    def warning(self, event: str, message: str, **fields: Any) -> None:
        self.write("warning", event, message, fields)

    def error(self, event: str, message: str, **fields: Any) -> None:
        self.write("error", event, message, fields)

    def write(self, level: str, event: str, message: str, fields: dict[str, Any]) -> None:
        if self.directory is None:
            return
        now = datetime.now().astimezone()
        extra = {
            key: value if isinstance(value, (bool, int, float)) else self.scrub(value)
            for key, value in fields.items()
            if value is not None
        }
        record = {
            "ts": now.isoformat(timespec="milliseconds"),
            "level": level,
            "event": event,
            "run": self.run,
            "session": self.session,
            "pid": os.getpid(),
            "message": self.scrub(message),
            **({"data": extra} if extra else {}),
        }
        try:
            self._append(format_line(record), json.dumps(record, ensure_ascii=False))
        except (OSError, FastVPNError) as exc:
            self.failure = str(exc)  # Logging must never take the tunnel down; doctor reports it.

    def _append(self, text: str, machine: str) -> None:
        assert self.directory is not None
        private_directory(self.directory)
        lock = _open(self.directory / ".lock")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for name, line in ((TEXT_NAME, text), (JSON_NAME, machine)):
                path = self.directory / name
                _rotate(path)
                fd = _open(path)
                try:
                    os.write(fd, (line + "\n").encode("utf-8", "replace"))
                finally:
                    os.close(fd)
        finally:
            os.close(lock)

    def clear(self) -> int:
        removed = 0
        if self.directory is not None and self.directory.is_dir():
            for path in self.directory.glob("fastvpn.*"):
                path.unlink(missing_ok=True)
                removed += 1
        return removed


def _open(path: Path) -> int:
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(path, flags, 0o600)
    os.fchmod(fd, 0o600)
    return fd


def _rotate(path: Path) -> None:
    try:
        if path.stat().st_size < MAX_BYTES:
            return
    except FileNotFoundError:
        return
    for index in range(BACKUPS - 1, 0, -1):
        older = path.with_name(f"{path.name}.{index}")
        if older.exists():
            older.replace(path.with_name(f"{path.name}.{index + 1}"))
    path.replace(path.with_name(f"{path.name}.1"))


def format_line(record: dict[str, Any]) -> str:
    stamp = str(record["ts"])[:19].replace("T", " ")
    session = record.get("session") or "-"
    pairs = " ".join(f"{key}={_quote(value)}" for key, value in record.get("data", {}).items())
    line = f"{stamp} {str(record['level']).upper():<7} [{session}] {record['event']}: {record['message']}"
    return f"{line} | {pairs}" if pairs else line


def _quote(value: object) -> str:
    text = str(value)
    return json.dumps(text, ensure_ascii=False) if not text or " " in text else text


def read_records(
    directory: Path, *, level: str = "debug", session: str | None = None, limit: int = 0
) -> list[dict[str, Any]]:
    """Return matching records, oldest first, including rotated files."""
    names = [f"{JSON_NAME}.{index}" for index in range(BACKUPS, 0, -1)] + [JSON_NAME]
    records: list[dict[str, Any]] = []
    for name in names:
        try:
            lines = (directory / name).read_text(encoding="utf-8", errors="replace").splitlines()
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise FastVPNError(f"Could not read {directory / name}: {exc.strerror}") from exc
        records.extend(record for line in lines if (record := parse_record(line)) is not None)
    if session == "last":
        session = next((r["session"] for r in reversed(records) if r.get("session")), None)
        if session is None:
            return []
    chosen = [record for record in records if matches(record, level, session)]
    return chosen[-limit:] if limit else chosen


def parse_record(line: str) -> dict[str, Any] | None:
    try:
        record = json.loads(line)
    except ValueError:
        return None
    if isinstance(record, dict) and {"ts", "level", "event", "message"} <= record.keys():
        return record
    return None


def matches(record: dict[str, Any], level: str, session: str | None) -> bool:
    rank = LEVELS.index(record["level"]) if record["level"] in LEVELS else 0
    return rank >= LEVELS.index(level) and (session is None or record.get("session") == session)


log = EventLog()
