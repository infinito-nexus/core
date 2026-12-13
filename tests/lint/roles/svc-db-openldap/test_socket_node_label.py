import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

CORE = PROJECT_ROOT / "roles/svc-db-openldap/tasks/00_core.yml"
LABEL_ADD = "container node update --label-add {{ LDAP.SERVER.NODE_LABEL }}=true"


def _index(tasks, predicate):
    return next(index for index, task in enumerate(tasks) if predicate(task))


def _is_label(task):
    return LABEL_ADD in str(task.get("ansible.builtin.command", ""))


class TestSocketNodeLabelOrder(unittest.TestCase):
    def test_the_node_is_labelled_before_the_stack_starts(self):
        tasks = load_yaml_any(str(CORE), default_if_missing=[])
        docker = _index(
            tasks, lambda task: task.get("include_tasks") == "01_docker.yml"
        )
        self.assertLess(_index(tasks, _is_label), docker)


if __name__ == "__main__":
    unittest.main()
