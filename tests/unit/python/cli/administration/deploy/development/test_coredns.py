# covers: compose/coredns/Corefile.tmpl default.env
from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.administration.deploy.development.coredns import CoreDNSCorefileRenderer
from utils.cache.files import PROJECT_ROOT, read_text
from utils.domains.default_primary import default_domain_primary

TEMPLATE = "compose/coredns/Corefile.tmpl"
DOMAIN = default_domain_primary()
STACK_IP6 = "fd53:73a7:1db0::10"
TARGET_IP = "172.30.0.20"


def _render(flavor: str = "legacy", dotenv_flavor: str = "legacy") -> str:
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.dict(os.environ, {"INFINITO_IP_FLAVOR": flavor}),
    ):
        root = Path(tmp)
        (root / ".env").write_text(
            f"INFINITO_DOMAIN={DOMAIN}\n"
            'INFINITO_IP4="172.30.0.10"\n'
            f"INFINITO_IP6_STACK={STACK_IP6}\n"
            f"INFINITO_TARGET_IP={TARGET_IP}\n"
            f"INFINITO_IP_FLAVOR={dotenv_flavor}\n",
            encoding="utf-8",
        )
        template = root / TEMPLATE
        template.parent.mkdir(parents=True)
        template.write_text(read_text(str(PROJECT_ROOT / TEMPLATE)), encoding="utf-8")
        out = CoreDNSCorefileRenderer(repo_root=root).render(show_preview=False)
        return read_text(str(out))


class TestCoreDNSCorefileRenderer(unittest.TestCase):
    def test_the_domain_regex_is_derived_from_the_domain_escaped_once(self) -> None:
        corefile = _render()
        self.assertIn(f"match ^{re.escape(DOMAIN)}\\.$", corefile)
        self.assertIn(f"match ^(.*)\\.{re.escape(DOMAIN)}\\.$", corefile)
        self.assertNotIn("\\\\", corefile)
        self.assertNotIn("${", corefile)

    def test_legacy_answers_no_aaaa(self) -> None:
        corefile = _render("legacy")
        self.assertNotIn("IN AAAA", corefile.replace("template IN AAAA {", ""))
        self.assertIn(
            f"  template IN AAAA {{\n    match ^{re.escape(DOMAIN)}\\.$\n    fallthrough\n  }}",
            corefile,
        )

    def test_the_process_flavor_wins_over_a_stale_dotenv(self) -> None:
        self.assertIn(f"IN AAAA {STACK_IP6}", _render("standard", "legacy"))
        self.assertNotIn(f"IN AAAA {STACK_IP6}", _render("legacy", "standard"))

    def test_standard_answers_aaaa_with_the_stack_ula(self) -> None:
        corefile = _render("standard")
        self.assertNotIn("${", corefile)
        self.assertEqual(
            corefile.count(f'    answer "{{{{ .Name }}}} 60 IN AAAA {STACK_IP6}"\n'),
            2,
        )
        self.assertIn(
            f"    match ^(.*)\\.{re.escape(DOMAIN)}\\.$\n"
            f'    answer "{{{{ .Name }}}} 60 IN AAAA {STACK_IP6}"\n'
            "    fallthrough\n",
            corefile,
        )

    def test_the_deployment_zone_answers_every_type_itself(self) -> None:
        corefile = _render()
        catch_all = f"template IN ANY {DOMAIN} {{"
        self.assertIn(catch_all, corefile)
        self.assertIn(f"IN SOA ns.{DOMAIN}. hostmaster.{DOMAIN}.", corefile)
        lines = corefile.splitlines()
        self.assertLess(
            max(
                index
                for index, line in enumerate(lines)
                if line.strip() == "template IN A {"
            ),
            next(
                index for index, line in enumerate(lines) if line.strip() == catch_all
            ),
            "the zone-wide template must come after the A templates, or it "
            "answers their names with NODATA and the deployment loses its own "
            "addresses",
        )
        self.assertLess(
            lines.index(f"  {catch_all}"),
            next(index for index, line in enumerate(lines) if "forward ." in line),
            "a type the zone does not answer must not reach the public "
            "resolvers: they return NXDOMAIN for the reserved TLD, and a "
            "caching resolver in front then denies every type of that name, "
            "including the A record the deployment depends on",
        )

    def test_the_shared_target_answers_to_its_hostname(self) -> None:
        self.assertIn(f"    {TARGET_IP} target\n", _render())


if __name__ == "__main__":
    unittest.main()
