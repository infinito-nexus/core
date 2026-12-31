"""Lint: ``meta/volumes.yml`` binds the Docker socket read-only."""

from __future__ import annotations

import unittest

from utils.roles.mapping import ROLE_FILE_META_VOLUMES

from . import load_role_meta, role_dirs

SOCKET = "/var/run/docker.sock"


def writable_socket_binds(volumes: object) -> list[str]:
    """
    Args:
        volumes: a parsed ``meta/volumes.yml``.

    Returns:
        The entries that bind the socket without ``read_only: true``.
    """
    if not isinstance(volumes, dict):
        return []
    return [
        str(name)
        for name, entry in volumes.items()
        if isinstance(entry, dict)
        and str(entry.get("source", "")).strip() == SOCKET
        and entry.get("read_only") is not True
    ]


class TestDockerSocketReadOnly(unittest.TestCase):
    def test_every_role_binds_the_socket_read_only(self) -> None:
        self.assertEqual(
            [],
            [
                f"{role.name}: {name}"
                for role in role_dirs()
                for name in writable_socket_binds(
                    load_role_meta(role / ROLE_FILE_META_VOLUMES)
                )
            ],
            f"these entries bind {SOCKET} writable; set `read_only: true`",
        )

    def test_a_writable_bind_is_found(self) -> None:
        self.assertEqual(
            ["open", "off"],
            writable_socket_binds(
                {
                    "open": {"type": "bind", "source": SOCKET},
                    "off": {"type": "bind", "source": SOCKET, "read_only": False},
                    "shut": {"type": "bind", "source": SOCKET, "read_only": True},
                    "data": {"type": "volume"},
                }
            ),
        )


if __name__ == "__main__":
    unittest.main()
