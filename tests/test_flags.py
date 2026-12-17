from __future__ import annotations

import struct
import sys
from importlib.resources import files
from pathlib import Path

import pytest

from fastvpn import flags
from fastvpn.cli import main
from fastvpn.countries import NAMES


def font_characters(data: bytes) -> set[int]:
    """Code points in a font's format 12 character map."""
    tables = {data[at:at + 4]: struct.unpack(">I", data[at + 8:at + 12])[0] for at in range(12, 12 + 16 * struct.unpack(">H", data[4:6])[0], 16)}
    start = tables[b"cmap"]
    found: set[int] = set()
    for index in range(struct.unpack(">H", data[start + 2:start + 4])[0]):
        at = start + struct.unpack(">I", data[start + 8 + 8 * index:start + 12 + 8 * index])[0]
        if struct.unpack(">H", data[at:at + 2])[0] == 12:
            for group in range(struct.unpack(">I", data[at + 12:at + 16])[0]):
                first, last, _ = struct.unpack(">III", data[at + 16 + 12 * group:at + 28 + 12 * group])
                found.update(range(first, last + 1))
    return found


@pytest.fixture
def vte(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VTE_VERSION", "8400")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)


def test_font_has_every_country() -> None:
    characters = font_characters((files("fastvpn") / "assets" / flags.FONT_NAME).read_bytes())
    assert {ord(flags.single(code)) for code in NAMES} <= characters


def test_other_terminals_get_the_emoji(monkeypatch: pytest.MonkeyPatch) -> None:
    assert flags.flag("DE") == "🇩🇪"
    monkeypatch.setenv("VTE_VERSION", "8400")
    monkeypatch.setenv("TERM_PROGRAM", "vscode")  # Started from a VTE terminal.
    assert flags.flag("DE") == "🇩🇪"


def test_vte_terminals_use_the_font_once_installed(vte: None, monkeypatch: pytest.MonkeyPatch) -> None:
    assert flags.flag("MX") == ""  # Better than two boxed letters.
    assert flags.install_font() and not flags.install_font()
    assert flags.flag("MX") == flags.single("MX") + " "
    assert flags.flag(None) == flags.flag("x1") == ""
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False, raising=False)
    assert flags.flag("MX") == ""  # A file or pipe has no font.


def test_doctor_fix_installs_the_font(vte: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["doctor", "--fix", "--dry-run"])
    assert not flags.font_installed() and "Country flags" in capsys.readouterr().out
    main(["doctor", "--fix"])
    assert (tmp_path / "share" / "fonts" / flags.FONT_NAME).is_file()
    assert "Country flags" not in capsys.readouterr().out


def test_doctor_leaves_fonts_alone_elsewhere() -> None:
    main(["doctor", "--fix"])
    assert not flags.font_installed()
