from __future__ import annotations

import importlib
import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

_unit = importlib.import_module(
    "tests.unit.python.roles.web-svc-logout.test_trust_boundary"
)
ROLE = _unit.ROLE
ENV_TEMPLATES = (
    ROLE / "templates" / "env.j2",
    PROJECT_ROOT / "roles" / "sys-svc-container" / "templates" / "env.j2",
)
CONTAINER_TEMPLATES = (*ENV_TEMPLATES, ROLE / ROLE_FILE_TEMPL_COMPOSE)
VHOST_TEMPLATES = (
    ROLE / "templates" / "logout-proxy.conf.j2",
    ROLE / "templates" / "proxy.conf.j2",
)
SERVED_LOCATIONS = ["= /logout", "^~ /backchannel/"]
BASIC_ENV_KEYS = {"LOGOUT_PORT", "TZ", "LANG", "GUNICORN_CMD_ARGS"}
GATE_ENV_KEYS = {"LOGOUT_GATE_ISSUER", "LOGOUT_GATE_JWKS_URL", "LOGOUT_GATE_CLIENTS"}
GATE_KEYCLOAK_VALUES = {"OIDC.CLIENT.ISSUER_URL", "OIDC.CLIENT.CERTS"}
KEYCLOAK_REFERENCE = re.compile(
    r"\bOIDC(?:\.[A-Z_]+)+|\bKEYCLOAK_[A-Z0-9_]+|web-app-keycloak"
)
CREDENTIAL = re.compile(r"secrets\.credentials\.([a-z0-9_]+)")
ENV_KEY = re.compile(r"(?m)^([A-Z][A-Z0-9_]*)=")
LOCATION = re.compile(r"(?m)^\s*location\s+([^{]+?)\s*\{")


def env_keys(sources: list[str]) -> set[str]:
    """Return every key the conductor's env file can hold.

    Args:
        sources: the raw text of the env template and of every template it includes.
    """
    return {key for source in sources for key in ENV_KEY.findall(source)}


def keycloak_references(sources: list[str]) -> set[str]:
    """Return every Keycloak value the conductor's container templates read.

    Args:
        sources: the raw text of the container's env and compose templates.
    """
    return {ref for source in sources for ref in KEYCLOAK_REFERENCE.findall(source)}


def credentials_read(sources: list[str]) -> set[str]:
    """Return the names of the credentials the conductor's env file reads.

    Args:
        sources: the raw text of the env template and of every template it includes.
    """
    return {name for source in sources for name in CREDENTIAL.findall(source)}


def served_locations(sources: list[str]) -> list[str]:
    """Return the nginx locations the conductor's vhost templates declare.

    Args:
        sources: the raw text of the role's vhost templates.
    """
    return [match.strip() for source in sources for match in LOCATION.findall(source)]


class TestLogoutConductorHoldsNoKeycloakSecret(unittest.TestCase):
    def setUp(self) -> None:
        self.sources = [read_text(str(path)) for path in ENV_TEMPLATES]

    def test_the_env_file_holds_the_port_the_basics_and_the_gate(self) -> None:  # nocheck: test.text-presence -- trust-boundary allowlist: the exact set of env keys across the env templates  # fmt: skip
        self.assertEqual(env_keys(self.sources), BASIC_ENV_KEYS | GATE_ENV_KEYS)

    def test_the_env_file_reads_only_the_gate_keys_as_credentials(self) -> None:  # nocheck: test.text-presence -- trust-boundary allowlist: the exact set of credentials the env templates read  # fmt: skip
        self.assertEqual(credentials_read(self.sources), {"logout_gate_key"})

    def test_the_keycloak_client_secret_in_the_env_file_is_caught(self) -> None:
        leaked = [*self.sources, "LOGOUT_GATE_SECRET={{ OIDC.CLIENT.SECRET }}"]
        self.assertEqual(
            keycloak_references(leaked) - GATE_KEYCLOAK_VALUES, {"OIDC.CLIENT.SECRET"}
        )

    def test_a_client_secret_credential_in_the_env_file_is_caught(self) -> None:
        leaked = [
            *self.sources,
            "LOGOUT_GATE_SECRET={{ lookup('config', app, 'secrets.credentials.client_secret') }}",
        ]
        self.assertEqual(credentials_read(leaked), {"logout_gate_key", "client_secret"})


class TestLogoutConductorCallsKeycloakOnlyForItsPublicKeys(unittest.TestCase):
    def setUp(self) -> None:
        self.sources = [read_text(str(path)) for path in CONTAINER_TEMPLATES]

    def test_the_container_reads_only_the_issuer_and_jwks_of_keycloak(self) -> None:  # nocheck: test.text-presence -- trust-boundary allowlist: the exact set of Keycloak values the container templates read  # fmt: skip
        self.assertEqual(keycloak_references(self.sources), GATE_KEYCLOAK_VALUES)

    def test_a_token_endpoint_call_is_caught(self) -> None:
        calling = [*self.sources, "LOGOUT_GATE_TOKEN_URL={{ OIDC.CLIENT.TOKEN_URL }}"]
        self.assertEqual(
            keycloak_references(calling) - GATE_KEYCLOAK_VALUES,
            {"OIDC.CLIENT.TOKEN_URL"},
        )

    def test_an_admin_api_call_is_caught(self) -> None:
        calling = [
            *self.sources,
            "LOGOUT_GATE_ADMIN_URL={{ lookup('tls', 'web-app-keycloak', 'url.origin') }}/admin",
        ]
        self.assertEqual(
            keycloak_references(calling) - GATE_KEYCLOAK_VALUES, {"web-app-keycloak"}
        )


class TestLogoutConductorServesOnlyTheGateAsNewRoute(unittest.TestCase):
    def setUp(self) -> None:
        self.sources = [read_text(str(path)) for path in VHOST_TEMPLATES]

    def test_the_vhost_serves_the_logout_endpoint_and_the_gate_only(self) -> None:  # nocheck: test.text-presence -- trust-boundary allowlist: the exact list of locations the vhost templates declare  # fmt: skip
        self.assertEqual(served_locations(self.sources), SERVED_LOCATIONS)

    def test_a_second_new_route_is_caught(self) -> None:
        widened = [*self.sources, "location = /everywhere {\n}\n"]
        self.assertEqual(
            served_locations(widened), [*SERVED_LOCATIONS, "= /everywhere"]
        )


if __name__ == "__main__":
    unittest.main()
