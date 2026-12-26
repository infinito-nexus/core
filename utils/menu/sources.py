from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

FEDIVERSE = (
    ("mastodon", "web-app-mastodon", "Mastodon", "fa-brands fa-mastodon"),
    ("pixelfed", "web-app-pixelfed", "Pixelfed", "fa-solid fa-camera"),
    ("peertube", "web-app-peertube", "Peertube", "fa-solid fa-video"),
    ("wordpress", "web-app-wordpress", "WordPress", "fa-solid fa-blog"),
    ("friendica", "web-app-friendica", "Friendica", "fa-solid fa-network-wired"),
)
NEWSLETTER_APPLICATION = "web-app-listmonk"


class FediverseHandleError(ValueError):
    pass


def fediverse_url(handle: str, protocol: str) -> str:
    """
    Args:
        handle: ``@user@instance.tld`` or ``user@instance.tld``; empty for none.
        protocol: ``http`` or ``https``.

    Returns:
        ``<protocol>://instance.tld/@user``, or ``""`` for an empty handle.

    Raises:
        FediverseHandleError: the handle is not ``user@host``.
    """
    if not handle:
        return ""
    parts = str(handle).strip().removeprefix("@").split("@")
    if len(parts) != 2 or not all(part.strip() for part in parts):
        raise FediverseHandleError(f"Invalid Fediverse handle '{handle}'")
    username, host = (part.strip() for part in parts)
    return f"{protocol}://{host}/@{username}"


def _value(contact: dict, key: str) -> str:
    value = contact.get(key)
    return str(value).strip() if value else ""


def followus_children(
    contact: dict,
    *,
    deployed: Iterable[str],
    protocol: str,
    fits_frame: Callable[[str, str], bool],
) -> list[dict]:
    """
    Args:
        contact: ``service_provider.contact``.
        deployed: the application ids deployed on the host.
        protocol: web protocol of the profile URLs.
        fits_frame: whether the page may show the URL of an application in
            its frame.

    Returns:
        One entry per Fediverse account the contact names, then the Bluesky
        handle and the newsletter when Listmonk is deployed.
    """
    children = []
    for key, application, name, icon in FEDIVERSE:
        handle = _value(contact, key)
        if handle:
            url = fediverse_url(handle, protocol)
            children.append(
                {
                    "id": key,
                    "name": name,
                    "description": f"follow_{key}",
                    "icon": icon,
                    "url": url,
                    "identifier": handle,
                    "iframe": fits_frame(application, url),
                }
            )
    bluesky = _value(contact, "bluesky")
    if bluesky:
        children.append(
            {
                "id": "bluesky",
                "name": "Bluesky",
                "description": "follow_bluesky",
                "icon": "fa-brands fa-bluesky",
                "identifier": bluesky,
            }
        )
    newsletter = _value(contact, "newsletter")
    if newsletter and NEWSLETTER_APPLICATION in set(deployed):
        children.append(
            {
                "id": "newsletter",
                "label": "newsletter",
                "description": "newsletter_description",
                "icon": "fa-solid fa-envelope",
                "url": newsletter,
                "iframe": fits_frame(NEWSLETTER_APPLICATION, newsletter),
            }
        )
    return children


def contact_children(contact: dict) -> list[dict]:
    """
    Args:
        contact: ``service_provider.contact``.

    Returns:
        The email, phone and Matrix entries the contact names, in that order.
    """
    children = []
    email = _value(contact, "email")
    if email:
        children.append(
            {
                "id": "email",
                "label": "email",
                "description": "email_description",
                "icon": "fa-solid fa-envelope",
                "url": f"mailto:{email}",
                "identifier": email,
            }
        )
    phone = _value(contact, "phone")
    if phone:
        children.append(
            {
                "id": "phone",
                "label": "phone",
                "description": "phone_description",
                "icon": "fa-solid fa-phone",
                "url": f"tel:{phone}",
                "identifier": phone,
                "target": "_top",
            }
        )
    matrix = _value(contact, "matrix")
    if matrix:
        children.append(
            {
                "id": "matrix",
                "name": "Matrix",
                "description": "matrix_description",
                "icon": "fa-solid fa-cubes",
                "identifier": matrix,
            }
        )
    return children
