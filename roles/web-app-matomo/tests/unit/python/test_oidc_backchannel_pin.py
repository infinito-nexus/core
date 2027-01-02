import unittest

from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

TEMPLATE = f"roles/web-app-matomo/{ROLE_FILE_TEMPL_COMPOSE}"
PINNED = ["auth.example.org:host-gateway"]
RELEASE_DIR = "/opt/matomo"


def _lookup(name, *terms, **_kwargs):
    if name == "container_extra_hosts":
        return "extra_hosts:\n  - " + PINNED[0]
    if name == "template":
        return "build:\n  context: ."
    if name == "compose_only":
        return f"{terms[0]}: {terms[1]}"
    if name == "container_image":
        return f"image: {terms[1]}"
    return ""


def compose_services() -> dict:
    """
    Returns:
        The ``services`` of the rendered compose file, every lookup stubbed
        and ``container_extra_hosts`` answering with ``PINNED``.
    """
    environment = Environment(
        loader=DictLoader(
            {
                TEMPLATE: read_text(str(PROJECT_ROOT / TEMPLATE)),
                "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
                "roles/sys-svc-container/templates/base.yml.j2": "",
            }
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    environment.globals["lookup"] = _lookup
    rendered = environment.get_template(TEMPLATE).render(
        application_id="web-app-matomo",
        MATOMO_SERVICE="matomo",
        MATOMO_NAME="matomo",
        MATOMO_VERSION="5",
        MATOMO_OIDC_PLUGIN_SOURCE="https://plugins.example.org/oidc.zip",
        MATOMO_OIDC_PLUGIN_ARCHIVE="oidc.zip",
        MATOMO_RELEASE_DIR=RELEASE_DIR,
        MATOMO_RUNTIME_OWNER="33:33",
        DOCKER_BIND_HOST="127.0.0.1",
        MATOMO_REPORTS_SERVICE="reports",
        MATOMO_RETENTION_PROGRAM_TARGET="/usr/local/lib/visit_retention.php",
        MATOMO_BOOTSTRAP_SERVICE="bootstrap",
        MATOMO_BOOTSTRAP_NAME="matomo-bootstrap",
        MATOMO_BOOTSTRAP_ENV_FILE="/opt/compose/matomo/bootstrap.env",
        MATOMO_BOOTSTRAP_PROFILE="bootstrap",
        IS_COMPOSE_MODE=True,
    )
    return load_yaml_str(rendered)["services"]


class TestMatomoReachesTheProviderItCallsItself(unittest.TestCase):
    def test_the_matomo_container_pins_the_provider(self):
        self.assertEqual(compose_services()["matomo"]["extra_hosts"], PINNED)


if __name__ == "__main__":
    unittest.main()
