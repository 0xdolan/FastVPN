from __future__ import annotations

import runpy
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
release_notes: Callable[..., str] = runpy.run_path(str(ROOT / "scripts" / "release_notes.py"))["release_notes"]


def test_current_version_can_be_released() -> None:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert release_notes(f"v{version}")
    locked = tomllib.loads((ROOT / "uv.lock").read_text())["package"]
    assert next(item["version"] for item in locked if item["name"] == "fastvpn") == version


def test_notes_hold_only_their_own_section(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.1.0"\n')
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("## [Unreleased]\n\n- next\n\n## [1.1.0] - 2026-01-02\n\n- this\n\n## [1.0.0] - 2026-01-01\n\n- old\n\n[1.1.0]: x\n")
    assert release_notes("v1.1.0", tmp_path) == "- this\n"
    with pytest.raises(ValueError, match="pyproject"):
        release_notes("v1.2.0", tmp_path)
    changelog.write_text("## [1.1.0] - 2026-01-02\n\n## [1.0.0] - 2026-01-01\n\n- old\n")
    with pytest.raises(ValueError, match="CHANGELOG"):
        release_notes("v1.1.0", tmp_path)


def test_readme_installs_the_current_version() -> None:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert f"/download/v{version}/fastvpn-{version}-py3-none-any.whl" in (ROOT / "README.md").read_text()
