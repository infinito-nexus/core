from __future__ import annotations

from typing import Any

from utils.design.spec import UI_PREFIXES
from utils.legal.facts import collect, is_on

NO_ROUTE = "none"
ENTRY_TOPICS = ("imprint", "privacy", "cookies")


def entry_url(topic: str, legal: dict[str, Any], domain: str) -> str:
    """
    Args:
        topic: a page of ``utils.legal.pages.build.PAGES``.
        legal: the page addresses, ``service_provider.legal``.
        domain: the site the entry is shown on.

    Returns:
        The page's address; the privacy page points at the section of
        ``domain``. Empty while the page has no address.
    """
    url = str(legal.get(topic) or "")
    if url and topic == "privacy":
        return f"{url}#{domain}"
    return url


def entry_links(legal: dict[str, Any], domain: str) -> list[dict[str, str]]:
    """
    Args:
        legal: the page addresses, ``service_provider.legal``.
        domain: the site the application serves.

    Returns:
        ``{topic, url}`` for each topic of ``ENTRY_TOPICS`` that has a page,
        in that order; the links a role with route ``setting`` writes into
        its application's options. Empty while the legal role is not deployed.
    """
    found = (
        {"topic": topic, "url": entry_url(topic, legal, domain)}
        for topic in ENTRY_TOPICS
    )
    return [item for item in found if item["url"]]


def link_texts(
    links: list[dict[str, str]], labels: dict[str, str]
) -> list[dict[str, str]]:
    """
    Args:
        links: what ``entry_links`` returns.
        labels: label key mapped to its text, the catalogue of one language.

    Returns:
        ``{url, text}`` per link, in the same order.
    """
    return [
        {"url": link["url"], "text": labels[f"legal_{link['topic']}"]} for link in links
    ]


def redirects(
    native_entry: Any, legal: dict[str, Any], domain: str
) -> list[dict[str, str]]:
    """
    Args:
        native_entry: ``legal.native_entry`` of the role, any value.
        legal: the page addresses, ``service_provider.legal``.
        domain: the site of the vhost.

    Returns:
        ``{path, url}`` per declared address of the application that has a
        generated page to point at, sorted by path; empty unless the route is
        ``redirect``.
    """
    if not isinstance(native_entry, dict) or native_entry.get("route") != "redirect":
        return []
    found = (
        {"path": path, "url": entry_url(topic, legal, domain)}
        for topic, path in (native_entry.get("paths") or {}).items()
    )
    return sorted(
        (item for item in found if item["url"]), key=lambda item: item["path"]
    )


def route_of(declaration: dict[str, Any]) -> str:
    """
    Args:
        declaration: the ``legal`` declaration of one role.

    Returns:
        ``native_entry.route``; :data:`NO_ROUTE` for a role without a
        native entry.
    """
    native = declaration.get("native_entry")
    return native["route"] if native else NO_ROUTE


def _bar_on(application: dict[str, Any]) -> bool:
    menu = (application.get("services") or {}).get("menu")
    return isinstance(menu, dict) and is_on(menu.get("enabled"))


def unlinked_sites(
    applications: dict[str, Any], deployed: list[str], domains: dict[str, Any]
) -> list[str]:
    """
    Args:
        applications: the merged ``applications`` tree, ``lookup('applications')``.
        deployed: the roles of the host, ``group_names``.
        domains: application id mapped to its domains, ``lookup('domains')``.

    Returns:
        ``<role> (<domain>)`` for every deployed site of a role that can carry
        the platform bar (``UI_PREFIXES``) and shows the legal links neither
        through that bar (``services.menu.enabled``) nor through a native
        entry (``legal.native_entry.route`` other than ``none``), sorted.
    """
    facts = collect(applications, deployed, domains, listed=())
    return sorted(
        f"{app} ({site})"
        for app, site in facts["sites"].items()
        if app.startswith(UI_PREFIXES)
        and route_of(facts["roles"][app]) == NO_ROUTE
        and not _bar_on(applications[app])
    )
