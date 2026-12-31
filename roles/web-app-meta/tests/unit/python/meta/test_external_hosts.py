# covers: roles/web-app-meta/meta/csp.yml roles/web-app-meta/meta/legal.yml roles/web-app-meta/meta/variants.yml
from __future__ import annotations

import unittest

from plugins.filter.csp_filters import FilterModule
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_CSP,
    ROLE_FILE_META_LEGAL,
    ROLE_FILE_META_VARIANTS,
)

APPLICATION_ID = "web-app-meta"
ROLE = PROJECT_ROOT / "roles" / APPLICATION_ID
GITHUB_API = "api.github.com"
ADMITS_GITHUB_API = {
    "*",
    "https:",
    "https://*.github.com",
    f"https://{GITHUB_API}",
    f"https://{GITHUB_API}/",
}
DOMAINS = {
    APPLICATION_ID: ["meta.example.org"],
    "web-svc-api": ["api.example.org"],
    "web-svc-cdn": ["cdn.example.org"],
    "web-svc-logout": ["logout.example.org"],
    "web-svc-mirror": ["mirror.example.org"],
    "web-svc-simpleicons": ["icons.example.org"],
    "web-app-dashboard": ["dashboard.example.org"],
    "web-app-keycloak": ["auth.example.org"],
    "web-app-matomo": ["matomo.example.org"],
}


def _load(relative: str):
    return load_yaml_str(read_text(str(ROLE / relative)))


def _connect_sources(services: dict) -> set[str]:
    applications = {
        APPLICATION_ID: {"csp": _load(ROLE_FILE_META_CSP), "services": services}
    }
    header = FilterModule().build_csp_header(
        applications, APPLICATION_ID, DOMAINS, "https"
    )
    for raw in header.split(";"):
        name, _, tokens = raw.strip().partition(" ")
        if name == "connect-src":
            return set(tokens.split())
    raise AssertionError(f"no connect-src in {header!r}")


class TestMetaExternalHosts(unittest.TestCase):
    def test_the_github_api_is_declared_exactly_when_the_browser_may_call_it(
        self,
    ) -> None:
        declared = GITHUB_API in {
            entry["host"] for entry in _load(ROLE_FILE_META_LEGAL)["external_hosts"]
        }
        for index, variant in enumerate(_load(ROLE_FILE_META_VARIANTS)):
            with self.subTest(variant=index):
                reachable = bool(
                    _connect_sources(variant["services"]) & ADMITS_GITHUB_API
                )
                self.assertEqual(
                    reachable,
                    declared,
                    "meta.js calls https://api.github.com from the browser while "
                    "the server holds no GitHub token; meta/legal.yml must list "
                    "the host under external_hosts exactly when the connect-src "
                    "of meta/csp.yml lets that call out",
                )


if __name__ == "__main__":
    unittest.main()
