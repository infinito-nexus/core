from __future__ import annotations

import argparse
import sys
from pathlib import Path

from cli.build.monitoring import update
from utils.cache.files import read_text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="infinito build monitoring",
        description=(
            "Render the table of all web-* and svc-* roles with their target "
            "tier, log and probes from meta/services.yml."
        ),
    )
    parser.add_argument("--doc", type=Path, required=True)
    parser.add_argument("--roles-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        page = update(read_text(str(args.doc)), args.roles_dir)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    args.doc.write_text(page, encoding="utf-8")
    print(f"{args.doc.name}: monitoring table rendered")
    return 0


if __name__ == "__main__":
    sys.exit(main())
