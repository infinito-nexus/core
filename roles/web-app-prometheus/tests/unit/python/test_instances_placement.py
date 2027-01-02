from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.resource_filter import resource_filter
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_VOLUMES

APPLICATION_ID = "web-app-prometheus"
ROLE = PROJECT_ROOT / "roles" / APPLICATION_ID
VOLUME = "instances"
SOURCE = "/srv/instances"


def directory_hosts(stack_host, inventory_hostname):
    """Args:
    stack_host: ``STACK_HOST`` of the play.
    inventory_hostname: the host the role runs for.

    Returns:
        The host of every task that creates the source of ``VOLUME``.
    """

    class Volume:
        source = SOURCE

    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.globals["lookup"] = lambda _kind, _role, name: (
        Volume if name == VOLUME else None
    )
    hosts = []
    for task in load_yaml_any(str(ROLE / "tasks" / "00_core.yml")):
        path = task.get("ansible.builtin.file", {}).get("path", "")
        if f"'{VOLUME}'" not in path:
            continue
        created = environment.from_string(path).render(application_id=APPLICATION_ID)
        if created == SOURCE:
            delegate = task.get("delegate_to", "{{ inventory_hostname }}")
            hosts.append(
                environment.from_string(delegate).render(
                    STACK_HOST=stack_host, inventory_hostname=inventory_hostname
                )
            )
    return hosts


class TestTheInstanceScrapeFiles(unittest.TestCase):
    def test_swarm_keeps_every_reader_on_the_stack_host(self) -> None:
        services = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
        volumes = load_yaml_any(str(ROLE / ROLE_FILE_META_VOLUMES))
        applications = {APPLICATION_ID: {"services": services}}
        readers = [mount["service"] for mount in volumes[VOLUME]["mounts"]]
        self.assertTrue(readers)
        for service in readers:
            with self.subTest(service=service):
                self.assertIs(
                    resource_filter(
                        applications, APPLICATION_ID, "stack_host", service, False
                    ),
                    True,
                )

    def test_the_deploy_creates_the_directory_on_the_stack_host(self) -> None:
        self.assertEqual(directory_hosts("manager-1", "manager-2"), ["manager-1"])


if __name__ == "__main__":
    unittest.main()
