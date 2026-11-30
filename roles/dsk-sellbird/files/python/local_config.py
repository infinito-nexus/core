"""Keep the keys the deployment owns in Sellbird's config files.

Sellbird reads sellbird.local.yaml instead of sellbird.yaml when it exists,
so every managed key goes into both files. The opt-out pull writes only
compliance.do_not_contact and seeds sellbird.local.yaml from sellbird.yaml
the first time, so the user's own settings stay in effect.

Usage:
    local_config.py managed <sellbird.yaml> <sellbird.local.yaml>
        stdin: YAML mapping of the managed keys.
        stdout: CHANGED or UNCHANGED.
    local_config.py optout <sellbird.yaml> <sellbird.local.yaml> <url>
        env SELLBIRD_BRIDGE_BEARER: bearer the n8n bridge expects.

Exit:
    0 on success, 1 when the pull or a file write failed; the files then
    keep their previous content.
"""

import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import yaml

TIMEOUT_SECONDS = 30
FILE_MODE = 0o600


def read(path: Path) -> dict:
    """
    Args:
        path: YAML file, which may be missing.

    Returns:
        The mapping it holds, an empty one when the file is missing or empty.
    """
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text) or {}  # nocheck: direct-yaml


def write(path: Path, data: dict) -> bool:
    """
    Args:
        path: target file, replaced atomically with mode 0600.
        data: mapping to store.

    Returns:
        True when the file content changed.
    """
    text = yaml.safe_dump(data, sort_keys=False)  # nocheck: direct-yaml
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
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


def merge(base: dict, overlay: dict) -> dict:
    """
    Args:
        base: existing mapping.
        overlay: keys that win, merged recursively into nested mappings.

    Returns:
        A new mapping with every key of base and the overlay applied.
    """
    merged = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def apply_managed(base_path: Path, local_path: Path, managed: dict) -> bool:
    """
    Args:
        base_path: sellbird.yaml.
        local_path: sellbird.local.yaml, only touched when it exists.
        managed: keys the deployment owns.

    Returns:
        True when either file changed.
    """
    changed = write(base_path, merge(read(base_path), managed))
    if local_path.exists():
        changed = write(local_path, merge(read(local_path), managed)) or changed
    return changed


def do_not_contact(payload: dict) -> list[str]:
    """
    Args:
        payload: bridge answer with "addresses" and "domains" lists.

    Returns:
        Every entry lower-cased, deduplicated and sorted.
    """
    entries = list(payload["addresses"]) + list(payload["domains"])
    return sorted(
        {str(entry).strip().lower() for entry in entries if str(entry).strip()}
    )


def apply_optout(base_path: Path, local_path: Path, entries: list[str]) -> bool:
    """
    Args:
        base_path: sellbird.yaml, the seed when sellbird.local.yaml is missing.
        local_path: sellbird.local.yaml.
        entries: the new do-not-contact list.

    Returns:
        True when sellbird.local.yaml changed.
    """
    current = read(local_path) if local_path.exists() else read(base_path)
    compliance = dict(current.get("compliance") or {})
    compliance["do_not_contact"] = entries
    return write(local_path, {**current, "compliance": compliance})


def pull(url: str, bearer: str) -> dict:
    """
    Args:
        url: opt-out endpoint of the n8n bridge.
        bearer: per-user bearer.

    Returns:
        The decoded JSON answer.

    Raises:
        ValueError: when the URL is not HTTPS, so the bearer never travels in clear text.
    """
    if not url.startswith("https://"):
        raise ValueError("opt-out URL must use https")
    request = urllib.request.Request(  # noqa: S310 - https enforced above
        url, headers={"Authorization": f"Bearer {bearer}", "Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - https enforced above
        return json.loads(response.read().decode("utf-8"))


def main(argv: list[str]) -> int:
    if len(argv) == 4 and argv[1] == "managed":
        managed = yaml.safe_load(sys.stdin.read()) or {}  # nocheck: direct-yaml
        print(
            "CHANGED"
            if apply_managed(Path(argv[2]), Path(argv[3]), managed)
            else "UNCHANGED"
        )
        return 0
    if len(argv) == 5 and argv[1] == "optout":
        try:
            payload = pull(argv[4], os.environ["SELLBIRD_BRIDGE_BEARER"])
            entries = do_not_contact(payload)
        except urllib.error.HTTPError as error:
            print(f"opt-out pull failed: HTTP {error.code}", file=sys.stderr)
            return 1
        except (
            urllib.error.URLError,
            OSError,
            KeyError,
            TypeError,
            ValueError,
        ) as error:
            print(f"opt-out pull failed: {type(error).__name__}", file=sys.stderr)
            return 1
        changed = apply_optout(Path(argv[2]), Path(argv[3]), entries)
        print(
            f"do_not_contact: {len(entries)} entries, {'changed' if changed else 'unchanged'}"
        )
        return 0
    print(__doc__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
