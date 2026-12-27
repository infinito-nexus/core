from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from utils.networks.reachability import is_network

BAR_KEYS = (
    "id",
    "label",
    "name",
    "description",
    "title",
    "icon",
    "url",
    "target",
    "anchor",
    "identifier",
)
PORT_UI_KEYS = ("url", "iframe", "target", "onclick", "identifier")


class MenuLabelError(KeyError):
    pass


def merge_catalogues(
    *catalogues: dict[str, dict[str, str]],
) -> dict[str, dict[str, str]]:
    """
    Args:
        catalogues: language code mapped to ``{key: text}``, as the
            ``i18n_catalogue`` lookup returns it; the key spaces are disjoint.

    Returns:
        One catalogue per language holding the keys of all of them; a language
        missing from one catalogue takes that catalogue's English texts.

    Raises:
        MenuLabelError: two catalogues define the same key.
    """
    _refuse_shared_keys(catalogues)
    languages = sorted({code for catalogue in catalogues for code in catalogue})
    merged: dict[str, dict[str, str]] = {}
    for code in languages:
        texts = {
            key: text
            for catalogue in catalogues
            for key, text in _language(catalogue, code).items()
        }
        own = next(catalogue[code] for catalogue in catalogues if code in catalogue)
        merged[code] = {**texts, "dir": own["dir"]}
    return merged


def with_prefix(
    catalogue: dict[str, dict[str, str]], prefix: str
) -> dict[str, dict[str, str]]:
    """
    Args:
        catalogue: language code mapped to ``{key: text}``.
        prefix: what the wanted keys start with.

    Returns:
        The catalogue with the wanted keys and the direction of each language.
    """
    return {
        code: {
            key: text
            for key, text in texts.items()
            if key == "dir" or key.startswith(prefix)
        }
        for code, texts in catalogue.items()
    }


def _refuse_shared_keys(catalogues: tuple[dict[str, dict[str, str]], ...]) -> None:
    seen: dict[str, int] = {}
    for index, catalogue in enumerate(catalogues):
        for key in catalogue.get("en", {}):
            if key != "dir" and seen.setdefault(key, index) != index:
                raise MenuLabelError(f"label key '{key}' is defined twice")


def _without_direction(texts: dict[str, str]) -> dict[str, str]:
    return {key: text for key, text in texts.items() if key != "dir"}


def _language(catalogue: dict[str, dict[str, str]], code: str) -> dict[str, str]:
    english = catalogue["en"]
    if code not in catalogue:
        return _without_direction(english)
    return _without_direction(catalogue[code])


def source_keyed(catalogue: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """
    Args:
        catalogue: language code mapped to ``{key: text}``, English included.

    Returns:
        Every language but English mapped to ``{English text: its text}``, the
        shape port-ui translates its navigation names with.
    """
    english = catalogue["en"]
    return {
        code: {english[key]: text for key, text in texts.items() if key != "dir"}
        for code, texts in catalogue.items()
        if code != "en"
    }


def application_entries(nodes: list[dict]) -> list[dict]:
    """
    Args:
        nodes: the ``menu`` list of the ``docker_cards_grouped`` lookup, folders
            holding cards as port-ui navigation entries.

    Returns:
        The same tree as menu entries: ``name`` and ``title`` keep the literal
        folder or card text, ``icon`` becomes the class string.
    """
    entries = []
    for node in nodes:
        entry: dict[str, Any] = {
            "id": node.get("url") or node["name"],
            "name": node["name"],
            "title": node["description"],
            "icon": node["icon"]["class"],
        }
        entry.update({key: node[key] for key in ("url", "iframe") if key in node})
        children = application_entries(node.get("children") or [])
        if children:
            entry["children"] = children
        entries.append(entry)
    return entries


def bar_entries(entries: list[dict]) -> list[dict]:
    """
    Args:
        entries: resolved ``bar`` entries of the menu definition.

    Returns:
        The entries reduced to the keys the bar script reads.
    """
    reduced = []
    for entry in entries:
        item = {key: entry[key] for key in BAR_KEYS if key in entry}
        if entry.get("children"):
            item["children"] = bar_entries(entry["children"])
        reduced.append(item)
    return reduced


def logo_in_network(logo: str, network: str) -> str:
    """
    Args:
        logo: URL of the instance logo.
        network: name of the network the page is served on.

    Returns:
        The logo, or ``""`` when its host belongs to another network.
    """
    host = urlsplit(logo).hostname
    return logo if not host or is_network(host, network) else ""


def bar_document(
    entries: list[dict],
    catalogue: dict[str, dict[str, str]],
    logo: str,
    home: str,
    network: str,
) -> dict:
    """
    Args:
        entries: resolved ``bar`` entries of the menu definition.
        catalogue: language code mapped to ``{label key: text}``, as the
            ``i18n_catalogue`` lookup returns it.
        logo: URL of the instance logo.
        home: URL the logo links to; empty for no link.
        network: name of the network the file is written for.

    Returns:
        The menu file of the instance: the logo, the labels of every language
        and the entries.
    """
    return {
        "logo": logo_in_network(logo, network),
        "home": home,
        "labels": catalogue,
        "entries": bar_entries(entries),
    }


def _english(english: dict[str, str], key: str, where: str) -> str:
    if key not in english:
        raise MenuLabelError(f"{where}: label key '{key}' is not in the catalogue")
    return english[key]


def port_ui_entries(entries: list[dict], english: dict[str, str]) -> list[dict]:
    """
    Args:
        entries: resolved ``dashboard`` entries of the menu definition.
        english: label key mapped to its English text.

    Returns:
        The entries as port-ui navigation items: ``name``, ``description``,
        ``icon.class``, the link keys and the nested ``children``.

    Raises:
        MenuLabelError: an entry names a label key the catalogue lacks.
    """
    items = []
    for entry in entries:
        where = f"menu entry '{entry['id']}'"
        name = (
            _english(english, entry["label"], where)
            if "label" in entry
            else entry["name"]
        )
        description = (
            _english(english, entry["description"], where)
            if "description" in entry
            else entry.get("title", "")
        )
        item: dict[str, Any] = {
            "name": name,
            "description": description,
            "icon": {"class": entry["icon"]},
        }
        item.update({key: entry[key] for key in PORT_UI_KEYS if key in entry})
        if entry.get("children"):
            item["children"] = port_ui_entries(entry["children"], english)
        items.append(item)
    return items
