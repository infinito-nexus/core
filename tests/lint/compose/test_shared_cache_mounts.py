from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

SHARED = "INFINITO_CACHE_SHARED_HOST_PATH"
HOST_PACMAN = "INFINITO_CACHE_HOST_PACMAN_PATH"


def _var(text: str) -> str:
    """Return the variable a compose interpolation names, empty for a literal."""
    found = re.fullmatch(r"\$\{([A-Z_][A-Z0-9_]*)(?::\?[^}]*)?\}", text.strip())
    return found.group(1) if found else ""


def _short(entry: str) -> list[str]:
    """Split a short-syntax mount on the colons outside interpolations."""
    parts, depth, current = [], 0, ""
    for char in entry:
        if char == "{" and current.endswith("$"):
            depth += 1
        elif char == "}" and depth:
            depth -= 1
        if char == ":" and not depth:
            parts.append(current)
            current = ""
            continue
        current += char
    return [*parts, current]


def _mount(entry: str | dict) -> tuple[str, str]:
    """Return the source and target of a volume entry.

    Args:
        entry: a short- or long-syntax compose volume entry.

    Returns:
        The source, empty for an anonymous volume, and the target.
    """
    if isinstance(entry, dict):
        return entry.get("source", ""), entry["target"]
    parts = _short(entry)
    return ("", parts[0]) if len(parts) == 1 else (parts[0], parts[1])


def _compose_files() -> list[dict]:
    paths = [
        PROJECT_ROOT / "compose.yml",
        *sorted(PROJECT_ROOT.glob("compose/**/*.yml")),
    ]
    docs = [load_yaml_any(str(path)) for path in paths]
    return [doc for doc in docs if isinstance(doc, dict) and "services" in doc]


class TestNoSharedDockerDataRoot(unittest.TestCase):
    def test_no_two_services_and_no_shared_cache_back_one_docker_data_root(
        self,
    ) -> None:
        owners: dict[str, set[str]] = {}
        for doc in _compose_files():
            for name, service in doc["services"].items():
                for entry in (service or {}).get("volumes", []):
                    source, target = _mount(entry)
                    if source and (
                        target == "/var/lib/docker"
                        or _var(target) == "INFINITO_DOCKER_MOUNT"
                    ):
                        owners.setdefault(source, set()).add(name)
        self.assertTrue(owners)
        self.assertEqual({s: n for s, n in owners.items() if len(n) > 1}, {})
        self.assertEqual([s for s in owners if SHARED in s or HOST_PACMAN in s], [])


if __name__ == "__main__":
    unittest.main()
