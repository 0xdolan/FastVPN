"""connect, disconnect, reconnect, status, ip."""

from __future__ import annotations

import argparse
import json
import shlex
import time
from pathlib import Path

from rich.console import Group, RenderableType
from rich.live import Live
from rich.prompt import Confirm
from rich.spinner import Spinner
from rich.text import Text

from fastvpn.audit import require_safe
from fastvpn.catalog import describe_server
from fastvpn.cli.context import Context
from fastvpn.cli.selection import choose_server, place
from fastvpn.console import BRAND, emit_json, human_bytes, human_duration, mapping_panel
from fastvpn.credentials import load_env, resolve_credentials, settings
from fastvpn.errors import EXIT_ERROR, EXIT_OK, EXIT_USAGE, FastVPNError
from fastvpn.logs import log
from fastvpn.models import AppPaths, Server
from fastvpn.network import check_routing, ipv6_enabled, public_ip
from fastvpn.paths import private_directory, write_private
from fastvpn.vpn.openvpn import MINIMUM_VERSION, build_command, find_openvpn, needs_sudo, openvpn_version
from fastvpn.vpn.processes import kill_openvpn, openvpn_processes
from fastvpn.vpn.session import STATE_LABELS, Session, SessionInfo, current_session, stop_session


def connect(ctx: Context, args: argparse.Namespace) -> int:
    return _connect(ctx, args, choose_server(ctx, args))


def reconnect(ctx: Context, args: argparse.Namespace) -> int:
    info, _ = current_session(ctx.paths)
    record = info.server if info and info.server else _last_server(ctx.paths)
    path = Path(str(record.get("path", "")))
    if not record or not path.is_file():
        raise FastVPNError("There is no earlier connection to repeat.", hint="Start with: fastvpn connect")
    args.replace = True
    return _connect(ctx, args, describe_server(path, str(record.get("source", "file")), None))


def _connect(ctx: Context, args: argparse.Namespace, server: Server) -> int:
    if args.timeout <= 0:
        raise FastVPNError("--timeout must be more than zero.", EXIT_USAGE)
    audit = require_safe(server.path)
    for warning in audit.warnings:
        ctx.warn(warning)
    binary = find_openvpn(args.openvpn)
    version = openvpn_version(binary)
    if version and version < MINIMUM_VERSION:
        raise FastVPNError(f"OpenVPN {'.'.join(map(str, version))} is too old. Version 2.5 or newer is needed.")
    command = build_command(
        binary=binary,
        socket=ctx.paths.runtime_dir / "openvpn.sock",
        sudo=needs_sudo(forced=args.sudo, disabled=args.no_sudo),
        block_ipv6=_block_ipv6(ctx, args),
        version=version,
        extra=args.extra,
    )
    if ctx.dry_run:
        return _show_plan(ctx, server, command)

    credentials = resolve_credentials(ctx.paths, explicit=ctx.env_file, ask=args.ask, lock=True)
    _make_room(ctx, replace=args.replace)
    private_directory(ctx.paths.state_dir)
    ctx.note(f"Connecting to {place(server.to_dict())} over {server.protocol.upper()}")
    view = _LiveView(ctx)
    session = Session(ctx.paths, server, credentials, background=args.background, listener=view.update)
    if command[0].endswith("/sudo"):
        ctx.note("OpenVPN needs root to create the tunnel. sudo may ask for your login password.")
    session.start(command, audit.config)  # Before the live view, so sudo can prompt cleanly.
    try:
        with view.show(session.info):
            session.wait_connected(args.timeout)
            write_private(ctx.paths.last_file, json.dumps(server.to_dict()).encode())
            routing = _checked_routing(session.info)
            view.routing = routing
            if not args.background:
                _warn_routing(ctx, routing)
                if ctx.format == "json":
                    emit_json(_status_payload(session.info, True, routing), compact=True)
                else:
                    ctx.note("Connected. Press Ctrl+C to disconnect.", "ok")
                session.run()
    except BaseException:
        session.stop()  # Never leave a tunnel behind that the user was told failed.
        raise
    if args.background:
        session.detach()
        _warn_routing(ctx, routing)
        if ctx.format == "json":
            emit_json(_status_payload(session.info, True, routing))
        else:
            ctx.out.print(_panel(session.info, routing))
            ctx.note("Running in the background. Stop it with: fastvpn disconnect")
        return EXIT_OK
    ctx.note("Disconnected.")
    return EXIT_OK


def _block_ipv6(ctx: Context, args: argparse.Namespace) -> bool:
    choice = args.ipv6 or settings(load_env(ctx.paths, ctx.env_file)).get("FASTVPN_IPV6", "block").lower()
    if choice not in {"block", "allow"}:
        raise FastVPNError(f"FASTVPN_IPV6 must be block or allow. Got: {choice}")
    return choice == "block" and ipv6_enabled()


def _show_plan(ctx: Context, server: Server, command: list[str]) -> int:
    try:
        source = resolve_credentials(ctx.paths, explicit=ctx.env_file)
        login = f"{source.source} ({source.public()['username']})"
    except FastVPNError as exc:
        login = f"missing: {exc}"
    if ctx.format == "json":
        emit_json({"dry_run": True, "server": server.to_dict(), "credentials": login, "command": command})
        return EXIT_OK
    ctx.out.print(
        mapping_panel("Dry run: nothing was started", [
            ("Server", place(server.to_dict())),
            ("Profile", server.filename),
            ("Protocol", server.protocol.upper()),
            ("Credentials", login),
        ])
    )
    ctx.out.print(Text(shlex.join(command), style="muted"), soft_wrap=True)
    return EXIT_OK


def _make_room(ctx: Context, *, replace: bool) -> None:
    info, _ = current_session(ctx.paths)
    if info is not None:
        where = place(info.server)
        if not replace:
            if not ctx.interactive:
                raise FastVPNError(f"Already connected to {where}.", hint="Add --replace, or run: fastvpn disconnect")
            if not Confirm.ask(f"Already connected to {where}. Switch?", console=ctx.err, default=True):
                raise FastVPNError("Kept the current connection.")
        ctx.note(f"Disconnecting from {where}…")
        stop_session(ctx.paths)
    if others := openvpn_processes():
        ctx.warn(f"OpenVPN is also running outside FastVPN (pid {', '.join(str(item['pid']) for item in others)}). Routes may conflict.")


def _last_server(paths: AppPaths) -> dict[str, object]:
    try:
        record = json.loads(paths.last_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


# Routing


def _checked_routing(info: SessionInfo) -> dict[str, object]:
    routing = check_routing(info.tunnel_ip)
    log.write("info" if _routing_ok(routing) else "warning", "routing.check", "Checked where traffic goes", routing)
    return routing


def _routing_ok(routing: dict[str, object]) -> bool:
    return routing["ipv4"] == "tunnel" and routing["ipv6"] != "direct"


def _warn_routing(ctx: Context, routing: dict[str, object]) -> None:
    if routing["ipv4"] != "tunnel":
        ctx.warn("Connected, but IPv4 traffic does not go through the VPN. See: fastvpn logs --session last")
    if routing["ipv6"] == "direct":
        ctx.warn("IPv6 traffic bypasses the VPN. Websites can see your real IPv6 address.")


# Views


class _LiveView:
    """A status panel pinned under the scrolling messages."""

    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.info: SessionInfo | None = None
        self.routing: dict[str, object] | None = None
        self.live: Live | None = None
        self._state = ""
        self._spinner = Spinner("dots", style=BRAND)

    def show(self, info: SessionInfo) -> Live:
        self.info = info
        animated = self.ctx.human and self.ctx.err.is_terminal and not self.ctx.quiet
        self.live = Live(self, console=self.ctx.err, refresh_per_second=4, transient=True, auto_refresh=animated)
        if not animated:
            self.live = Live("", console=self.ctx.err, transient=True, auto_refresh=False)
        return self.live

    def update(self, info: SessionInfo, line: str | None) -> None:
        self.info = info
        if line and self.ctx.verbose:
            self.ctx.err.print(Text(line, style="muted"), soft_wrap=True)
        if info.state != self._state:
            self._state = info.state
            if not self.ctx.err.is_terminal or info.state == "RECONNECTING":
                self.ctx.note(STATE_LABELS.get(info.state, info.state), "warn" if info.state == "RECONNECTING" else "muted")

    def __rich__(self) -> RenderableType:
        assert self.info is not None
        if self.info.state == "CONNECTED":
            return _panel(self.info, self.routing)
        self._spinner.update(text=Text(f"{STATE_LABELS.get(self.info.state, self.info.state)}…", style="brand"))
        return Group(self._spinner)


def _panel(info: SessionInfo, routing: dict[str, object] | None, *, supervised: bool = True) -> RenderableType:
    up = info.state == "CONNECTED"
    server = info.server
    state = Text(f"● {STATE_LABELS.get(info.state, info.state)}", style="ok" if up else "warn")
    if info.connected_at:
        state.append(f"  {human_duration(time.time() - info.connected_at)}", style="muted")
    rows: list[tuple[str, RenderableType]] = [
        ("Status", state),
        ("Server", place(server)),
        ("Protocol", Text(str(server.get("protocol", "?")).upper(), style=str(server.get("protocol", "")) if server.get("protocol") in {"tcp", "udp"} else "")),
    ]
    if info.remote_ip:
        rows.append(("VPN server IP", f"{info.remote_ip}:{info.remote_port}"))
    if info.tunnel_ip:
        rows.append(("Tunnel IP", info.tunnel_ip))
    rows.append(("Traffic", f"↓ {human_bytes(info.bytes_in)}   ↑ {human_bytes(info.bytes_out)}"))
    if info.reconnects:
        rows.append(("Reconnects", str(info.reconnects)))
    if routing is not None and up:
        rows += [
            ("IPv4", _route_text(routing["ipv4"])),
            ("IPv6", _route_text("blocked" if info.ipv6_blocked and routing["ipv6"] == "tunnel" else routing["ipv6"])),
        ]
        if routing["dns"]:
            rows.append(("DNS", " ".join(str(item) for item in routing["dns"])))  # type: ignore[attr-defined]
    if not supervised:
        rows.append(("Note", Text("FastVPN is no longer supervising this. Run: fastvpn reconnect", style="warn")))
    return mapping_panel("FastVPN", rows, border="green" if up else "yellow")


def _route_text(value: object) -> Text:
    return {
        "tunnel": Text("through the VPN", style="ok"),
        "blocked": Text("blocked", style="ok"),
        "none": Text("not in use", style="ok"),
        "direct": Text("NOT through the VPN", style="err"),
    }[str(value)]


def _status_payload(info: SessionInfo | None, supervised: bool, routing: dict[str, object] | None) -> dict[str, object]:
    return {
        "connected": info is not None and info.state == "CONNECTED",
        "supervised": supervised,
        "session": info.to_dict() if info else None,
        "routing": routing,
    }


def _snapshot(ctx: Context) -> tuple[SessionInfo | None, bool, dict[str, object] | None]:
    info, supervised = current_session(ctx.paths)
    routing = check_routing(info.tunnel_ip) if info and info.state == "CONNECTED" else None
    return info, supervised, routing


def status_view(ctx: Context) -> RenderableType:
    info, supervised, routing = _snapshot(ctx)
    if info is not None:
        return _panel(info, routing, supervised=supervised)
    rows: list[tuple[str, RenderableType]] = [("Status", Text("○ Not connected", style="muted"))]
    last = _last_server(ctx.paths)
    if last:
        rows.append(("Last server", f"{place(last)} ({str(last.get('protocol', '')).upper()})"))
    return mapping_panel("FastVPN", rows, border="bright_black")


def status(ctx: Context, args: argparse.Namespace) -> int:
    """Exit code 0 means connected, 1 means not connected."""
    if args.watch and ctx.human and ctx.out.is_terminal:
        with Live(status_view(ctx), console=ctx.out, refresh_per_second=2) as live:
            try:
                while True:
                    time.sleep(1)
                    live.update(status_view(ctx))
            except KeyboardInterrupt:
                return EXIT_OK
    if args.watch:
        raise FastVPNError("--watch needs a terminal and the table format.", EXIT_USAGE)
    info, supervised, routing = _snapshot(ctx)
    payload = _status_payload(info, supervised, routing)
    if ctx.format == "json":
        emit_json(payload)
    elif ctx.human:
        ctx.out.print(status_view(ctx))
    else:
        row = {"state": info.state if info else "DISCONNECTED", "location": place(info.server, plain=True) if info else None,
               "tunnel_ip": info.tunnel_ip if info else None, **{key: (routing or {}).get(key) for key in ("ipv4", "ipv6")}}
        ctx.records([row], [(key, key) for key in row], title="", empty="", payload=payload)
    return EXIT_OK if payload["connected"] else EXIT_ERROR


def disconnect(ctx: Context, args: argparse.Namespace) -> int:
    info, _ = current_session(ctx.paths)
    if ctx.dry_run:
        others = openvpn_processes() if args.all else []
        found = [f"session in {place(info.server)}"] if info else []
        found += [f"OpenVPN pid {item['pid']}" for item in others]
        ctx.note("Would stop: " + (", ".join(found) or "nothing"))
        return EXIT_OK
    stopped: list[str] = []
    if info is not None:
        try:
            stop_session(ctx.paths)
        except FastVPNError:
            if not args.force or info.openvpn_pid is None:
                raise
            ctx.warn("OpenVPN did not stop. Killing it.")
            kill_openvpn([info.openvpn_pid], force=True)
        stopped.append(place(info.server))
    if args.all and (others := openvpn_processes()):
        pids = [int(str(item["pid"])) for item in others]
        question = f"Stop {len(pids)} other OpenVPN process(es): {', '.join(map(str, pids))}?"
        if not args.yes and not ctx.interactive:
            raise FastVPNError("Other OpenVPN processes are running. Add --yes to stop them.", EXIT_USAGE)
        if args.yes or Confirm.ask(question, console=ctx.err, default=False):
            kill_openvpn(pids, force=args.force)
            stopped += [f"pid {pid}" for pid in pids]
    if ctx.format == "json":
        emit_json({"stopped": stopped})
    elif stopped:
        ctx.note(f"Disconnected: {', '.join(stopped)}", "ok")
    else:
        ctx.note("Not connected.")
    return EXIT_OK


def ip(ctx: Context, _args: argparse.Namespace) -> int:
    address = public_ip()
    info, _ = current_session(ctx.paths)
    connected = info is not None and info.state == "CONNECTED"
    payload = {**address, "vpn": connected}
    if ctx.human:
        where = ", ".join(part for part in (address["city"], address["region"], address["country"]) if part)
        ctx.out.print(mapping_panel("Public IP", [
            ("Address", Text(address["ip"], style="bold")),
            ("Location", where or "unknown"),
            ("Network", address["org"] or "unknown"),
            ("VPN", Text("connected", style="ok") if connected else Text("not connected: this is your real address", style="warn")),
        ]))
    else:
        ctx.records([payload], [(key, key) for key in payload], title="", empty="", payload=payload)
    return EXIT_OK
