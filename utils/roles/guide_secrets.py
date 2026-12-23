"""Credentials marked ``obtain_from``, which a role's guide asks its reader for."""

from __future__ import annotations

from typing import TYPE_CHECKING

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SECRETS, ROLE_FILE_META_VARIANTS

if TYPE_CHECKING:
    from pathlib import Path


def guide_secrets(role_dir: Path) -> list[dict[str, str]]:
    """
    Args:
        role_dir: the role directory.

    Returns:
        Per marked credential its schema ``key``, ``description`` and
        ``obtain_from``, plus the shell ``variable`` and the ``placeholder``
        that carry it in the published block.
    """
    schema = load_yaml_any(
        str(role_dir / ROLE_FILE_META_SECRETS), default_if_missing={}
    )
    return [
        {
            "key": key,
            "description": leaf["description"].rstrip("."),
            "obtain_from": leaf["obtain_from"],
            "variable": key.upper(),
            "placeholder": f"<your-{key.replace('_', '-')}>",
        }
        for key, leaf in schema.get("credentials", {}).items()
        if "obtain_from" in leaf
    ]


def guide_test_values(role_dir: Path) -> dict[str, str]:
    """
    Args:
        role_dir: the role directory.

    Returns:
        ``{placeholder: value}`` with the value ``meta/variants.yml`` deploys
        each marked credential with in tests.

    Raises:
        ValueError: no variant sets a marked credential.
    """
    variants = load_yaml_any(
        str(role_dir / ROLE_FILE_META_VARIANTS), default_if_missing=[]
    )
    values = {}
    for secret in guide_secrets(role_dir):
        declared = [
            variant["secrets"]["credentials"][secret["key"]]
            for variant in variants
            if secret["key"] in variant.get("secrets", {}).get("credentials", {})
        ]
        if not declared:
            raise ValueError(
                f"{role_dir.name}: no variant in {ROLE_FILE_META_VARIANTS} sets "
                f"credentials.{secret['key']}, so its guide cannot be replayed"
            )
        values[secret["placeholder"]] = declared[0]
    return values
