from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASKS = PROJECT_ROOT / "roles" / "web-app-openproject" / "tasks"


class TestZammadProjects(unittest.TestCase):
    def _projects(self, rules: list[dict[str, str]]) -> dict[str, dict[str, str]]:
        tasks = load_yaml_any(TASKS / "sync" / "zammad-openproject.yml")
        (given,) = (
            task["vars"]
            for task in tasks
            if "openproject_integration" in task.get("vars", {})
        )
        templar = Templar(
            loader=DataLoader(),
            variables={
                "openproject_zammad_sync": {"rules": rules},
                "openproject_zammad_projects": trust_as_template(
                    given["openproject_zammad_projects"]
                ),
            },
        )
        return templar.template(
            trust_as_template(given["openproject_integration"]["projects"])
        )

    def test_a_name_one_rule_gives_counts_for_every_rule_of_the_project(self) -> None:
        named = {"project": "garden", "tag": "development", "name": "Garden"}
        plain = {"project": "garden", "group": "Workshop"}
        for rules in ([named, plain], [plain, named]):
            with self.subTest(rules=rules):
                self.assertEqual(self._projects(rules)["garden"]["name"], "Garden")

    def test_a_project_without_a_name_is_still_asked_for(self) -> None:
        rules = [{"project": "garden", "tag": "a"}, {"project": "shed", "tag": "b"}]
        self.assertEqual(set(self._projects(rules)), {"garden", "shed"})


class TestZammadGroups(unittest.TestCase):
    def _order(self, rules: list[dict[str, str]]) -> tuple[list[str], bool]:
        tasks = load_yaml_any(TASKS / "sync" / "zammad-openproject.yml")
        (order,) = (
            task["ansible.builtin.set_fact"]["zammad_integration"]
            for task in tasks
            if "zammad_integration" in task.get("ansible.builtin.set_fact", {})
        )
        templar = Templar(
            loader=DataLoader(),
            variables={"openproject_zammad_sync": {"rules": rules}},
        )
        groups, every = (
            templar.template(trust_as_template(order[key]))
            for key in ("groups", "every_group")
        )
        return groups, every

    def test_only_a_rule_without_a_group_asks_for_every_group(self) -> None:
        grouped = {"project": "garden", "group": "Workshop"}
        tagged = {"project": "garden", "tag": "development"}
        for rules, wanted in (
            ([], ([], False)),
            ([grouped, grouped], (["Workshop"], False)),
            ([grouped, tagged], (["Workshop"], True)),
        ):
            with self.subTest(rules=rules):
                self.assertEqual(self._order(rules), wanted)


if __name__ == "__main__":
    unittest.main()
