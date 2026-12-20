from __future__ import annotations

import unittest
import unittest.mock as mock
from pathlib import PurePosixPath

from ansible.plugins.filter.core import to_json
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from plugins.lookup.compose_only import LookupModule as ComposeOnlyLookup
from plugins.lookup.container_image import LookupModule as ContainerImageLookup
from plugins.lookup.container_ports import LookupModule as ContainerPortsLookup
from plugins.lookup.image import LookupModule as ImageLookup
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_USERS,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

APP = "web-app-mirofish"
ROLE = PROJECT_ROOT / "roles" / APP
SERVICES = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_SERVICES)))
VARS = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
USERS = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_USERS)))
ADAPTER_USERS = load_yaml_str(
    read_text(str(PROJECT_ROOT / "roles" / "svc-ai-mcp-adapter" / ROLE_FILE_META_USERS))
)
DOCKERFILE = read_text(str(ROLE / "files" / "Dockerfile"))
BUILD_TEMPLATE = "roles/sys-svc-container/templates/build.yml.j2"
CLIENTS_TEMPLATE = "roles/svc-ai-mcp-adapter/templates/clients.yml.j2"

BIND_HOST = "127.0.0.1"
REGISTRY = {"host": "registry.example", "port": "5000"}
MODES = ("compose", "swarm")
BACKEND_PORT = SERVICES["backend"]["ports"]["internal"]["http"]
PINNED_COMMIT = "7657031ac01184afe2cb220f5ee3545573b5e843"
DEV_SERVERS = ("npm run dev", "vite")

INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
    BUILD_TEMPLATE: read_text(str(PROJECT_ROOT / BUILD_TEMPLATE)),
    CLIENTS_TEMPLATE: read_text(str(PROJECT_ROOT / CLIENTS_TEMPLATE)),
}


class _Stub(LookupBase):
    def __init__(self, answer):
        super().__init__()
        self._answer = answer

    def run(self, terms, variables=None, **kwargs):
        return [self._answer]


def _environment() -> Environment:
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        loader=DictLoader(INCLUDES),
    )
    env.filters["path_join"] = lambda parts: str(PurePosixPath(*parts))
    env.filters["to_json"] = to_json
    env.filters["bool"] = bool
    return env


def render(mode: str) -> dict:
    """Render the MiroFish compose file with the image and port lookups live.

    Args:
        mode: the deployment mode, ``compose`` or ``swarm``.

    Returns:
        The ``services`` mapping of the rendered compose file.
    """
    variables = {
        "application_id": APP,
        "DEPLOYMENT_MODE": mode,
        "swarm": {"registry": REGISTRY},
    }
    applications = {
        APP: {"services": SERVICES},
        "svc-ai-mcp-adapter": {"users": ADAPTER_USERS},
    }
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        if name == "applications":
            return _Stub(applications)
        if name == "image":
            return ImageLookup()
        return real_get(name, *args, **kwargs)

    live = {
        "compose_only": ComposeOnlyLookup,
        "container_image": ContainerImageLookup,
        "container_ports": ContainerPortsLookup,
        "image": ImageLookup,
    }
    env = _environment()

    def lookup(name, *terms, **kwargs):
        if name in live:
            return live[name]().run(list(terms), variables=variables, **kwargs)[0]
        if name == "template":
            return env.get_template(terms[0]).render(lookup=lookup)
        if name == "config":
            node = applications[terms[0]]
            for part in terms[1].split("."):
                node = node[part]
            return node
        return ""

    env.globals["lookup"] = lookup
    context = {
        "application_id": APP,
        "DOCKER_BIND_HOST": BIND_HOST,
        "MIROFISH_MCP_ENABLED": True,
        "MIROFISH_MCP_SERVICE_KEY": VARS["MIROFISH_MCP_SERVICE_KEY"],
        "MIROFISH_MCP_CONTAINER": SERVICES["mirofishmcp"]["name"],
        "MIROFISH_MCP_PORT": SERVICES["mirofishmcp"]["ports"]["internal"]["http"],
        "MIROFISH_MCP_INSTANCE_DIR": "/opt/compose/mirofish/mcp",
        "MIROFISH_MCP_CONTRACT": {"provider": APP},
        "MIROFISH_MCP_UPSTREAM_KEY": "",
        "MIROFISH_CONTAINER": SERVICES["mirofish"]["name"],
        "MIROFISH_BACKEND_CONTAINER": SERVICES["backend"]["name"],
        "MIROFISH_BACKEND_SERVICE": VARS["MIROFISH_BACKEND_SERVICE"],
        "MIROFISH_BACKEND_PORT": BACKEND_PORT,
        "MIROFISH_BACKEND_THREADS": SERVICES["backend"]["threads"],
        "MIROFISH_BACKEND_TIMEOUT_SECONDS": SERVICES["backend"]["timeout_seconds"],
        "MIROFISH_BACKEND_UV_VERSION": SERVICES["backend"]["uv_version"],
        "MIROFISH_BACKEND_GUNICORN_VERSION": SERVICES["backend"]["gunicorn_version"],
        "MIROFISH_BACKEND_DIR": VARS["MIROFISH_BACKEND_DIR"],
        "MIROFISH_BACKEND_USER": USERS["mirofish"]["username"],
        "MIROFISH_BACKEND_UID": USERS["mirofish"]["uid"],
        "MIROFISH_BACKEND_GID": USERS["mirofish"]["gid"],
        "MIROFISH_FRONTEND_DIST": VARS["MIROFISH_FRONTEND_DIST"],
        "MIROFISH_API_BASE_URL": VARS["MIROFISH_API_BASE_URL"],
        "MIROFISH_REPO_URL": SERVICES["mirofish"]["repository"],
        "MIROFISH_REF": SERVICES["mirofish"]["ref"],
        "MIROFISH_NODE_BASE": "node:26-slim",
        "MIROFISH_PYTHON_BASE": "python:3.11.18",
        "MIROFISH_NGINX_BASE": "nginx:1.31.9-alpine",
    }
    with mock.patch.object(lookup_loader, "get", side_effect=get):
        rendered = env.from_string(
            read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE))
        ).render(**context)
    return load_yaml_str(rendered)["services"]


def published(service: dict) -> list[str]:
    """Return every published port term of one rendered service.

    Args:
        service: one entry of the rendered ``services`` mapping.
    """
    return [str(term) for term in service.get("ports") or []]


class TestBackendPortIsNeverPublished(unittest.TestCase):
    def setUp(self) -> None:
        self.services = {mode: render(mode) for mode in MODES}

    def test_the_backend_has_no_ports_key(self) -> None:
        for mode, services in self.services.items():
            with self.subTest(mode=mode):
                self.assertNotIn("ports", services["backend"])

    def test_no_service_publishes_the_backend_port(self) -> None:
        for mode, services in self.services.items():
            for name, service in services.items():
                with self.subTest(mode=mode, service=name):
                    for term in published(service):
                        self.assertNotIn(str(BACKEND_PORT), term.split(":"))

    def test_the_adapter_publishes_nothing(self) -> None:
        for mode, services in self.services.items():
            with self.subTest(mode=mode):
                self.assertNotIn("ports", services["mirofishmcp"])

    def test_only_the_frontend_publishes_a_port_in_compose(self) -> None:
        services = self.services["compose"]
        self.assertEqual(
            [name for name, service in services.items() if published(service)],
            ["mirofish"],
        )


class TestStartCommand(unittest.TestCase):
    def setUp(self) -> None:
        self.services = render("compose")

    def test_the_backend_runs_under_gunicorn_with_the_app_factory(self) -> None:
        command = " ".join(self.services["backend"]["command"])
        self.assertIn("exec gunicorn", command)
        self.assertIn("'app:create_app()'", command)
        self.assertIn(f"--bind 0.0.0.0:{BACKEND_PORT}", command)

    def test_the_backend_keeps_the_upstream_config_validation(self) -> None:
        command = " ".join(self.services["backend"]["command"])
        self.assertLess(
            command.index("Config.validate()"), command.index("exec gunicorn")
        )

    def test_no_start_command_runs_a_development_server(self) -> None:
        for name, service in self.services.items():
            command = " ".join(str(part) for part in service.get("command") or [])
            for dev in DEV_SERVERS:
                with self.subTest(service=name, dev=dev):
                    self.assertNotIn(dev, command)

    def test_the_frontend_and_backend_build_their_own_targets(self) -> None:
        self.assertEqual(self.services["mirofish"]["build"]["target"], "frontend")
        self.assertEqual(self.services["backend"]["build"]["target"], "backend")


class TestPinnedBuild(unittest.TestCase):
    def test_the_build_checks_out_the_pinned_commit(self) -> None:
        self.assertEqual(SERVICES["mirofish"]["ref"], PINNED_COMMIT)
        self.assertEqual(
            render("compose")["backend"]["build"]["args"]["MIROFISH_REF"],
            PINNED_COMMIT,
        )

    def test_the_dockerfile_verifies_the_checked_out_head(self) -> None:
        self.assertIn('test "$(git rev-parse HEAD)" = "${MIROFISH_REF}"', DOCKERFILE)

    def test_the_frontend_is_a_vite_production_build(self) -> None:
        self.assertIn("npm run build", DOCKERFILE)
        self.assertNotIn("npm run dev", DOCKERFILE)


if __name__ == "__main__":
    unittest.main()
