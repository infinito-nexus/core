import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE_DIR = PROJECT_ROOT / "roles/web-app-grafana"
VARS = load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))


class TestBreakglassReachesTheInstanceTask(unittest.TestCase):
    """In swarm a ``container_address`` is a ``$(resolve-container-id ...)``
    subshell; a label suffix appended to it names no container, and the
    resolver refuses to run off the manager."""

    def test_no_label_is_appended_to_a_swarm_resolver_subshell(self):
        for name, value in VARS.items():
            if "labelled" in str(value):
                self.assertNotIn("container_address", str(value), name)
                self.assertNotIn("CONTAINER_ADDRESS", str(value), name)


if __name__ == "__main__":
    unittest.main()
