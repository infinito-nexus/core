"""The Secrets with the logins of an engine whose instances the project runs."""

from __future__ import annotations

from base64 import b64encode
from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import content_name, dns_label
from utils.kubernetes.stack import PART_LABEL
from utils.roles.db.cluster.objects import SETTINGS_MARK, labels_of, named

if TYPE_CHECKING:
    from collections.abc import Mapping


def logins_name(name: str) -> str:
    """
    Args:
        name: the name of the engine.

    Returns:
        The Secret with the passwords the instances use among themselves. Its
        name stays, so a new password reaches the running pods as a new file
        and moves no writer.
    """
    return f"{name}-logins"


def logins_mark(settings: Mapping[str, Any]) -> str:
    """
    Args:
        settings: ``name`` and ``logins`` of the engine.

    Returns:
        A text that changes with the passwords and tells nothing about them.
    """
    held = {key: text.encode() for key, text in settings["logins"].items()}
    return content_name(logins_name(settings["name"]), held)


def logins_manifest(role: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    """
    Args:
        role: the role id of the engine, which is also the namespace.
        settings: what :func:`logins_mark` takes.

    Returns:
        The Secret of :func:`logins_name` with that mark on it.
    """
    item = named(
        role,
        "v1",
        "Secret",
        logins_name(settings["name"]),
        type="Opaque",
        data={
            key: b64encode(text.encode()).decode()
            for key, text in settings["logins"].items()
        },
    )
    item["metadata"]["annotations"] = {SETTINGS_MARK: logins_mark(settings)}
    return item


def _login(consumer: Mapping[str, Any]) -> dict[str, bytes]:
    return {
        key: str(consumer[key]).encode() for key in ("username", "password", "database")
    }


def login_name(consumer: Mapping[str, Any]) -> str:
    """
    Args:
        consumer: the app as ``application``, its ``username`` and ``password``
            and the name of its ``database``.

    Returns:
        The name of its Secret. It follows the content, so an engine that has no
        Secret of that name has not yet closed the connections of the login.
    """
    login = dns_label(str(consumer["username"]), consumer["application"])
    return content_name(f"{login}-login", _login(consumer))


def login_manifests(role: str, consumer: Mapping[str, Any]) -> dict[str, Any]:
    """
    Args:
        role: the role id of the engine, which is also the namespace.
        consumer: what :func:`login_name` takes.

    Returns:
        ``base`` and ``waves`` with the login of one app and the name of its
        database, which is all a restore into an empty engine needs of it.
    """
    item = named(
        role,
        "v1",
        "Secret",
        login_name(consumer),
        type="kubernetes.io/basic-auth",
        immutable=True,
        data={
            key: b64encode(value).decode() for key, value in _login(consumer).items()
        },
    )
    item["metadata"]["labels"] = {
        **labels_of(role),
        PART_LABEL: consumer["application"],
    }
    return {"base": [item], "waves": []}
