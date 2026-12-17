"""Entry point: parse, dispatch, and turn errors into exit codes."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable

from rich.console import Console

from fastvpn import distribution_version
from fastvpn.cli import connection, profiles, system
from fastvpn.cli.context import Context
from fastvpn.cli.parser import ALIASES, build_parser, print_overview
from fastvpn.console import make_console, print_error
from fastvpn.errors import EXIT_INTERRUPTED, EXIT_OK, EXIT_USAGE, FastVPNError
from fastvpn.logs import log
from fastvpn.paths import resolve_paths

COMMANDS: dict[str, Callable[[Context, argparse.Namespace], int]] = {
    "connect": connection.connect,
    "disconnect": connection.disconnect,
    "reconnect": connection.reconnect,
    "status": connection.status,
    "ip": connection.ip,
    "list": profiles.list_profiles,
    "show": profiles.show,
    "ping": profiles.ping,
    "fetch": profiles.fetch,
    "import": profiles.import_profiles,
    "setup": system.setup,
    "creds": system.creds,
    "doctor": system.doctor,
    "logs": system.logs,
    "report": system.report,
    "paths": system.paths,
}


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    extra: list[str] = []
    if "--" in arguments:
        split = arguments.index("--")
        arguments, extra = arguments[:split], arguments[split + 1 :]
    no_color = "--no-color" in arguments or bool(os.environ.get("NO_COLOR"))
    if no_color:
        os.environ["NO_COLOR"] = "1"  # rich-argparse builds its own console.
    out, err = make_console(sys.stdout, no_color=no_color), make_console(sys.stderr, no_color=no_color)
    parser, by_name = build_parser()
    try:
        args = parser.parse_args(arguments)
        command = ALIASES.get(args.command or "", args.command)
        if args.help or command == "help":
            return _help(out, parser, by_name, getattr(args, "topic", None))
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE

    try:
        ctx = Context(
            out=out,
            err=err,
            format=getattr(args, "format", "table"),
            verbose=getattr(args, "verbose", False),
            quiet=getattr(args, "quiet", False),
            dry_run=getattr(args, "dry_run", False),
            paths=resolve_paths(getattr(args, "root", None)),
            env_file=getattr(args, "env_file", None),
        )
        log.configure(ctx.paths.log_dir)
        args.extra = extra
        if extra and command not in {"connect", "reconnect"}:
            raise FastVPNError("Arguments after -- are only used by connect and reconnect.", EXIT_USAGE)
        shortcut = args.tcp or args.udp or args.file
        if command and (shortcut or args.background and command not in {"connect", "reconnect"}):
            raise FastVPNError("-t, -u, and -f connect on their own. Use them without a command.", EXIT_USAGE)
        if shortcut:
            command, args = "connect", _shortcut(by_name["connect"], args)
        elif command is None:
            return system.home(ctx)
        log.debug("command", f"fastvpn {command}", version=distribution_version())
        return COMMANDS[command](ctx, args)
    except FastVPNError as exc:
        log.error("command.failed", str(exc), command=command, exit_code=exc.code)
        print_error(err, log.scrub(exc), exc.hint)
        return exc.code
    except KeyboardInterrupt:
        err.print("\nInterrupted.", style="warn")
        return EXIT_INTERRUPTED
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_OK
    except Exception as exc:
        log.error("command.crashed", f"{type(exc).__name__}: {exc}", command=command, where=_where(exc))
        if getattr(args, "verbose", False):
            raise
        print_error(err, f"Unexpected error: {log.scrub(exc)}", "Run it again with --verbose, or share: fastvpn report")
        return 1


def _help(out: Console, parser: argparse.ArgumentParser, by_name: dict[str, argparse.ArgumentParser], topic: str | None) -> int:
    name = ALIASES.get(topic or "", topic)
    if name is None:
        print_overview(out)
    elif name == "options":
        parser.print_help()
    elif name in by_name:
        by_name[name].print_help()
    else:
        parser.error(f"argument <command>: invalid choice: '{name}'")
    return EXIT_OK


def _shortcut(parser: argparse.ArgumentParser, args: argparse.Namespace) -> argparse.Namespace:
    words = [args.file] if args.file else ["--random", "--protocol", "udp" if args.udp else "tcp"]
    if args.background:
        words.append("--background")
    if args.file and args.file.startswith("-"):
        raise FastVPNError("-f needs a profile name, path, or URL.", EXIT_USAGE)
    parsed = parser.parse_args(words)
    parsed.extra = args.extra
    return parsed


def _where(exc: BaseException) -> str:
    trace = exc.__traceback__
    while trace is not None and trace.tb_next is not None:
        trace = trace.tb_next
    return f"{os.path.basename(trace.tb_frame.f_code.co_filename)}:{trace.tb_lineno}" if trace else "?"
