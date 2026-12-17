"""Full sessions as separate processes, against the stand-in for OpenVPN."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from conftest import PASSWORD, USERNAME, profile_text

SOURCE = Path(__file__).resolve().parent.parent / "src"


class Runner:
    def __init__(self, binary: Path, record: Path, logs: Path) -> None:
        self.binary, self.record, self.logs = binary, record, logs
        self.environment = {**os.environ, "PYTHONPATH": str(SOURCE), "FAKE_OPENVPN_RECORD": str(record)}

    def command(self, *words: str) -> list[str]:
        return [sys.executable, "-m", "fastvpn", *words]

    def run(self, *words: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(self.command(*words), env=self.environment, capture_output=True, text=True, timeout=60, check=False)

    def connect(self, *words: str) -> subprocess.CompletedProcess[str]:
        return self.run("connect", "berlin", "--no-sudo", "--openvpn", str(self.binary), *words)

    def status(self) -> dict[str, object]:
        return json.loads(self.run("status", "--format", "json").stdout)


@pytest.fixture
def vpn(fake_openvpn: Path, add_profile: Callable[..., Path], env_file: Path, tmp_path: Path):  # type: ignore[no-untyped-def]
    add_profile()
    record = tmp_path / "record"
    record.mkdir()
    runner = Runner(fake_openvpn, record, tmp_path / "state" / "logs")
    yield runner
    runner.run("disconnect")


def test_background_session(vpn: Runner) -> None:
    done = vpn.connect("--background")
    assert done.returncode == 0, done.stderr
    status = vpn.status()
    assert status["connected"] and status["supervised"]

    start = json.loads((vpn.record / "start.json").read_text())
    assert "remote vpn.example.com 443" in start["config"]
    assert not any(name.startswith("FASTVPN_") for name in start["env"])
    login = json.loads((vpn.record / "login.json").read_text())
    assert login["username"] == f'"{USERNAME}"'
    assert login["password"] == '"pa ss#\\"\\\\word"'

    again = vpn.connect("--background")
    assert again.returncode == 1 and "Already connected" in again.stderr
    assert vpn.run("disconnect").returncode == 0
    assert not vpn.status()["connected"]

    everything = done.stdout + done.stderr + "".join(path.read_text() for path in vpn.logs.glob("fastvpn.*")) + " ".join(start["argv"])
    assert PASSWORD not in everything and USERNAME not in everything and 'pa ss#' not in everything


def test_reconnect_repeats_the_last_server(vpn: Runner) -> None:
    assert vpn.connect("-b").returncode == 0
    assert vpn.run("disconnect").returncode == 0
    done = vpn.run("reconnect", "-b", "--no-sudo", "--openvpn", str(vpn.binary))
    assert done.returncode == 0, done.stderr
    assert vpn.status()["session"]["server"]["city"] == "Berlin"  # type: ignore[index]


def test_wrong_password(vpn: Runner, env_file: Path) -> None:
    env_file.write_text("FASTVPN_USERNAME=alice\nFASTVPN_PASSWORD=reject-me\n")
    done = vpn.connect("-b")
    assert done.returncode == 3 and "rejected the username or password" in done.stderr
    assert "reject-me" not in "".join(path.read_text() for path in vpn.logs.glob("fastvpn.*"))


def test_start_failure(vpn: Runner, add_profile: Callable[..., Path]) -> None:
    add_profile(text=profile_text(host="fail-to-start.example.com"))
    done = vpn.connect()
    assert done.returncode == 4 and "something is wrong" in done.stderr
    assert not vpn.status()["connected"]


def test_foreground_stops_on_interrupt(vpn: Runner) -> None:
    command = vpn.command("connect", "berlin", "--no-sudo", "--openvpn", str(vpn.binary))
    process = subprocess.Popen(command, env=vpn.environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 20
    while not vpn.status()["connected"] and time.monotonic() < deadline:
        time.sleep(0.1)
    process.send_signal(signal.SIGINT)
    _out, err = process.communicate(timeout=20)
    assert process.returncode == 0 and "Disconnected" in err
    assert not vpn.status()["connected"]


def test_lost_supervisor_is_recovered(vpn: Runner) -> None:
    assert vpn.connect("-b").returncode == 0
    os.kill(vpn.status()["session"]["pid"], signal.SIGKILL)  # type: ignore[index]
    time.sleep(0.5)
    status = vpn.status()
    assert status["connected"] and not status["supervised"]
    assert vpn.run("disconnect").returncode == 0
    assert vpn.status()["session"] is None
