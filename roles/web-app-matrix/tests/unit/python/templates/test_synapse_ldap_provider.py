from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import load_yaml_tagged

from .test_synapse_oidc_client import APPLICATION_ID, environment, lookup

TEMPLATE = "templates/flavor/ansible/vars.yml.j2"


def ldap(security: str) -> dict:
    """
    Args:
        security: ``LDAP.SERVER.SECURITY``: empty for none, ``TLS`` or ``SSL``.
    """
    return {
        "SERVER": {"DOMAIN": "openldap", "PORT": 389, "SECURITY": security},
        "DN": {
            "OU": {"USERS": "ou=users,dc=example,dc=com"},
            "ADMINISTRATOR": {"DATA": "cn=admin,dc=example,dc=com"},
        },
        "BIND_CREDENTIAL": "s3cret",
        "USER": {"ATTRIBUTES": {"ID": "uid", "MAIL": "mail", "FULLNAME": "cn"}},
    }


def rendered_vars(security: str) -> dict:
    """
    Args:
        security: ``LDAP.SERVER.SECURITY`` of the rendered host.
    """
    rendered = (
        environment()
        .get_template(TEMPLATE)
        .render(
            lookup=lookup,
            application_id=APPLICATION_ID,
            LDAP=ldap(security),
            MATRIX_LDAP_ENABLED=True,
            MATRIX_OIDC_ENABLED=False,
            MATRIX_BRIDGES=[],
            MATRIX_MDAD_SYNAPSE_LOG_ARGS=[],
        )
    )
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "vars.yml"
        path.write_text(rendered)
        return load_yaml_tagged(path)


class TestSynapseLdapProviderTransport(unittest.TestCase):
    def test_plain_directory_disables_the_mdad_starttls_default(self) -> None:
        self.assertIs(
            rendered_vars("")["matrix_synapse_ext_password_provider_ldap_start_tls"],
            False,
        )

    def test_tls_directory_keeps_starttls(self) -> None:
        self.assertIs(
            rendered_vars("TLS")["matrix_synapse_ext_password_provider_ldap_start_tls"],
            True,
        )


if __name__ == "__main__":
    unittest.main()
