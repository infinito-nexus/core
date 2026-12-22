"""Merge one MCP server entry into Cursor's mcp.json.

Only mcpServers.<name> is written; every other key and server entry stays.
The file is replaced atomically and kept at mode 0600.

Usage:
    cursor_mcp.py <mcp.json> <name>
        stdin: JSON object of the server entry (command, args, env).
        stdout: CHANGED or UNCHANGED.
"""

import json
import os
import sys
import tempfile
from pathlib import Path

FILE_MODE = 0o600


def merged(document: dict, name: str, entry: dict) -> dict:
    """
    Args:
        document: the current mcp.json content.
        name: server key under mcpServers.
        entry: server definition.

    Returns:
        A new document with only mcpServers.<name> replaced.
    """
    servers = dict(document.get("mcpServers") or {})
    servers[name] = entry
    return {**document, "mcpServers": servers}


def apply(path: Path, name: str, entry: dict) -> bool:
    """
    Args:
        path: Cursor's mcp.json, created with its directory when missing.
        name: server key under mcpServers.
        entry: server definition.

    Returns:
        True when the file content or its mode changed.
    """
    current = (
        json.loads(path.read_text(encoding="utf-8") or "{}") if path.exists() else {}
    )
    text = json.dumps(merged(current, name, entry), indent=2) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == text:
        if path.stat().st_mode & 0o777 == FILE_MODE:
            return False
        path.chmod(FILE_MODE)
        return True
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        temporary.chmod(FILE_MODE)
        temporary.replace(path)
    except BaseException:
        temporary.unlink()
        raise
    return True


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 1
    changed = apply(Path(argv[1]), argv[2], json.loads(sys.stdin.read()))
    print("CHANGED" if changed else "UNCHANGED")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
