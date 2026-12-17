"""FastVPN terminal client."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version


def distribution_version() -> str:
    """The installed version. ``pyproject.toml`` is the only place that sets it."""
    try:
        return version("fastvpn")
    except PackageNotFoundError:
        return "unknown"
