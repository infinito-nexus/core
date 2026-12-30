# covers: group_vars/all/04_webserver.yml plugins/filter/network_of.py utils/networks/reachability.py

import unittest
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT

_WEBSERVER_VARS = Path(PROJECT_ROOT) / "group_vars" / "all" / "04_webserver.yml"
_ONION = "a" * 56 + ".onion"


class TestLegalConsentDomain(unittest.TestCase):
    def _domain(self, domain: str) -> str:
        source = DataLoader().load_from_file(
            str(_WEBSERVER_VARS), trusted_as_template=True
        )["LEGAL_CONSENT_DOMAIN"]
        scope = {"DOMAIN_PRIMARY": "example.org", "domain": domain}
        return Templar(loader=DataLoader(), variables=scope).template(source)

    def test_sites_of_the_instance_share_the_primary_domain(self) -> None:
        for domain in ("example.org", "wiki.example.org", "a.b.example.org"):
            with self.subTest(domain=domain):
                self.assertEqual("example.org", self._domain(domain))

    def test_a_site_outside_the_primary_domain_keeps_its_own(self) -> None:
        for domain in ("other.net", "notexample.org"):
            with self.subTest(domain=domain):
                self.assertEqual(domain, self._domain(domain))

    def test_onion_sites_share_the_onion_address(self) -> None:
        for domain in (_ONION, f"wiki.{_ONION}", f"a.b.{_ONION}"):
            with self.subTest(domain=domain):
                self.assertEqual(_ONION, self._domain(domain))


if __name__ == "__main__":
    unittest.main()
