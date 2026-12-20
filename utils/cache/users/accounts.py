from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

IDENTITY_ACCOUNT = "identity"
DIRECTORY_ACCOUNT = "directory"


def holds_directory_only(accounts: Iterable[str]) -> bool:
    """
    Args:
        accounts: the record's ``accounts`` list.

    Returns:
        True for ``directory`` without ``identity``.
    """
    held = set(accounts)
    return DIRECTORY_ACCOUNT in held and IDENTITY_ACCOUNT not in held
