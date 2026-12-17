"""Rich rendering for tables, panels, and machine-readable output."""

from __future__ import annotations

import csv
import json
import sys
from collections.abc import Sequence
from typing import Any

from rich import box
from rich.console import Console, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

BRAND = "#ff864a"
THEME = Theme(
    {
        "brand": f"bold {BRAND}",
        "tcp": "bold bright_cyan",
        "udp": "bold bright_magenta",
        "ok": "bold green",
        "warn": "bold yellow",
        "err": "bold red",
        "muted": "dim",
        "command": "cyan",
    }
)
_STATUS = {"ok": ("✓ ok", "ok"), "warn": ("! warn", "warn"), "fail": ("✗ fail", "err"), "info": ("· info", "muted")}
_LEVEL = {"debug": "muted", "info": "green", "warning": "warn", "error": "err"}
Column = tuple[str, str]


def make_console(stream: Any, *, no_color: bool) -> Console:
    return Console(file=stream, theme=THEME, no_color=no_color, highlight=False)


def emit_json(payload: object, *, compact: bool = False) -> None:
    sys.stdout.write(json.dumps(payload, indent=None if compact else 2, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def print_error(console: Console, message: str, hint: str | None = None) -> None:
    console.print(Text.assemble(("✗ ", "err"), (message, "err")), soft_wrap=True)
    if hint:
        console.print(Text.assemble(("  → ", "muted"), hint), soft_wrap=True)


def records_table(records: Sequence[dict[str, Any]], columns: Sequence[Column], title: str) -> Table:
    table = Table(
        title=title, title_style="brand", caption=f"{len(records)} shown", caption_style="muted",
        box=box.ROUNDED, header_style="brand", border_style="bright_black",
    )
    for key, header in columns:
        numeric = key in {"index", "tcp", "udp", "total", "pid", "latency_ms", "count"}
        table.add_column(header, justify="right" if numeric else "left", overflow="fold")
    for record in records:
        table.add_row(*[_cell(key, record.get(key)) for key, _ in columns])
    return table


def _cell(key: str, value: object) -> Text:
    if isinstance(value, Text):
        return value
    if value is None:
        return Text("")
    if isinstance(value, bool):
        return Text("yes" if value else "no")
    if key == "protocol" and value in {"tcp", "udp"}:
        return Text(str(value).upper(), style=str(value))
    if key == "status" and value in _STATUS:
        return Text(*_STATUS[str(value)])
    return Text(str(value))


def write_delimited(records: Sequence[dict[str, Any]], columns: Sequence[Column], delimiter: str) -> None:
    writer = csv.writer(sys.stdout, delimiter=delimiter, lineterminator="\n")
    writer.writerow([header for _key, header in columns])
    for record in records:
        writer.writerow([_plain(record.get(key)) for key, _header in columns])


def _plain(value: object) -> object:
    if isinstance(value, bool):
        return "yes" if value else "no"
    return "" if value is None else value


def mapping_panel(title: str, rows: Sequence[tuple[str, RenderableType]], *, border: str = BRAND) -> Panel:
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="muted", justify="right", no_wrap=True)
    grid.add_column(overflow="fold")
    for key, value in rows:
        grid.add_row(key, Text(value) if isinstance(value, str) else value)
    return Panel(grid, title=Text(title, style="brand"), border_style=border, expand=False, padding=(0, 1))


def log_text(record: dict[str, Any]) -> Text:
    """One log record as a coloured line."""
    data = " ".join(f"{key}={value}" for key, value in record.get("data", {}).items())
    level = str(record["level"])
    return Text.assemble(
        (str(record["ts"])[:19].replace("T", " "), "muted"), " ",
        (f"{level.upper():<7}", _LEVEL.get(level, "")), " ",
        (str(record["event"]), BRAND), " ", str(record["message"]),
        (f"  {data}" if data else "", "muted"),
    )


def human_bytes(count: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if count < 1024:
            return f"{count:.0f} {unit}" if unit == "B" else f"{count:.1f} {unit}"
        count /= 1024
    return f"{count:.1f} TiB"


def human_duration(seconds: float) -> str:
    minutes, secs = divmod(int(max(0, seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    clock = f"{hours:02}:{minutes:02}:{secs:02}"
    return f"{days}d {clock}" if days else clock
