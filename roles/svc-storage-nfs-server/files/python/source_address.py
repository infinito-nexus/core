from __future__ import annotations

import socket
import sys

NFS_PORT = 2049


def mount_server(mount_source: str) -> str:
    """
    Args:
        mount_source: the ``server:/path`` an NFS mount names; an IPv6 server
            stands in brackets or bare.

    Returns:
        The server without brackets.
    """
    return mount_source.partition(":/")[0].strip("[]")


def source_address(server: str) -> str:
    """
    Args:
        server: name or address of the NFS server.

    Returns:
        The address this host reaches the server from.

    Raises:
        OSError: the server has no address, or none this host has a route to.
    """
    failure = OSError("no address found")
    for family, kind, protocol, _, target in socket.getaddrinfo(
        server, NFS_PORT, type=socket.SOCK_DGRAM
    ):
        try:
            with socket.socket(family, kind, protocol) as probe:
                probe.connect(target)
                return probe.getsockname()[0]
        except OSError as exc:
            failure = exc
    raise failure


def main(argv: list[str]) -> None:
    if len(argv) != 2:
        sys.exit("usage: source_address.py <server:/path>")
    server = mount_server(argv[1])
    try:
        print(source_address(server))
    except OSError as exc:
        sys.exit(f"this host does not reach the NFS server {server!r}: {exc}")


if __name__ == "__main__":
    main(sys.argv)
