"""Report on the certificate list the main process of a container uses."""

from __future__ import annotations

import hashlib
import os
import ssl
import stat
import sys
from pathlib import Path

_VARIABLE = b"SSL_CERT_FILE"


def bundle_path(environ: Path) -> bytes | None:
    """Args:
        environ: the environment of the main process.

    Returns:
        The list that process was started with, else the configured one.
    """
    try:
        entries = environ.read_bytes().split(b"\0")  # nocheck: cache-read - /proc file
    except OSError:
        entries = []
    started = dict(entry.split(b"=", 1) for entry in entries if b"=" in entry)
    return {**os.environb, **started}.get(_VARIABLE)


def main(argv: list[str]) -> int:
    """Args:
        argv: the program name and the environment of the main process.

    Returns:
        The exit status.
    """
    configured = bundle_path(Path(argv[1]))
    if not configured:
        return 0
    bundle = Path(os.fsdecode(configured))
    print(f"path {bundle}")
    print(f"user {os.getuid()}:{os.getgid()} groups {os.getgroups()}")
    found = bundle.stat()
    print(f"owner {found.st_uid}:{found.st_gid} mode {stat.filemode(found.st_mode)}")
    content = bundle.read_bytes()  # nocheck: cache-read - runs inside the container
    print(f"size {len(content)} sha256 {hashlib.sha256(content).hexdigest()}")
    print(
        f"certificates begun {content.count(b'BEGIN CERTIFICATE')} "
        f"ended {content.count(b'END CERTIFICATE')}"
    )
    print(f"loaded {ssl.create_default_context(cafile=str(bundle)).cert_store_stats()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
