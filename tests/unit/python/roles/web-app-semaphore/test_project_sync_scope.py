from __future__ import annotations

import functools
import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

APPLICATION_ID = "web-app-semaphore"
ROLES = PROJECT_ROOT / "roles"
ROLE = ROLES / APPLICATION_ID
SYNC_TASKS = ROLE / "tasks" / "utils" / "project" / "sync.yml"
SERVICES = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_SERVICES)))
PORT = SERVICES["semaphore"]["ports"]["internal"]["http"]
CLI_TESTED_VARS = sorted(
    role / ROLE_FILE_VARS_MAIN
    for role in ROLES.iterdir()
    if role.name != APPLICATION_ID
    and (role / "files" / "test" / "test.sh").is_file()
    and (role / ROLE_FILE_VARS_MAIN).is_file()
)


class _Config(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        application_id, path = terms
        node = {"services": SERVICES}
        for part in path.split("."):
            if application_id != APPLICATION_ID or part not in node:
                raise AnsibleError(f"{application_id} has no {path}")
            node = node[part]
        return [node]


@functools.cache
def load(path):
    return DataLoader().load_from_file(str(path), trusted_as_template=True)


def project_url(leaked=None):
    """Args:
    leaked: a role's ``vars/main.yml`` that ``test-e2e-cli`` loaded with
        ``include_vars`` earlier in the play, ``None`` for none.

    Returns:
        The API URL the stop and start template sync of the destructor stage
        talks to.
    """
    variables = dict(load(ROLE / ROLE_FILE_VARS_MAIN))
    if leaked is not None:
        variables.update(load(leaked))
    variables["application_id"] = APPLICATION_ID
    spec = next(
        task["vars"]["semaphore_project_spec"]
        for task in load(SYNC_TASKS)
        if "semaphore_project_spec" in (task.get("vars") or {})
    )
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        return _Config() if name == "config" else real_get(name, *args, **kwargs)

    with mock.patch.object(lookup_loader, "get", side_effect=get):
        return Templar(loader=DataLoader(), variables=variables).template(spec["url"])


class TestProjectSyncScope(unittest.TestCase):
    def test_url_targets_semaphore_without_leaked_vars(self) -> None:
        self.assertEqual(project_url(), f"http://127.0.0.1:{PORT}/api")

    def test_url_survives_the_stalwart_vars_the_cli_tests_load(self) -> None:
        self.assertEqual(
            project_url(ROLES / "web-app-stalwart" / ROLE_FILE_VARS_MAIN),
            f"http://127.0.0.1:{PORT}/api",
        )

    def test_url_survives_every_cli_tested_role_vars(self) -> None:
        self.assertTrue(CLI_TESTED_VARS)
        for leaked in CLI_TESTED_VARS:
            with self.subTest(role=leaked.parent.parent.name):
                self.assertEqual(project_url(leaked), f"http://127.0.0.1:{PORT}/api")


if __name__ == "__main__":
    unittest.main()
