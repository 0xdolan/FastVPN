"""Turn a target and filters into one server."""

from __future__ import annotations

import argparse
import random
import re
from pathlib import Path

from rich.prompt import Prompt

from fastvpn.catalog import ServerFilter, describe_server, load_servers, select_servers, summarize
from fastvpn.cli.context import Context
from fastvpn.console import records_table
from fastvpn.countries import country_name
from fastvpn.credentials import load_env, settings
from fastvpn.errors import EXIT_USAGE, FastVPNError
from fastvpn.fetch import fetch_profile
from fastvpn.flags import flag
from fastvpn.models import Server, read_city_code
from fastvpn.network import measure

SERVER_COLUMNS = (
    ("protocol", "Protocol"), ("country_code", "Code"), ("country", "Country"), ("city", "City"),
    ("virtual", "Virtual"), ("filename", "Profile"),
)
COUNTRY_COLUMNS = (("country_code", "Code"), ("country", "Country"), ("tcp", "TCP"), ("udp", "UDP"), ("total", "Total"))
NO_PROFILES_HINT = "Run: fastvpn fetch    (or fastvpn import with a downloaded zip)"


def filter_from(args: argparse.Namespace, query: str | None = None) -> ServerFilter:
    return ServerFilter(args.protocol, tuple(args.country or ()), tuple(args.city or ()), query)


def installed(ctx: Context) -> list[Server]:
    servers = load_servers(ctx.paths)
    if not servers:
        raise FastVPNError("No VPN profiles are installed yet.", hint=NO_PROFILES_HINT)
    return servers


def find_profile(servers: list[Server], name: str) -> Server | None:
    """An exact profile name, or a path to a .ovpn file."""
    wanted = {name.casefold(), f"{name}.ovpn".casefold()}
    for server in servers:
        if server.filename.casefold() in wanted:
            return server
    path = Path(name).expanduser()
    if path.suffix.lower() == ".ovpn" and path.is_file():
        return describe_server(path, "file", None)
    if "/" in name or path.suffix.lower() == ".ovpn":
        raise FastVPNError(f"Profile not found: {name}", hint="See the installed ones: fastvpn list")
    return None


def choose_server(ctx: Context, args: argparse.Namespace) -> Server:
    target = (args.target or "").strip()
    if re.match(r"https?://", target, re.IGNORECASE):
        return describe_server(fetch_profile(target, ctx.paths.cache_dir), "url", None)
    servers = load_servers(ctx.paths)
    if target:
        exact = find_profile(servers, target)
        if exact is not None:
            return exact
    if not servers:
        raise FastVPNError("No VPN profiles are installed yet.", hint=NO_PROFILES_HINT)
    matches = match_target(servers, target, _with_defaults(ctx, args))
    if not matches:
        wanted = " ".join([target, *(args.country or ()), *(args.city or ()), args.protocol or ""]).strip()
        raise FastVPNError(f"No profile matches '{wanted}'.", hint="See what is available: fastvpn list --summary")
    if len(matches) == 1 or args.first:
        return matches[0]
    if args.random:
        return random.SystemRandom().choice(matches)
    if args.fastest:
        return fastest(ctx, matches)
    if not ctx.interactive:
        raise FastVPNError(
            f"{len(matches)} profiles match.", EXIT_USAGE, hint="Add --fastest, --random, or --first, or name one profile."
        )
    return _pick(ctx, matches)


def match_target(servers: list[Server], target: str, base: ServerFilter) -> list[Server]:
    """Read ``target`` as a country, a city, the start of either, free text, then separate words."""
    pool = select_servers(servers, base)
    if not target:
        return pool
    for attempt in (ServerFilter(countries=(target,)), ServerFilter(cities=(target,))):
        if found := select_servers(pool, attempt):
            return found
    start = target.casefold()
    if found := [item for item in pool if any((name or "").casefold().startswith(start) for name in (item.country, item.city))]:
        return found  # "ger" is Germany, not Algeria.
    if found := select_servers(pool, ServerFilter(query=target)):
        return found
    for word in target.split():
        narrowed = select_servers(pool, ServerFilter(countries=(word,)))
        pool = narrowed or select_servers(pool, ServerFilter(query=word))
    return pool


def _with_defaults(ctx: Context, args: argparse.Namespace) -> ServerFilter:
    """Fill gaps from the env file. A place you name always replaces the default place."""
    defaults = settings(load_env(ctx.paths, ctx.env_file))
    protocol = args.protocol or defaults.get("FASTVPN_PROTOCOL", "any").lower()
    if protocol not in {"tcp", "udp", "any"}:
        raise FastVPNError(f"FASTVPN_PROTOCOL must be tcp, udp, or any. Got: {protocol}")
    countries, cities = tuple(args.country or ()), tuple(args.city or ())
    if not (args.target or countries or cities):
        countries = tuple(filter(None, [defaults.get("FASTVPN_COUNTRY")]))
        cities = tuple(filter(None, [defaults.get("FASTVPN_CITY")]))
    return ServerFilter(protocol, countries, cities)


def fastest(ctx: Context, servers: list[Server]) -> Server:
    ctx.note(f"Timing {len(servers)} locations…")
    server, latency = measure(servers)[0]
    if latency is None:
        raise FastVPNError("None of the matching servers answered.", hint="Check your internet connection: fastvpn doctor --online")
    ctx.note(f"Fastest: {place(server.to_dict())} ({latency:.0f} ms)")
    return server


def _pick(ctx: Context, servers: list[Server]) -> Server:
    if len({server.country_code for server in servers}) > 10:
        servers = _pick_country(ctx, servers)
        if len(servers) == 1:
            return servers[0]
    while True:
        rows = [{"index": number, **server.to_dict()} for number, server in enumerate(servers, start=1)]
        ctx.err.print(records_table(rows, (("index", "#"), *SERVER_COLUMNS[:5]), "Choose a server"))
        answer = Prompt.ask("Number, text to narrow, or Enter for the fastest", console=ctx.err, default="", show_default=False)
        if not answer.strip():
            return fastest(ctx, servers)
        if answer.strip().isdigit():
            number = int(answer)
            if 1 <= number <= len(servers):
                return servers[number - 1]
            ctx.warn(f"Choose a number from 1 to {len(servers)}.")
            continue
        narrowed = match_target(servers, answer, ServerFilter())
        if not narrowed:
            ctx.warn(f"Nothing matches '{answer}'.")
            continue
        servers = narrowed
        if len(servers) == 1:
            return servers[0]


def _pick_country(ctx: Context, servers: list[Server]) -> list[Server]:
    ctx.err.print(records_table(summarize(servers), COUNTRY_COLUMNS, "Choose a country"))
    while True:
        answer = Prompt.ask("Country code or name, city, or Enter for the fastest anywhere", console=ctx.err, default="", show_default=False)
        if not answer.strip():
            return [fastest(ctx, servers)]
        found = match_target(servers, answer, ServerFilter())
        if found:
            return found
        ctx.warn(f"Nothing matches '{answer}'.")


def place(record: dict[str, object], *, plain: bool = False) -> str:
    """Location text for a server record: ``🇲🇽 Queretaro (QRO), Mexico (MX)``, or without the extras."""
    code = str(record.get("country_code") or "")
    country, city = record.get("country") or country_name(code), record.get("city")
    if plain:
        return ", ".join(str(part) for part in (city, country) if part) or str(record.get("filename") or "Unknown")
    # Sessions saved by 2.0.0 before this field existed still name the profile.
    city_code = record.get("city_code") or read_city_code(Path(str(record.get("path") or "")))
    parts = [f"{name} ({short})" if short else str(name) for name, short in ((city, city_code), (country, code)) if name]
    return f"{flag(code)} {', '.join(parts) or record.get('filename') or 'Unknown'}".strip()
