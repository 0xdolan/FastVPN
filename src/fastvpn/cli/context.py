"""State shared by every command."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.text import Text

from fastvpn.console import Column, emit_json, records_table, write_delimited
from fastvpn.models import AppPaths


@dataclass
class Context:
    out: Console
    err: Console
    format: str
    verbose: bool
    quiet: bool
    dry_run: bool
    paths: AppPaths
    env_file: Path | None

    @property
    def human(self) -> bool:
        return self.format == "table"

    @property
    def interactive(self) -> bool:
        return self.human and sys.stdin.isatty() and sys.stderr.isatty()

    def note(self, message: str, style: str = "muted") -> None:
        """Progress and hints go to stderr, so stdout stays parseable."""
        if not self.quiet:
            self.err.print(Text(message, style=style), soft_wrap=True)

    def warn(self, message: str) -> None:
        self.err.print(Text(f"! {message}", style="warn"), soft_wrap=True)

    def records(
        self,
        records: Sequence[dict[str, Any]],
        columns: Sequence[Column],
        *,
        title: str,
        empty: str,
        payload: object,
    ) -> None:
        if self.format == "json":
            emit_json(payload)
        elif self.format == "csv":
            write_delimited(records, columns, ",")
        elif self.format == "plain":
            write_delimited(records, columns, "\t")
        elif records:
            self.out.print(records_table(records, columns, title))
        else:
            self.note(empty, "warn")
