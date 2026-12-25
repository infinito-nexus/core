# covers: roles/web-app-dashboard/** roles/web-app-dashboard/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import unittest

from plugins.filter.csp_filters import FilterModule
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_CSP, ROLE_FILE_META_VARIANTS

APPLICATION_ID = "web-app-dashboard"
ROLE = PROJECT_ROOT / "roles" / APPLICATION_ID
IMAGE_PROVIDERS = {
    "design": "web-svc-cdn",
    "matomo": "web-app-matomo",
    "simpleicons": "web-svc-simpleicons",
    "tor": "web-svc-mirror",
}
DOMAINS = {
    app: [f"{app}.example.org"]
    for app in (
        APPLICATION_ID,
        "web-app-keycloak",
        "web-svc-logout",
        *IMAGE_PROVIDERS.values(),
    )
}


def _variants() -> list[dict]:
    return load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_VARIANTS)))


def _directives(services: dict) -> dict[str, list[str]]:
    header = FilterModule().build_csp_header(
        {
            APPLICATION_ID: {
                "csp": load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_CSP))),
                "services": services,
            }
        },
        APPLICATION_ID,
        DOMAINS,
        "https",
    )
    parts = [part.split() for part in header.split(";") if part.strip()]
    return {part[0]: part[1:] for part in parts}


class TestDashboardCsp(unittest.TestCase):
    def test_no_script_rule_admits_inline_code_in_any_variant(self) -> None:
        for index, variant in enumerate(_variants()):
            directives = _directives(variant["services"])
            for directive in ("script-src", "script-src-elem", "script-src-attr"):
                with self.subTest(variant=index, directive=directive):
                    self.assertNotIn(
                        "'unsafe-inline'",
                        directives[directive],
                        "inline scripts of the start page run by hash and its "
                        "handlers are listeners in files/javascript/handlers.js",
                    )

    def test_images_load_only_from_the_enabled_providers(self) -> None:
        for index, variant in enumerate(_variants()):
            services = variant["services"]
            tokens = _directives(services)["img-src"]
            with self.subTest(variant=index):
                for wide in ("*", "blob:", "http:", "https:"):
                    self.assertNotIn(wide, tokens)
                self.assertIn("'self'", tokens)
                for service, provider in IMAGE_PROVIDERS.items():
                    origin = f"https://{provider}.example.org"
                    check = (
                        self.assertIn
                        if services[service]["enabled"]
                        else self.assertNotIn
                    )
                    check(origin, tokens)


if __name__ == "__main__":
    unittest.main()
