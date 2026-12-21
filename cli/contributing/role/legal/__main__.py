from __future__ import annotations

import argparse
import sys

from utils.cache import PROJECT_ROOT
from utils.legal.roles import declaration_problems
from utils.legal.vocabulary import load_vocabulary


def main(argv: list[str]) -> int:
    """
    Args:
        argv: role names whose ``meta/legal.yml`` to validate.

    Returns:
        0 when every named declaration is valid, 1 otherwise.
    """
    parser = argparse.ArgumentParser(
        prog="python -m cli.contributing.role.legal",
        description="Validate roles/<role>/meta/legal.yml against the vocabularies of web-svc-legal.",
    )
    parser.add_argument("roles", nargs="+", help="role names, e.g. web-app-gitea")
    args = parser.parse_args(argv)
    vocabulary = load_vocabulary(PROJECT_ROOT)
    problems: list[str] = []
    for role in args.roles:
        role_dir = PROJECT_ROOT / "roles" / role
        if not role_dir.is_dir():
            problems.append(f"{role}: no such role")
            continue
        problems += declaration_problems(role_dir, vocabulary)
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        print(f"{len(args.roles)} declaration(s) valid")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
