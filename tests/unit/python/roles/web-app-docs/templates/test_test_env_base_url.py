from __future__ import annotations

import unittest
import unittest.mock as mock

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar, trust_as_template

from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text

APP = "web-app-docs"
TEMPLATE = PROJECT_ROOT / "roles" / APP / "templates" / "test.env.j2"
LOCAL_BASE_URL = "http://0.0.0.0:8036"
ORIGIN = "https://docs.infinito.example"
CA_CERT = "/etc/infinito/ca/root-ca.crt"


class _Tls(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        return [ORIGIN if list(terms) == [APP, "url.origin"] else None]


def rendered(compose_mode: str, tls_mode: str = "self_signed") -> dict[str, str]:
    """
    Args:
        compose_mode: the effective deploy mode of the role.
        tls_mode: the deploy's ``TLS_MODE``.

    Returns:
        The ``DOCS_TEST_BASE_URL`` and ``DOCS_TEST_CA_FILE`` values the
        template renders.
    """
    lines = read_text(str(TEMPLATE)).splitlines()
    end = next(i for i, row in enumerate(lines) if row.startswith("DOCS_TEST_CA_FILE="))
    source = "\n".join(lines[: end + 1])
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        if name == "tls":
            return _Tls()
        return real_get(name, *args, **kwargs)

    templar = Templar(
        loader=DataLoader(),
        variables={
            "application_id": APP,
            "compose_mode": compose_mode,
            "DOCS_LOCAL_BASE_URL": LOCAL_BASE_URL,
            "TLS_MODE": tls_mode,
            "CA_TRUST": {"cert_host": CA_CERT},
        },
    )
    with mock.patch.object(lookup_loader, "get", side_effect=get):
        text = templar.template(trust_as_template(source))
    return dict(
        row.split("=", 1) for row in text.splitlines() if row.startswith("DOCS_TEST_")
    )


class TestDocsTestBaseUrl(unittest.TestCase):
    def test_compose_reads_the_published_local_port(self) -> None:
        self.assertEqual(
            rendered("compose"),
            {"DOCS_TEST_BASE_URL": LOCAL_BASE_URL, "DOCS_TEST_CA_FILE": ""},
        )

    def test_swarm_reads_the_vhost_the_proxy_serves(self) -> None:
        """Swarm publishes no ``ports.local`` port and may place docs on a worker.

        Fork run 46440836174 polled ``http://0.0.0.0:8036`` from the manager for
        5400 s with ``Connection refused`` while the docs task ran on wrk-01.
        """
        self.assertEqual(
            rendered("swarm"),
            {"DOCS_TEST_BASE_URL": ORIGIN, "DOCS_TEST_CA_FILE": CA_CERT},
        )

    def test_swarm_with_a_public_ca_keeps_the_default_trust(self) -> None:
        self.assertEqual(rendered("swarm", "letsencrypt")["DOCS_TEST_CA_FILE"], "")


if __name__ == "__main__":
    unittest.main()
