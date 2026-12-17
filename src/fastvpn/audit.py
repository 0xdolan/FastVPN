"""Check an OpenVPN profile and rebuild it from known-safe directives.

OpenVPN runs as root, and a profile can name scripts to run, plugins to load,
and files to read or write. Profiles are downloaded and stored where any of
your programs can edit them, so they are treated as untrusted input:

* only directives on an allowlist are accepted;
* keys and certificates must be inline, never file paths;
* the bytes that were checked are the bytes OpenVPN receives (on stdin), so
  editing the file after the check has no effect.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from fastvpn.errors import FastVPNError

MAX_PROFILE_BYTES = 2 * 1024 * 1024
_MAX_LINE = 250  # OpenVPN reads options in 256-byte pieces.

_ALLOWED = frozenset(
    """
    allow-compression auth auth-nocache auth-retry auth-user-pass block-ipv6 cipher client comp-lzo
    compress connect-retry connect-retry-max connect-timeout data-ciphers data-ciphers-fallback dev
    dev-type dhcp-option disable-dco dns explicit-exit-notify fast-io float fragment hand-window
    ifconfig-ipv6 inactive keepalive key-direction keysize link-mtu lport mssfix mtu-disc mute
    mute-replay-warnings ncp-ciphers nobind persist-key persist-local-ip persist-remote-ip persist-tun
    ping ping-exit ping-restart ping-timer-rem port proto proto-force pull pull-filter rcvbuf
    redirect-gateway remote remote-cert-eku remote-cert-ku remote-cert-tls remote-random
    remote-random-hostname reneg-bytes reneg-pkts reneg-sec replay-window resolv-retry route
    route-delay route-gateway route-ipv6 route-metric route-nopull rport server-poll-timeout sndbuf
    tls-cert-profile tls-cipher tls-ciphersuites tls-client tls-exit tls-groups tls-timeout
    tls-version-max tls-version-min topology tran-window tun-mtu tun-mtu-extra txqueuelen verb
    verify-x509-name
    """.split()
)
# Harmless lines that only matter on other platforms or that FastVPN sets itself.
_IGNORED = frozenset("block-outside-dns register-dns route-method setenv service tap-sleep ip-win32 push-peer-info".split())
_INLINE = frozenset("ca cert extra-certs key tls-auth tls-crypt tls-crypt-v2".split())
_NO_ARGUMENT = frozenset({"auth-user-pass"})
_HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")


@dataclass
class ProfileAudit:
    """The outcome of checking one profile."""

    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    proto: str | None = None
    remotes: list[dict[str, str]] = field(default_factory=list)
    directives: dict[str, str] = field(default_factory=dict)
    config: str = ""

    @property
    def ok(self) -> bool:
        return not self.problems


def audit_profile(data: bytes) -> ProfileAudit:
    audit = ProfileAudit()
    if len(data) > MAX_PROFILE_BYTES:
        audit.problems.append("the file is too large to be a profile")
        return audit
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        audit.problems.append("the file is not UTF-8 text")
        return audit

    output: list[str] = []
    inline: str | None = None
    in_connection = False
    inline_seen: set[str] = set()
    for number, raw in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        line = raw.strip(" \t")
        if inline is not None:
            # OpenVPN closes a block at any line that starts with the tag, so
            # anything else that looks like a tag is refused, not interpreted.
            if line == f"</{inline}>":
                inline = None
            elif line.startswith("<") or _unsafe_line(raw):
                audit.problems.append(f"line {number}: unexpected text inside <{inline}>")
                return audit
            output.append(line)
            continue
        if not line or line[0] in "#;":
            continue
        if _unsafe_line(raw):
            audit.problems.append(f"line {number}: too long, or contains control characters")
            continue
        if line in {"<connection>", "</connection>"}:
            opening = line == "<connection>"
            if opening == in_connection:
                audit.problems.append(f"line {number}: unbalanced <connection>")
            in_connection = opening
            output.append(line)
            continue
        if line[0] == "<":
            tag = line[1:-1]
            if line[-1] != ">" or tag not in _INLINE or in_connection:
                audit.problems.append(f"line {number}: block {_show(line)} is not allowed")
                return audit
            inline = tag
            inline_seen.add(tag)
            output.append(line)
            continue
        _check_directive(audit, output, line, number)

    if inline is not None or in_connection:
        audit.problems.append("a block is never closed")
    _check_whole(audit, inline_seen)
    audit.config = "\n".join(output) + "\n"
    return audit


def _check_directive(audit: ProfileAudit, output: list[str], line: str, number: int) -> None:
    parts = line.split()
    name = parts[0].removeprefix("--")
    if name in _IGNORED:
        audit.warnings.append(f"line {number}: '{name}' is ignored")
        return
    if name in _INLINE:
        if parts[1:2] != ["[inline]"]:
            audit.problems.append(f"line {number}: '{name}' must be embedded in the profile, not a file path")
            return
    elif name not in _ALLOWED:
        audit.problems.append(f"line {number}: directive {_show(name)} is not allowed")
        return
    if name in _NO_ARGUMENT and len(parts) > 1:
        audit.problems.append(f"line {number}: '{name}' must not name a file")
        return
    if name == "remote":
        if len(parts) < 2 or not _HOST.match(parts[1]):
            audit.problems.append(f"line {number}: the remote host is not valid")
            return
        port = parts[2] if len(parts) > 2 and parts[2].isdigit() else ""
        audit.remotes.append({"host": parts[1], "port": port})
    elif name == "proto" and len(parts) > 1:
        audit.proto = parts[1].lower()
    audit.directives[name] = " ".join(parts[1:])
    output.append(line)


def _check_whole(audit: ProfileAudit, inline_seen: set[str]) -> None:
    if audit.problems:
        return
    if not audit.remotes:
        audit.problems.append("no remote server is defined")
    if not {"client", "tls-client"} & audit.directives.keys():
        audit.problems.append("this is not a client profile")
    if "ca" not in inline_seen:
        audit.warnings.append("no CA certificate is embedded")
    if not {"remote-cert-tls", "remote-cert-eku", "verify-x509-name"} & audit.directives.keys():
        audit.warnings.append("the server certificate type is not verified")


def _unsafe_line(raw: str) -> bool:
    return len(raw.encode()) > _MAX_LINE or any(
        (ord(char) < 32 and char != "\t") or ord(char) == 127 for char in raw
    )


def _show(value: str) -> str:
    return "'" + "".join(char if char.isprintable() else "?" for char in value[:40]) + "'"


def read_profile(path: Path) -> ProfileAudit:
    try:
        with path.open("rb") as handle:
            data = handle.read(MAX_PROFILE_BYTES + 1)
    except OSError as exc:
        raise FastVPNError(f"Could not read {path}: {exc.strerror}") from exc
    return audit_profile(data)


def require_safe(path: Path) -> ProfileAudit:
    audit = read_profile(path)
    if not audit.ok:
        raise FastVPNError(
            f"{path.name} was refused: " + "; ".join(audit.problems[:3]) + ".",
            hint="OpenVPN runs as root, so profiles may not run scripts or touch files. Re-download it: fastvpn fetch",
        )
    return audit
