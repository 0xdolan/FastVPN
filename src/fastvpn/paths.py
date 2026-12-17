"""Resolve project, data, config, cache, state, and runtime directories."""

from __future__ import annotations

import os
import stat
import tempfile
import tomllib
from pathlib import Path

from fastvpn.errors import FastVPNError
from fastvpn.models import AppPaths


def _base(override: str, xdg: str, fallback: Path) -> Path:
    value = os.environ.get(override)
    if value:
        return Path(value).expanduser().resolve()
    base = os.environ.get(xdg)
    return (Path(base).expanduser() if base else fallback) / "fastvpn"


def _runtime_directory(state_dir: Path) -> Path:
    override = os.environ.get("FASTVPN_RUNTIME_DIR")
    if override:
        return Path(override).expanduser().resolve()
    base = os.environ.get("XDG_RUNTIME_DIR")
    if base and Path(base).is_dir():
        return Path(base) / "fastvpn"
    return state_dir / "run"


def _is_checkout(path: Path) -> bool:
    try:
        with (path / "pyproject.toml").open("rb") as handle:
            return tomllib.load(handle).get("project", {}).get("name") == "fastvpn"
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        return False


def find_project(cwd: Path) -> Path | None:
    """Return the FastVPN checkout around ``cwd``, or the one this code runs from."""
    for candidate in (cwd, *cwd.parents):
        if _is_checkout(candidate):
            return candidate
    source = Path(__file__).resolve().parents[2]
    return source if _is_checkout(source) else None


def resolve_paths(root: Path | None = None, *, cwd: Path | None = None) -> AppPaths:
    """Choose which directories are scanned and where new profiles are written.

    ``--root`` and ``FASTVPN_ROOT`` select one root and nothing else. Without
    them, the checkout is scanned together with the user data directory.
    """
    data_dir = _base("FASTVPN_DATA_HOME", "XDG_DATA_HOME", Path.home() / ".local" / "share")
    state_dir = _base("FASTVPN_STATE_HOME", "XDG_STATE_HOME", Path.home() / ".local" / "state")
    env_root = os.environ.get("FASTVPN_ROOT")
    if root is None and env_root:
        root = Path(env_root)
    if root is not None:
        primary = root.expanduser().resolve()
        scan: tuple[tuple[Path, str], ...] = ((primary, "root"),)
    else:
        project = find_project((cwd or Path.cwd()).resolve())
        primary = project or data_dir
        scan = ((data_dir, "data"),)
        if project is not None:
            scan = ((project, "project"), *scan)
    return AppPaths(
        root=primary,
        scan_roots=scan,
        config_dir=_base("FASTVPN_CONFIG_HOME", "XDG_CONFIG_HOME", Path.home() / ".config"),
        cache_dir=_base("FASTVPN_CACHE_HOME", "XDG_CACHE_HOME", Path.home() / ".cache"),
        state_dir=state_dir,
        runtime_dir=_runtime_directory(state_dir),
    )


def private_directory(path: Path) -> Path:
    """Create ``path`` as 0700 and refuse one that another user controls."""
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
        raise FastVPNError(f"{path} must be a real directory that you own.")
    if stat.S_IMODE(info.st_mode) != 0o700:
        path.chmod(0o700)
    return path


def write_private(path: Path, data: bytes, *, mode: int = 0o600) -> None:
    """Replace ``path`` atomically, never exposing a partial or readable file."""
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)  # created 0600
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(name, mode)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
