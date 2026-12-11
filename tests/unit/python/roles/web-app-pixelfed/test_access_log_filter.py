"""The Caddy access log filter drops Pixelfed's secret-bearing URI parts and keeps the rest.

Caddy's ``multi_regexp`` filter runs its operations in order on ``request>uri``.
The checks read the operations from the shipped snippet and apply them the same
way, so a pattern that stops matching a token route fails here instead of
leaking a reset link into the logs.
"""

from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

SNIPPET = PROJECT_ROOT / "roles/web-app-pixelfed/files/caddy/access-log.caddyfile"
OPERATION = re.compile(r'^\s*regexp "((?:[^"\\]|\\.)*)" "((?:[^"\\]|\\.)*)"\s*$')


def _operations() -> list[tuple[re.Pattern[str], str]]:
    text = read_text(str(SNIPPET))
    return [
        (re.compile(match.group(1)), re.sub(r"\$\{(\d+)\}", r"\\g<\1>", match.group(2)))
        for match in map(OPERATION.match, text.splitlines())
        if match
    ]


def _filtered(uri: str) -> str:
    for pattern, replacement in _operations():
        uri = pattern.sub(replacement, uri)
    return uri


class TestAccessLogFilter(unittest.TestCase):
    def test_secret_query_parameters_are_deleted(self):
        cases = {
            "/api/v1/timelines/home?access_token=SECRET": "/api/v1/timelines/home?",
            "/api/v1/timelines/home?limit=5&access_token=SECRET&max_id=9": "/api/v1/timelines/home?limit=5&max_id=9",
            "/auth/oidc/callback?code=SECRET&state=s1": "/auth/oidc/callback?state=s1",
            "/.well-known/mercure?authorization=SECRET": "/.well-known/mercure?",
            "/signed?signature=SECRET&expires=1": "/signed?expires=1",
        }
        for uri, expected in cases.items():
            with self.subTest(uri=uri):
                self.assertEqual(_filtered(uri), expected)

    def test_token_path_segments_are_replaced(self):
        cases = {
            "/password/reset/SECRET": "/password/reset/REDACTED",
            "/password/reset/SECRET?email=a%40b.example": "/password/reset/REDACTED?email=a%40b.example",
            "/i/confirm-email/SECRET/SECRET": "/i/confirm-email/REDACTED",
            "/auth/pci/7/SECRET": "/auth/pci/7/REDACTED",
            "/auth/invite/a/SECRET": "/auth/invite/a/REDACTED",
        }
        for uri, expected in cases.items():
            with self.subTest(uri=uri):
                self.assertEqual(_filtered(uri), expected)

    def test_other_requests_keep_their_uri(self):
        for uri in (
            "/login",
            "/password/reset",
            "/oauth/authorize?client_id=1&code_challenge=c",
            "/INFINITO_WAZUH_CANARY-pixelfed-deploy-20261211T080000",
        ):
            with self.subTest(uri=uri):
                self.assertEqual(_filtered(uri), uri)

    def test_the_referer_header_is_deleted(self):
        self.assertIn("request>headers>Referer delete", read_text(str(SNIPPET)))


if __name__ == "__main__":
    unittest.main()
