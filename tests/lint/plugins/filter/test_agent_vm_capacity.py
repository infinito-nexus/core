import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

CAPACITY_TASKS = PROJECT_ROOT / "roles/svc-ai-agent-broker/tasks/utils/vm/capacity.yml"


class TestAgentVmProblems(unittest.TestCase):
    def test_deploy_checks_the_contract_before_the_capacity(self):
        tasks = load_yaml_any(str(CAPACITY_TASKS), default_if_missing=[])
        names = [task.get("name", "") for task in tasks]
        contract = names.index(
            "🛑 Refuse an agent VM workspace that breaks the workspace contract"
        )
        capacity = names.index(
            "🛑 Refuse a VM host that cannot hold the warm pool and the running agents"
        )
        self.assertLess(contract, capacity)
        self.assertLess(
            names.index(
                "📋 Collect the agent configs {{ inventory_hostname }} may serve"
            ),
            contract,
        )


if __name__ == "__main__":
    unittest.main()
