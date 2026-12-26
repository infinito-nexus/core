from __future__ import annotations

import json
import unittest
from urllib.parse import urlsplit

from ansible.plugins.test.core import TestModule as JinjaTests
from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.dotenv import dotenv_quote
from plugins.filter.network_of import in_network, network_of
from plugins.lookup.network_siblings import served_siblings
from plugins.lookup.network_suffixes import LookupModule as NetworkSuffixes
from utils.cache.yaml import load_yaml_any
from utils.domains.default_primary import default_domain_primary
from utils.networks.reachability import browser_proxy_bypass

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles/test-e2e-playwright/tasks/03_run_pass.yml"
TASK_NAME = "📄 Render .env from templates/playwright.env.j2"
PRIMARY = default_domain_primary()
NODE = "abcdefghijklmnopqrstuvwxyz234567abcdefghijklmnopqrstuvw.onion"
CLEARNET = [f"api.s3.{PRIMARY}", f"console.s3.{PRIMARY}"]
TOR = [f"api.s3.{NODE}", f"console.s3.{NODE}"]


def render(
    pass_domain: str,
    passes: tuple[str, ...] = (CLEARNET[0], TOR[0]),
    group_names: tuple[str, ...] = (),
) -> str:
    tasks = load_yaml_any(str(TASKS))
    task = next(t for t in tasks if t.get("name") == TASK_NAME)
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
        undefined=StrictUndefined,
    )
    env.filters.update(
        bool=bool,
        dotenv_quote=dotenv_quote,
        in_network=in_network,
        network_of=network_of,
        to_json=json.dumps,
        urlsplit=lambda url, part: getattr(urlsplit(url), part),
    )
    env.tests.update(JinjaTests().tests())

    def lookup(name, *terms, template_vars=None, legal=None, consent_cookie=None):
        if name == "legal_check":
            return {
                "route": "selector",
                "application": terms[0],
                "legal": legal,
                "consent_cookie": consent_cookie,
            }
        if name == "template":
            return (
                f'APP_BASE_URL="https://{template_vars["domain"]}/"\n'
                f'CANONICAL_DOMAIN="{CLEARNET[1]}"\n'
            )
        if name == "browser_proxy_bypass":
            return browser_proxy_bypass(
                terms[0], "multi", [*CLEARNET, *TOR, *terms[1:]]
            )
        if name == "network_suffixes":
            return NetworkSuffixes().run(list(terms))[0]
        return served_siblings(
            terms[0], {"web-app-minio": CLEARNET + TOR}, PRIMARY, NODE
        )

    return env.from_string(task["ansible.builtin.copy"]["content"]).render(
        lookup=lookup,
        _playwright_env_template="playwright.env.j2",
        _playwright_pass_domain=pass_domain,
        _playwright_passes=list(passes),
        TEST_E2E_PLAYWRIGHT_CONFIG_TIMEOUTS={},
        OIDC={"URL": f"https://auth.{PRIMARY}/realms/main"},
        DOMAIN_PRIMARY=PRIMARY,
        DEPLOYMENT_MODE="compose",
        application_id="web-app-minio",
        group_names=list(group_names),
        service_provider={
            "legal": {"imprint": "https://html.example/legal/imprint.html"}
        },
        TEST_E2E_PLAYWRIGHT_LEGAL_STORAGE_CHECK=False,
        LEGAL_CONSENT_COOKIE="consent",
        LEGAL_CONSENT_DOMAIN=next(
            (base for base in (PRIMARY, NODE) if pass_domain.endswith(base)), ""
        ),
    )


class TestEnvCanonicalDomain(unittest.TestCase):
    def test_onion_pick_moves_the_canonical_domain_to_its_onion_sibling(self):
        rendered = render(TOR[0])
        self.assertIn(f'APP_BASE_URL="https://{TOR[0]}/"\n', rendered)
        self.assertIn(f'CANONICAL_DOMAIN="{TOR[1]}"\n', rendered)

    def test_onion_pick_bypasses_the_proxy_for_the_issuer_and_the_clearnet_node(self):
        self.assertIn(
            f"PLAYWRIGHT_PROXY_BYPASS=api.s3.{PRIMARY},auth.{PRIMARY},console.s3.{PRIMARY}\n",
            render(TOR[0]),
        )
        self.assertNotIn("PLAYWRIGHT_PROXY_BYPASS", render(CLEARNET[0]))

    def test_every_pass_carries_the_suffix_of_every_registry_network(self):
        line = f"PLAYWRIGHT_NETWORK_SUFFIXES={json.dumps({'tor': '.onion'})}\n"
        for passes in ((CLEARNET[0], TOR[0]), (CLEARNET[0],)):
            with self.subTest(passes=passes):
                self.assertIn(line, render(passes[0], passes))

    def test_a_domainless_pass_keeps_the_env_without_leak_check_or_bypass(self):
        rendered = render("", ("",))
        self.assertIn(f'CANONICAL_DOMAIN="{CLEARNET[1]}"\n', rendered)
        self.assertIn("PLAYWRIGHT_NETWORK_LEAK=false\n", rendered)
        self.assertNotIn("PLAYWRIGHT_PROXY_BYPASS", rendered)

    def test_the_legal_facts_reach_the_run_only_while_the_legal_role_runs(self):
        self.assertIn("LEGAL_CHECK_JSON=\n", render(CLEARNET[0]))
        line = next(
            line
            for line in render(CLEARNET[0], group_names=("web-svc-legal",)).splitlines()
            if line.startswith("LEGAL_CHECK_JSON=")
        )
        facts = json.loads(json.loads(line.split("=", 1)[1]))
        self.assertEqual(facts["application"], "web-app-minio")
        self.assertEqual(
            facts["legal"]["imprint"], "https://html.example/legal/imprint.html"
        )

    def test_the_consent_answer_covers_each_base_domain_of_the_pass_once(self):
        for pass_domain, domains in (
            (TOR[0], [PRIMARY, NODE]),
            (CLEARNET[0], [PRIMARY]),
            ("", [PRIMARY]),
        ):
            with self.subTest(pass_domain=pass_domain):
                rendered = render(pass_domain, (pass_domain,), ("web-svc-legal",))
                line = next(
                    line
                    for line in rendered.splitlines()
                    if line.startswith("LEGAL_CHECK_JSON=")
                )
                facts = json.loads(json.loads(line.split("=", 1)[1]))
                self.assertEqual(
                    facts["consent_cookie"], {"name": "consent", "domains": domains}
                )

    def test_the_storage_check_stays_off_for_every_role_by_default(self):
        self.assertIn("LEGAL_STORAGE_CHECK=false\n", render(CLEARNET[0]))

    def test_canonical_network_pick_keeps_the_rendered_env(self):
        self.assertTrue(
            render(CLEARNET[0]).startswith(
                f'APP_BASE_URL="https://{CLEARNET[0]}/"\n'
                f'CANONICAL_DOMAIN="{CLEARNET[1]}"\n'
            )
        )


if __name__ == "__main__":
    unittest.main()
