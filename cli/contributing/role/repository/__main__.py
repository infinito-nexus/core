from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from cli.contributing.role.repository.manifest import schema, validate
from cli.contributing.role.repository.render import TOPIC, render
from cli.contributing.role.skeleton.__main__ import fail, parse_manifest
from cli.contributing.role.skeleton.render import RenderError


def _render(target: Path, force: bool) -> int:
    try:
        data = parse_manifest(sys.stdin.read())
    except yaml.YAMLError as exc:
        return fail([f"manifest: is neither JSON nor YAML: {exc}"])
    manifest, errors = validate(data)
    if manifest is None:
        return fail(errors)
    try:
        root = render(manifest, target, force=force)
    except RenderError as exc:
        return fail(exc.errors)
    print(root)
    print(f"gh repo edit --add-topic {TOPIC}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cli contributing role repository",
        description=(
            "Render a complete i8-role-<name> repository for one Infinito.Nexus "
            "role: schema prints the manifest fields as JSON, render reads a JSON "
            "or YAML manifest from stdin and writes the role, infinito.yml, the "
            "licence and the verify, update and release workflows, then prints "
            "the command that tags the repository for discovery."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("schema", help="print every manifest field as JSON")
    render_parser = commands.add_parser(
        "render",
        help="write the repository into --target from the manifest on stdin",
    )
    render_parser.add_argument(
        "--target",
        required=True,
        type=Path,
        help="repository root the files are written into",
    )
    render_parser.add_argument(
        "--force",
        action="store_true",
        help="render into a non-empty root, replacing the rendered files",
    )
    args = parser.parse_args(argv)
    if args.command == "schema":
        print(json.dumps(schema(), indent=2))
        return 0
    return _render(args.target, args.force)


if __name__ == "__main__":
    sys.exit(main())
