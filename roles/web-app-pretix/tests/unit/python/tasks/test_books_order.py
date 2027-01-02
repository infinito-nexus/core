from __future__ import annotations

import datetime as dt
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASKS = PROJECT_ROOT / "roles" / "web-app-pretix" / "tasks"


class TestBooksOrder(unittest.TestCase):
    def _accepts(self, **sync) -> bool:
        tasks = load_yaml_any(TASKS / "sync" / "pretix-erpnext.yml")
        (refusal,) = (
            task["ansible.builtin.assert"]
            for task in tasks
            if "ansible.builtin.assert" in task
        )
        templar = Templar(loader=DataLoader(), variables={"pretix_erpnext_sync": sync})
        return all(
            templar.template(trust_as_template(f"{{{{ {condition} }}}}"))
            for condition in refusal["that"]
        )

    def test_a_day_with_and_without_quotes_is_accepted(self) -> None:
        for since in ("2027-01-01", dt.date(2027, 1, 1)):
            with self.subTest(since=since):
                self.assertTrue(self._accepts(since=since, customer="Ticket sales"))

    def test_a_missing_day_and_a_missing_customer_stop_the_deploy(self) -> None:
        for since, customer in (
            ("", "Ticket sales"),
            ("soon", "Ticket sales"),
            ("2027-01-01", ""),
        ):
            with self.subTest(since=since, customer=customer):
                self.assertFalse(self._accepts(since=since, customer=customer))


if __name__ == "__main__":
    unittest.main()
