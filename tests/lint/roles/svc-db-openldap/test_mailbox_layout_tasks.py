import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE_DIR = PROJECT_ROOT / "roles/svc-db-openldap"
LAYOUT = load_yaml_any(str(ROLE_DIR / "tasks/06_mailbox.yml"))
SEED_TASKS = "mailbox.yml"


def _index(tasks, needle):
    return next(
        index
        for index, task in enumerate(tasks)
        if needle in str(task.get("ldap_entries", {}).get("entries", ""))
    )


def _flatten(tasks):
    for task in tasks:
        yield task
        yield from _flatten(task.get("block", []))


def _seed_includes(tasks):
    return [
        task
        for task in _flatten(tasks)
        if task.get("ansible.builtin.include_role", {}).get("tasks_from") == SEED_TASKS
    ]


class TestMailboxLayoutTasks(unittest.TestCase):
    def test_the_current_external_address_is_kept_before_the_mailbox_replaces_it(self):
        keep = _index(LAYOUT, "openldap_current_mail_secondary_entries")
        rewrite = _index(LAYOUT, "openldap_mailbox_entries")
        self.assertLess(keep, rewrite)
        self.assertEqual(LAYOUT[keep]["ldap_entries"]["state"], "missing")
        self.assertEqual(LAYOUT[rewrite]["ldap_entries"]["state"], "exact")

    def test_the_timer_seed_starts_only_after_the_layout_is_applied(self):
        seeds = _seed_includes(LAYOUT)
        self.assertGreater(
            LAYOUT.index(seeds[0]), _index(LAYOUT, "openldap_mailbox_entries")
        )


if __name__ == "__main__":
    unittest.main()
