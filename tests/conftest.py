"""Isolated FastVPN folders, sample profiles, and a stand-in for OpenVPN."""

from __future__ import annotations

import os
import stat
import sys
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from fastvpn.logs import log

FAKE = Path(__file__).with_name("fake_openvpn.py")
USERNAME = "alice@example.com"
PASSWORD = 'pa ss#"\\word'
PROFILE = """client
dev tun
proto {proto}
remote {host} {port}
nobind
persist-key
persist-tun
auth-user-pass
remote-cert-tls server
<ca>
-----BEGIN CERTIFICATE-----
MIIBszCCAVmgAwIBAgIUTEST
-----END CERTIFICATE-----
</ca>
"""


def profile_text(proto: str = "tcp", host: str = "vpn.example.com", port: int = 443) -> str:
    return PROFILE.format(proto=proto, host=host, port=port)


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.chdir(root)
    for name in list(os.environ):
        if name.startswith("FASTVPN_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("FASTVPN_ROOT", str(root))
    for name in ("CONFIG", "DATA", "CACHE", "STATE"):
        monkeypatch.setenv(f"FASTVPN_{name}_HOME", str(tmp_path / name.lower()))
    monkeypatch.setenv("FASTVPN_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))  # Where fonts are installed.
    monkeypatch.delenv("VTE_VERSION", raising=False)
    monkeypatch.delenv("TERM_PROGRAM", raising=False)
    monkeypatch.setenv("COLUMNS", "160")
    log.configure(tmp_path / "state" / "logs")
    yield root


@pytest.fixture
def add_profile(project: Path) -> Callable[..., Path]:
    def add(name: str = "NCVPN-DE-Berlin-TCP.ovpn", text: str | None = None, folder: str | None = None) -> Path:
        proto = "udp" if name.endswith("-UDP.ovpn") else "tcp"
        path = project / "profiles" / (folder or proto) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text or profile_text(proto))
        return path

    return add


@pytest.fixture
def env_file(project: Path) -> Path:
    path = project / ".env"
    path.write_text(f"FASTVPN_USERNAME={USERNAME}\nFASTVPN_PASSWORD='{PASSWORD}'\n")
    path.chmod(0o600)
    return path


@pytest.fixture
def archive(tmp_path: Path) -> Callable[[dict[str, str]], Path]:
    def build(members: dict[str, str]) -> Path:
        path = tmp_path / "servers.zip"
        with zipfile.ZipFile(path, "w") as bundle:
            for name, text in members.items():
                bundle.writestr(name, text)
        return path

    return build


@pytest.fixture
def fake_openvpn(tmp_path: Path) -> Path:
    path = tmp_path / "openvpn"
    path.write_text(f"#!{sys.executable}\n{FAKE.read_text()}")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path
