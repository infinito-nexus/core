# covers: roles/svc-ai-agent-orchestrator/** plugins/lookup/container_volumes.py plugins/lookup/compose_volumes.py
"""Unit test: ``services.socket-proxy.enabled`` takes the socket proxy, the
Docker socket, the shared socket volume, the dependency and ``ENGINE_SOCKET``
in and out together, and the role's variants deploy both positions."""

from __future__ import annotations

import unittest

from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2 import DictLoader, Environment, StrictUndefined, meta, select_autoescape

from plugins.filter.dotenv import dotenv_quote
from plugins.lookup.compose_volumes import compose_volumes
from plugins.lookup.container_volumes import container_volumes
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.variants import get_variants
from utils.cache.yaml import dump_yaml_str, load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE, ROLE_FILE_VARS_MAIN

APP = "svc-ai-agent-orchestrator"
ROLE = PROJECT_ROOT / "roles" / APP
SWITCH = "AGENT_ORCHESTRATOR_SOCKET_PROXY_ENABLED"
PROXY = "socket-proxy"
ENGINE_VOLUME = "engine_socket"
ENGINE_SOCKET = "/run/orchestrator-engine/engine.sock"
DOCKER_SOCKET = "docker.sock"
MODES = ("compose", "swarm")
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
    "roles/sys-svc-container/templates/env.j2": "",
}


def _variants() -> list[dict]:
    """Returns:
    The role's config as each of its variants deploys it.
    """
    return get_variants(roles_dir=PROJECT_ROOT / "roles")[APP]


def _enabled(config: dict) -> bool:
    """Args:
        config: the role's merged config.

    Returns:
        What the role's vars hand the templates as the switch.
    """
    env = _environment(config, "compose")
    declared = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))[SWITCH]
    return env.from_string(declared).render(application_id=APP) == "True"


def _environment(config: dict, mode: str) -> Environment:
    """Args:
        config: the role's merged config.
        mode: the deployment mode the volumes are rendered for.

    Returns:
        An environment whose volume lookups are the project's own.
    """
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        loader=DictLoader(INCLUDES),
    )
    env.filters.update(CoreFilters().filters())
    env.filters["dotenv_quote"] = dotenv_quote
    applications = {APP: config}

    def render(expression: str) -> str:
        return env.from_string(expression).render()

    def lookup(name, *terms, **kwargs):
        if name == "config":
            node = applications[terms[0]]
            for part in terms[1].split("."):
                node = node[part]
            return node
        if name == "container_volumes":
            block = container_volumes(applications, APP, *terms, render_jinja=render)
            return f"\n{block}" if block else ""
        if name == "compose_volumes":
            return compose_volumes(
                applications,
                APP,
                deployment_mode=mode,
                storage={"backend": "nfs" if mode == "swarm" else "local"},
                dir_var_lib="/var/lib/infinito",
                render_jinja=render,
            )
        if name == "container_depends_on":
            extra = kwargs["extra"]
            return dump_yaml_str({"depends_on": extra}).rstrip() if extra else ""
        return ""

    env.globals["lookup"] = lookup
    return env


def _render(template: str, config: dict, mode: str) -> str:
    """Args:
        template: path of the template below the role.
        config: the role's merged config.
        mode: the deployment mode.

    Returns:
        The rendered template, every variable the switch does not decide
        standing for itself.
    """
    source = read_text(str(ROLE / template))
    env = _environment(config, mode)
    names = meta.find_undeclared_variables(env.parse(source)) - {"lookup"}
    return env.from_string(source).render(
        {
            **{name: name for name in names},
            "application_id": APP,
            "AGENT_ORCHESTRATOR_PUBLICLY_REACHABLE": False,
            "AGENT_ORCHESTRATOR_ENGINE_SOCKET": ENGINE_SOCKET,
            SWITCH: _enabled(config),
        }
    )


class TestSocketProxySwitch(unittest.TestCase):
    def setUp(self) -> None:
        self.configs = {_enabled(config): config for config in _variants()}

    def _compose(self, enabled: bool, mode: str) -> tuple[str, dict]:
        text = _render(ROLE_FILE_TEMPL_COMPOSE, self.configs[enabled], mode)
        return text, load_yaml_str(text)

    def test_the_variants_deploy_both_positions(self) -> None:
        self.assertEqual(set(self.configs), {True, False})

    def test_switched_off_nothing_of_the_proxy_is_left(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                text, stack = self._compose(False, mode)
                self.assertNotIn(DOCKER_SOCKET, text)
                self.assertNotIn(ENGINE_VOLUME, text)
                self.assertNotIn(PROXY, text)
                self.assertEqual(list(stack["services"]), ["agent-orchestrator"])
                self.assertNotIn("depends_on", stack["services"]["agent-orchestrator"])
                self.assertIn("state", stack["volumes"])

    def test_switched_on_every_part_of_the_proxy_is_there(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                _, stack = self._compose(True, mode)
                server = stack["services"]["agent-orchestrator"]
                proxy = stack["services"][PROXY]
                self.assertEqual(
                    server["depends_on"], {PROXY: {"condition": "service_healthy"}}
                )
                self.assertIn(f"/var/run/{DOCKER_SOCKET}", proxy["volumes"][0])
                for service in (server, proxy):
                    self.assertIn(
                        f"{ENGINE_VOLUME}:/run/orchestrator-engine", service["volumes"]
                    )
                self.assertIn(ENGINE_VOLUME, stack["volumes"])

    def test_the_other_volumes_do_not_depend_on_the_switch(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                off = dict(self.configs[False])
                on = {
                    **off,
                    "services": {
                        **off["services"],
                        PROXY: {**off["services"][PROXY], "enabled": True},
                    },
                }
                volumes = {
                    name: load_yaml_str(_render(ROLE_FILE_TEMPL_COMPOSE, config, mode))[
                        "volumes"
                    ]
                    for name, config in (("on", on), ("off", off))
                }
                del volumes["on"][ENGINE_VOLUME]
                self.assertEqual(volumes["off"], volumes["on"])

    def test_the_server_gets_the_engine_socket_only_when_switched_on(self) -> None:
        for enabled, expected in (
            (True, [f"ENGINE_SOCKET={ENGINE_SOCKET}"]),
            (False, []),
        ):
            with self.subTest(enabled=enabled):
                rendered = _render("templates/env.j2", self.configs[enabled], "compose")
                self.assertEqual(
                    [line for line in rendered.splitlines() if "ENGINE" in line],
                    expected,
                )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
