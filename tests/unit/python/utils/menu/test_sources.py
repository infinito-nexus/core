# covers: utils/menu/sources.py
from __future__ import annotations

import unittest

from utils.menu.sources import (
    FediverseHandleError,
    contact_children,
    fediverse_url,
    followus_children,
)

CONTACT = {
    "mastodon": "@infinito@microblog.example",
    "pixelfed": "",
    "bluesky": "@infinito.bsky.example",
    "newsletter": "https://news.example/form",
    "email": "contact@example.org",
    "phone": "+0 000",
    "matrix": "@contact:example.org",
}


class TestFediverseUrl(unittest.TestCase):
    def test_a_handle_becomes_its_profile_url(self) -> None:
        cases = {
            "@alice@example.social": "https://example.social/@alice",
            "bob@example.com": "https://example.com/@bob",
            "   @carol@example.net   ": "https://example.net/@carol",
            "": "",
        }
        for handle, url in cases.items():
            with self.subTest(handle=handle):
                self.assertEqual(fediverse_url(handle, "https"), url)

    def test_the_protocol_is_the_callers(self) -> None:
        self.assertEqual(
            fediverse_url("bob@example.com", "http"), "http://example.com/@bob"
        )

    def test_a_malformed_handle_is_refused(self) -> None:
        for handle in ("no-separator", "too@many@parts.example", "@@host", "@user@"):
            with self.subTest(handle=handle), self.assertRaises(FediverseHandleError):
                fediverse_url(handle, "https")


class TestFollowus(unittest.TestCase):
    def test_every_named_account_is_listed_with_its_iframe_flag(self) -> None:
        children = followus_children(
            CONTACT,
            deployed=["web-app-listmonk"],
            protocol="https",
            fits_frame=lambda *link: (
                link == ("web-app-mastodon", "https://microblog.example/@infinito")
            ),
        )

        self.assertEqual(
            [child["id"] for child in children], ["mastodon", "bluesky", "newsletter"]
        )
        self.assertEqual(children[0]["url"], "https://microblog.example/@infinito")
        self.assertTrue(children[0]["iframe"])
        self.assertNotIn("url", children[1])
        self.assertFalse(children[2]["iframe"])

    def test_the_newsletter_needs_listmonk(self) -> None:
        children = followus_children(
            CONTACT, deployed=[], protocol="https", fits_frame=lambda *_: False
        )

        self.assertNotIn("newsletter", [child["id"] for child in children])


class TestContact(unittest.TestCase):
    def test_email_phone_and_matrix_follow_the_contact(self) -> None:
        children = contact_children(CONTACT)

        self.assertEqual(
            [(child["id"], child.get("url")) for child in children],
            [
                ("email", "mailto:contact@example.org"),
                ("phone", "tel:+0 000"),
                ("matrix", None),
            ],
        )

    def test_an_empty_contact_lists_nothing(self) -> None:
        self.assertEqual(contact_children({"email": "", "phone": None}), [])


if __name__ == "__main__":
    unittest.main()
