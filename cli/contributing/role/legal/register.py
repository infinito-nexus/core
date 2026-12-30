from __future__ import annotations

import argparse
import sys

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import dump_yaml_str
from utils.legal.pages.register import entry
from utils.legal.pages.sources import texts


def main(argv: list[str]) -> int:
    """
    Args:
        argv: ``--date <YYYY-MM-DD>`` and the text block keys a lawyer checked.

    Returns:
        0 after printing the register entries to paste into
        ``roles/web-svc-legal/files/register.yml``; 1 for an unknown key.
    """
    parser = argparse.ArgumentParser(
        prog="python -m cli.contributing.role.legal.register",
        description="Print register entries recording the current wording of text blocks as checked.",
    )
    parser.add_argument("--date", required=True, help="ISO date of the check")
    parser.add_argument(
        "keys",
        nargs="+",
        help="text block keys of roles/web-svc-legal/locale/legal.yml",
    )
    args = parser.parse_args(argv)
    words = texts(PROJECT_ROOT)
    unknown = [key for key in args.keys if key not in words["en"]]
    if unknown:
        print(f"unknown text block(s): {unknown}", file=sys.stderr)
        return 1
    print(
        dump_yaml_str({key: entry(key, words, args.date) for key in args.keys}), end=""
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
