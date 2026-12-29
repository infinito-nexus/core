# covers: tasks/utils/vhost/retire.yml roles/web-app-bigbluebutton/tasks/00_core/manager_ops.yml roles/web-app-bigbluebutton/meta/** roles/web-app-jitsi/tasks/02_manager_ops.yml roles/web-app-jitsi/meta/**
from __future__ import annotations

import unittest
import unittest.mock as mock

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.template import Templar

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_DOMAINS, ROLE_FILE_META_SERVICES
from utils.templating.ansible import _trust_as_template

RETIRE = "utils/vhost/retire.yml"
SERVERS = "/etc/nginx/servers"
PRIMARY = "example.org"
RENAMED = {
    "web-app-bigbluebutton": "00_core/manager_ops.yml",
    "web-app-jitsi": "02_manager_ops.yml",
}


def _former_domain(role: str) -> str:
    """
    Args:
        role: a role that includes the shared task file.

    Returns:
        The former address the role hands over.
    """
    tasks = load_yaml_any(str(PROJECT_ROOT / "roles" / role / "tasks" / RENAMED[role]))
    (value,) = (
        task["vars"]["former_domain"]
        for task in tasks
        if task.get("include_tasks") == RETIRE
    )
    services = load_yaml_any(
        str(PROJECT_ROOT / "roles" / role / ROLE_FILE_META_SERVICES)
    )

    def config(terms, variables, **_kwargs):
        node = {"services": services}
        for key in terms[1].split("."):
            node = node[key]
        return [node]

    return _render(value, {"config": config}, application_id=role)


def _render(expression: str, lookups: dict, **variables):
    """
    Args:
        expression: the template of a task.
        lookups: lookup name mapped to the function that answers it.
        variables: the variables of the play.

    Returns:
        The rendered value.
    """

    def get(name, *_args, **_kwargs):
        return mock.Mock(run=lookups[name])

    templar = Templar(
        loader=DataLoader(), variables={"DOMAIN_PRIMARY": PRIMARY, **variables}
    )
    with mock.patch.object(lookup_loader, "get", side_effect=get):
        return templar.template(_trust_as_template(expression))


def _removed(former: str, served: list[str]) -> list[str]:
    """
    Args:
        former: the former address.
        served: every address the host serves.

    Returns:
        The files the shared task removes.
    """
    (task,) = load_yaml_any(str(PROJECT_ROOT / "tasks" / RETIRE))
    variables = {"former_domain": former, "CURRENT_PLAY_DOMAINS_ALL": served}
    if not _render("{{ " + task["when"] + " }}", {}, **variables):
        return []
    return [
        _render(
            task["ansible.builtin.file"]["path"],
            {"nginx": lambda terms, variables, **_kwargs: [SERVERS]},
            **variables,
            **{task["loop_control"]["loop_var"]: item},
        )
        for item in task["loop"]
    ]


class TestRetire(unittest.TestCase):
    def test_a_renamed_role_removes_its_former_address_and_no_other(self) -> None:
        for role in RENAMED:
            with self.subTest(role=role):
                (current,) = load_yaml_any(
                    str(PROJECT_ROOT / "roles" / role / ROLE_FILE_META_DOMAINS)
                )["canonical"]
                now = _render(current, {})
                former = _former_domain(role)
                self.assertNotEqual(now, former)
                self.assertEqual(
                    [
                        f"{SERVERS}/{protocol}/{former}.conf"
                        for protocol in ("http", "https")
                    ],
                    _removed(former, [now]),
                )

    def test_an_address_the_host_still_serves_stays(self) -> None:
        for role in RENAMED:
            with self.subTest(role=role):
                former = _former_domain(role)
                self.assertEqual([], _removed(former, [former]))


if __name__ == "__main__":
    unittest.main()
