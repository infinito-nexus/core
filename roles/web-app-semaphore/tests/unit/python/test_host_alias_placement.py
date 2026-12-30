# covers: roles/web-app-semaphore/** roles/web-app-semaphore/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import copy
import unittest

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    select_autoescape,
)

from plugins.filter.resource_filter import resource_filter
from plugins.filter.swarm.deploy import swarm_deploy, swarm_deploy_replicas
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)
from utils.roles.meta_lookup import iter_roles_with_placement

APPLICATION_ID = "web-app-semaphore"
ROLE = PROJECT_ROOT / "roles" / APPLICATION_ID
SERVICES = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_SERVICES)))
VARIABLES = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
COMPOSE = read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE))
HOST_ALIAS = "host.docker.internal"
STACK_HOST_NODE = "mgr-01"
STACK_HOST_PIN = f"node.hostname == {STACK_HOST_NODE}"
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": (
        "{% include 'roles/sys-svc-container/templates/deploy.yml.j2' %}\n"
    ),
}


def platform_runners(variables=VARIABLES):
    """Args:
    variables: the parsed ``vars/main.yml``.

    Returns:
        ``SEMAPHORE_PLATFORM_RUNNERS_ACTIVE`` with every platform runner on.
    """
    return [
        {
            "key": entry["key"],
            "service": entry["service"].replace(
                "{{ SEMAPHORE_RUNNER_SERVICE }}", variables["SEMAPHORE_RUNNER_SERVICE"]
            ),
        }
        for entry in variables["SEMAPHORE_PLATFORM_RUNNERS"]
    ]


def render_swarm(services=SERVICES):
    """Args:
    services: the parsed ``meta/services.yml``, possibly planted.

    Returns:
        The swarm stack file of the role, with the real ``deploy.yml.j2`` and
        ``resource_filter`` and a stub for every lookup the placement does not
        read; ``container_extra_hosts`` answers the host alias exactly when
        the caller asks for it.
    """
    applications = {APPLICATION_ID: {"services": services}}

    def lookup(name, *terms, **kwargs):
        if name == "applications":
            return applications
        if name == "compose_replicas":
            return "replicas: 1"
        if name == "roles_with_placement":
            return iter_roles_with_placement(terms[0])
        if name == "container_extra_hosts" and kwargs.get("host_alias"):
            return f'extra_hosts:\n  - "{HOST_ALIAS}:host-gateway"'
        if name == "container_image":
            return f'image: "{terms[1]}"'
        return ""

    environment = Environment(
        loader=ChoiceLoader(
            [DictLoader(INCLUDES), FileSystemLoader(str(PROJECT_ROOT))]
        ),
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    environment.globals["lookup"] = lookup
    environment.filters["bool"] = bool
    environment.filters["resource_filter"] = resource_filter
    environment.filters["swarm_restart_condition"] = str
    environment.filters["swarm_deploy"] = swarm_deploy
    environment.filters["swarm_deploy_replicas"] = swarm_deploy_replicas
    text = environment.from_string(COMPOSE).render(
        application_id=APPLICATION_ID,
        compose_mode="swarm",
        groups={},
        RUNTIME="local",
        STACK_HOST_NODE=STACK_HOST_NODE,
        DOCKER_RESTART_POLICY="unless-stopped",
        RESOURCE_CPUS="1",
        RESOURCE_HOST_CPUS="8",
        RESOURCE_MEM_LIMIT="1g",
        RESOURCE_MEM_RESERVATION="256m",
        RESOURCE_PIDS_LIMIT="512",
        SEMAPHORE_SERVICE="semaphore",
        SEMAPHORE_RUNNER_SERVICE=VARIABLES["SEMAPHORE_RUNNER_SERVICE"],
        SEMAPHORE_RUNNER_BUILD_ARGS={},
        SEMAPHORE_PLATFORM_RUNNERS_ACTIVE=platform_runners(),
        SEMAPHORE_EXPORT_RUNNER_SERVICE=VARIABLES["SEMAPHORE_EXPORT_RUNNER_SERVICE"],
        SEMAPHORE_EXPORT_RUNNER_ENABLED=True,
        SEMAPHORE_EGRESS_SERVICE=VARIABLES["SEMAPHORE_EGRESS_SERVICE"],
        SEMAPHORE_EGRESS_BUILD_DIR="/opt/compose/semaphore/egress",
        SEMAPHORE_EGRESS_BUILD_ARGS={},
    )
    return load_yaml_str(text)["services"]


def host_alias_services(services=SERVICES):
    """Args:
    services: the parsed ``meta/services.yml``, possibly planted.

    Returns:
        ``{service: placement constraints}`` of every rendered service whose
        ``host.docker.internal`` resolves to the gateway of the node it runs on.
    """
    return {
        name: ((entry.get("deploy") or {}).get("placement") or {}).get(
            "constraints", []
        )
        for name, entry in render_swarm(services).items()
        if any(
            str(host).startswith(f"{HOST_ALIAS}:")
            for host in entry.get("extra_hosts") or []
        )
    }


def placement_findings(services=SERVICES):
    """Args:
    services: the parsed ``meta/services.yml``, possibly planted.

    Returns:
        Every service that reaches the stack host as ``host.docker.internal``
        while swarm may place it on another node.
    """
    return [
        f"{name} reaches {HOST_ALIAS} but swarm may place it off the stack host"
        for name, constraints in sorted(host_alias_services(services).items())
        if STACK_HOST_PIN not in constraints
    ]


class TestHostAliasPlacement(unittest.TestCase):
    def test_the_app_control_and_workspaces_runners_reach_the_host_alias(self):
        self.assertLessEqual(
            {"task-runner", "workspaces-runner"}, set(host_alias_services())
        )

    def test_every_service_reaching_the_host_alias_runs_on_the_stack_host(self):
        self.assertEqual(placement_findings(), [])

    def test_negative_control_an_unpinned_task_runner_is_reported(self):
        services = copy.deepcopy(SERVICES)
        services["task-runner"].pop("stack_host", None)
        self.assertEqual(
            placement_findings(services),
            [
                (
                    f"task-runner reaches {HOST_ALIAS} "
                    "but swarm may place it off the stack host"
                )
            ],
        )


if __name__ == "__main__":
    unittest.main()
