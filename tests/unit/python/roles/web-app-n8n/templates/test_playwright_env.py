from __future__ import annotations

import importlib.util
import unittest

from jinja2 import ChainableUndefined, Environment, FileSystemLoader, select_autoescape

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-n8n"
SEED = "SEEDseedSEEDseed" * 4
USERS = {
    "alice": {"generation": 1, "crm_users": {"espocrm": "e-alice"}},
    "bob": {"generation": 3, "crm_users": {"espocrm": "e-bob"}},
}
E2E = {
    "name": "infinito-e2e",
    "secret": "TESTsecret" * 6,
    "bearer": "TESTbearer" * 6,
    "crm_users": {"espocrm": "e-test"},
}


def _provision():
    path = ROLE / "files/python/provision/sellbird.py"
    spec = importlib.util.spec_from_file_location("provision_sellbird_env", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def render(e2e: dict) -> str:
    """
    Args:
        e2e: the N8N_SELLBIRD_E2E test identity.

    Returns:
        The rendered Playwright env, every lookup and unrelated variable empty.
    """
    environment = Environment(
        loader=FileSystemLoader(str(ROLE / "templates")),
        undefined=ChainableUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["dotenv_quote"] = lambda value: f'"{value}"'
    environment.filters["bool"] = bool
    environment.globals["lookup"] = lambda *_args, **_kwargs: ChainableUndefined()
    return environment.get_template("playwright.env.j2").render(
        application_id="web-app-n8n",
        N8N_SELLBIRD_ACTIVE_CRMS=["espocrm"],
        N8N_SELLBIRD_E2E=e2e,
        N8N_SELLBIRD_PAYLOAD={"seed": SEED, "users": USERS, "e2e": e2e},
    )


class TestPlaywrightEnvCarriesOnlyTheTestIdentity(unittest.TestCase):
    def setUp(self) -> None:
        self.rendered = render(E2E)
        self.keys = {
            line.split("=", 1)[0]
            for line in self.rendered.splitlines()
            if "=" in line and not line.startswith("#")
        }

    def test_no_seed_key_and_no_seed_value(self) -> None:
        self.assertEqual([key for key in self.keys if "SEED" in key], [])
        self.assertNotIn(SEED, self.rendered)

    def test_no_real_bridge_users_secret_or_bearer(self) -> None:
        provision = _provision()
        for user, spec in USERS.items():
            for purpose in provision.PURPOSES:
                with self.subTest(user=user, purpose=purpose):
                    value = provision.derive(SEED, user, purpose, spec["generation"])
                    self.assertNotIn(value, self.rendered)
        for name in USERS:
            self.assertNotIn(name, self.rendered)

    def test_the_test_identity_is_rendered_and_gates_the_spec(self) -> None:
        self.assertIn(f'SELLBIRD_E2E_WEBHOOK_SECRET="{E2E["secret"]}"', self.rendered)
        self.assertIn(f'SELLBIRD_E2E_BRIDGE_BEARER="{E2E["bearer"]}"', self.rendered)
        self.assertIn('SELLBIRD_E2E_CRM_USER="e-test"', self.rendered)
        self.assertIn("SELLBIRD_BRIDGE_SERVICE_ENABLED=true", self.rendered)

    def test_an_unmapped_test_identity_disables_the_spec(self) -> None:
        rendered = render({**E2E, "crm_users": {}})
        self.assertIn("SELLBIRD_BRIDGE_SERVICE_ENABLED=false", rendered)


if __name__ == "__main__":
    unittest.main()
