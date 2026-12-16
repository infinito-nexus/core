from __future__ import annotations

import argparse
import sys
from pathlib import Path

from cli.contributing.role.audit.findings import CoreTree, audit
from cli.contributing.role.audit.online import origin_slug, topic_findings
from cli.contributing.role.repository.render import ROLES_DIR
from utils.cache import PROJECT_ROOT
from utils.github.app import TIMEOUT
from utils.github.rest import Rest
from utils.roles.custom import COMMUNITY_TOPIC, MANIFEST_FILE


def github_topics(slug: str) -> list[str]:
    """
    Args:
        slug: ``<owner>/<repo>`` of a public GitHub repository.

    Returns:
        Its topics as the public REST API lists them.
    """
    answer = Rest(token="", timeout=TIMEOUT).get(f"repos/{slug}")
    topics = answer.get("topics") if isinstance(answer, dict) else None
    return [str(topic) for topic in topics or ()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cli contributing role audit",
        description=(
            "Audit a repository for Infinito.Nexus roles: roles outside an "
            "i8-role-* repository, the deprecated web-app-cst- prefix, a "
            "missing or wrong infinito.yml, caller hash drift against the "
            "template of the pinned core commit, a missing licence, "
            "role-mapping violations and name collisions with this core "
            "checkout. Prints one line per finding with its fix and exits 1 on "
            "any finding."
        ),
    )
    parser.add_argument("path", type=Path, help="root of the repository to audit")
    parser.add_argument(
        "--online",
        action="store_true",
        help=f"also ask GitHub whether the repository carries the topic {COMMUNITY_TOPIC}",
    )
    args = parser.parse_args(argv)
    if not args.path.is_dir():
        print(f"{args.path}: no directory", file=sys.stderr)
        return 2
    findings = audit(
        args.path,
        CoreTree(PROJECT_ROOT / ROLES_DIR, PROJECT_ROOT / MANIFEST_FILE, PROJECT_ROOT),
    )
    if args.online:
        root = args.path.resolve()
        findings.extend(topic_findings(root, origin_slug(root), github_topics))
    for finding in findings:
        print(finding.line())
    if findings:
        return 1
    print(f"{args.path.resolve()}: no findings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
