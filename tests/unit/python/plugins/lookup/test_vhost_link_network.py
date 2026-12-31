# covers: ansible.cfg default.env plugins/** utils/** roles/web-svc-menu/** roles/web-app-dashboard/meta/** roles/sys-front-inj-legal/** roles/web-svc-legal/**
"""The bar, the consent window and the legal redirects of an onion vhost keep the visitor in Tor."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from pathlib import Path
from typing import Any

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader, lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar, trust_as_template

from tests.unit.python.utils.legal._fixtures import applications, silent
from utils.cache.files import PROJECT_ROOT, read_text
from utils.domains.default_primary import default_domain_primary

ROOT = Path(PROJECT_ROOT)
filter_loader.add_directory(str(ROOT / "plugins" / "filter"))

PRIMARY = default_domain_primary()
NODE = "a" * 56 + ".onion"
CLEARNET = f"https://%s.{PRIMARY}"
ONION = f"http://%s.{NODE}"
SITES = {
    "web-svc-cdn": "cdn",
    "web-svc-html": "html",
    "web-app-dashboard": "dashboard",
    "web-app-gitea": "git",
    "web-app-keycloak": "auth",
}
DOMAINS = {
    **{app: [f"{sub}.{PRIMARY}", f"{sub}.{NODE}"] for app, sub in SITES.items()},
    "web-svc-menu": [f"menu.{PRIMARY}"],
}
LEGAL = {
    topic: f"{CLEARNET % 'html'}/legal/{topic}.html"
    for topic in ("imprint", "privacy", "cookies", "ai")
}
REDIRECT = {"route": "redirect", "paths": {"imprint": "/about"}}


class _Stub(LookupBase):
    def __init__(self, answer):
        super().__init__()
        self._answer = answer

    def run(self, terms, variables=None, **kwargs):
        return [self._answer(*terms)]


def _config(application_id, key, *_fallback):
    answers = {
        ("svc-net-tor", "services.tor.node"): NODE,
        ("web-app-gitea", "legal.native_entry"): REDIRECT,
    }
    return answers.get((application_id, key), False)


def _render(value: Any, application_id: str, domain: str, **extra: Any) -> Any:
    """Template ``value`` through the real network lookups of a clearnet and onion node.

    Args:
        value: a trusted template or a structure of them.
        application_id: the role in whose scope the value renders.
        domain: the vhost being rendered.
        extra: further variables of the scope.
    """
    stubs = {
        "domains": lambda: DOMAINS,
        "applications": lambda: {
            **applications(),
            "web-svc-legal": {"legal": silent(), "services": {}},
            "web-app-dashboard": {
                "legal": _load("web-app-dashboard", "meta", "legal.yml"),
                "services": {},
            },
        },
        "config": _config,
    }
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        if name in stubs:
            return _Stub(stubs[name])
        return real_get(name, *args, **kwargs)

    templar = Templar(
        loader=DataLoader(),
        variables={
            "DOMAIN_PRIMARY": PRIMARY,
            "TLS_ENABLED": True,
            "TLS_MODE": "letsencrypt",
            "playbook_dir": str(ROOT),
            "group_names": ["svc-net-tor", "web-svc-menu", "web-svc-legal", *SITES],
            "service_provider": {"legal": LEGAL},
            **extra,
            "application_id": application_id,
            "domain": domain,
        },
    )
    with mock.patch.object(lookup_loader, "get", side_effect=get):
        return templar.template(value)


def _load(*parts: str) -> Any:
    return DataLoader().load_from_file(
        str(ROOT.joinpath("roles", *parts)), trusted_as_template=True
    )


def _bar_home_url(network_domain: str) -> str:
    include = _load("web-svc-menu", "tasks", "_menu_file.yml")[0]
    resolve = _load("web-svc-menu", "tasks", include["include_tasks"])[0]
    variables = _load("web-svc-menu", "vars", "main.yml")
    owner = {"application_id": variables.pop("application_id"), **include["vars"]}
    return _render(
        resolve["set_fact"]["menu_bar_home_url"],
        owner["application_id"],
        network_domain,
        **variables,
    )


def _consent_links(domain: str) -> dict[str, str]:
    config = _load("sys-front-inj-legal", "vars", "main.yml")["INJ_LEGAL_CONFIG"]
    links = {
        key: config[key]
        for key in ("cookies_url", "imprint_url", "privacy_url", "ai_url")
    }
    return _render(links, "web-app-gitea", domain, INJ_LEGAL_AI_INTERACTION=True)


def _ai_shown(providers: dict[str, Any]) -> tuple[bool, str]:
    apps = applications()
    apps["web-app-chat"]["legal"]["ai"]["service"] = "litellm"
    apps["web-app-chat"]["services"]["litellm"] = {"enabled": False}
    entry = _load("sys-front-inj-legal", "vars", "main.yml")
    shown = {
        "notice": entry["INJ_LEGAL_AI_INTERACTION"],
        "page": trust_as_template(
            "{{ lookup('legal_page', 'ai', base='https://html.example.org/') }}"
        ),
    }
    with mock.patch.dict(globals(), {"applications": lambda: apps}):
        found = _render(
            shown,
            "web-app-chat",
            f"chat.{PRIMARY}",
            group_names=["web-svc-legal", "web-app-chat"],
            service_provider={"legal": {"providers": providers}},
            INJ_LEGAL_DECLARATION=entry["INJ_LEGAL_DECLARATION"],
        )
    return found["notice"], found["page"]


def _redirects(domain: str) -> str:
    template = ROOT / "roles/sys-front-inj-legal/templates/redirect.conf.j2"
    return _render(trust_as_template(read_text(str(template))), "web-app-gitea", domain)


def _checked_entries(application_id: str, domain: str) -> set[str]:
    expression = (
        "{{ lookup('legal_check', application_id, legal=service_provider.legal, "
        "consent_cookie={}).entries | map(attribute='url') | list }}"
    )
    found = _render(trust_as_template(expression), application_id, domain)
    return {url.split("/legal/")[0] for url in found}


class TestVhostLinkNetwork(unittest.TestCase):
    def test_the_home_link_of_each_bar_file_stays_in_its_network(self) -> None:
        for base, host in ((CLEARNET, PRIMARY), (ONION, NODE)):
            with self.subTest(host=host):
                self.assertEqual(_bar_home_url(f"cdn.{host}"), f"{base % 'dashboard'}/")

    def test_the_consent_window_links_stay_in_the_network_of_the_vhost(self) -> None:
        for base, host in ((CLEARNET, PRIMARY), (ONION, NODE)):
            for key, url in _consent_links(f"git.{host}").items():
                with self.subTest(host=host, key=key):
                    self.assertTrue(url.startswith(f"{base % 'html'}/legal/"), url)

    def test_the_legal_redirects_stay_in_the_network_of_the_vhost(self) -> None:
        for base, host in ((CLEARNET, PRIMARY), (ONION, NODE)):
            with self.subTest(host=host):
                self.assertIn(
                    f'return 302 "{base % "html"}/legal/imprint.html"',
                    _redirects(f"git.{host}"),
                )

    def test_a_list_by_hand_keeps_the_ai_notice_without_the_gateway(self) -> None:
        page = "https://html.example.org/legal/ai.html"
        by_hand = {"web-app-chat": [{"name": "Chosen by hand", "country": "DE"}]}
        self.assertEqual(_ai_shown(by_hand), (True, page))
        self.assertEqual(_ai_shown({}), (False, ""))

    def test_the_legal_check_expects_what_the_route_can_deliver(self) -> None:
        for application_id, sub, expected in (
            ("web-app-gitea", "git", ONION % "html"),
            ("web-app-keycloak", "auth", CLEARNET % "html"),
            ("web-app-dashboard", "dashboard", ONION % "html"),
        ):
            with self.subTest(application_id=application_id):
                self.assertEqual(
                    _checked_entries(application_id, f"{sub}.{NODE}"), {expected}
                )


if __name__ == "__main__":
    unittest.main()
