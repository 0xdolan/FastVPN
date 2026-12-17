"""Country flags, also in terminals that cannot draw flag emoji.

A flag emoji is two characters that the terminal must join. Terminals built on
VTE (GNOME Terminal, Ptyxis, Terminator, Tilix) draw them apart, as two boxed
letters, whatever the font. For those, FastVPN has a small font in which each
flag is one character. The pictures come from Google's Noto Color Emoji.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

from fastvpn.paths import write_private

FONT_NAME = "FastVPNFlags.ttf"
# A private range that icon fonts such as Nerd Fonts do not use.
_FIRST = 0x10F000


def _letters(code: str | None) -> str:
    code = {"UK": "GB"}.get(code or "", code or "")
    return code if re.fullmatch("[A-Z]{2}", code) else ""


def emoji(code: str | None) -> str:
    """The flag emoji for a country code, or nothing if it is not one."""
    return "".join(chr(0x1F1E6 + ord(char) - ord("A")) for char in _letters(code))


def single(code: str | None) -> str:
    """The flag as one character of the FastVPN font."""
    letters = _letters(code)
    return chr(_FIRST + (ord(letters[0]) - 65) * 26 + ord(letters[1]) - 65) if letters else ""


def needs_font() -> bool:
    """VTE sets VTE_VERSION. Other terminals inherit it when started from one, but name themselves."""
    return "VTE_VERSION" in os.environ and "TERM_PROGRAM" not in os.environ


def font_path() -> Path:
    data = os.environ.get("XDG_DATA_HOME", "")
    return (Path(data) if data.startswith("/") else Path.home() / ".local" / "share") / "fonts" / FONT_NAME


def font_installed() -> bool:
    return font_path().is_file()


def install_font() -> bool:
    """Put the font in the user's font folder. Return whether anything changed."""
    path, data = font_path(), (files("fastvpn") / "assets" / FONT_NAME).read_bytes()
    if path.is_file() and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    write_private(path, data, mode=0o644)
    if refresh := shutil.which("fc-cache"):
        subprocess.run([refresh, str(path.parent)], check=False, capture_output=True, timeout=60)
    return True


def flag(code: str | None) -> str:
    """The flag in the form this terminal can draw, or nothing."""
    if not needs_font():
        return emoji(code)
    if not (font_installed() and sys.stdout.isatty()):
        return ""
    # The picture is two columns wide, and the character counts as one.
    return f"{single(code)} " if _letters(code) else ""
