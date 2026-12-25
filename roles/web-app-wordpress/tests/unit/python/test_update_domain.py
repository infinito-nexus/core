from __future__ import annotations

import shlex
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.templating.ansible import _trust_as_template

TASKS = PROJECT_ROOT / "roles/web-app-wordpress/tasks/08_update_domain.yml"
NEW = "https://blog.infinito.example"


def _replacement(old: str) -> tuple[bool, list[str]]:
    task = next(
        task
        for task in load_yaml_any(str(TASKS), default_if_missing=[])
        if task.get("register") == "wp_sr_domain"
    )
    variables = {
        "wp_home": {"stdout": old},
        "WORDPRESS_ADDRESS": {"home": NEW},
        "WORDPRESS_USER": "www-data",
        "WORDPRESS_CONTAINER_ADDRESS": "wordpress",
        "WORDPRESS_DOCKER_HTML_PATH": "/var/www/html",
    }
    for name, value in task["vars"].items():
        variables[name] = Templar(
            loader=DataLoader(), variables=variables
        ).template(_trust_as_template(value))
    templar = Templar(loader=DataLoader(), variables=variables)
    runs = templar.template(_trust_as_template("{{ (" + task["when"] + ") | bool }}"))
    return runs, shlex.split(templar.template(_trust_as_template(task["shell"])))


class TestUpdateDomain(unittest.TestCase):
    def test_an_old_address_is_replaced_by_the_managed_one(self):
        for old in ("http://old.example", "https://old.example:8443/blog/"):
            with self.subTest(old=old):
                runs, words = _replacement(old)
                self.assertTrue(runs)
                at = words.index("search-replace")
                self.assertEqual(words[at + 1 : at + 3], [old.rstrip("/"), NEW])

    def test_an_option_that_is_no_address_reaches_no_command(self):
        for old in (
            "",
            "https://x/$(id)",
            'https://x"; id; "',
            "https://x/`id`",
            "https://x\nid",
            "--all-tables",
        ):
            with self.subTest(old=old):
                self.assertFalse(_replacement(old)[0])

    def test_the_address_stays_one_word_of_the_command(self):
        words = _replacement("https://x/$(id) y")[1]
        self.assertIn("https://x/$(id) y", words)


if __name__ == "__main__":
    unittest.main()
