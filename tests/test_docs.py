"""Every command in the documentation must be one the program accepts."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

from fastvpn.cli import main

ROOT = Path(__file__).resolve().parent.parent
PAGES = [*sorted(ROOT.glob("*.md")), *sorted((ROOT / "docs").glob("*.md"))]


def documented_commands() -> list[str]:
    found = set()
    for page in PAGES:
        for block in re.findall(r"```bash\n(.*?)```", page.read_text(), re.DOTALL):
            for line in block.splitlines():
                for part in re.split(r"&&|\|\|?|<|>", line):
                    command = part.strip().removeprefix("uv run ")
                    if command == "fastvpn" or command.startswith("fastvpn "):
                        found.add(shlex.join(shlex.split(command, comments=True)[1:]))
    return sorted(found)


@pytest.mark.parametrize("command", documented_commands())
def test_documented_command_is_accepted(command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from fastvpn.cli import app

    monkeypatch.setattr(app, "COMMANDS", dict.fromkeys(app.COMMANDS, lambda ctx, args: 0))
    assert main(shlex.split(command)) == 0, capsys.readouterr().err


def test_links_in_the_docs_exist() -> None:
    for page in PAGES:
        for link in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)|(?:src|srcset)=\"([^\"]+)\"", page.read_text()):
            target = page.parent / (link[0] or link[1])
            assert target.exists(), f"{page.name}: {target}"


def test_screenshots_show_no_addresses_or_accounts() -> None:
    pictures = sorted((ROOT / "docs" / "assets" / "screenshots").glob("*.svg"))
    assert pictures
    for picture in pictures:
        text = picture.read_text(encoding="utf-8")
        assert not re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text), f"{picture.name} shows an IP address"
        assert set(re.findall(r"/home/(\w+)", text)) <= {"alex"}, picture.name
        assert not re.search(r"[\w*]@[\w-]+\.\w", text), f"{picture.name} shows an account"
        assert not re.search(r"url\([\"']?http|href=", text), f"{picture.name} loads something from the internet"


def test_old_secrets_files_stay_out_of_git() -> None:
    ignored = (ROOT / ".gitignore").read_text().splitlines()
    assert {"*.env", ".env.*", "!.env.example", "/profiles/"} <= set(ignored)
