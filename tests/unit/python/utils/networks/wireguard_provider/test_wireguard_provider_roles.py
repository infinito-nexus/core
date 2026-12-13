from __future__ import annotations

import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.networks.wireguard_provider_roles import (
    COMPOSE_BASE,
    FOREIGN_CONTAINER,
    NO_COMPOSE,
    SCOPE_FLAG,
    SECOND_COMPOSE,
    SHARED_NET,
    UNDECLARED,
    role_findings,
    scope_role_refusals,
    starts_containers,
    static_findings,
)
from utils.roles.mapping import (
    ROLE_FILE_DEFAULTS_MAIN,
    ROLE_FILE_TASKS_MAIN,
    ROLE_FILE_TEMPL_COMPOSE,
)

COMPOSE = (
    f"{{% include '{COMPOSE_BASE}' %}}\n"
    "  app:\n"
    "    {% include 'roles/sys-svc-container/templates/base.yml.j2' %}\n"
    "    network_mode: host\n"
)
TASKS = (
    "- name: Flush compose up handlers and docker run notes\n"
    "  ansible.builtin.meta: flush_handlers\n"
    "# docker run --rm alpine\n"
    "- ansible.builtin.command:\n"
    "    argv: [docker, network, inspect, x]  # compose up\n"
)
DECLARED = {"local": {"subnet": "192.168.240.0/24", SCOPE_FLAG: True}}
RUNNER = "templates/runner.yml.j2"
SCRIPT = read_text(str(Path(__file__).with_name("fixtures") / "runner.sh"))


def _role(files: dict[str, str | None] | None = None) -> dict[str, str]:
    role = {ROLE_FILE_TEMPL_COMPOSE: COMPOSE, ROLE_FILE_TASKS_MAIN: TASKS}
    role.update(files or {})
    return {path: text for path, text in role.items() if text is not None}


def _kinds(files: dict[str, str], networks: dict = DECLARED) -> set[tuple[str, str]]:
    return {(found.kind, found.path) for found in role_findings(files, networks)}


class TestDeclaration(unittest.TestCase):
    def test_a_declared_role_without_foreign_containers_passes(self) -> None:
        self.assertEqual(set(), _kinds(_role()))

    def test_nothing_is_scopable_by_default(self) -> None:
        for networks in (
            {},
            {"local": {"subnet": "192.168.240.0/24"}},
            {"local": {SCOPE_FLAG: "true"}},
            {"local": {SCOPE_FLAG: False}},
        ):
            with self.subTest(networks=networks):
                self.assertEqual({(UNDECLARED, "")}, _kinds(_role(), networks))

    def test_a_shared_net_provider_is_refused(self) -> None:
        networks = {**DECLARED, "overlay": {"topology": "shared_net"}}
        self.assertEqual({(SHARED_NET, "")}, _kinds(_role(), networks))
        networks = {**DECLARED, "overlay": {"topology": "default_net"}}
        self.assertEqual(set(), _kinds(_role(), networks))

    def test_the_static_findings_ignore_the_declaration(self) -> None:
        self.assertEqual([], static_findings(_role(), {}))


class TestProjectsBesideTheCompose(unittest.TestCase):
    def test_a_role_without_compose_is_refused(self) -> None:
        self.assertEqual(
            {(NO_COMPOSE, "")}, _kinds(_role({ROLE_FILE_TEMPL_COMPOSE: None}))
        )

    def test_a_second_project_is_found_whatever_its_name(self) -> None:
        for label, text in {
            "a top-level services key": "services:\n  runner:\n    image: x\n",
            "the compose base": f"{{% include '{COMPOSE_BASE}' %}}\n",
        }.items():
            with self.subTest(label):
                found = _kinds(_role({RUNNER: text}))
                self.assertEqual({(SECOND_COMPOSE, RUNNER)}, found)
        for path in ("templates/compose.override.yml.j2", "files/docker-compose.yml"):
            with self.subTest(path=path):
                self.assertEqual(
                    {(SECOND_COMPOSE, path)}, _kinds(_role({path: "x: 1\n"}))
                )

    def test_a_template_without_services_is_no_project(self) -> None:
        files = {
            RUNNER: "runner:\n  services: 3\n# services:\n",
            "templates/env.j2": "SERVICES=a\n",
        }
        self.assertEqual(set(), _kinds(_role(files)))


class TestForeignContainers(unittest.TestCase):
    def test_every_form_of_starting_a_container_is_found(self) -> None:
        for label, text in {
            "compose v2 module": (
                "- community.docker.docker_compose_v2:\n    project_src: /opt/r\n"
            ),
            "compose module": "- docker_compose:\n    project_src: /opt/r\n",
            "container module": "- community.docker.docker_container:\n    name: x\n",
            "inline compose": "- shell: docker compose -p runner up -d\n",
            "inline run": "- command: docker run --rm alpine\n",
            "the repo's wrapper": "- command: container run --rm alpine\n",
            "docker container run": "- command: docker container run alpine\n",
            "flow argv": "- command:\n    argv: [docker, run, --rm, alpine]\n",
            "block argv": (
                "- command:\n    argv:\n      - docker\n      - run\n      - alpine\n"
            ),
            "block argv compose": (
                "- command:\n    argv:\n      - docker\n      - compose\n"
                "      - -p\n      - runner\n      - up\n"
            ),
            "a script": SCRIPT,
            "a binary from a variable": '- command: "{{ docker_bin }} run alpine"\n',
            "a binary from a variable in block argv": (
                '- command:\n    argv:\n      - "{{ bin }}"\n      - create\n'
            ),
            "a full path": "- command: /usr/bin/docker run alpine\n",
            "a host flag": "- command: docker -H tcp://x:2375 run alpine\n",
            "a context flag": "- command: docker --context=remote run alpine\n",
            "a boolean flag": "- command: podman --debug run alpine\n",
            "nerdctl": "- command: nerdctl run alpine\n",
            "the podman module": "- containers.podman.podman_container:\n    name: x\n",
            "the docker sdk": "client.containers.run('alpine', detach=True)\n",
            "a systemd unit": "[Service]\nExecStart=/usr/bin/docker run alpine\n",
            "past a quoted hash": "- shell: echo ' #' ; podman run alpine\n",
        }.items():
            with self.subTest(label):
                self.assertTrue(starts_containers(text))
                found = _kinds(_role({"tasks/runner.yml": text}))
                self.assertEqual({(FOREIGN_CONTAINER, "tasks/runner.yml")}, found)

    def test_files_beyond_tasks_are_read_like_tasks(self) -> None:
        for path in (
            ROLE_FILE_DEFAULTS_MAIN,
            "library/start.py",
            "files/agent.service",
        ):
            with self.subTest(path=path):
                found = _kinds(_role({path: "x: docker run alpine\n"}))
                self.assertEqual({(FOREIGN_CONTAINER, path)}, found)

    def test_comments_names_and_other_docker_commands_are_not_starts(self) -> None:
        self.assertFalse(starts_containers(TASKS))
        for text in (
            "{# docker run --rm alpine #}\n",
            "- command: docker ps --all\n",
            "- command: docker network inspect x\n",
            "- command: docker -H tcp://x:2375 ps\n",
            "- command: docker container ls\n",
            '- debug:\n    var: "{{ result }}"\n',
            "- shell: echo hi # docker run alpine\n",
            "client.containers.list()\n",
            "- name: compose_restart\n  debug: {}\n",
        ):
            with self.subTest(text=text):
                self.assertFalse(starts_containers(text))


class TestScopeRoleRefusals(unittest.TestCase):
    def test_every_listed_role_gets_an_entry_an_unknown_one_a_refusal(self) -> None:
        found = scope_role_refusals(["web-app-does-not-exist"])
        self.assertEqual(["web-app-does-not-exist"], list(found))
        self.assertEqual(1, len(found["web-app-does-not-exist"]))


if __name__ == "__main__":
    unittest.main()
