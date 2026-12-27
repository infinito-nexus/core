from __future__ import annotations

from ansible.errors import AnsibleFilterError

from utils.menu.document import (
    MenuLabelError,
    bar_document,
    port_ui_entries,
    source_keyed,
)


def menu_source_keyed(catalogue):
    """
    Args:
        catalogue: ``lookup('menu_catalogue')``.

    Returns:
        Every language but English mapped to ``{English text: its text}``.
    """
    return source_keyed(dict(catalogue))


def menu_bar_document(entries, catalogue, logo, home, network):
    """
    Args:
        entries: ``lookup('menu_entries', 'bar', ...)``.
        catalogue: ``lookup('menu_catalogue')``.
        logo: URL of the instance logo.
        home: URL the logo links to.
        network: name of the network the file is written for.

    Returns:
        The menu file of the instance as a mapping.
    """
    return bar_document(
        list(entries), dict(catalogue), str(logo), str(home), str(network)
    )


def menu_port_ui(entries, english):
    """
    Args:
        entries: ``lookup('menu_entries', 'dashboard', ...)``, one area of it.
        english: the English labels of ``lookup('menu_catalogue')``.

    Returns:
        The entries as port-ui navigation items.
    """
    try:
        return port_ui_entries(list(entries), dict(english))
    except MenuLabelError as exc:
        raise AnsibleFilterError(str(exc)) from exc


class FilterModule:
    def filters(self):
        return {
            "menu_bar_document": menu_bar_document,
            "menu_port_ui": menu_port_ui,
            "menu_source_keyed": menu_source_keyed,
        }
