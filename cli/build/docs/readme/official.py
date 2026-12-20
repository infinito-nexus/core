from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from cli.administration.roles.manifest import read_manifest
from utils.roles.custom import MANIFEST_FILE, tier_of


@dataclass(frozen=True)
class OfficialRole:
    """
    Args:
        name: the role name the registry lists.
        tier: the tier core derives for the role.
        status: the registry ``status``; empty when the entry states none.
        version: the release tag the role is pinned at.
        commit: the commit the tag resolves to.
        core: the core release tag the role targets; empty when unstated.
        license: the SPDX id of the role; empty when unstated.
        repository: the URL of the role repository.
        description: the role's ``galaxy_info.description``; empty when unstated.
    """

    name: str
    tier: str
    status: str
    version: str
    commit: str
    core: str
    license: str
    repository: str
    description: str


def official_roles(roles_dir: Path) -> list[OfficialRole]:
    """
    Args:
        roles_dir: the ``roles/`` of a core checkout; the registry is the
            ``meta/official_roles.yml`` beside it.

    Returns:
        One row per valid registry entry, sorted by name; none when the
        registry is missing or empty.
    """
    registry, _ = read_manifest(roles_dir.parent / MANIFEST_FILE, roles_dir)
    sources = {**registry.pinned, **registry.unbundled}
    rows = []
    for name in sorted(registry.listed):
        source = sources[name]
        fields = registry.fields[name]
        infinito = fields.get("infinito") or {}
        rows.append(
            OfficialRole(
                name=name,
                tier=tier_of(roles_dir / name, registry.listed),
                status=fields.get("status", ""),
                version=str(source.version),
                commit=str(source.pinned_commit),
                core=infinito.get("version", ""),
                license=fields.get("license", ""),
                repository=source.url,
                description=fields.get("description", ""),
            )
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Write the official roles the Sphinx roles overview lists."
    )
    parser.add_argument("--roles-dir", required=True, help="The core roles/.")
    parser.add_argument("--output-file", required=True, help="JSON file to write.")
    args = parser.parse_args(argv)

    rows = official_roles(Path(args.roles_dir))
    output = Path(args.output_file)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps([asdict(row) for row in rows], indent=2), encoding="utf-8"
    )
    print(f"{output.name}: {len(rows)} official roles")
    return 0


if __name__ == "__main__":
    sys.exit(main())
