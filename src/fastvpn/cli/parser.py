"""Arguments, options, and help text."""

from __future__ import annotations

import argparse
import difflib
import os
import re
import sys
from pathlib import Path
from typing import Any, NoReturn

from rich.console import Console
from rich.table import Table
from rich.text import Text
from rich_argparse import RawDescriptionRichHelpFormatter

from fastvpn import distribution_version
from fastvpn.console import BRAND, make_console, print_error
from fastvpn.errors import EXIT_USAGE
from fastvpn.fetch import SOURCES
from fastvpn.logs import LEVELS

ALIASES = {
    "up": "connect", "c": "connect", "down": "disconnect", "d": "disconnect", "st": "status",
    "ls": "list", "search": "list", "update": "fetch", "credentials": "creds", "check": "doctor",
}

GROUPS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("Connection", (
        ("connect", "Connect to a country, city, or profile"),
        ("disconnect", "Stop the VPN (no sudo needed)"),
        ("reconnect", "Connect to the last server again"),
        ("status", "Show the connection, addresses, routing, and traffic"),
        ("ip", "Show the public IP address that websites see"),
    )),
    ("Servers", (
        ("list", "List and filter installed profiles"),
        ("show", "Show one profile and its safety check"),
        ("ping", "Time every matching location and rank them"),
        ("fetch", "Download or update the server lists"),
        ("import", "Import a .ovpn file, folder, or zip"),
    )),
    ("Setup and troubleshooting", (
        ("setup", "First run: credentials, profiles, and checks"),
        ("creds", "Show, set, or lock the credentials in .env"),
        ("doctor", "Check the installation and explain any problem"),
        ("logs", "Read or follow the logs"),
        ("report", "Write a redacted diagnostic report to share"),
        ("paths", "Show every file and folder in use"),
        ("help", "Show help for a command"),
    )),
)
_SUMMARY = {name: text for _title, commands in GROUPS for name, text in commands}

EXAMPLES = {
    "connect": """
  fastvpn connect                    pick a country, then a city
  fastvpn connect de --fastest       lowest latency in Germany
  fastvpn connect new york -b        connect in the background
  fastvpn connect --country us --city miami -p udp
  fastvpn connect "NCVPN-DE-Frankfurt-TCP.ovpn"
  fastvpn connect us --random --dry-run
  fastvpn connect de -- --mute 20    pass extra arguments to OpenVPN""",
    "disconnect": """
  fastvpn disconnect
  fastvpn disconnect --force         kill OpenVPN if it is stuck (sudo)
  fastvpn disconnect --all           also stop OpenVPN started elsewhere (sudo)""",
    "reconnect": "\n  fastvpn reconnect\n  fastvpn reconnect -b",
    "status": "\n  fastvpn status\n  fastvpn status --watch\n  fastvpn status --format json",
    "ip": "\n  fastvpn ip\n  fastvpn ip --format json",
    "list": """
  fastvpn list
  fastvpn list germany
  fastvpn list --summary
  fastvpn list -c us -c ca -p udp --format csv""",
    "show": "\n  fastvpn show \"NCVPN-DE-Frankfurt-TCP.ovpn\"",
    "ping": "\n  fastvpn ping\n  fastvpn ping de\n  fastvpn ping --limit 10 --format json",
    "fetch": """
  fastvpn fetch                      TCP and UDP lists
  fastvpn fetch --source tcp
  fastvpn fetch --prune              also delete servers that were retired
  fastvpn fetch --url https://example.com/servers.zip""",
    "import": """
  fastvpn import                     the server list zips in the project folder
  fastvpn import ~/Downloads/serverListTCP.zip
  fastvpn import ./profiles-folder""",
    "setup": "\n  fastvpn setup\n  fastvpn setup --yes",
    "creds": """
  fastvpn creds set
  fastvpn creds set --username alice --password-stdin < password.txt
  fastvpn creds show
  fastvpn creds lock""",
    "doctor": "\n  fastvpn doctor\n  fastvpn doctor --online\n  fastvpn doctor --fix",
    "logs": """
  fastvpn logs
  fastvpn logs -f
  fastvpn logs --session last --level warning
  fastvpn logs --format json""",
    "report": "\n  fastvpn report\n  fastvpn report -o report.txt",
}


class _Words(argparse.Action):
    """Join words, so that ``connect new york`` needs no quotes."""

    def __call__(self, parser: argparse.ArgumentParser, namespace: argparse.Namespace, values: Any, option_string: str | None = None) -> None:
        setattr(namespace, self.dest, " ".join(values) if values else getattr(namespace, self.dest, None) or None)


class Parser(argparse.ArgumentParser):
    """Report mistakes in one line with the next step, not a wall of usage text."""

    def error(self, message: str) -> NoReturn:
        hint = f"See: {self.prog.replace('fastvpn', 'fastvpn help', 1)}"
        unknown = re.search(r"argument <command>: invalid choice: '([^']*)'", message)
        if unknown:
            message = f"There is no command named '{unknown[1]}'."
            close = difflib.get_close_matches(unknown[1], [*_SUMMARY, *ALIASES], n=1, cutoff=0.7)
            hint = f"Did you mean: fastvpn {close[0]}" if close else "See them all: fastvpn help"
        print_error(make_console(sys.stderr, no_color=bool(os.environ.get("NO_COLOR"))), message, hint)
        sys.exit(EXIT_USAGE)


class HelpFormatter(RawDescriptionRichHelpFormatter):
    styles = {
        **RawDescriptionRichHelpFormatter.styles,
        "argparse.args": "cyan",
        "argparse.groups": f"bold {BRAND}",
        "argparse.metavar": "yellow",
        "argparse.prog": f"bold {BRAND}",
    }


def print_overview(console: Console) -> None:
    console.print(Text.assemble(("FastVPN", "brand"), (f" {distribution_version()}", "muted"), "  OpenVPN from your terminal\n"))
    console.print(Text.assemble(("Usage  ", "brand"), "fastvpn [options] <command> [arguments]\n"))
    for title, commands in GROUPS:
        console.print(Text(title, style="brand"))
        grid = Table.grid(padding=(0, 2))
        grid.add_column(style="command", min_width=12, no_wrap=True)
        grid.add_column()
        for name, text in commands:
            grid.add_row(f"  {name}", Text(text))
        console.print(grid)
        console.print()
    console.print(Text("Quick start", style="brand"))
    for command, text in (
        ("fastvpn setup", "once, to get ready"),
        ("fastvpn connect de --fastest", "best server in Germany"),
        ("fastvpn -t  |  -u  |  -f NAME", "random TCP, random UDP, or one profile"),
    ):
        console.print(Text.assemble("  ", (f"{command:<32}", "command"), (text, "muted")))
    console.print()
    console.print(Text.assemble(("Options for every command: ", "muted"), "fastvpn help options", ("   Command help: ", "muted"), "fastvpn help connect"))


def shared_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    group = parser.add_argument_group("global options")
    group.add_argument("--format", choices=("table", "json", "csv", "plain"), help="Output format. Default: table")
    group.add_argument("--env-file", type=Path, metavar="FILE", help="Read credentials and defaults from this file")
    group.add_argument("--root", type=Path, metavar="DIR", help="Folder that holds profiles/ and .env")
    group.add_argument("--dry-run", action="store_true", help="Show what would happen and change nothing")
    group.add_argument("--no-color", action="store_true", help="Disable colour (NO_COLOR also works)")
    group.add_argument("-v", "--verbose", action="store_true", help="Show more detail")
    group.add_argument("-q", "--quiet", action="store_true", help="Hide hints and progress")
    return parser


def _filters(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("filters")
    group.add_argument("-c", "--country", action="append", metavar="COUNTRY", help="Country name or code. Repeatable")
    group.add_argument("--city", action="append", metavar="CITY", help="Part of a city name. Repeatable")
    group.add_argument("-p", "--protocol", choices=("tcp", "udp", "any"), help="Protocol")


def _connection_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("connection options")
    group.add_argument("-b", "--background", action="store_true", help="Return to the shell once connected")
    group.add_argument("--replace", action="store_true", help="Disconnect the current session first")
    group.add_argument("--ask", action="store_true", help="Type the username and password for this connection only")
    group.add_argument("--timeout", type=float, default=90, metavar="SEC", help="Give up if not connected by then. Default: 90")
    group.add_argument("--ipv6", choices=("block", "allow"), help="Block IPv6 so it cannot bypass the VPN. Default: block")
    group.add_argument("--openvpn", metavar="PATH", help="OpenVPN binary to use")
    sudo = group.add_mutually_exclusive_group()
    sudo.add_argument("--sudo", action="store_true", help="Always use sudo")
    sudo.add_argument("--no-sudo", action="store_true", help="Never use sudo")


def build_parser() -> tuple[argparse.ArgumentParser, dict[str, argparse.ArgumentParser]]:
    shared = shared_parser()
    parser = Parser(
        prog="fastvpn", parents=[shared], formatter_class=HelpFormatter, add_help=False, allow_abbrev=False
    )
    parser.add_argument("-h", "--help", action="store_true", help="Show the overview")
    parser.add_argument("--version", action="version", version=f"fastvpn {distribution_version()}")
    quick = parser.add_argument_group("shortcuts").add_mutually_exclusive_group()
    quick.add_argument("-t", "--tcp", action="store_true", help="Connect to a random TCP server")
    quick.add_argument("-u", "--udp", action="store_true", help="Connect to a random UDP server")
    quick.add_argument("-f", "--file", metavar="NAME", help="Connect with a profile name, path, or https URL")
    parser.add_argument("-b", "--background", action="store_true", help="With a shortcut: return to the shell once connected")
    commands = parser.add_subparsers(dest="command", metavar="<command>")
    by_name: dict[str, argparse.ArgumentParser] = {}

    def add(name: str) -> argparse.ArgumentParser:
        examples = EXAMPLES.get(name)
        by_name[name] = commands.add_parser(
            name, parents=[shared], formatter_class=HelpFormatter, help=_SUMMARY[name], description=f"{_SUMMARY[name]}.",
            epilog=f"examples:{examples}" if examples else None, allow_abbrev=False,
            aliases=[alias for alias, target in ALIASES.items() if target == name],
        )
        return by_name[name]

    connect = add("connect")
    connect.add_argument("target", nargs="*", action=_Words, help="Country, city, profile name, .ovpn path, or https URL")
    _filters(connect)
    choice = connect.add_argument_group("choosing a server").add_mutually_exclusive_group()
    choice.add_argument("--fastest", action="store_true", help="Lowest latency among the matches")
    choice.add_argument("--random", action="store_true", help="Any of the matches")
    choice.add_argument("--first", action="store_true", help="First match in list order")
    _connection_options(connect)

    disconnect = add("disconnect")
    disconnect.add_argument("--all", action="store_true", help="Also stop OpenVPN processes FastVPN did not start")
    disconnect.add_argument("--force", action="store_true", help="Kill OpenVPN if it does not stop")
    disconnect.add_argument("-y", "--yes", action="store_true", help="Do not ask for confirmation")

    _connection_options(add("reconnect"))
    add("status").add_argument("-w", "--watch", action="store_true", help="Keep updating until Ctrl+C")
    add("ip")

    listing = add("list")
    listing.add_argument("query", nargs="*", action=_Words, help="Text in the name, city, or country. Try 'virtual'")
    _filters(listing)
    listing.add_argument("--summary", action="store_true", help="Count profiles per country")
    listing.add_argument("--limit", type=_count, default=0, metavar="N", help="Maximum rows")

    add("show").add_argument("profile", nargs="+", action=_Words, help="Profile name or .ovpn path")

    ping = add("ping")
    ping.add_argument("query", nargs="*", action=_Words, help="Text in the name, city, or country")
    _filters(ping)
    ping.add_argument("--limit", type=_count, default=15, metavar="N", help="Rows to show. 0 shows all. Default: 15")

    fetch = add("fetch")
    origin = fetch.add_mutually_exclusive_group()
    origin.add_argument("--source", choices=tuple(SOURCES), default="grouped", help="Built-in list. Default: grouped (TCP and UDP)")
    origin.add_argument("--url", help="https URL of a zip or .ovpn file")
    importer = add("import")
    importer.add_argument("path", nargs="?", type=Path, help="File, folder, or zip. Default: server list zips in the root folder")
    for item in (fetch, importer):
        item.add_argument("--keep-existing", action="store_true", help="Do not update profiles that are already installed")
        item.add_argument("--prune", action="store_true", help="Delete provider profiles that the new list no longer has")

    add("setup").add_argument("-y", "--yes", action="store_true", help="Accept the default answers")

    creds = add("creds").add_subparsers(dest="action", metavar="<action>")
    for action, text in (("show", "Show where credentials come from"), ("set", "Save a username and password"), ("lock", "Make the env file private (0600)")):
        sub = creds.add_parser(action, parents=[shared], formatter_class=HelpFormatter, help=text, description=f"{text}.")
        if action == "set":
            sub.add_argument("--username", help="Username. Asked for when omitted")
            sub.add_argument("--password-stdin", action="store_true", help="Read the password from stdin")
            sub.add_argument("--user", action="store_true", help="Save to ~/.config/fastvpn/.env instead of the project")

    doctor = add("doctor")
    doctor.add_argument("--online", action="store_true", help="Also test DNS, the download site, and one VPN server")
    doctor.add_argument("--fix", action="store_true", help="Repair file permissions, and install the flag font if this terminal needs it")

    logs = add("logs")
    logs.add_argument("-n", "--lines", type=_count, default=50, metavar="N", help="Lines to show. 0 shows all. Default: 50")
    logs.add_argument("-f", "--follow", action="store_true", help="Keep printing new lines")
    logs.add_argument("--level", choices=LEVELS, default="debug", help="Lowest level to show")
    logs.add_argument("--session", metavar="ID", help="One session, or 'last'")
    logs.add_argument("--clear", action="store_true", help="Delete every log file")

    add("report").add_argument("-o", "--output", type=Path, metavar="FILE", help="Write to a file instead of the terminal")
    add("paths")
    add("help").add_argument("topic", nargs="?", help="Command name, or 'options'")
    return parser, by_name


def _count(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be zero or more")
    return number
