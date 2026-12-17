"""Find the VPN username and password.

Credentials come from the environment or a ``.env`` file. They are held in
memory and handed to OpenVPN over its private management socket, so they are
never copied to another file, a command line, or a log.
"""

from __future__ import annotations

import getpass
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from fastvpn.envfile import EnvFile, lock_env_file, read_env_file
from fastvpn.errors import FastVPNError
from fastvpn.logs import log
from fastvpn.models import AppPaths

USERNAME_KEY = "FASTVPN_USERNAME"
PASSWORD_KEY = "FASTVPN_PASSWORD"
SETTING_KEYS = ("FASTVPN_PROTOCOL", "FASTVPN_COUNTRY", "FASTVPN_CITY", "FASTVPN_IPV6")
SETUP_HINT = "Run: fastvpn creds set    (or copy .env.example to .env and fill it in)"


@dataclass(frozen=True)
class Credentials:
    username: str = field(repr=False)
    password: str = field(repr=False)
    source: str
    path: Path | None = None

    def public(self) -> dict[str, object]:
        mode = self.path.stat().st_mode & 0o777 if self.path else None
        return {
            "source": self.source,
            "username": mask(self.username),
            "path": str(self.path) if self.path else None,
            "permissions": format(mode, "03o") if mode is not None else None,
            "private": mode is None or mode & 0o077 == 0,
        }


def mask(username: str) -> str:
    name, at, domain = username.partition("@")
    visible = name[:2] if len(name) > 4 else name[:1]
    return f"{visible}***{at}{domain}"


def env_path(paths: AppPaths, explicit: Path | None) -> Path | None:
    """The env file in effect: --env-file, FASTVPN_ENV_FILE, project, user config."""
    if explicit is not None:
        return explicit.expanduser().absolute()
    configured = os.environ.get("FASTVPN_ENV_FILE")
    if configured:
        return Path(configured).expanduser().absolute()
    for candidate in (paths.project_env, paths.user_env):
        if candidate.is_file():
            return candidate
    return None


def load_env(paths: AppPaths, explicit: Path | None) -> EnvFile | None:
    path = env_path(paths, explicit)
    return read_env_file(path) if path is not None else None


def settings(env: EnvFile | None) -> dict[str, str]:
    """Non-secret defaults. A real environment variable beats the file."""
    values = env.values if env else {}
    merged = {key: os.environ.get(key, values.get(key, "")).strip() for key in SETTING_KEYS}
    return {key: value for key, value in merged.items() if value}


def resolve_credentials(
    paths: AppPaths, *, explicit: Path | None = None, ask: bool = False, lock: bool = False
) -> Credentials:
    """Order: ``--ask``, ``--env-file``, environment variables, then the env file.

    Username and password always come from the same place, so a stale variable
    cannot be paired with the wrong password.
    """
    if ask:
        return prompt_credentials()
    if explicit is None and (os.environ.get(USERNAME_KEY) or os.environ.get(PASSWORD_KEY)):
        return _checked(dict(os.environ), "environment", None)
    env = load_env(paths, explicit)
    if env is None:
        raise FastVPNError("No credentials found.", hint=SETUP_HINT)
    if lock and not env.private and lock_env_file(env.path):
        log.warning("env.locked", "Env file was readable by other users; set it to 0600", path=env.path)
    return _checked(env.values, "env-file", env.path)


def prompt_credentials() -> Credentials:
    if not sys.stdin.isatty():
        raise FastVPNError("Cannot ask for credentials without a terminal.", hint=SETUP_HINT)
    sys.stderr.write("Username: ")
    sys.stderr.flush()
    username = sys.stdin.readline().strip()
    password = getpass.getpass("Password: ")
    return _checked({USERNAME_KEY: username, PASSWORD_KEY: password}, "prompt", None)


def _checked(values: dict[str, str], source: str, path: Path | None) -> Credentials:
    where = str(path) if path else f"the {source}"
    username = values.get(USERNAME_KEY, "").strip()
    password = values.get(PASSWORD_KEY, "")
    for key, value in ((USERNAME_KEY, username), (PASSWORD_KEY, password)):
        if not value:
            raise FastVPNError(f"{key} is missing or empty in {where}.", hint=SETUP_HINT)
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise FastVPNError(f"{key} in {where} contains a control character.")
    log.redact(password)
    log.redact(username, mask(username))
    return Credentials(username=username, password=password, source=source, path=path)
