"""Shared records for servers and resolved paths."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_CITY_CODE = re.compile(rb"^[ \t]*remote[ \t]+([a-z]{3})-[a-z0-9]+\.", re.MULTILINE)


def read_city_code(path: Path) -> str | None:
    """FastVPN's short name for a city, from the server host: ``qro-c11.vpn…`` is QRO."""
    try:
        found = _CITY_CODE.search(path.read_bytes())
    except OSError:
        return None
    return found[1].decode().upper() if found else None


@dataclass(frozen=True)
class Server:
    path: Path
    filename: str
    protocol: str
    country_code: str | None
    country: str | None
    city: str | None
    virtual: bool
    source: str

    @property
    def location(self) -> str:
        return ", ".join(part for part in (self.city, self.country) if part) or "Unknown location"

    def to_dict(self) -> dict[str, object]:
        return {
            "protocol": self.protocol,
            "country_code": self.country_code,
            "country": self.country,
            "city": self.city,
            "city_code": read_city_code(self.path),
            "virtual": self.virtual,
            "filename": self.filename,
            "path": str(self.path),
            "source": self.source,
        }


@dataclass(frozen=True)
class AppPaths:
    root: Path
    """Project checkout, ``--root``, or the user data directory."""
    scan_roots: tuple[tuple[Path, str], ...]
    config_dir: Path
    cache_dir: Path
    state_dir: Path
    runtime_dir: Path

    @property
    def profiles_dir(self) -> Path:
        """Where ``fetch`` and ``import`` write."""
        return self.root / "profiles"

    @property
    def project_env(self) -> Path:
        return self.root / ".env"

    @property
    def user_env(self) -> Path:
        return self.config_dir / ".env"

    @property
    def log_dir(self) -> Path:
        return self.state_dir / "logs"

    @property
    def last_file(self) -> Path:
        return self.state_dir / "last.json"
