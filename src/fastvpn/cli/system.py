"""Dashboard, setup, creds, logs, report, and paths."""

from __future__ import annotations

import argparse
import getpass
import os
import platform
import re
import socket
import sys
import time
from pathlib import Path

from rich.console import RenderableType
from rich.prompt import Confirm
from rich.text import Text

from fastvpn import distribution_version
from fastvpn.catalog import load_servers
from fastvpn.cli.connection import status_view
from fastvpn.cli.context import Context
from fastvpn.cli.doctor import doctor, run_checks
from fastvpn.cli.profiles import download_profiles, import_all, local_archives
from fastvpn.console import emit_json, log_text, mapping_panel
from fastvpn.credentials import PASSWORD_KEY, SETUP_HINT, USERNAME_KEY, env_path, mask, resolve_credentials
from fastvpn.envfile import lock_env_file, update_env_file
from fastvpn.errors import EXIT_OK, EXIT_USAGE, FastVPNError
from fastvpn.fetch import SOURCES
from fastvpn.logs import JSON_NAME, TEXT_NAME, clean_text, format_line, log, matches, parse_record, read_records
from fastvpn.models import AppPaths
from fastvpn.paths import write_private
from fastvpn.vpn.session import current_session

__all__ = ["creds", "doctor", "home", "logs", "paths", "report", "setup"]


def home(ctx: Context) -> int:
    servers = load_servers(ctx.paths)
    try:
        login = resolve_credentials(ctx.paths, explicit=ctx.env_file).public()
        missing = ""
    except FastVPNError as exc:
        login, missing = None, str(exc)
    info, _ = current_session(ctx.paths)
    if not ctx.human:
        payload = {"version": distribution_version(), "state": info.state if info else "DISCONNECTED",
                   "profiles": len(servers), "credentials": login}
        row = {**payload, "credentials": login is not None}
        ctx.records([row], [(key, key) for key in row], title="", empty="", payload=payload)
        return EXIT_OK
    ctx.out.print(status_view(ctx))
    countries = len({server.country_code for server in servers if server.country_code})
    ready: list[tuple[str, RenderableType]] = [
        ("Profiles", f"{len(servers)} in {countries} countries" if servers else Text("none installed", style="warn")),
        ("Credentials", f"{login['username']}  ({login['path'] or login['source']})" if login else Text(missing, style="warn")),
    ]
    if login and not login["private"]:
        ready.append(("", Text("Other users can read that file. Run: fastvpn creds lock", style="warn")))
    ctx.out.print(mapping_panel("Ready to use" if servers and login else "Not set up yet", ready, border="bright_black"))
    if not servers or not login:
        tips = (("fastvpn setup", "get ready in one step"),)
    elif info:
        tips = (("fastvpn status --watch", "follow the connection"), ("fastvpn disconnect", "stop the VPN"))
    else:
        tips = (("fastvpn connect", "choose a server"), ("fastvpn connect de --fastest", "best server in Germany"), ("fastvpn help", "all commands"))
    for command, text in tips:
        ctx.out.print(Text.assemble("  ", (f"{command:<30}", "command"), (text, "muted")))
    return EXIT_OK


# Setup and credentials


def _default_env(paths: AppPaths) -> Path:
    """A checkout or --root keeps its own .env. A plain install uses the config folder."""
    return paths.user_env if paths.scan_roots[0][1] == "data" else paths.project_env


def setup(ctx: Context, args: argparse.Namespace) -> int:
    if not ctx.human:
        raise FastVPNError("setup is interactive. For scripts use: creds set, import, fetch, and doctor.", EXIT_USAGE)
    if ctx.dry_run:
        ctx.note("Would save credentials if missing, lock the env file, install profiles if missing, and run the checks.")
        return EXIT_OK
    ctx.note("1/3  Credentials", "brand")
    try:
        login = resolve_credentials(ctx.paths, explicit=ctx.env_file, lock=True)
        ctx.note(f"Using {mask(login.username)} from {login.path or login.source}", "ok")
    except FastVPNError as exc:
        if not ctx.interactive:
            raise
        ctx.note(str(exc))
        path = env_path(ctx.paths, ctx.env_file) or _default_env(ctx.paths)
        _save_credentials(ctx, path, None, False)

    ctx.note("2/3  Profiles", "brand")
    servers = load_servers(ctx.paths)
    archives = local_archives(ctx)
    if servers:
        ctx.note(f"{len(servers)} already installed. Update them with: fastvpn fetch", "ok")
    elif archives:
        found = import_all(ctx, archives)
        ctx.note(f"{found.found} profiles installed in {found.destination}", "ok")
    elif args.yes or (ctx.interactive and Confirm.ask("Download the server lists?", console=ctx.err, default=True)):
        found = download_profiles(ctx, SOURCES["grouped"])
        ctx.note(f"{found.found} profiles installed in {found.destination}", "ok")
    else:
        ctx.note("Skipped. Later: fastvpn fetch", "warn")

    ctx.note("3/3  Checks", "brand")
    return doctor(ctx, argparse.Namespace(online=False, fix=True))


def creds(ctx: Context, args: argparse.Namespace) -> int:
    action = args.action or "show"
    path = env_path(ctx.paths, ctx.env_file)
    if action == "set":
        if args.user and ctx.env_file:
            raise FastVPNError("Use --user or --env-file, not both.", EXIT_USAGE)
        target = ctx.paths.user_env if args.user else path or _default_env(ctx.paths)
        if ctx.dry_run:
            ctx.note(f"Would save {USERNAME_KEY} and {PASSWORD_KEY} to {target}")
            return EXIT_OK
        return _save_credentials(ctx, target, args.username, args.password_stdin)
    if action == "lock":
        if path is None or not path.is_file():
            raise FastVPNError("There is no env file to lock.", hint=SETUP_HINT)
        if ctx.dry_run:
            ctx.note(f"Would set {path} to 0600")
            return EXIT_OK
        changed = lock_env_file(path)
        ctx.note(f"{path} is {'now' if changed else 'already'} private (0600)", "ok")
        return EXIT_OK
    public = resolve_credentials(ctx.paths, explicit=ctx.env_file).public()
    if not ctx.human:
        ctx.records([public], [(key, key) for key in public], title="", empty="", payload=public)
        return EXIT_OK
    access = Text("only you", style="ok") if public["private"] else Text("other users too. Run: fastvpn creds lock", style="err")
    ctx.out.print(mapping_panel("Credentials", [
        ("Username", str(public["username"])),
        ("Password", "set (never shown)"),
        ("From", str(public["path"] or public["source"])),
        ("Readable by", access if public["path"] else "this process"),
    ]))
    return EXIT_OK


def _save_credentials(ctx: Context, path: Path, username: str | None, password_stdin: bool) -> int:
    if not password_stdin and not sys.stdin.isatty():
        raise FastVPNError("Cannot ask for a password without a terminal.", EXIT_USAGE, hint="Use --username NAME --password-stdin")
    if password_stdin and not username:
        raise FastVPNError("--password-stdin needs --username.", EXIT_USAGE)
    if not username:
        ctx.err.print("Username: ", end="")
        username = sys.stdin.readline().strip()
    password = sys.stdin.readline().rstrip("\r\n") if password_stdin else getpass.getpass("Password (hidden): ")
    if not username or not password:
        raise FastVPNError("The username and password cannot be empty.")
    if clean_text(username + password) != username + password:
        raise FastVPNError("The username or password contains a control character.")
    log.redact(password)
    log.redact(username, mask(username))
    update_env_file(path, {USERNAME_KEY: username, PASSWORD_KEY: password})
    log.info("env.saved", "Saved credentials", path=path)
    ctx.note(f"Saved to {path} (0600)", "ok")
    if os.environ.get(USERNAME_KEY) or os.environ.get(PASSWORD_KEY):
        ctx.warn(f"{USERNAME_KEY}/{PASSWORD_KEY} are also set in this shell and take priority over the file.")
    return EXIT_OK


# Logs and diagnostics


def logs(ctx: Context, args: argparse.Namespace) -> int:
    directory = ctx.paths.log_dir
    if args.clear:
        if ctx.dry_run:
            ctx.note(f"Would delete the logs in {directory}")
            return EXIT_OK
        ctx.note(f"Deleted {log.clear()} log files.", "ok")
        return EXIT_OK
    records = read_records(directory, level=args.level, session=args.session, limit=args.lines)
    for record in records:
        _print_record(ctx, record)
    if not records:
        ctx.note("No matching log entries.")
    elif ctx.human and not args.follow:
        ctx.note(f"Files: {directory / TEXT_NAME} (text), {directory / JSON_NAME} (JSON lines)")
    if args.follow:
        session = args.session
        if session == "last":
            session = next((item["session"] for item in reversed(records) if item.get("session")), None)
        _follow(ctx, directory / JSON_NAME, args.level, session)
    return EXIT_OK


def _print_record(ctx: Context, record: dict[str, object]) -> None:
    if ctx.format == "json":
        emit_json(record, compact=True)
    elif ctx.human:
        ctx.out.print(log_text(record), soft_wrap=True)
    else:
        sys.stdout.write(format_line(record) + "\n")
        sys.stdout.flush()


def _follow(ctx: Context, path: Path, level: str, session: str | None) -> None:
    """Print new records until Ctrl+C, also across log rotation."""
    position = path.stat().st_size if path.exists() else 0
    inode = path.stat().st_ino if path.exists() else None
    pending = b""
    while True:
        time.sleep(0.5)
        try:
            with path.open("rb") as handle:
                info = os.fstat(handle.fileno())
                if info.st_ino != inode or info.st_size < position:
                    inode, position, pending = info.st_ino, 0, b""
                handle.seek(position)
                data = handle.read()
        except FileNotFoundError:
            continue
        position += len(data)
        *lines, pending = (pending + data).split(b"\n")
        for line in lines:
            record = parse_record(line.decode("utf-8", "replace"))
            if record is not None and matches(record, level, session):
                _print_record(ctx, record)


def report(ctx: Context, args: argparse.Namespace) -> int:
    """Everything needed to troubleshoot, without secrets or personal details."""
    lines = [
        f"FastVPN {distribution_version()}  Python {platform.python_version()}  {platform.system()} {platform.release()}",
        "", "Checks",
    ]
    for check in run_checks(ctx):
        lines.append(f"  [{check['status']}] {check['name']}: {check['detail']}")
    lines += ["", "Last 200 log entries"]
    lines += [f"  {format_line(record)}" for record in read_records(ctx.paths.log_dir, limit=200)]
    text = _anonymous(ctx, "\n".join(lines) + "\n")
    if args.output and not ctx.dry_run:
        target = args.output.expanduser()
        if target.exists():
            raise FastVPNError(f"{target} already exists. Choose another name.")
        write_private(target, text.encode())
        ctx.note(f"Wrote {target}. Read it before you share it.", "ok")
    elif ctx.format == "json":
        emit_json({"report": text})
    else:
        sys.stdout.write(text)
    return EXIT_OK


def _anonymous(ctx: Context, text: str) -> str:
    text = "\n".join(log.scrub(line) for line in text.split("\n"))
    try:
        username = resolve_credentials(ctx.paths, explicit=ctx.env_file).username
        text = text.replace(username, "[username]").replace(mask(username), "[username]")
    except FastVPNError:
        pass
    text = re.sub(r"\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b", "[mac]", text, flags=re.IGNORECASE)
    text = text.replace(str(Path.home()), "~")
    for word, label in ((socket.gethostname(), "[host]"), (getpass.getuser(), "[user]")):
        text = re.sub(rf"\b{re.escape(word)}\b", label, text)
    return text


def paths(ctx: Context, _args: argparse.Namespace) -> int:
    env = env_path(ctx.paths, ctx.env_file)
    items = {
        "root": ctx.paths.root,
        "env_file": env or _default_env(ctx.paths),
        "profiles": ctx.paths.profiles_dir,
        "logs": ctx.paths.log_dir,
        "state": ctx.paths.state_dir,
        "cache": ctx.paths.cache_dir,
        "config": ctx.paths.config_dir,
        "runtime": ctx.paths.runtime_dir,
    }
    rows = [{"name": name, "path": str(path), "exists": path.exists()} for name, path in items.items()]
    ctx.records(rows, (("name", "Name"), ("path", "Path"), ("exists", "Exists")), title="Paths", empty="",
                payload={name: str(path) for name, path in items.items()})
    return EXIT_OK
