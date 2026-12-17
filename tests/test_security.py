from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from conftest import profile_text
from fastvpn.audit import audit_profile
from fastvpn.errors import FastVPNError
from fastvpn.logs import JSON_NAME, TEXT_NAME, log, read_records
from fastvpn.vpn import openvpn
from fastvpn.vpn.management import parse_line, quote


def test_normal_profile_passes() -> None:
    audit = audit_profile(profile_text().encode())
    assert audit.ok and audit.proto == "tcp"
    assert audit.remotes[0]["host"] == "vpn.example.com"


@pytest.mark.parametrize(
    "line",
    [
        "up /tmp/run.sh", "down /tmp/run.sh", "script-security 2", "plugin /tmp/x.so", "route-up id", "tls-verify id",
        "log /etc/passwd", "writepid /etc/x", "management 0.0.0.0 1", "config /etc/shadow", "auth-user-pass /etc/shadow",
        "ca /etc/shadow", "--up /tmp/x", '"up" /tmp/x', "  UP /tmp/x", "iproute /tmp/x", "setenv-safe x y; up z\nup z",
        "client-connect x", "daemon", "user root", "cd /", "chroot /", "providers /tmp/x.so", "engine x", "tmp-dir /etc",
    ],
)
def test_profile_cannot_run_code_or_touch_files(line: str) -> None:
    assert not audit_profile(f"{profile_text()}\n{line}\n".encode()).ok


def test_directive_hidden_after_an_inline_block_is_found() -> None:
    assert not audit_profile(profile_text().replace("</ca>", "</ca>\nup /bin/sh").encode()).ok
    assert not audit_profile(profile_text().replace("</ca>\n", "").encode()).ok
    assert not audit_profile(b"\x00" + profile_text().encode()).ok


def test_command_holds_no_credentials(tmp_path: Path) -> None:
    command = openvpn.build_command(
        binary=tmp_path / "openvpn", socket=tmp_path / "s", sudo=False, block_ipv6=True, version=(2, 7, 0), extra=["--mute", "20"]
    )
    assert command[command.index("--config") + 1] == "stdin"
    assert "--management-query-passwords" in command and "--auth-user-pass" not in command
    assert "--block-ipv6" in command
    assert command[-2:] == ["--mute", "20"]


def test_sudo_refuses_a_binary_the_user_can_change(fake_openvpn: Path, tmp_path: Path) -> None:
    with pytest.raises(FastVPNError, match="will not be run with sudo"):
        openvpn.build_command(binary=fake_openvpn, socket=tmp_path / "s", sudo=True, block_ipv6=False, version=None, extra=[])


@pytest.mark.parametrize("option", ["--config", "--management", "--management-client-user", "--daemon", "--auth-user-pass", "--log", "--log-append"])
def test_reserved_arguments_are_refused(option: str) -> None:
    with pytest.raises(FastVPNError):
        openvpn.check_extra([option, "x"])


def test_management_quoting_and_parsing() -> None:
    assert quote('a"b\\c d') == '"a\\"b\\\\c d"'
    assert parse_line(">STATE:1,CONNECTED,SUCCESS,10.0.0.2,1.2.3.4,443,,").fields[1] == "CONNECTED"
    assert parse_line(">BYTECOUNT:5,6").fields == ("5", "6")
    assert parse_line(">PASSWORD:Verification Failed: 'Auth'").kind == "auth-failed"


def test_logs_are_private_redacted_and_single_line(tmp_path: Path) -> None:
    directory = tmp_path / "logs"
    log.configure(directory)
    log.redact("hunter2secret")
    log.redact("alice", "al***")
    log.info("test", "user alice password hunter2secret\nforged ERROR line\x1b[31m", detail="hunter2secret")
    text = (directory / TEXT_NAME).read_text() + (directory / JSON_NAME).read_text()
    assert "hunter2secret" not in text and "alice" not in text and "\x1b" not in text
    assert len((directory / TEXT_NAME).read_text().splitlines()) == 1
    assert json.loads((directory / JSON_NAME).read_text())["event"] == "test"
    assert directory.stat().st_mode & 0o777 == 0o700
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in directory.iterdir())


def test_log_filters(tmp_path: Path) -> None:
    directory = tmp_path / "logs"
    log.configure(directory)
    log.debug("a", "one")
    log.session = "s1"
    log.warning("b", "two")
    log.session = "s2"
    log.error("c", "three")
    assert [item["event"] for item in read_records(directory, level="warning")] == ["b", "c"]
    assert [item["event"] for item in read_records(directory, session="last")] == ["c"]
    assert [item["event"] for item in read_records(directory, limit=1)] == ["c"]


def test_log_does_not_follow_a_link(tmp_path: Path) -> None:
    directory = tmp_path / "logs"
    directory.mkdir(mode=0o700)
    target = tmp_path / "target"
    target.write_text("keep")
    (directory / TEXT_NAME).symlink_to(target)
    log.configure(directory)
    log.info("test", "hello")
    assert target.read_text() == "keep"
    assert log.failure


def test_unsafe_profile_is_refused(add_profile: Callable[..., Path], env_file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from fastvpn.cli import main

    add_profile(text=profile_text() + "up /bin/sh\n")
    assert main(["connect", "de", "--dry-run"]) == 1
    assert "was refused" in capsys.readouterr().err
