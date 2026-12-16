from __future__ import annotations

import argparse
import sys
from pathlib import Path

from cli.contributing.role.audit.findings import CoreTree, audit
from cli.contributing.role.repository.render import ROLES_DIR
from utils.cache import PROJECT_ROOT
from utils.roles.custom import MANIFEST_FILE


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cli contributing role audit",
        description=(
            "Audit a repository for Infinito.Nexus roles: roles outside an "
            "i8-role-* repository, the deprecated web-app-cst- prefix, a "
            "missing or wrong infinito.yml, caller hash drift, a missing "
            "licence, role-mapping violations and name collisions with this "
            "core checkout. Prints one line per finding with its fix and exits "
            "1 on any finding."
        ),
    )
    parser.add_argument("path", type=Path, help="root of the repository to audit")
    args = parser.parse_args(argv)
    if not args.path.is_dir():
        print(f"{args.path}: no directory", file=sys.stderr)
        return 2
    findings = audit(
        args.path,
        CoreTree(PROJECT_ROOT / ROLES_DIR, PROJECT_ROOT / MANIFEST_FILE),
    )
    for finding in findings:
        print(finding.line())
    if findings:
        return 1
    print(f"{args.path.resolve()}: no findings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
