from __future__ import annotations

import re
from typing import TYPE_CHECKING

from utils.cache.files import read_text
from utils.roles.lifecycle_evidence.model import FAILED, MET, Criterion, role_file

if TYPE_CHECKING:
    from pathlib import Path

README = "README.md"
KNOWN_BROKEN_BANNER = "> **Known broken.**"
NO_SSO_BANNER = "> **No single sign-on.**"


def _banner(text: str) -> re.Pattern[str]:
    body = re.escape(text.removeprefix(">").strip())
    return re.compile(rf"^\s*>\s*{body}", re.MULTILINE | re.IGNORECASE)


_KNOWN_BROKEN = _banner(KNOWN_BROKEN_BANNER)
_NO_SSO = _banner(NO_SSO_BANNER)


def readme_path(role_dir: Path) -> Path:
    """Args:
        role_dir: the role directory.

    Returns:
        The role's ``README.md`` path, whether or not it exists.
    """
    return role_dir / README


def readme_text(role_dir: Path) -> str:
    """Args:
        role_dir: the role directory.

    Returns:
        The README body, ``""`` when the role ships none.
    """
    path = readme_path(role_dir)
    return read_text(str(path)) if path.is_file() else ""


def declares_no_sso(role_dir: Path) -> bool:
    """Args:
        role_dir: the role directory.

    Returns:
        Whether the README carries the banner stating that upstream ships
        neither an OIDC nor an LDAP adapter.
    """
    return bool(_NO_SSO.search(readme_text(role_dir)))


def known_broken_criterion(role_dir: Path) -> Criterion:
    """Args:
        role_dir: the role directory.

    Returns:
        The ``readme`` criterion: failed while the README carries the
        known-broken banner.
    """
    link = (role_file(role_dir, README),)
    if _KNOWN_BROKEN.search(readme_text(role_dir)):
        return Criterion(
            "readme", FAILED, f"README carries '{KNOWN_BROKEN_BANNER}'", link
        )
    return Criterion("readme", MET, "README carries no known-broken banner", link)
