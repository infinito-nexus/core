from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from humanfriendly import InvalidSize, format_size, parse_size

from utils.annotations.message import warning
from utils.cache.yaml import load_yaml_any
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.roles.meta_lookup import get_role_min_storage

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path


def _roles_root() -> Path:
    return (PROJECT_ROOT / "roles").resolve()


def _deep_get(dct: dict, path: list[str]) -> Any:
    cur: Any = dct
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def _load_yaml_file(path: Path) -> dict:
    data = load_yaml_any(str(path), default_if_missing={})
    return data if isinstance(data, dict) else {}


def _parse_storage_to_gb(value: Any) -> float:
    return parse_size(str(value)) / (1000**3)


def _readable(size: object) -> str:
    try:
        return format_size(parse_size(str(size)))
    except InvalidSize:
        return repr(size)


def dropped_by_storage(
    role_names: Iterable[str], required_storage: str
) -> dict[str, str]:
    """
    Args:
        role_names: role names a caller asks for.
        required_storage: the storage one runner offers.

    Returns:
        role name -> declared ``min_storage`` of every role that
        :func:`filter_roles_by_min_storage` drops for it, in the order given.
    """
    names = list(dict.fromkeys(role_names))
    kept = filter_roles_by_min_storage(
        role_names=names, required_storage=required_storage
    )
    declared = {
        name: get_role_min_storage(_roles_root() / name, role_name=name)
        for name in names
        if name not in kept
    }
    return {name: _readable(size) for name, size in declared.items() if size}


def filter_roles_by_min_storage(
    *,
    role_names: Iterable[str],
    required_storage: str | float,
    emit_warnings: bool = False,
) -> list[str]:
    roles_root_path = _roles_root()
    out: list[str] = []

    try:
        required_gb = _parse_storage_to_gb(required_storage)
    except Exception as exc:
        raise ValueError(
            f"Invalid required_storage value: {required_storage!r}"
        ) from exc

    for role_name in role_names:
        role_dir = (roles_root_path / role_name).resolve()
        if not role_dir.is_dir():
            if emit_warnings:
                warning(
                    f"Role directory not found: {role_dir}",
                    title="min_storage validation",
                )
            continue

        entity = entity_name(role_name)
        if not entity:
            cfg_path_early = role_dir / ROLE_FILE_META_SERVICES
            if cfg_path_early.is_file():
                with contextlib.suppress(Exception):
                    early_cfg = _load_yaml_file(cfg_path_early)
                    if isinstance(early_cfg, dict) and role_name in early_cfg:
                        entity = role_name
        if not entity:
            if emit_warnings:
                warning(
                    f"Could not derive entity_name from role_name '{role_name}'.",
                    title="min_storage validation",
                )
            continue

        cfg_path = role_dir / ROLE_FILE_META_SERVICES
        if not cfg_path.is_file():
            continue

        try:
            cfg = _load_yaml_file(cfg_path)
        except Exception as exc:
            if emit_warnings:
                warning(
                    f"Failed to parse YAML: {cfg_path} ({exc})",
                    title="min_storage validation",
                )
            continue

        service_cfg = _deep_get(cfg, [entity])
        if service_cfg is None or not isinstance(service_cfg, dict):
            out.append(role_name)
            continue

        min_storage_val = service_cfg.get("min_storage")

        if min_storage_val is None:
            if emit_warnings:
                warning(
                    f"Missing key services.{entity}.min_storage in {cfg_path} (treating as 0GB)",
                    title="min_storage validation",
                )
            out.append(role_name)
            continue

        try:
            min_storage_gb = _parse_storage_to_gb(min_storage_val)
        except Exception as exc:
            if emit_warnings:
                warning(
                    f"Invalid min_storage value in {cfg_path}: {min_storage_val!r} ({exc})",
                    title="min_storage validation",
                )
            continue

        if min_storage_gb <= required_gb:
            out.append(role_name)
        elif emit_warnings:
            warning(
                f"{role_name} requires {min_storage_gb:.1f}GB but runner provides only {required_gb:.1f}GB",
                title="min_storage validation",
            )

    return out
