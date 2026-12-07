from __future__ import annotations

import unittest
import unittest.mock

from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from plugins.lookup.compose_only import LookupModule as ComposeOnlyLookup
from plugins.lookup.container_image import LookupModule as ContainerImageLookup
from plugins.lookup.image import LookupModule as ImageLookup
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE

APP = "web-app-openproject"
ROLE = PROJECT_ROOT / "roles" / APP
TEMPLATE = ROLE / ROLE_FILE_TEMPL_COMPOSE
SERVICES = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_SERVICES)))
WEB = SERVICES["web"]
APP_SERVICES = ("web", "worker", "cron", "seeder")
REGISTRY = {"host": "registry.example", "port": "5000"}
PREFIX = {"compose": "", "swarm": "registry.example:5000/"}

INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
}


class _Stub(LookupBase):
    def __init__(self, answer):
        super().__init__()
        self._answer = answer

    def run(self, terms, variables=None, **kwargs):
        return [self._answer]


def render(template: str, mode: str) -> dict:
    """Render the OpenProject compose file.

    Args:
        template: the compose template source.
        mode: the deployment mode, ``compose`` or ``swarm``.

    Returns:
        The ``services`` mapping of the rendered compose file.
    """
    variables = {"DEPLOYMENT_MODE": mode, "swarm": {"registry": REGISTRY}}
    applications = {APP: {"services": {"web": WEB}}}
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        if name == "applications":
            return _Stub(applications)
        if name == "image":
            return ImageLookup()
        return real_get(name, *args, **kwargs)

    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        loader=DictLoader(INCLUDES),
    )

    def lookup(name, *terms, **_kwargs):
        if name == "template":
            return env.from_string(read_text(str(PROJECT_ROOT / terms[0]))).render()
        if name == "compose_only":
            return ComposeOnlyLookup().run(list(terms), variables=variables)[0]
        if name == "container_image" and terms[0] == APP:
            return ContainerImageLookup().run(list(terms), variables=variables)[0]
        if name == "container_image":
            return f'image: "{terms[1]}"'
        return ""

    env.globals["lookup"] = lookup
    names = {
        f"OPENPROJECT_{key}_CONTAINER": f"openproject-{key.lower()}"
        for key in ("CACHE", "PROXY", "WEB", "WORKER", "CRON", "SEEDER")
    }
    with unittest.mock.patch.object(lookup_loader, "get", side_effect=get):
        rendered = env.from_string(template).render(
            application_id=APP,
            OPENPROJECT_WEB_SERVICE="web",
            OPENPROJECT_SEEDER_SERVICE="seeder",
            OPENPROJECT_IMAGE=WEB["image"],
            OPENPROJECT_VERSION=WEB["version"],
            OPENPROJECT_DB_KEEPALIVE_IDLE_SECONDS=60,
            OPENPROJECT_DB_KEEPALIVE_INTERVAL_SECONDS=10,
            OPENPROJECT_DB_KEEPALIVE_COUNT=6,
            OPENPROJECT_AWAIT_MIGRATIONS_TARGET="/await",
            OPENPROJECT_MIGRATION_WAIT_SECONDS=600,
            OPENPROJECT_MIGRATION_POLL_SECONDS=5,
            DOCKER_BIND_HOST="127.0.0.1",
            **names,
        )
    return load_yaml_str(rendered)["services"]


def builders(services: dict) -> list[str]:
    return sorted(name for name, service in services.items() if "build" in service)


class TestOpenProjectBuildsItsImageOnce(unittest.TestCase):
    def setUp(self) -> None:
        source = read_text(str(TEMPLATE))
        self.services = {mode: render(source, mode) for mode in PREFIX}

    def test_only_web_builds_the_custom_image(self) -> None:
        for mode, services in self.services.items():
            with self.subTest(mode=mode):
                self.assertEqual(
                    builders(services),
                    ["web"],
                    "every app service building one Dockerfile under one tag "
                    "makes `compose build` run parallel BuildKit builds of the "
                    "same image",
                )

    def test_every_app_service_runs_the_image_web_builds(self) -> None:
        for mode, services in self.services.items():
            expected = f"{PREFIX[mode]}openproject_custom:{WEB['version']}"
            for name in (*APP_SERVICES, "proxy"):
                with self.subTest(mode=mode, service=name):
                    self.assertEqual(services[name]["image"], expected)

    def test_the_build_bases_on_the_configured_upstream_image(self) -> None:
        for mode, services in self.services.items():
            with self.subTest(mode=mode):
                self.assertEqual(
                    services["web"]["build"],
                    {
                        "context": ".",
                        "dockerfile": "Dockerfile",
                        "args": {
                            "OPENPROJECT_IMAGE": WEB["image"],
                            "OPENPROJECT_VERSION": WEB["version"],
                        },
                    },
                )

    def test_compose_never_pulls_the_locally_built_tag(self) -> None:
        for name in (*APP_SERVICES, "proxy"):
            with self.subTest(service=name):
                self.assertEqual(self.services["compose"][name]["pull_policy"], "never")

    def test_swarm_carries_no_pull_policy(self) -> None:
        for name, service in self.services["swarm"].items():
            with self.subTest(service=name):
                self.assertNotIn("pull_policy", service)

    def test_negative_control_the_build_in_the_shared_anchor_builds_four_times(
        self,
    ) -> None:
        source = read_text(str(TEMPLATE))
        build = "\n  {{ lookup('template', 'roles/sys-svc-container/templates/build.yml.j2') | indent(2) }}\n    args:\n      OPENPROJECT_IMAGE: x\n"
        anchored = source.replace("\n\n", build + "\n", 1)
        self.assertEqual(builders(render(anchored, "compose")), sorted(APP_SERVICES))


if __name__ == "__main__":
    unittest.main()
