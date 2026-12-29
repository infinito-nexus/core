#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import yaml

DESCRIPTION = "Fail when a mounted config or secret of a compose project has no content"
SECTIONS = {"configs": "config", "secrets": "secret"}


def load_documents(files: list[Path]) -> list[dict[str, Any]]:
    """
    Args:
        files: the compose files, in the order they are merged; one that does
            not exist or cannot be parsed is left out, because the engine names
            it itself and a parser error quotes the line, which may hold a secret.

    Returns:
        The parsed files that hold a mapping.
    """
    documents = []
    for path in files:
        try:
            document = yaml.safe_load(path.read_text())  # nocheck: direct-yaml
        except (FileNotFoundError, yaml.YAMLError):
            continue
        if isinstance(document, dict):
            documents.append(document)
    return documents


def consumers(documents: list[dict[str, Any]], section: str, key: str) -> list[str]:
    """
    Args:
        documents: the parsed compose files.
        section: ``configs`` or ``secrets``.
        key: the name the top-level entry carries.

    Returns:
        The services that mount the entry.
    """
    names: list[str] = []
    for document in documents:
        for service, spec in (document.get("services") or {}).items():
            mounts = (spec or {}).get(section) or []
            sources = [
                mount.get("source") if isinstance(mount, dict) else mount
                for mount in mounts
            ]
            if key in sources and service not in names:
                names.append(service)
    return names


def fault(source: Path) -> str:
    """
    Args:
        source: the file a config or secret is read from.

    Returns:
        What is wrong with it, empty when it holds content.
    """
    if not source.is_file():
        return "is missing"
    if not source.read_bytes().strip():
        return "is empty"
    return ""


def findings(role: str, files: list[Path], project_dir: Path) -> list[str]:
    """
    Args:
        role: the role the compose project belongs to.
        files: the compose files of the project.
        project_dir: the directory a relative source starts at.

    Returns:
        One line per mounted config or secret without content.
    """
    documents = load_documents(files)
    lines: list[str] = []
    for section, kind in SECTIONS.items():
        entries: dict[str, Any] = {}
        for document in documents:
            entries.update(document.get(section) or {})
        for key, spec in entries.items():
            services = consumers(documents, section, key)
            if not services or not isinstance(spec, dict) or "file" not in spec:
                continue
            source = project_dir / str(spec["file"] or "")
            if problem := fault(source):
                lines.append(
                    f"role {role}, service {', '.join(services)}: "
                    f"the file {source} of the {kind} '{key}' {problem}"
                )
    return lines


def main(argv: list[str]) -> int:
    """
    Args:
        argv: the command line without the program name.

    Returns:
        1 when a source has no content, 0 otherwise.
    """
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument("--role", required=True, help="Role that owns the project")
    parser.add_argument("--chdir", required=True, type=Path, help="Project directory")
    parser.add_argument(
        "-f", dest="files", action="append", required=True, type=Path, help="File"
    )
    args = parser.parse_args(argv)
    lines = findings(args.role, args.files, args.chdir)
    for line in lines:
        print(line, file=sys.stderr)
    return 1 if lines else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
