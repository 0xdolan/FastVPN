from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from conftest import PASSWORD, USERNAME, profile_text
from fastvpn.cli import connection, main, selection
from fastvpn.cli.parser import ALIASES, GROUPS, build_parser
from fastvpn.envfile import read_env_file

Add = Callable[..., Path]
Capture = pytest.CaptureFixture[str]


def run(capsys: Capture, *words: str) -> tuple[int, str, str]:
    code = main(list(words))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.fixture(autouse=True)
def openvpn_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dry runs need an OpenVPN that belongs to root, but never start it."""
    monkeypatch.setattr(connection, "find_openvpn", lambda _explicit: Path("/usr/bin/true"))


def test_every_command_has_help(capsys: Capture) -> None:
    _parser, commands = build_parser()
    assert set(commands) == {name for _title, items in GROUPS for name, _text in items}
    assert set(ALIASES.values()) <= set(commands)
    for name in commands:
        code, out, _err = run(capsys, "help", name)
        assert code == 0 and "Usage" in out
        assert run(capsys, name, "--help")[0] == 0
    assert "connect" in run(capsys, "help")[1]
    assert "--env-file" in run(capsys, "help", "options")[1]


def test_unknown_command_suggests_the_right_one(capsys: Capture) -> None:
    code, _out, err = run(capsys, "conect")
    assert code == 2 and "Did you mean: fastvpn connect" in err
    assert run(capsys, "help", "conect")[0] == 2


def test_dashboard_guides_a_new_user(capsys: Capture) -> None:
    code, out, _err = run(capsys)
    assert code == 0 and "fastvpn setup" in out


def test_global_options_work_before_and_after_the_command(add_profile: Add, capsys: Capture) -> None:
    add_profile()
    for words in (("--format", "json", "list"), ("list", "--format", "json")):
        assert json.loads(run(capsys, *words)[1])["total"] == 1
    assert run(capsys, "list", "--format", "csv")[1].splitlines()[0].startswith("Protocol,Code")


def test_dry_run_shows_no_secret(add_profile: Add, env_file: Path, capsys: Capture) -> None:
    add_profile()
    for words in (("connect", "berlin"), ("-t",), ("-f", "NCVPN-DE-Berlin-TCP")):
        code, out, err = run(capsys, *words, "--dry-run", "--no-sudo") if words[0] == "connect" else run(capsys, *words, "--dry-run")
        assert code == 0 and "Berlin" in out
        assert PASSWORD not in out + err and USERNAME not in out + err


def test_defaults_come_from_the_env_file(add_profile: Add, env_file: Path, capsys: Capture) -> None:
    add_profile("NCVPN-DE-Berlin-TCP.ovpn")
    add_profile("NCVPN-DE-Berlin-UDP.ovpn")
    add_profile("NCVPN-FR-Paris-UDP.ovpn")
    env_file.write_text(env_file.read_text() + "FASTVPN_PROTOCOL=udp\nFASTVPN_COUNTRY=de\n")

    def chosen(*words: str) -> str:
        return json.loads(run(capsys, "connect", *words, "--dry-run", "--format", "json")[1])["server"]["filename"]

    assert chosen() == "NCVPN-DE-Berlin-UDP.ovpn"
    assert chosen("fr") == "NCVPN-FR-Paris-UDP.ovpn"
    assert chosen("de", "-p", "tcp") == "NCVPN-DE-Berlin-TCP.ovpn"


def test_ambiguous_target_needs_a_choice_in_scripts(add_profile: Add, env_file: Path, capsys: Capture) -> None:
    add_profile("NCVPN-DE-Berlin-TCP.ovpn")
    add_profile("NCVPN-DE-Munich-TCP.ovpn")
    code, _out, err = run(capsys, "connect", "de")
    assert code == 2 and "--fastest" in err


def test_fastest_uses_the_measured_order(add_profile: Add, env_file: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch) -> None:
    add_profile("NCVPN-DE-Berlin-TCP.ovpn")
    add_profile("NCVPN-DE-Munich-TCP.ovpn")
    monkeypatch.setattr(selection, "measure", lambda servers: [(servers[1], 9.0), (servers[0], 20.0)])
    out = run(capsys, "connect", "de", "--fastest", "--dry-run", "--format", "json")[1]
    assert json.loads(out)["server"]["city"] == "Munich"


def test_creds_set_show_and_lock(project: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    code, out, err = run(capsys, "creds", "set", "--username", USERNAME, "--password-stdin")
    assert code == 0 and PASSWORD not in out + err
    env = read_env_file(project / ".env")
    assert env.private and env.values["FASTVPN_PASSWORD"] == PASSWORD
    code, out, _err = run(capsys, "creds", "show", "--format", "json")
    assert json.loads(out)["username"] == "al***@example.com" and PASSWORD not in out
    (project / ".env").chmod(0o644)
    assert run(capsys, "creds", "lock")[0] == 0
    assert (project / ".env").stat().st_mode & 0o777 == 0o600


def test_doctor_explains_problems_and_fixes_permissions(add_profile: Add, env_file: Path, capsys: Capture) -> None:
    def results(*words: str) -> dict[str, str]:
        return {item["name"]: item["status"] for item in json.loads(run(capsys, "doctor", "--format", "json", *words)[1])["checks"]}

    assert results()["Profiles"] == "fail"
    add_profile()
    env_file.chmod(0o644)
    assert results()["Env file access"] == "fail"
    assert results("--fix")["Env file access"] == "ok"


def test_report_hides_personal_details(add_profile: Add, env_file: Path, capsys: Capture) -> None:
    add_profile()
    run(capsys, "connect", "nowhere")
    code, out, _err = run(capsys, "report")
    assert code == 0 and "No profile matches" in out
    assert str(Path.home()) not in out and USERNAME not in out and "example.com" not in out


def test_unfinished_connection_errors_have_next_steps(add_profile: Add, capsys: Capture) -> None:
    add_profile()
    code, _out, err = run(capsys, "connect", "berlin")
    assert code == 1 and "fastvpn creds set" in err
    assert run(capsys, "status")[0] == 1
    assert run(capsys, "disconnect")[0] == 0
    assert run(capsys, "reconnect")[0] == 1


def test_import_finds_archives_in_the_root(archive: Callable[[dict[str, str]], Path], project: Path, capsys: Capture) -> None:
    archive({"NCVPN-DE-Berlin-TCP.ovpn": profile_text()}).rename(project / "serverListTCP.zip")
    code, out, _err = run(capsys, "import", "--format", "json")
    assert code == 0 and json.loads(out)["added"]


@pytest.mark.parametrize("words", [("new", "york"), ("new york",), ("-p", "tcp", "new", "york"), ("new", "york", "-p", "tcp"), ("us", "-p", "tcp", "--first")])
def test_place_names_need_no_quotes(words: tuple[str, ...], add_profile: Add, env_file: Path, capsys: Capture) -> None:
    add_profile("NCVPN-US-New York-TCP.ovpn")
    add_profile("NCVPN-DE-Berlin-TCP.ovpn")
    assert json.loads(run(capsys, "connect", *words, "--dry-run", "--format", "json")[1])["server"]["city"] == "New York"
    assert json.loads(run(capsys, "show", "new", "york", "--format", "json")[1])["city"] == "New York"
    assert json.loads(run(capsys, "list", "--format", "json")[1])["total"] == 2
