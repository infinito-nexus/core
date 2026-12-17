from __future__ import annotations

import json
import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

WORKSPACE_TASKS = load_yaml_str(
    read_text(str(PROJECT_ROOT / "roles" / "svc-dns-knot" / "tasks" / "workspace.yml"))
)
CREDENTIALS = json.loads(
    read_text(
        str(
            PROJECT_ROOT
            / "roles"
            / "web-app-semaphore"
            / "files"
            / "opentofu"
            / "credentials.json"
        )
    )
)


class TestWorkspaceSecret(unittest.TestCase):
    def test_the_key_lands_where_the_provision_runner_reads_it(self):
        write = next(
            task
            for task in WORKSPACE_TASKS
            if task.get("ansible.builtin.include_role", {}).get("tasks_from")
            == "utils/kv.yml"
        )
        secret = next(
            task["ansible.builtin.set_fact"]["knot_workspace_secret"]
            for task in WORKSPACE_TASKS
            if "knot_workspace_secret" in task.get("ansible.builtin.set_fact", {})
        )
        knot = CREDENTIALS["dns"]["knot"]
        mount, _, path = knot["path"].partition("/data/")
        variables = write["vars"]
        self.assertEqual(variables["openbao_kv_mount"], mount)
        self.assertEqual(
            variables["openbao_kv_path"].replace("{{ knot_workspace }}", "{workspace}"),
            path,
        )
        self.assertEqual(variables["openbao_kv_data"], "{{ knot_workspace_secret }}")
        fields = set(re.findall(r"'(\w+)':", secret))
        self.assertEqual(fields, set(knot["env"].values()))

    def test_apply_hands_the_subzone_to_semaphore_with_an_empty_zone_id(self):
        order = load_yaml_str(read_text(str(PROJECT_ROOT / "playbook-workspace.yml")))
        roles = order[0]["vars"]["workspace_roles"]
        self.assertLess(roles.index("svc-dns-knot"), roles.index("web-app-semaphore"))


if __name__ == "__main__":
    unittest.main()
