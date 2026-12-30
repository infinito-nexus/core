# covers: utils/**
from __future__ import annotations

import copy
import unittest
from typing import Any

from utils.roles.applications.services.crawlers import (
    PROXY_APPLICATION_ID,
    SHARED_APPLICATION_ID,
    get_crawlers_config,
    is_check_enabled,
)

APP = "web-app-x"
BLOCK = {
    "limit": {
        "enabled": True,
        "pages": {"rate": 2, "burst": 30},
        "machines": {"rate": 10, "burst": 200},
        "sign_in": {"rate": 20, "burst": 100},
    },
    "check": {"enabled": False},
    "session": {
        "cookies": ["session"],
        "remember": [],
        "sign_in": {"path": "/login", "argument": "back"},
        "questions": {
            "cookie": {"path": "/me", "signed_in": [200]},
            "authorization": {"path": "/api/me", "signed_in": [200, 404]},
        },
        "challenge": {"realm": "App", "paths": ["^/git/"]},
    },
    "ways": {
        "open": ["^/assets/"],
        "sign_in": ["^/login$"],
        "machines": ["^/api/"],
        "queries": [],
    },
}

SHARED = {
    "memory": {"size": "1m"},
    "share_percent": 50,
    "questions": {
        "timeout": "2s",
        "cookie": {"rate": 50, "burst": 100},
        "authorization": {"rate": 20, "burst": 50},
    },
}
CHECK = {"page": "/check/", "limit": {"rate": 4, "burst": 10}}


def _with(path: str, value: Any) -> dict[str, Any]:
    """
    Args:
        path: a dotted key path below ``BLOCK``.
        value: what to put there; ``None`` removes the key.

    Returns:
        A copy of ``BLOCK`` with that one difference.
    """
    block = copy.deepcopy(BLOCK)
    *parents, key = path.split(".")
    target = block
    for parent in parents:
        target = target[parent]
    if value is None:
        del target[key]
    else:
        target[key] = value
    return block


def _config(block: dict[str, Any] | None) -> dict[str, Any]:
    services = {} if block is None else {"x": {"crawlers": block}}
    return get_crawlers_config(
        {
            APP: {"services": services},
            SHARED_APPLICATION_ID: {
                "services": {
                    "crawlers": {
                        "addresses": {"visitor": "/v", "busy": "/b"},
                        **SHARED,
                    }
                }
            },
            PROXY_APPLICATION_ID: {
                "services": {"anubis": {"check": copy.deepcopy(CHECK)}}
            },
        },
        APP,
    )


class TestGetCrawlersConfig(unittest.TestCase):
    def test_an_application_without_the_block_stays_open(self) -> None:
        self.assertEqual(_config(None), {"app": APP, "active": False})

    def test_an_application_that_switches_both_parts_off_stays_open(self) -> None:
        self.assertEqual(
            _config(_with("limit.enabled", False)), {"app": APP, "active": False}
        )

    def test_each_part_protects_without_the_other(self) -> None:
        for limit, check in ((True, False), (False, True), (True, True)):
            with self.subTest(limit=limit, check=check):
                block = _with("limit.enabled", limit)
                block["check"]["enabled"] = check
                config = _config(block)
                self.assertEqual(
                    (
                        config["active"],
                        config["limit"]["enabled"],
                        config["check"]["enabled"],
                    ),
                    (True, limit, check),
                )

    def test_rendered_texts_count_as_flags_and_numbers(self) -> None:
        block = _with("limit.enabled", "True")
        block["check"]["enabled"] = "False"
        block["limit"]["pages"] = {"rate": "0.5", "burst": "3"}
        config = _config(block)
        self.assertIs(config["limit"]["enabled"], True)
        self.assertIs(config["check"]["enabled"], False)
        self.assertEqual(
            config["limit"]["pages"],
            {"rate": 0.5, "burst": 3, "each": {"rate": 0.25, "burst": 1.5}},
        )

    def test_every_limit_and_budget_names_the_part_of_one_address(self) -> None:
        config = _config(BLOCK)
        limits = {
            **{
                way: config["limit"][way] for way in config["limit"] if way != "enabled"
            },
            **{kind: config["questions"][kind] for kind in ("cookie", "authorization")},
        }
        self.assertEqual(
            {name: tuple(limit["each"].values()) for name, limit in limits.items()},
            {
                "pages": (1, 15),
                "machines": (5, 100),
                "sign_in": (10, 50),
                "check": (2, 5),
                "cookie": (25, 50),
                "authorization": (10, 25),
            },
        )

    def test_a_block_with_a_gap_or_a_slip_is_refused(self) -> None:
        for path, value in (
            ("limit", None),
            ("limit.machines", None),
            ("limit.machine", {"rate": 1, "burst": 1}),
            ("limit.enabled", ""),
            ("limit.enabled", "maybe"),
            ("limit.pages.rate", 0),
            ("limit.pages.burst", -1),
            ("check.enabled", None),
            ("session.cookies", []),
            ("session.cookies", "session"),
            ("session.sign_in.path", "https://evil.example/login"),
            ("session.sign_in.path", "/login?next=1"),
            ("session.questions.authorization", None),
            ("session.questions.cookie.path", "/me /other"),
            ("session.questions.cookie.signed_in", []),
            ("session.questions.cookie.signed_in", [200, 502]),
            ("session.challenge", None),
            ("session.challenge.realm", 'App", Bearer realm="x'),
            ("session.challenge.paths", "^/git/"),
            ("ways.queries", None),
            ("ways.queries", ["go-get=1"]),
            ("ways.queries", [{"query": "go-get=1"}]),
            ("ways.queries", [{"query": "go-get=1", "path": "alice"}]),
            ("ways.open", "^/assets/"),
            ("ways.open", ["assets/"]),
            ("ways.open", ["^/(assets"]),
        ):
            with self.subTest(path=path, value=value):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    _config(_with(path, value))
                self.assertIn(f"{APP}: services.x.crawlers", str(caught.exception))

    def test_a_sign_in_nobody_reaches_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "'/login'"):
            _config(_with("ways.sign_in", ["^/user/"]))


class TestIsCheckEnabled(unittest.TestCase):
    def test_only_a_declared_switch_turns_the_check_on(self) -> None:
        for block, expected in (
            ({}, False),
            (None, False),
            ({"check": {}}, False),
            ({"check": {"enabled": "False"}}, False),
            ({"check": {"enabled": True}}, True),
            ({"check": {"enabled": "true"}}, True),
        ):
            with self.subTest(block=block):
                self.assertIs(is_check_enabled(block), expected)


if __name__ == "__main__":
    unittest.main()
