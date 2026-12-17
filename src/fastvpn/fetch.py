"""Download and import OpenVPN profiles from zips, directories, files, and URLs."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from fastvpn.audit import MAX_PROFILE_BYTES, audit_profile
from fastvpn.catalog import LAYOUT, protocol_from_bytes
from fastvpn.errors import FastVPNError
from fastvpn.logs import log
from fastvpn.paths import private_directory, write_private

SOURCES: dict[str, str] = {
    "grouped": "https://vpn.ncapi.io/groupedServerList.zip",
    "tcp": "https://vpn.ncapi.io/serverListTCP.zip",
    "udp": "https://vpn.ncapi.io/serverListUDP.zip",
}
LOCAL_ARCHIVES = ("groupedServerList.zip", "serverListTCP.zip", "serverListUDP.zip")

MAX_DOWNLOAD = 64 * 1024 * 1024
MAX_PROFILES = 10_000
_PROVIDER = re.compile(r"^NCVPN-.+\.ovpn$", re.IGNORECASE)

Progress = Callable[[int, int | None], None]


@dataclass
class ImportReport:
    destination: Path
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    pruned: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)

    @property
    def found(self) -> int:
        return len(self.added) + len(self.updated) + len(self.unchanged) + len(self.kept)

    def counts(self) -> dict[str, int]:
        return {
            "added": len(self.added),
            "updated": len(self.updated),
            "unchanged": len(self.unchanged),
            "kept": len(self.kept),
            "pruned": len(self.pruned),
            "rejected": len(self.rejected),
        }

    def to_dict(self) -> dict[str, object]:
        return {
            "destination": str(self.destination),
            "added": self.added,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "kept": self.kept,
            "pruned": self.pruned,
            "rejected": self.rejected,
            "counts": self.counts(),
        }


def import_path(source: Path, dest: Path, *, keep_existing: bool = False, prune: bool = False) -> ImportReport:
    """Import a ``.ovpn`` file, a directory, or a zip archive."""
    if not source.exists():
        raise FastVPNError(f"Path not found: {source}")
    if source.resolve() == dest.resolve():
        raise FastVPNError("The import source and destination are the same directory.")
    report = ImportReport(destination=dest)
    if source.is_dir():
        members = _from_directory(source.resolve(), report)
    elif zipfile.is_zipfile(source):
        members = _from_archive(source, report)
    elif source.suffix.lower() == ".ovpn":
        members = iter([(source.name, _read_limited(source))])
    else:
        raise FastVPNError(f"Give a .ovpn file, a directory, or a zip archive. Got: {source}")
    for count, (name, data) in enumerate(members, start=1):
        if count > MAX_PROFILES:
            raise FastVPNError(f"More than {MAX_PROFILES} profiles in {source}; stopping.")
        _commit(report, dest, name, data, keep_existing)
    if prune and report.found and not report.rejected:
        _prune(report, dest)
    log.info("profiles.import", "Imported profiles", source=source, destination=dest, **report.counts())
    for item in report.rejected:
        log.warning("profiles.rejected", item)
    return report


def fetch_url(
    url: str,
    dest: Path,
    *,
    keep_existing: bool = False,
    prune: bool = False,
    progress: Progress | None = None,
) -> ImportReport:
    with tempfile.TemporaryDirectory(prefix="fastvpn-") as tmp:
        payload = Path(tmp) / "payload.zip"
        download(url, payload, progress)
        if not zipfile.is_zipfile(payload):
            payload = payload.rename(payload.with_name(_profile_name(url)))
        return import_path(payload, dest, keep_existing=keep_existing, prune=prune)


def fetch_profile(url: str, cache_dir: Path, progress: Progress | None = None) -> Path:
    """Download one ``.ovpn`` into the cache and return its path."""
    directory = private_directory(private_directory(cache_dir) / "remote")
    target = directory / _profile_name(url)
    with tempfile.TemporaryDirectory(prefix="fastvpn-") as tmp:
        payload = Path(tmp) / "payload"
        download(url, payload, progress)
        if zipfile.is_zipfile(payload):
            raise FastVPNError("That URL is a zip archive.", hint="Import it with: fastvpn fetch --url URL")
        write_private(target, _read_limited(payload))
    return target


def _profile_name(url: str) -> str:
    name = urllib.parse.unquote(Path(urllib.parse.urlsplit(url).path).name)
    name = re.sub(r"[^\w .()-]", "_", name).lstrip(".") or "remote"
    return name if name.lower().endswith(".ovpn") else f"{name}.ovpn"


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        _require_https(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _require_https(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise FastVPNError("Only https:// URLs are accepted, so profiles cannot be altered in transit.")


def download(url: str, destination: Path, progress: Progress | None = None) -> None:
    _require_https(url)
    shown = urllib.parse.urlsplit(url)
    label = f"https://{shown.hostname}{shown.path}"  # Never echo a token from the query string.
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    opener = urllib.request.build_opener(_HttpsOnly())
    digest = hashlib.sha256()
    received = 0
    try:
        with opener.open(request, timeout=30) as response, destination.open("wb") as handle:
            length = response.headers.get("Content-Length", "")
            total = int(length) if length.isdigit() else None
            while chunk := response.read(64 * 1024):
                received += len(chunk)
                if received > MAX_DOWNLOAD:
                    raise FastVPNError(f"The download from {label} is larger than expected; stopping.")
                digest.update(chunk)
                handle.write(chunk)
                if progress:
                    progress(received, total)
            if total is not None and received != total:
                raise FastVPNError(f"The download from {label} was cut short. Try again.")
    except urllib.error.HTTPError as exc:
        raise FastVPNError(f"Download failed with HTTP {exc.code} for {label}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise FastVPNError(f"Download failed for {label}: {reason}") from None
    log.info("download.done", "Downloaded file", url=label, bytes=received, sha256=digest.hexdigest())


def _read_limited(path: Path) -> bytes:
    try:
        with path.open("rb") as handle:
            return handle.read(MAX_PROFILE_BYTES + 1)
    except OSError as exc:
        raise FastVPNError(f"Could not read {path}: {exc.strerror}") from exc


def _from_directory(source: Path, report: ImportReport) -> Iterator[tuple[str, bytes]]:
    for dirpath, dirnames, filenames in os.walk(source, followlinks=False):
        dirnames[:] = sorted(name for name in dirnames if name not in {".git", "__pycache__", ".venv"})
        for filename in sorted(filenames):
            if not filename.lower().endswith(".ovpn"):
                continue
            path = Path(dirpath) / filename
            relative = path.relative_to(source).as_posix()
            if path.is_symlink() or not path.is_file():
                report.rejected.append(f"{relative}: not a regular file")
                continue
            yield relative, _read_limited(path)


def _from_archive(archive: Path, report: ImportReport) -> Iterator[tuple[str, bytes]]:
    try:
        with zipfile.ZipFile(archive) as handle:
            for info in handle.infolist():
                name = info.filename.replace("\\", "/")
                base = name.rsplit("/", 1)[-1]
                if info.is_dir() or base.startswith("._") or not base.lower().endswith(".ovpn"):
                    continue
                if info.flag_bits & 0x1:
                    report.rejected.append(f"{name}: encrypted")
                    continue
                with handle.open(info) as member:
                    yield name, member.read(MAX_PROFILE_BYTES + 1)
    except (zipfile.BadZipFile, NotImplementedError, EOFError, zlib.error) as exc:
        raise FastVPNError(f"{archive.name} is damaged: {exc}") from exc


def _commit(report: ImportReport, dest: Path, name: str, data: bytes, keep_existing: bool) -> None:
    label = "".join(char if char.isprintable() else "?" for char in name.replace("\\", "/"))
    relative = _relative_target(name, data)
    if relative is None:
        report.rejected.append(f"{label}: unsafe path")
        return
    audit = audit_profile(data)
    if not audit.ok:
        report.rejected.append(f"{label}: {audit.problems[0]}")
        return
    target = dest / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.parent.is_symlink() or dest.resolve() not in target.parent.resolve().parents:
        report.rejected.append(f"{label}: destination leaves {dest}")
        return
    shown = relative.as_posix()
    if target.exists():
        if _read_limited(target) == data:
            report.unchanged.append(shown)
            return
        if keep_existing:
            report.kept.append(shown)
            return
        report.updated.append(shown)
    else:
        report.added.append(shown)
    write_private(target, data, mode=0o644)


def _relative_target(name: str, data: bytes) -> Path | None:
    """Flatten any archive path to ``<protocol>/<file>``."""
    parts = name.replace("\\", "/").split("/")
    base = parts[-1]
    if name.startswith("/") or ".." in parts or not base.isprintable() or base.startswith(".") or len(base) > 200:
        return None
    folder = parts[-2].lower() if len(parts) > 1 else ""
    return Path(folder if folder in LAYOUT else protocol_from_bytes(base, data)) / base


def _prune(report: ImportReport, dest: Path) -> None:
    """Delete provider profiles that this list no longer has, per protocol it covers."""
    current = {*report.added, *report.updated, *report.unchanged, *report.kept}
    for proto in {name.split("/", 1)[0] for name in current} & {"tcp", "udp"}:
        for path in sorted((dest / proto).iterdir()):
            relative = f"{proto}/{path.name}"
            if _PROVIDER.match(path.name) and relative not in current:
                path.unlink()
                report.pruned.append(relative)
