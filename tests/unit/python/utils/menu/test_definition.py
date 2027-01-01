# covers: utils/cache/base.py utils/menu/definition.py
from __future__ import annotations

import unittest

from utils.cache.base import _deep_merge
from utils.menu.definition import MenuDefinitionError, MenuScope, resolve

URLS = {
    "web-app-dashboard": "https://dash.example/",
    "web-app-docs": "https://docs.example/",
}

ENTRIES = {
    "home": {
        "order": 10,
        "surfaces": ["bar"],
        "label": "home",
        "icon": "fa-solid fa-house",
        "application": "web-app-dashboard",
    },
    "applications": {
        "order": 20,
        "surfaces": ["bar", "dashboard"],
        "area": "header",
        "label": "applications",
        "icon": "fa fa-th-large",
        "source": "applications",
    },
    "documentation": {
        "order": 40,
        "surfaces": ["bar", "dashboard"],
        "area": "footer",
        "label": "documentation",
        "icon": "fas fa-book",
        "application": "web-app-docs",
    },
    "account": {
        "order": 30,
        "surfaces": ["bar", "dashboard"],
        "area": "header",
        "label": "account",
        "icon": "fa-solid fa-user",
        "requires": ["web-app-keycloak"],
        "children": {
            "profile": {
                "order": 10,
                "label": "profile",
                "icon": "fa-solid fa-id-card",
                "url": "https://auth.example/profile",
            },
            "everywhere": {
                "order": 20,
                "surfaces": ["dashboard"],
                "label": "sign_out_everywhere",
                "icon": "fa-solid fa-users-slash",
                "application": "web-app-dashboard",
                "path": "?logout=everywhere",
            },
        },
    },
    "legal": {
        "order": 100,
        "surfaces": ["bar", "dashboard"],
        "area": "footer",
        "label": "legal_group",
        "icon": "fa-solid fa-scale-balanced",
        "children": {
            "imprint": {
                "order": 10,
                "label": "legal_imprint",
                "icon": "fa-solid fa-scale-balanced",
                "url": "https://html.example/imprint.html",
            },
            "ai": {
                "order": 40,
                "label": "legal_ai",
                "icon": "fa-solid fa-robot",
                "url": "",
            },
        },
    },
}
APPS = [{"id": "chess", "name": "Chess", "icon": "fa-chess", "url": "https://chess"}]


def _resolve(entries, surface, deployed, in_network=str, fits_frame=lambda *_: True):
    """
    Args:
        entries: the definition.
        surface: ``bar`` or ``dashboard``.
        deployed: the deployed application ids.
        in_network: moves a URL into the network of the page.
        fits_frame: whether the page may show an application's URL.

    Returns:
        The resolved entries.
    """
    return resolve(
        entries,
        MenuScope(
            surface=surface,
            deployed=frozenset(deployed),
            url_of=URLS.__getitem__,
            in_network=in_network,
            fits_frame=fits_frame,
            sources={"applications": APPS},
        ),
        "services.menu.entries",
    )


def _ids(entries):
    return [
        (entry["id"], _ids(entry["children"])) if "children" in entry else entry["id"]
        for entry in entries
    ]


def _groups(entries):
    return [
        (entry["id"], entry["children"]) for entry in entries if "children" in entry
    ]


ALL = ["web-app-dashboard", "web-app-docs", "web-app-keycloak"]


class TestResolve(unittest.TestCase):
    def test_the_bar_gets_its_entries_in_order_with_resolved_urls(self) -> None:
        entries = _resolve(ENTRIES, "bar", ALL)

        self.assertEqual(
            _ids(entries),
            [
                "home",
                ("applications", ["chess"]),
                ("account", ["profile"]),
                "documentation",
                ("legal", ["imprint"]),
            ],
        )
        self.assertEqual(entries[0]["url"], "https://dash.example/")
        self.assertNotIn("area", entries[0])

    def test_the_dashboard_gets_its_own_entries_and_their_area(self) -> None:
        entries = _resolve(ENTRIES, "dashboard", ALL)

        self.assertEqual(
            _ids(entries),
            [
                ("applications", ["chess"]),
                ("account", ["profile", "everywhere"]),
                "documentation",
                ("legal", ["imprint"]),
            ],
        )
        self.assertEqual(
            [entry["area"] for entry in entries],
            ["header", "header", "footer", "footer"],
        )
        self.assertEqual(
            entries[1]["children"][1]["url"], "https://dash.example/?logout=everywhere"
        )

    def test_an_entry_of_an_undeployed_role_is_left_out(self) -> None:
        entries = _resolve(ENTRIES, "bar", ["web-app-dashboard"])

        self.assertEqual(
            _ids(entries), ["home", ("applications", ["chess"]), ("legal", ["imprint"])]
        )

    def test_a_group_without_children_or_url_is_left_out(self) -> None:
        entries = resolve(
            ENTRIES,
            MenuScope(
                surface="bar",
                deployed=frozenset(),
                url_of=URLS.__getitem__,
                in_network=str,
                fits_frame=lambda *_: True,
                sources={"applications": []},
            ),
            "services.menu.entries",
        )

        self.assertEqual(_ids(entries), [("legal", ["imprint"])])

    def test_an_inventory_extends_replaces_and_switches_off_entries(self) -> None:
        override = {
            "wiki": {
                "order": 45,
                "surfaces": ["bar"],
                "label": "wiki",
                "icon": "fa-solid fa-book-open",
                "url": "https://wiki.example/",
            },
            "documentation": {"url": "https://handbook.example/"},
            "home": {"enabled": False},
        }
        entries = _resolve(_deep_merge(ENTRIES, override), "bar", ALL)

        self.assertEqual(
            [entry["id"] for entry in entries],
            ["applications", "account", "documentation", "wiki", "legal"],
        )
        self.assertEqual(entries[2]["url"], "https://handbook.example/")

    def test_an_entry_stays_away_from_a_surface_that_signs_nobody_in(self) -> None:
        for off in (False, "False"):
            entries = _deep_merge(ENTRIES, {"account": {"sign_in": {"dashboard": off}}})
            found = {
                surface: "account" in dict(_groups(_resolve(entries, surface, ALL)))
                for surface in ("bar", "dashboard")
            }
            with self.subTest(off=off):
                self.assertEqual(found, {"bar": True, "dashboard": False})

    def test_a_missing_required_key_is_named(self) -> None:
        complete = {
            "order": 1,
            "surfaces": ["bar", "dashboard"],
            "area": "footer",
            "label": "x",
            "icon": "i",
            "url": "u",
        }
        for key in ("order", "surfaces", "area", "label", "icon"):
            spec = {name: value for name, value in complete.items() if name != key}
            with (
                self.subTest(key=key),
                self.assertRaises(MenuDefinitionError) as caught,
            ):
                _resolve({"broken": spec}, "dashboard", ALL)
            self.assertIn(f"'{key}'", str(caught.exception))
            self.assertIn("broken", str(caught.exception))

    def test_an_entry_opens_in_the_frame_only_where_the_page_may_show_it(self) -> None:
        def _frames(iframe, fits):
            spec = {**ENTRIES["legal"]["children"]["imprint"], "frame": "web-svc-html"}
            entries = {
                "imprint": {**spec, "surfaces": ["dashboard"], "area": "footer"}
                | iframe
            }
            asked = []

            def _fits(application_id, url):
                asked.append((application_id, url))
                return fits

            entry = _resolve(
                entries,
                "dashboard",
                ALL,
                in_network=lambda url: url.replace("https://", "http://onion."),
                fits_frame=_fits,
            )[0]
            return entry["url"], entry["iframe"], asked

        moved = "http://onion.html.example/imprint.html"
        asked = [("web-svc-html", moved)]
        self.assertEqual(_frames({}, True), (moved, True, asked))
        self.assertEqual(_frames({}, False), (moved, False, asked))
        self.assertEqual(_frames({"iframe": "False"}, True), (moved, False, []))

    def test_an_unknown_source_or_surface_is_refused(self) -> None:
        bad = {
            "source": {
                "order": 1,
                "surfaces": ["bar"],
                "label": "x",
                "icon": "i",
                "source": "nope",
            },
            "surface": {
                "order": 1,
                "surfaces": ["tv"],
                "label": "x",
                "icon": "i",
                "url": "u",
            },
        }
        for name, spec in bad.items():
            with self.subTest(name=name), self.assertRaises(MenuDefinitionError):
                _resolve({"broken": spec}, "bar", ALL)


if __name__ == "__main__":
    unittest.main()
