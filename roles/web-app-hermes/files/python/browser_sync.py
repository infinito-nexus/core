from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

LABEL_PREFIX = "keepass:"


@dataclass(frozen=True)
class Account:
    username: str
    url: str
    length: int


def browser_vault() -> object:
    from agent.vault_store import get_vault_store

    return get_vault_store()


def _otp(vault: object, entry: str) -> str:
    try:
        return vault._read("show", "-s", "-a", "otp", entry).strip()
    except Exception:
        return ""


def _identifier_type(username: str) -> str:
    return "email" if "@" in username else "username"


def mirror(
    vault: object,
    entry: str,
    store_factory: Callable[[], object],
) -> dict:
    """Args:
        vault: the KeePass vault (credential_store.Vault).
        entry: the KeePass entry path; needs a user name and a URL.
        store_factory: builds the Hermes browser vault.

    Returns:
        The metadata of the mirrored item. It carries no secret.
    """
    fields = vault.show(entry)
    username = fields.get("UserName", "")
    url = fields.get("URL", "")
    if not username or not url:
        raise ValueError(f"{entry} needs a user name and a URL to be mirrored")
    secret = {
        "identifier_type": _identifier_type(username),
        "identifier": username,
        "password": vault.secret(entry),
    }
    seed = _otp(vault, entry)
    if seed:
        secret["otp_secret"] = seed
    label = LABEL_PREFIX + entry
    try:
        store = store_factory()
        for item in store.list_items():
            if item.label == label:
                store.remove_item(item.id)
                result = "updated"
                break
        else:
            result = "added"
        meta = store.add_item("login", label, secret, origin=url)
    except ImportError as error:
        raise ValueError(
            "this Hermes has no browser vault (needs 1.0 or newer)"
        ) from error
    except Exception as error:
        raise ValueError(
            f"browser vault refused {entry}: {type(error).__name__}"
        ) from error
    return {
        "entry": entry,
        "origin": meta.origin,
        "handle": meta.id,
        "result": result,
        "has_otp": meta.has_otp,
    }


def register(
    vault: object,
    entry: str,
    account: Account,
    store_factory: Callable[[], object],
) -> dict:
    """Args:
        vault: the KeePass vault.
        entry: the new entry path.
        account: the user name or e-mail address, the service URL and the password length.
        store_factory: builds the Hermes browser vault.

    Returns:
        The metadata of the new, mirrored item. It carries no secret.
    """
    if not account.username or not account.url:
        raise ValueError("register needs a username and a url")
    vault.add(entry, username=account.username, url=account.url, length=account.length)
    return mirror(vault, entry, store_factory)
