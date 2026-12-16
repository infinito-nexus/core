from __future__ import annotations

import sys
from pathlib import Path

from .devices import required_devices


def main(argv: list[str]) -> int:
    """Args:
        argv: the roles directory, then the role ids of a deploy.

    Returns:
        0 after printing every device path the roles require in
        ``requires_devices``, one per line; 2 when no role id is given or one
        names no role below the roles directory.
    """
    if len(argv) < 2:
        print("usage: required <roles_dir> <role_id>...", file=sys.stderr)
        return 2
    roles_dir = Path(argv[0]).resolve()
    unknown = [role for role in argv[1:] if not (roles_dir / role).is_dir()]
    if unknown:
        print(f"no role below {roles_dir}: {', '.join(unknown)}", file=sys.stderr)
        return 2
    for device in required_devices(roles_dir, argv[1:]):
        print(device)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
