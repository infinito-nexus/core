# covers: utils/menu/definition.py utils/menu/document.py
from __future__ import annotations

import json
import unittest

from utils.menu.definition import MenuScope, resolve
from utils.menu.document import (
    MenuLabelError,
    application_entries,
    bar_document,
    merge_catalogues,
    port_ui_entries,
    source_keyed,
)

MENU = {
    "en": {"home": "Home", "account": "Account", "dir": "ltr"},
    "de": {"home": "Startseite", "account": "Konto", "dir": "ltr"},
    "ar": {"home": "Home-ar", "account": "Account-ar", "dir": "rtl"},
}
LEGAL = {
    "en": {"legal_group": "Legal", "legal_privacy": "Privacy", "dir": "ltr"},
    "de": {"legal_group": "Rechtliches", "legal_privacy": "Datenschutz", "dir": "ltr"},
}
DEFINITION = {
    "home": {
        "order": 10,
        "surfaces": ["bar"],
        "label": "home",
        "icon": "fa-solid fa-house",
        "application": "web-app-dashboard",
        "iframe": True,
    },
    "legal": {
        "order": 100,
        "surfaces": ["bar", "dashboard"],
        "area": "footer",
        "label": "legal_group",
        "icon": "fa-solid fa-scale-balanced",
        "children": {
            "privacy": {
                "order": 20,
                "label": "legal_privacy",
                "icon": "fa-solid fa-user-shield",
                "url": "https://html.example/privacy.html",
                "anchor": "site",
                "iframe": True,
            },
        },
    },
}
GROUPED = [
    {
        "name": "Games",
        "description": "Play",
        "icon": {"class": "fa-solid fa-dice"},
        "children": [
            {
                "name": "Chess",
                "description": "Chess text",
                "icon": {"class": "fa-solid fa-chess"},
                "url": "https://chess.example",
                "iframe": True,
            }
        ],
    }
]


def _entries(surface):
    return resolve(
        DEFINITION,
        MenuScope(
            surface=surface,
            deployed=frozenset({"web-app-dashboard"}),
            url_of=lambda _: "https://dash.example/",
            in_network=str,
            fits_frame=lambda *_: True,
            sources={},
        ),
        "services.menu.entries",
    )


class TestMergeCatalogues(unittest.TestCase):
    def test_every_language_holds_both_label_sets(self) -> None:
        merged = merge_catalogues(MENU, LEGAL)

        self.assertEqual(merged["de"]["home"], "Startseite")
        self.assertEqual(merged["de"]["legal_privacy"], "Datenschutz")
        self.assertEqual(merged["ar"]["legal_group"], "Legal")
        self.assertEqual(merged["ar"]["dir"], "rtl")

    def test_a_key_in_both_catalogues_is_refused(self) -> None:
        clash = {"en": {"home": "Start", "dir": "ltr"}}
        with self.assertRaises(MenuLabelError):
            merge_catalogues(MENU, clash)


class TestSourceKeyed(unittest.TestCase):
    def test_port_ui_gets_the_legal_labels_keyed_by_their_english_text(self) -> None:
        keyed = source_keyed(merge_catalogues(MENU, LEGAL))

        self.assertNotIn("en", keyed)
        self.assertEqual(keyed["de"]["Legal"], "Rechtliches")
        self.assertEqual(keyed["de"]["Home"], "Startseite")
        self.assertNotIn("ltr", keyed["de"].values())


class TestMenuFile(unittest.TestCase):
    def test_the_definition_renders_to_the_menu_file(self) -> None:
        document = bar_document(
            _entries("bar"),
            merge_catalogues(MENU, LEGAL),
            "https://asset.example/logo.png",
            "https://dash.example",
            "clearnet",
        )

        self.assertEqual(
            json.loads(json.dumps(document))["entries"],
            [
                {
                    "id": "home",
                    "label": "home",
                    "icon": "fa-solid fa-house",
                    "url": "https://dash.example/",
                },
                {
                    "id": "legal",
                    "label": "legal_group",
                    "icon": "fa-solid fa-scale-balanced",
                    "children": [
                        {
                            "id": "privacy",
                            "label": "legal_privacy",
                            "icon": "fa-solid fa-user-shield",
                            "url": "https://html.example/privacy.html",
                            "anchor": "site",
                        }
                    ],
                },
            ],
        )
        self.assertEqual(document["labels"]["de"]["legal_group"], "Rechtliches")
        self.assertEqual(document["logo"], "https://asset.example/logo.png")

    def test_an_entry_without_an_address_keeps_its_identifier(self) -> None:
        contact = {"id": "matrix", "name": "Matrix", "identifier": "@c:example.org"}
        document = bar_document([contact], MENU, "", "", "clearnet")

        self.assertEqual(document["entries"], [contact])

    def test_the_logo_never_leaves_the_network_of_the_page(self) -> None:
        clearnet = "https://asset.example/logo.png"
        onion = "http://asset.node.onion/logo.png"
        relative = "/img/logo.png"
        for logo, network, shown in (
            (clearnet, "clearnet", clearnet),
            (clearnet, "tor", ""),
            (onion, "tor", onion),
            (onion, "clearnet", ""),
            (relative, "tor", relative),
        ):
            with self.subTest(logo=logo, network=network):
                document = bar_document([], MENU, logo, "", network)
                self.assertEqual(document["logo"], shown)


class TestPortUi(unittest.TestCase):
    def test_the_dashboard_gets_english_names_and_its_link_keys(self) -> None:
        items = port_ui_entries(
            _entries("dashboard"), merge_catalogues(MENU, LEGAL)["en"]
        )

        self.assertEqual(
            items,
            [
                {
                    "name": "Legal",
                    "description": "",
                    "icon": {"class": "fa-solid fa-scale-balanced"},
                    "children": [
                        {
                            "name": "Privacy",
                            "description": "",
                            "icon": {"class": "fa-solid fa-user-shield"},
                            "url": "https://html.example/privacy.html",
                            "iframe": True,
                        }
                    ],
                }
            ],
        )

    def test_a_label_missing_from_the_catalogue_is_named(self) -> None:
        with self.assertRaises(MenuLabelError) as caught:
            port_ui_entries(_entries("dashboard"), {"legal_group": "Legal"})
        self.assertIn("legal_privacy", str(caught.exception))


class TestApplicationEntries(unittest.TestCase):
    def test_folders_and_cards_become_menu_entries(self) -> None:
        self.assertEqual(
            application_entries(GROUPED),
            [
                {
                    "id": "Games",
                    "name": "Games",
                    "title": "Play",
                    "icon": "fa-solid fa-dice",
                    "children": [
                        {
                            "id": "https://chess.example",
                            "name": "Chess",
                            "title": "Chess text",
                            "icon": "fa-solid fa-chess",
                            "url": "https://chess.example",
                            "iframe": True,
                        }
                    ],
                }
            ],
        )


if __name__ == "__main__":
    unittest.main()
