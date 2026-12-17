"""list, show, ping, fetch, import."""

from __future__ import annotations

import argparse
from pathlib import Path

from rich.console import RenderableType
from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn, TransferSpeedColumn
from rich.text import Text

from fastvpn.audit import read_profile
from fastvpn.catalog import ServerFilter, load_servers, summarize
from fastvpn.cli.context import Context
from fastvpn.cli.selection import COUNTRY_COLUMNS, SERVER_COLUMNS, filter_from, find_profile, installed, match_target, place
from fastvpn.console import emit_json, mapping_panel
from fastvpn.errors import EXIT_ERROR, EXIT_OK, EXIT_USAGE, FastVPNError
from fastvpn.fetch import LOCAL_ARCHIVES, SOURCES, ImportReport, fetch_url, import_path
from fastvpn.network import measure

_REPORT_STYLE = {"added": "ok", "updated": "ok", "unchanged": "muted", "kept": "muted", "pruned": "warn", "rejected": "err"}


def list_profiles(ctx: Context, args: argparse.Namespace) -> int:
    servers = match_target(installed(ctx), args.query or "", filter_from(args))
    empty = "No profile matches."
    if args.summary:
        rows = summarize(servers)
        ctx.records(rows, COUNTRY_COLUMNS, title="Profiles by country", empty=empty, payload={"total": len(servers), "countries": rows})
    else:
        shown = [server.to_dict() for server in (servers[: args.limit] if args.limit else servers)]
        columns = [item for item in SERVER_COLUMNS if not (ctx.human and item[0] == "virtual")]  # The name says it.
        ctx.records(shown, columns, title="Profiles", empty=empty, payload={"total": len(servers), "servers": shown})
        if ctx.human and len(shown) < len(servers):
            ctx.note(f"{len(servers) - len(shown)} more not shown.")
    return EXIT_OK if servers else EXIT_ERROR


def show(ctx: Context, args: argparse.Namespace) -> int:
    servers = load_servers(ctx.paths)
    server = find_profile(servers, args.profile)
    if server is None:
        matches = match_target(servers, args.profile, ServerFilter())
        if not matches:
            raise FastVPNError(f"Profile not found: {args.profile}", hint="See the installed ones: fastvpn list")
        if len(matches) > 1:
            names = ", ".join(item.filename for item in matches[:3]) + (", …" if len(matches) > 3 else "")
            raise FastVPNError(f"{len(matches)} profiles match '{args.profile}'.", EXIT_USAGE, hint=f"Name one of them: {names}")
        server = matches[0]
    audit = read_profile(server.path)
    payload = {
        **server.to_dict(), "safe": audit.ok, "problems": audit.problems, "warnings": audit.warnings,
        "remotes": audit.remotes, "directives": audit.directives,
    }
    if not ctx.human:
        if ctx.format != "json":
            raise FastVPNError("show supports the table and json formats.", EXIT_USAGE)
        emit_json(payload)
        return EXIT_OK if audit.ok else EXIT_ERROR
    rows: list[tuple[str, RenderableType]] = [
        ("Location", place(server.to_dict()) + (" (virtual)" if server.virtual else "")),
        ("Protocol", Text(server.protocol.upper(), style=server.protocol if server.protocol in {"tcp", "udp"} else "")),
        ("Servers", _remotes(audit.remotes, everything=ctx.verbose)),
        ("File", str(server.path)),
        ("Safety check", Text("passed", style="ok") if audit.ok else Text("\n".join(audit.problems), style="err")),
    ]
    rows += [("Warning", Text(item, style="warn")) for item in audit.warnings]
    if ctx.verbose:
        rows += [(key, value) for key, value in audit.directives.items()]
    ctx.out.print(mapping_panel(server.filename, rows))
    return EXIT_OK if audit.ok else EXIT_ERROR


def _remotes(remotes: list[dict[str, str]], *, everything: bool) -> str:
    names = [f"{item['host']}:{item['port'] or '1194'}" for item in remotes]
    if everything or len(names) <= 3:
        return "\n".join(names) or "none"
    return "\n".join([*names[:3], f"and {len(names) - 3} more (--verbose)"])


def ping(ctx: Context, args: argparse.Namespace) -> int:
    servers = match_target(installed(ctx), args.query or "", filter_from(args))
    if not servers:
        raise FastVPNError("No profile matches.", hint="See what is available: fastvpn list --summary")
    if args.protocol is None:  # TCP and UDP profiles of a city share the same hosts.
        unique = {(item.country_code, item.city, item.virtual) if item.city else item.path: item for item in reversed(servers)}
        servers = list(reversed(unique.values()))
    ctx.note(f"Timing {len(servers)} locations…")
    results = [
        {"index": rank, "latency_ms": round(latency, 1) if latency is not None else None, **server.to_dict()}
        for rank, (server, latency) in enumerate(measure(servers), start=1)
    ]
    shown = results[: args.limit] if args.limit else results
    columns = (("index", "#"), ("latency_ms", "ms"), ("country_code", "Code"), ("country", "Country"), ("city", "City"), ("virtual", "Virtual"))
    ctx.records(shown, columns, title="Latency", empty="No results.", payload={"total": len(results), "servers": shown})
    silent = sum(1 for item in results if item["latency_ms"] is None)
    if silent:
        ctx.note(f"{silent} did not answer.")
    return EXIT_OK if silent < len(results) else EXIT_ERROR


def fetch(ctx: Context, args: argparse.Namespace) -> int:
    url = args.url or SOURCES[args.source]
    if ctx.dry_run:
        ctx.note(f"Would download {url} into {ctx.paths.profiles_dir}")
        return EXIT_OK
    return show_report(ctx, download_profiles(ctx, url, keep_existing=args.keep_existing, prune=args.prune))


def download_profiles(ctx: Context, url: str, *, keep_existing: bool = False, prune: bool = False) -> ImportReport:
    columns = (TextColumn("{task.description}"), BarColumn(), DownloadColumn(), TransferSpeedColumn())
    with Progress(*columns, console=ctx.err, transient=True, disable=ctx.quiet or not ctx.err.is_terminal) as bar:
        task = bar.add_task("Downloading", total=None)
        return fetch_url(
            url, ctx.paths.profiles_dir, keep_existing=keep_existing, prune=prune,
            progress=lambda done, total: bar.update(task, completed=done, total=total),
        )


def local_archives(ctx: Context) -> list[Path]:
    return [path for name in LOCAL_ARCHIVES if (path := ctx.paths.root / name).is_file()]


def import_profiles(ctx: Context, args: argparse.Namespace) -> int:
    sources = [args.path.expanduser()] if args.path else local_archives(ctx)
    if not sources:
        raise FastVPNError(
            f"No server list zip was found in {ctx.paths.root}.",
            hint="Give a path: fastvpn import FILE    Or download the list: fastvpn fetch",
        )
    if ctx.dry_run:
        ctx.note(f"Would import {', '.join(map(str, sources))} into {ctx.paths.profiles_dir}")
        return EXIT_OK
    return show_report(ctx, import_all(ctx, sources, keep_existing=args.keep_existing, prune=args.prune))


def import_all(ctx: Context, sources: list[Path], *, keep_existing: bool = False, prune: bool = False) -> ImportReport:
    total = ImportReport(ctx.paths.profiles_dir)
    for source in sources:
        ctx.note(f"Importing {source.name}")
        part = import_path(source, ctx.paths.profiles_dir, keep_existing=keep_existing, prune=prune)
        for name in part.counts():
            getattr(total, name).extend(getattr(part, name))
    return total


def show_report(ctx: Context, report: ImportReport) -> int:
    if ctx.format != "table":
        counts = report.counts()
        ctx.records([counts], [(key, key) for key in counts], title="", empty="", payload=report.to_dict())
    else:
        rows: list[tuple[str, RenderableType]] = [
            (name.capitalize(), Text(str(count), style=_REPORT_STYLE[name])) for name, count in report.counts().items() if count
        ]
        ctx.out.print(mapping_panel("Profiles", [*rows, ("Folder", str(report.destination))]))
        for item in report.rejected[:10]:
            ctx.warn(item)
    if not report.found:
        raise FastVPNError("No usable profile was found.")
    return EXIT_ERROR if report.rejected else EXIT_OK
