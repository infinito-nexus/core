# covers: roles/svc-net-matterbridge/** utils/**
from __future__ import annotations

import html
import re
import socket
import tomllib
import unittest
from urllib.parse import urlsplit

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT, read_text
from utils.templating.ansible import _trust_as_template

TEMPLATE = PROJECT_ROOT / "roles/svc-net-matterbridge/templates/matterbridge.toml.j2"
PAIRS = [
    {"mattermost": "town-square", "matrix": "lobby"},
    {"mattermost": "dev", "matrix": "workshop"},
]


def configuration(channels: list[dict], scheme: str) -> dict:
    """Return the configuration the bridge reads.

    Args:
        channels: the channel pairs.
        scheme: the scheme both chats are served with.
    """
    variables = {
        "MATTERBRIDGE_CHANNELS": channels,
        "MATTERBRIDGE_MATTERMOST_TEAM": "main",
        "MATTERBRIDGE_MATTERMOST_TOKEN": 'mattermost"token',
        "MATTERBRIDGE_MATTERMOST_URL": f"{scheme}://chat.example.org",
        "MATTERBRIDGE_MATRIX_DEVICE": "device",
        "MATTERBRIDGE_MATRIX_SERVER_NAME": "example.org",
        "MATTERBRIDGE_MATRIX_TOKEN": "matrix\\token",
        "MATTERBRIDGE_MATRIX_URL": f"{scheme}://matrix.example.org",
        "MATTERBRIDGE_PORT": 4242,
        "MATTERBRIDGE_MATRIX_ID": "@bridge:example.org",
    }
    rendered = Templar(loader=DataLoader(), variables=variables).template(
        _trust_as_template(read_text(str(TEMPLATE))), escape_backslashes=False
    )
    return tomllib.loads(rendered)


def connected(settings: dict) -> list[set[tuple[str, str]]]:
    """Return per gateway the accounts and channels it connects."""
    return [
        {(end["account"], end["channel"]) for end in gateway["inout"]}
        for gateway in settings["gateway"]
    ]


class TestConfiguration(unittest.TestCase):
    def test_every_pair_gets_a_gateway_of_its_own(self) -> None:
        gateways = connected(configuration(PAIRS, "https"))

        for pair in PAIRS:
            self.assertIn(
                {
                    ("mattermost.platform", pair["mattermost"]),
                    ("matrix.platform", f"#{pair['matrix']}:example.org"),
                },
                gateways,
            )
        self.assertEqual(len(gateways), len(PAIRS) + 1)

    def test_an_empty_list_knows_no_chat_but_still_starts(self) -> None:
        settings = configuration([], "https")

        self.assertNotIn("mattermost", settings)
        self.assertNotIn("matrix", settings)
        self.assertTrue(
            settings["gateway"], "the bridge refuses to start without a gateway"
        )

    def test_no_channel_takes_the_name_of_the_health_gateway(self) -> None:
        own = configuration([], "https")["gateway"][0]["name"]

        for name in ("health", "api", own.replace(".", "-")):
            with self.subTest(name):
                pair = {"mattermost": name, "matrix": "lobby"}
                gateways = configuration([pair], "https")["gateway"]
                self.assertEqual(len({gateway["name"] for gateway in gateways}), 2)

    def test_the_way_to_a_file_in_a_matrix_room_leads_nowhere(self) -> None:
        settings = configuration(PAIRS, "https")
        proxy = urlsplit(settings["matrix"]["platform"]["http_proxy"])

        with self.assertRaises(ConnectionRefusedError):
            socket.create_connection((proxy.hostname, proxy.port), timeout=5)

    def test_mattermost_is_called_with_the_scheme_it_is_served_with(self) -> None:
        for scheme, plain in (("https", False), ("http", True)):
            with self.subTest(scheme):
                mattermost = configuration(PAIRS, scheme)["mattermost"]["platform"]
                self.assertEqual(mattermost["Server"], "chat.example.org")
                self.assertIs(mattermost["NoTLS"], plain)

    def test_a_token_with_special_characters_survives(self) -> None:
        settings = configuration(PAIRS, "https")

        self.assertEqual(
            settings["mattermost"]["platform"]["Token"], 'mattermost"token'
        )
        self.assertEqual(settings["matrix"]["platform"]["Token"], "matrix\\token")

    def test_a_matrix_message_calls_nobody_but_single_people(self) -> None:
        rules = configuration(PAIRS, "https")["matrix"]["platform"]["ReplaceMessages"]

        def replaced(text: str) -> str:
            for pattern, replacement in rules:
                text = re.sub(pattern, re.sub(r"\$(\d)", r"\\\1", replacement), text)
            return text

        plain = ("@all", "@channel", "@here", "@HERE", "**@all**", "@all_@here")
        for call in (*plain, "@al&#108;", "@her&#101;", "@&#x61;ll", "@al&#108;_"):
            with self.subTest(call):
                shown = html.unescape(replaced(call))
                self.assertIsNone(re.search(r"(?i)@(all|channel|here)", shown))
        for text in ("@allison", "@alice", "@alice & bob;", "all of us", "here"):
            with self.subTest(text):
                self.assertEqual(replaced(text), text)

    def test_a_matrix_name_that_could_leave_its_quotes_is_left_out(self) -> None:
        platforms = configuration(PAIRS, "https")
        matrix = platforms["matrix"]["platform"]
        quote = platforms["mattermost"]["platform"]["RemoteNickFormat"][0]

        def left_out(account: str, shown: str) -> bool:
            name = account if matrix["UseUserName"] else shown
            return any(re.search(one, name) for one in matrix["IgnoreNicks"].split())

        self.assertTrue(left_out(f"x{quote}@all{quote}", "Alice"))
        self.assertFalse(left_out("alice", f"Alice {quote}"))


if __name__ == "__main__":
    unittest.main()
