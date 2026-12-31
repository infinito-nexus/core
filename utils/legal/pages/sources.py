from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.cache.yaml import load_yaml_any
from utils.i18n.keyed import keyed_catalogue
from utils.legal.pages.render import wordings
from utils.legal.vocabulary import LEGAL_ROLE

if TYPE_CHECKING:
    from pathlib import Path

DOMAIN = "legal"


def role_dir(root: Path) -> Path:
    """
    Args:
        root: repository root.

    Returns:
        ``roles/web-svc-legal``.
    """
    return root / "roles" / LEGAL_ROLE


def texts(root: Path) -> dict[str, dict[str, str]]:
    """
    Args:
        root: repository root.

    Returns:
        ``{language: {key: wording}}`` of the legal catalog for every
        language of ``utils.legal.pages.render.LANGUAGES``.
    """
    directory = role_dir(root)
    source = load_yaml_any(str(directory / "locale" / f"{DOMAIN}.yml"))
    catalogue = keyed_catalogue(
        root, lambda key: f"{DOMAIN}:{key}", source, directory, DOMAIN
    )
    return wordings(catalogue)


def register(root: Path) -> dict[str, Any]:
    """
    Args:
        root: repository root.

    Returns:
        The register of checked blocks, ``files/register.yml``.

    Raises:
        TypeError: the file holds no mapping.
    """
    data = load_yaml_any(str(role_dir(root) / "files" / "register.yml"))
    if not isinstance(data, dict):
        raise TypeError("roles/web-svc-legal/files/register.yml must hold a mapping")
    return data
