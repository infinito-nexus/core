import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE_DIR = PROJECT_ROOT / "roles/web-app-keycloak"
UPDATE_ROUTINES = load_yaml_any(
    str(ROLE_DIR / "tasks/03_manager_ops/update_routines.yml")
)
EMAIL_POLICY = load_yaml_any(str(ROLE_DIR / "tasks/update/14_email_policy.yml"))


def layout_gate() -> int:
    return next(
        index
        for index, task in enumerate(EMAIL_POLICY)
        if "kc_email_mailbox_layout" in task.get("ansible.builtin.set_fact", {})
    )


def layout_block() -> int:
    return next(
        index
        for index, task in enumerate(EMAIL_POLICY)
        if any(
            child.get("ansible.builtin.include_role", {}).get("tasks_from")
            == "06_mailbox.yml"
            for child in task.get("block", [])
        )
    )


class TestLdapUserObjectClasses(unittest.TestCase):
    def test_every_mailbox_deploy_attaches_the_class_before_the_federation_needs_it(
        self,
    ):
        includes = [task.get("include_tasks", "") for task in UPDATE_ROUTINES]
        policy = next(i for i, path in enumerate(includes) if "14_email_policy" in path)
        federation = next(
            i for i, path in enumerate(includes) if "03_ldap/shared" in path
        )
        self.assertLess(policy, federation)
        self.assertLess(layout_gate(), layout_block())


if __name__ == "__main__":
    unittest.main()
