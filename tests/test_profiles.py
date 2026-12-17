from __future__ import annotations

import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from conftest import profile_text
from fastvpn import fetch
from fastvpn.catalog import ServerFilter, describe_server, load_servers, parse_filename, select_servers
from fastvpn.cli.selection import match_target, place
from fastvpn.countries import flag
from fastvpn.errors import FastVPNError
from fastvpn.paths import resolve_paths

Add = Callable[..., Path]
Archive = Callable[[dict[str, str]], Path]


def test_parse_filename() -> None:
    assert parse_filename("NCVPN-US-New York-TCP.ovpn") == ("US", "New York", "tcp", False)
    assert parse_filename("NCVPN-LT-Vilnius - Virtual-UDP.ovpn") == ("LT", "Vilnius", "udp", True)


def test_target_reads_country_city_and_mixed_words(add_profile: Add) -> None:
    for name in ("NCVPN-DE-Berlin-TCP.ovpn", "NCVPN-DE-Berlin-UDP.ovpn", "NCVPN-US-New York-TCP.ovpn", "NCVPN-US-Miami-TCP.ovpn", "NCVPN-DZ-Algiers-TCP.ovpn"):
        add_profile(name)
    servers = load_servers(resolve_paths())

    def names(target: str) -> set[str | None]:
        return {item.city for item in match_target(servers, target, ServerFilter())}

    assert names("de") == {"Berlin"}
    assert names("ger") == {"Berlin"}
    assert names("lgier") == {"Algiers"}
    assert names("usa") == {"New York", "Miami"}
    assert names("new york") == {"New York"}
    assert names("us miami") == {"Miami"}
    assert names("atlantis") == set()
    assert len(select_servers(servers, ServerFilter("udp"))) == 1


def test_old_folder_layout_still_works(project: Path) -> None:
    (project / "tcp").mkdir()
    (project / "tcp" / "NCVPN-DE-Berlin-TCP.ovpn").write_text(profile_text())
    assert [item.filename for item in load_servers(resolve_paths())] == ["NCVPN-DE-Berlin-TCP.ovpn"]


def test_import_update_and_prune_stay_within_a_protocol(archive: Archive, project: Path, add_profile: Add) -> None:
    dest = project / "profiles"
    udp = add_profile("NCVPN-DE-Berlin-UDP.ovpn")
    first = fetch.import_path(archive({"NCVPN-DE-Berlin-TCP.ovpn": profile_text(), "x/NCVPN-FR-Paris-TCP.ovpn": profile_text()}), dest)
    assert (len(first.added), len(first.rejected)) == (2, 0)
    mine = add_profile("mine.ovpn", folder="tcp")
    second = fetch.import_path(archive({"NCVPN-DE-Berlin-TCP.ovpn": profile_text(host="new.example.com")}), dest, prune=True)
    assert (second.updated, second.pruned) == (["tcp/NCVPN-DE-Berlin-TCP.ovpn"], ["tcp/NCVPN-FR-Paris-TCP.ovpn"])
    assert udp.exists() and mine.exists()


def test_keep_existing(archive: Archive, project: Path, add_profile: Add) -> None:
    path = add_profile(text=profile_text(host="mine.example.com"))
    report = fetch.import_path(archive({path.name: profile_text()}), project / "profiles", keep_existing=True)
    assert report.kept and "mine.example.com" in path.read_text()


def test_import_refuses_escapes_and_unsafe_profiles(archive: Archive, project: Path, tmp_path: Path) -> None:
    source = archive({
        "../../escape.ovpn": profile_text(), "/abs.ovpn": profile_text(),
        "NCVPN-DE-Evil-TCP.ovpn": profile_text() + "up /bin/sh\n", "NCVPN-DE-Good-TCP.ovpn": profile_text(),
    })
    report = fetch.import_path(source, project / "profiles")
    assert report.added == ["tcp/NCVPN-DE-Good-TCP.ovpn"]
    assert len(report.rejected) == 3
    assert [path.name for path in tmp_path.rglob("*.ovpn")] == ["NCVPN-DE-Good-TCP.ovpn"]


def test_import_does_not_write_through_a_link(archive: Archive, project: Path, tmp_path: Path) -> None:
    victim = tmp_path / "victim"
    victim.write_text("keep")
    folder = project / "profiles" / "tcp"
    folder.mkdir(parents=True)
    (folder / "NCVPN-DE-Good-TCP.ovpn").symlink_to(victim)
    fetch.import_path(archive({"NCVPN-DE-Good-TCP.ovpn": profile_text()}), project / "profiles")
    assert victim.read_text() == "keep"


def test_oversized_member_is_rejected(tmp_path: Path, project: Path) -> None:
    path = tmp_path / "bomb.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("NCVPN-DE-Big-TCP.ovpn", b"#" * (3 * 1024 * 1024))
    report = fetch.import_path(path, project / "profiles")
    assert not report.found and report.rejected


@pytest.mark.parametrize("url", ["http://example.com/x.zip", "file:///etc/passwd", "ftp://example.com/x"])
def test_only_https_downloads(url: str, tmp_path: Path) -> None:
    with pytest.raises(FastVPNError):
        fetch.download(url, tmp_path / "out")


def test_place_shows_flag_and_short_names(add_profile: Add) -> None:
    server = describe_server(add_profile("NCVPN-MX-Queretaro-TCP.ovpn", profile_text(host="qro-c11.vpn.example.com")), "test", None)
    record = server.to_dict()
    assert place(record) == "🇲🇽 Queretaro (QRO), Mexico (MX)"
    assert place({**record, "city_code": None}) == place(record)  # Saved before the field existed.
    assert place(record, plain=True) == "Queretaro, Mexico"
    assert flag("UK") == "🇬🇧" and flag(None) == flag("x1") == ""


def test_place_without_a_known_code(add_profile: Add) -> None:
    server = describe_server(add_profile("mine.ovpn", profile_text()), "test", None)
    assert server.to_dict()["city_code"] is None
    assert place(server.to_dict())
