from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.cache.yaml import load_yaml_any
from utils.legal.schema import validate
from utils.roles.mapping import (
    ROLE_FILE_META_DOMAINS,
    ROLE_FILE_META_LEGAL,
    ROLE_FILE_META_SERVER,
)

if TYPE_CHECKING:
    from pathlib import Path


def has_web_face(role_dir: Path) -> bool:
    """
    Args:
        role_dir: ``roles/<role>``.

    Returns:
        Whether the role serves a site of its own.
    """
    return (role_dir / ROLE_FILE_META_SERVER).is_file() or (
        role_dir / ROLE_FILE_META_DOMAINS
    ).is_file()


def declaration_problems(role_dir: Path, vocabulary: dict[str, Any]) -> list[str]:
    """
    Args:
        role_dir: ``roles/<role>``.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.

    Returns:
        ``<role>: <problem>`` lines; empty when ``meta/legal.yml`` exists and is valid.
    """
    path = role_dir / ROLE_FILE_META_LEGAL
    if not path.is_file():
        return [f"{role_dir.name}: no {ROLE_FILE_META_LEGAL}"]
    declaration = load_yaml_any(str(path), default_if_missing=None)
    return [
        f"{role_dir.name}: {problem}"
        for problem in validate(declaration, vocabulary, has_web_face(role_dir))
    ]
