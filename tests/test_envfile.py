from __future__ import annotations

from pathlib import Path

import pytest

from conftest import PASSWORD, USERNAME
from fastvpn.credentials import mask, resolve_credentials, settings
from fastvpn.envfile import format_value, parse_env, read_env_file, update_env_file
from fastvpn.errors import FastVPNError
from fastvpn.paths import resolve_paths


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("KEY=plain", "plain"),
        ("export KEY=plain", "plain"),
        ("KEY = spaced ", "spaced"),
        ("KEY=value # comment", "value"),
        ("KEY=va#lue", "va#lue"),
        ("KEY='single # $HOME'", "single # $HOME"),
        ('KEY="double \\" quote"', 'double " quote'),
        ("KEY=$(id)", "$(id)"),
        ("KEY=", ""),
    ],
)
def test_values_are_read_literally(line: str, expected: str) -> None:
    assert parse_env(line, Path(".env"))["KEY"] == expected


@pytest.mark.parametrize("value", ["plain", "a b", "a#b", " lead", "q'uote", 'd"uote', "back\\slash", "$(id) `id`", PASSWORD, "é"])
def test_written_values_read_back_unchanged(value: str, tmp_path: Path) -> None:
    assert parse_env(f"KEY={format_value(value)}", tmp_path)["KEY"] == value


def test_update_keeps_comments_and_other_keys(project: Path) -> None:
    path = project / ".env"
    path.write_text("# note\nFASTVPN_PROTOCOL=udp\nFASTVPN_USERNAME=old\n")
    update_env_file(path, {"FASTVPN_USERNAME": "new", "FASTVPN_PASSWORD": PASSWORD})
    assert "# note" in path.read_text()
    env = read_env_file(path)
    assert env.values == {"FASTVPN_PROTOCOL": "udp", "FASTVPN_USERNAME": "new", "FASTVPN_PASSWORD": PASSWORD}
    assert env.private


def test_error_does_not_show_the_line(project: Path) -> None:
    path = project / ".env"
    path.write_text("my-secret-password\n")
    with pytest.raises(FastVPNError) as caught:
        read_env_file(path)
    assert "my-secret-password" not in str(caught.value)


def test_open_env_file_is_locked_on_connect(env_file: Path) -> None:
    env_file.chmod(0o644)
    resolve_credentials(resolve_paths())
    assert env_file.stat().st_mode & 0o777 == 0o644
    resolve_credentials(resolve_paths(), lock=True)
    assert env_file.stat().st_mode & 0o777 == 0o600


def test_priority(env_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    other = tmp_path / "other.env"
    other.write_text("FASTVPN_USERNAME=bob\nFASTVPN_PASSWORD=file\n")
    assert resolve_credentials(resolve_paths()).username == USERNAME
    monkeypatch.setenv("FASTVPN_USERNAME", "carol")
    with pytest.raises(FastVPNError, match="FASTVPN_PASSWORD"):  # Never mixed with the file.
        resolve_credentials(resolve_paths())
    monkeypatch.setenv("FASTVPN_PASSWORD", "shell")
    assert resolve_credentials(resolve_paths()).password == "shell"
    assert resolve_credentials(resolve_paths(), explicit=other).username == "bob"


def test_credentials_never_appear_in_repr(env_file: Path) -> None:
    login = resolve_credentials(resolve_paths())
    assert PASSWORD not in repr(login) and USERNAME not in repr(login)
    assert PASSWORD not in repr(read_env_file(env_file))
    assert mask(USERNAME) == "al***@example.com"


def test_environment_beats_the_file_for_settings(env_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    update_env_file(env_file, {"FASTVPN_PROTOCOL": "udp"})
    assert settings(read_env_file(env_file)) == {"FASTVPN_PROTOCOL": "udp"}
    monkeypatch.setenv("FASTVPN_PROTOCOL", "tcp")
    assert settings(read_env_file(env_file)) == {"FASTVPN_PROTOCOL": "tcp"}
