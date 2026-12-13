import importlib
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-peertube.test_rbac_channels"
)
PROVISION = _unit.PROVISION
RBAC = _unit.RBAC


def _api_task():
    return next(task for task in PROVISION if "rbac/provision.py" in str(task))


class TestPeertubeRbacSplitsByChannel(unittest.TestCase):
    def test_a_transient_api_failure_is_retried_then_named_after_the_hook(self):
        """One unprovisionable member must not block the link and the demotions."""
        task = _api_task()
        self.assertGreaterEqual(task["retries"], 1)
        self.assertFalse([t for t in PROVISION if "ansible.builtin.fail" in t])
        hook = next(
            i
            for i, t in enumerate(RBAC)
            if "rbac/sync.yml" in str(t.get("ansible.builtin.include_tasks", ""))
        )
        failure = next(i for i, t in enumerate(RBAC) if "ansible.builtin.fail" in t)
        self.assertGreater(failure, hook)


if __name__ == "__main__":
    unittest.main()
