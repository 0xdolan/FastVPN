"""Draw the screenshots in docs/assets/screenshots.

    uv run scripts/screenshots.py

The program is real and the data is made up: a temporary folder, an example
account, and IP addresses reserved for documentation (RFC 5737). Nothing is read
from your .env, profiles, logs, or connection. IP addresses and the account are
also covered, so nobody has to wonder whether they are real.
"""

from __future__ import annotations

import io
import os
import re
import tempfile
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

from rich.console import Console
from rich.segment import Segment
from rich.style import Style
from rich.terminal_theme import TerminalTheme
from rich.text import Text

from fastvpn.cli import app, connection, doctor, profiles, selection
from fastvpn.console import THEME
from fastvpn.credentials import mask
from fastvpn.logs import log
from fastvpn.models import Server, read_city_code
from fastvpn.vpn.session import SessionInfo

OUTPUT = Path(__file__).resolve().parent.parent / "docs" / "assets" / "screenshots"
HOME = "/home/alex/FastVPN"
PLACES = {
    "AU-Sydney": "syd", "CA-Toronto": "yyz", "CH-Zurich": "zrh", "DE-Berlin": "ber", "DE-Frankfurt": "fra", "ES-Madrid": "mad",
    "FR-Paris": "cdg", "JP-Tokyo": "nrt", "MX-Queretaro": "qro", "NL-Amsterdam": "ams", "UK-London": "lon", "US-New York": "jfk",
}
LATENCY = {"AMS": 18.4, "FRA": 21.9, "BER": 27.3, "LON": 31.0, "CDG": 33.6, "ZRH": 35.2}
SERVER_IP, TUNNEL_IP, DNS_IP = "203.0.113.24", "198.51.100.7", "198.51.100.53"
DARK = TerminalTheme(
    (13, 17, 23), (230, 237, 243),
    [(72, 79, 88), (255, 123, 114), (63, 185, 80), (210, 153, 34), (88, 166, 255), (188, 140, 255), (57, 197, 207), (177, 186, 196)],
    [(110, 118, 129), (255, 161, 152), (86, 211, 100), (227, 179, 65), (121, 192, 255), (210, 168, 255), (86, 212, 221), (240, 246, 252)],
)
SENSITIVE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b|[\w.*+-]+@[\w.-]+\w")
COVER = Style(color="#484f58")
USERNAME, PASSWORD = "alex@example.com", "example-password"
LOG: list[tuple[str, str, str, dict[str, Any]]] = [
    ("debug", "openvpn", f"MANAGEMENT: CMD 'username \"Auth\" \"{USERNAME}\"'", {}),
    ("debug", "openvpn", "MANAGEMENT: CMD 'password [...]'", {}),
    ("info", "session.state", "Looking up the server", {"state": "RESOLVE"}),
    ("info", "session.state", "Opening a TCP connection", {"state": "TCP_CONNECT"}),
    ("info", "session.state", "Waiting for the server", {"state": "WAIT"}),
    ("info", "session.state", "Securing the connection", {"state": "AUTH"}),
    ("info", "session.state", "Assigning an address", {"state": "ASSIGN_IP", "tunnel_ip": TUNNEL_IP}),
    ("debug", "openvpn", "Initialization Sequence Completed", {}),
    ("info", "session.state", "Connected", {"state": "CONNECTED", "detail": "SUCCESS", "tunnel_ip": TUNNEL_IP, "remote_ip": SERVER_IP}),
    ("info", "routing.check", "Checked where traffic goes", {"device": "tun0", "ipv4": "tunnel", "ipv6": "tunnel", "dns": [DNS_IP]}),
]


class ExampleConsole(Console):
    """Print example paths in place of the temporary folder."""

    root = ""

    def print(self, *objects: Any, **options: Any) -> None:
        def example(item: Any) -> Any:
            if isinstance(item, Text) and self.root in item.plain:
                return Text(example(item.plain), style=item.style)
            if isinstance(item, str):
                return item.replace(f"{self.root}/state", "/home/alex/.local/state/fastvpn").replace(self.root, HOME)
            return item

        super().print(*map(example, objects), **options)


def prepare(root: Path) -> None:
    for place, code in PLACES.items():
        for protocol in ("tcp", "udp"):
            path = root / "profiles" / protocol / f"NCVPN-{place}-{protocol.upper()}.ovpn"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                f"client\ndev tun\nproto {protocol}\nremote {code}-c01.vpn.example.com 443\nauth-user-pass\n"
                "remote-cert-tls server\n<ca>\n-----BEGIN CERTIFICATE-----\nRVhBTVBMRQ==\n-----END CERTIFICATE-----\n</ca>\n"
            )
    env = root / ".env"
    env.write_text(f"FASTVPN_USERNAME={USERNAME}\nFASTVPN_PASSWORD={PASSWORD}\n")
    env.chmod(0o600)


def write_log(directory: Path) -> None:
    """Use the program's own log writer, so the masking in the picture is the real one."""
    log.configure(directory)
    log.redact(PASSWORD)
    log.redact(USERNAME, mask(USERNAME))
    log.session = "4f1c9a2e"
    for second, entry in enumerate(LOG, start=1):
        with patch("fastvpn.logs.datetime") as clock:
            clock.now.return_value = datetime(2026, 1, 15, 9, 30, second, tzinfo=UTC)
            log.write(*entry)


def demo_measure(servers: Sequence[Server]) -> list[tuple[Server, float | None]]:
    timed = [(server, LATENCY.get(read_city_code(server.path) or "", 180.0)) for server in servers]
    return sorted(timed, key=lambda item: item[1])


def demo_session() -> SessionInfo:
    return SessionInfo(
        id="4f1c9a2e", pid=1, background=True, state="CONNECTED", connected_at=time.time() - 5077,
        server={"protocol": "tcp", "country_code": "DE", "country": "Germany", "city": "Frankfurt", "city_code": "FRA"},
        tunnel_ip=TUNNEL_IP, remote_ip=SERVER_IP, remote_port="443", bytes_in=734003200, bytes_out=52428800, ipv6_blocked=True,
    )


def cover(screen: Console) -> None:
    """Replace every address with blocks. The text itself is gone, so it cannot be recovered."""
    covered: list[Segment] = []
    with screen._record_buffer_lock:
        for segment in screen._record_buffer:
            end = 0
            for found in SENSITIVE.finditer(segment.text):
                covered += [segment._replace(text=segment.text[end:found.start()]), Segment("█" * len(found[0]), COVER)]
                end = found.end()
            covered.append(segment._replace(text=segment.text[end:]))
        screen._record_buffer[:] = [segment for segment in covered if segment.text]


def draw_flag(svg: str) -> str:
    """Draw the German flag as shapes, because some systems have no flag emoji."""
    def shapes(found: re.Match[str]) -> str:
        x, y = float(found[2]), float(found[3]) - 14.5
        bands = "".join(f'<rect x="{x:g}" y="{y + 5.5 * row:g}" width="24" height="5.5" fill="{color}"/>'
                        for row, color in enumerate(("#000", "#d00", "#ffce00")))
        return f"{bands}{found[1]}&#160;&#160;"

    return re.sub(r'(<text [^>]*?x="([\d.]+)" y="([\d.]+)"[^>]*>)🇩🇪', shapes, svg)


def capture(root: Path, name: str, words: list[str], width: int) -> None:
    screen = ExampleConsole(theme=THEME, record=True, width=width, file=io.StringIO(), force_terminal=True, color_system="truecolor", highlight=False)
    screen.root = str(root)
    screen.print(f"[bold green]$[/] fastvpn {' '.join(words)}".rstrip(), highlight=False)
    real_checks = doctor.run_checks

    def checks(*args: Any, **options: Any) -> list[Any]:
        example = {"Python": "3.15.2", "OpenVPN": "2.7.0 at /usr/sbin/openvpn", "DNS setup": "handled by OpenVPN",
                   "Root access": "/usr/bin/sudo starts OpenVPN", "Tunnel device": "/dev/net/tun",
                   "Log folder": "/home/alex/.local/state/fastvpn/logs", "Runtime folder": "/run/user/1000/fastvpn"}
        found = real_checks(*args, **options)
        return [{**item, "status": "ok" if item["name"] in example else item["status"],
                 "detail": example.get(item["name"], item["detail"].replace(str(root), HOME))} for item in found]

    session = demo_session() if name == "status" else None
    routing: dict[str, object] = {"ipv4": "tunnel", "ipv6": "tunnel", "dns": [DNS_IP]}
    with (
        patch.object(app, "make_console", lambda *_args, **_options: screen),
        patch.object(connection, "_snapshot", lambda _ctx: (session, True, routing if session else None)),
        patch.object(doctor, "run_checks", checks),
        patch.object(doctor, "current_session", lambda _paths: (None, False)),
        patch.object(doctor, "openvpn_processes", lambda: []),
        patch.object(selection, "measure", demo_measure),
        patch.object(profiles, "measure", demo_measure),
    ):
        app.main(words)
    if PASSWORD in screen.export_text(clear=False) or USERNAME in screen.export_text(clear=False):
        raise SystemExit(f"{name}: the program printed the example credentials.")
    cover(screen)
    svg = screen.export_svg(title="FastVPN", theme=DARK, unique_id=f"fastvpn-{name}")
    svg = re.sub(r"\s*@font-face \{.*?\n    \}", "", svg, flags=re.DOTALL)  # No requests to a font server.
    svg = svg.replace("Fira Code, monospace", "ui-monospace, 'DejaVu Sans Mono', Menlo, Consolas, monospace")
    svg = draw_flag(svg)
    if re.search("[🇦-🇿]", svg):
        raise SystemExit(f"{name}: the picture holds a flag that draw_flag cannot draw.")
    private = [str(root), str(Path.home()), os.environ.get("USER") or "\0"]
    if found := [word for word in private if word in svg]:
        raise SystemExit(f"{name}: the picture holds {len(found)} private value(s). Nothing was written for it.")
    (OUTPUT / f"{name}.svg").write_text(re.sub(r"[ \t]+\n", "\n", svg), encoding="utf-8")
    print(f"docs/assets/screenshots/{name}.svg")


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fastvpn-demo-") as folder:
        root = Path(folder).resolve()
        prepare(root)
        for name in [name for name in os.environ if name.startswith("FASTVPN_") or name in ("NO_COLOR", "VTE_VERSION")]:
            del os.environ[name]
        os.environ["TZ"] = "UTC"  # The local time zone would hint at where the author is.
        time.tzset()
        write_log(root / "state" / "logs")
        os.environ["FASTVPN_ROOT"] = str(root)
        for name in ("CONFIG", "DATA", "CACHE", "STATE"):
            os.environ[f"FASTVPN_{name}_HOME"] = str(root / name.lower())
        os.environ["FASTVPN_RUNTIME_DIR"] = str(root / "run")
        capture(root, "overview", ["help"], 92)
        capture(root, "status", ["status"], 64)
        capture(root, "list", ["list", "germany"], 84)
        capture(root, "ping", ["ping", "--limit", "6"], 76)
        capture(root, "doctor", ["doctor"], 84)
        capture(root, "logs", ["logs", "--session", "last", "--lines", "10"], 130)


if __name__ == "__main__":
    main()
