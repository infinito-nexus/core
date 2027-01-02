from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.tests.wazuh.relay import (
    PROXY,
    ROLE,
    declared_agent,
    filter_settings,
    load_program,
)

if TYPE_CHECKING:
    from pathlib import Path

__all__ = [
    "HOSTS",
    "NOW",
    "PROXY",
    "ROLE",
    "access",
    "declared_relay",
    "event",
    "journal",
    "load_relay",
    "settings",
]

HOSTS = {"cloud.example": "web-app-nextcloud", "wazuh.example": WATCHER}
NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
WRITTEN = "Dec 29 08:26:40"


def load_relay() -> Any:
    return load_program("relay")


def declared_relay() -> dict:
    return declared_agent()["relay"]


def settings(folder: Path, **profiles: str) -> dict:
    """
    Args:
        folder: where the agent of the test has its queue.
        profiles: the profile per application, with ``_`` for ``-``.

    Returns:
        The settings of the service as the role writes them.
    """
    return {
        **filter_settings(HOSTS),
        "profiles": {name.replace("_", "-"): value for name, value in profiles.items()},
        "queue": str(folder / "queue"),
        "wait": str(folder / ".wait"),
        "state": str(folder / "state.json"),
        "pause": 0.05,
    }


def journal(application: str, text: str) -> bytes:
    """
    Args:
        application: the tag of the line.
        text: its message.

    Returns:
        The line as the log collector of the agent sends it.
    """
    return f"{WRITTEN} node-1 {application}[4711]: {text}".encode()


def access(
    application: str,
    request: str,
    attack: str = "-",
    referer: str = "-",
    onion: str = "-",
) -> str:
    """
    Args:
        application: the application of the virtual host.
        request: method, path and protocol.
        attack: the class of the request.
        referer: the page the visitor came from.
        onion: ``onion`` for a visitor of the onion service.

    Returns:
        A line of the front proxy.
    """
    return (
        f'203.0.113.7 - - [29/Dec/2026:08:26:40 +0000] "{request}" 200 12 '
        f'"{referer}" "curl/8" "{application}" "{attack}" "{onion}"'
    )


def event(payload: bytes) -> dict:
    return json.loads(payload)
