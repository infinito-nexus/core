import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROUTINES = (
    PROJECT_ROOT / "roles/web-app-keycloak/tasks/03_manager_ops/update_routines.yml"
)
TRUST = "tasks/update/06_users/email/federated.yml"
SETTINGS = "tasks/update/01_settings.yml"


def trust_precedes_settings(tasks: list[dict]) -> bool:
    """Whether the directory trust runs before the settings converge turns verifyEmail on.

    Args:
        tasks: the update routines, in include order.
    """
    includes = [str(task.get("include_tasks", "")) for task in tasks]
    position = {
        name: next(i for i, include in enumerate(includes) if include.endswith(name))
        for name in (TRUST, SETTINGS)
    }
    return position[TRUST] < position[SETTINGS]


class TestDirectoryTrustOrder(unittest.TestCase):
    def setUp(self):
        self.tasks = load_yaml_any(str(ROUTINES))

    def test_the_trust_runs_before_verify_email_turns_on(self):
        self.assertTrue(trust_precedes_settings(self.tasks))

    def test_a_trust_after_the_settings_converge_fails_the_check(self):
        trust = next(
            t for t in self.tasks if str(t.get("include_tasks", "")).endswith(TRUST)
        )
        swapped = [t for t in self.tasks if t is not trust] + [trust]
        self.assertFalse(trust_precedes_settings(swapped))


if __name__ == "__main__":
    unittest.main()
