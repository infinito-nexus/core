from __future__ import annotations

from typing import TYPE_CHECKING

from cli.administration.inventory.ruamel_io import (
    dump_document,
    ensure_map,
    load_document,
)
from utils.cache.yaml import load_yaml_any

if TYPE_CHECKING:
    from pathlib import Path

    from ruamel.yaml.comments import CommentedMap

IMAGE_KEYS = ("image", "version")


def _is_blank(val: object) -> bool:
    if val is None:
        return True
    if isinstance(val, str):
        return not val.strip()
    return False


def _get_policy(svc_doc: CommentedMap, inherited: str) -> str:
    """
    Read mirror policy from existing host_vars service node.
    Allowed: force | skip | if_missing
    Without one: *inherited*, the policy of the block around the node
    """
    raw = svc_doc.get("mirror_policy")
    if raw is None:
        return inherited
    if not isinstance(raw, str):
        return inherited
    policy = raw.strip().lower()
    if policy in {"force", "skip", "if_missing"}:
        return policy
    return inherited


def _names_an_image(block: dict) -> bool:
    return all(
        isinstance(block.get(key), str) and not _is_blank(block[key])
        for key in IMAGE_KEYS
    )


def _apply_blocks(parent_doc: CommentedMap, blocks: dict, inherited: str) -> bool:
    """
    Args:
        parent_doc: the host_vars node the blocks stand under.
        blocks: the mirror copies by service, a service's nested blocks below
            it.
        inherited: the mirror policy of the node around them.

    Returns:
        Whether the host_vars changed.
    """
    changed = False
    for name, block in blocks.items():
        if not isinstance(block, dict):
            continue
        nested = {key: val for key, val in block.items() if isinstance(val, dict)}
        if not nested and not _names_an_image(block):
            continue

        svc_doc = ensure_map(parent_doc, str(name))
        policy = _get_policy(svc_doc, inherited)
        if policy != "skip" and _names_an_image(block):
            for key in IMAGE_KEYS:
                value = block[key].strip()
                current = svc_doc.get(key)
                if current != value and (policy == "force" or _is_blank(current)):
                    svc_doc[key] = value
                    changed = True
        changed |= _apply_blocks(svc_doc, nested, policy)
    return changed


def apply_mirror_overrides(host_vars_file: Path, mirrors_file: Path) -> None:
    """
    Apply image mirror overrides to host_vars.

    See docs/contributing/artefact/mirror.md for the full architecture, format,
    and mirror_policy documentation.
    """
    if not mirrors_file.exists():
        raise SystemExit(f"Mirrors file not found: {mirrors_file}")

    try:
        mirrors_raw = load_yaml_any(str(mirrors_file), default_if_missing={}) or {}
    except Exception as exc:
        raise SystemExit(f"Failed to load mirrors file {mirrors_file}: {exc}") from exc

    if not isinstance(mirrors_raw, dict):
        raise SystemExit(
            f"Mirrors file must contain a mapping at top-level: {mirrors_file}"
        )

    mirrors_apps = mirrors_raw.get("applications", {}) or {}
    has_applications = isinstance(mirrors_apps, dict) and bool(mirrors_apps)
    if not has_applications:
        return

    doc = load_document(host_vars_file)
    changed = False

    apps_doc = ensure_map(doc, "applications")
    for app_id, app_block in mirrors_apps.items():
        if not isinstance(app_block, dict):
            continue

        services = app_block.get("services") or {}
        if not isinstance(services, dict):
            continue

        app_doc = ensure_map(apps_doc, str(app_id))
        changed |= _apply_blocks(
            ensure_map(app_doc, "services"), services, "if_missing"
        )

    if not changed:
        return

    dump_document(host_vars_file, doc)
