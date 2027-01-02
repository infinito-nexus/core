from __future__ import annotations

import unittest
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles" / "web-app-nextcloud"
FORM = {"owner": "anna", "title": "Ask us"}


def _template(text: str, **variables: object) -> object:
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(trust_as_template(text))


def _tasks_of(sync: str) -> list[dict]:
    """The tasks the role includes for one sync, found the way its loop finds them."""
    (path,) = (
        _template(
            task["ansible.builtin.include_tasks"],
            role_path=str(ROLE),
            nextcloud_sync_id=sync,
        )
        for task in load_yaml_any(ROLE / "tasks" / "03_syncs.yml")
        if "loop" in task
    )
    return load_yaml_any(Path(str(path)))


class TestFormsAreNamed(unittest.TestCase):
    def _accepts(self, sync: str, forms: list[dict]) -> bool:
        (refusal,) = (
            task["ansible.builtin.assert"]
            for task in _tasks_of(sync)
            if "ansible.builtin.assert" in task
        )
        settings = {f"{sync.replace('-', '_')}_sync": {"forms": forms}}
        return all(
            _template(f"{{{{ {condition} }}}}", **settings)
            for condition in refusal["that"]
            if "lookup" not in condition
        )

    def test_every_sync_of_the_settings_refuses_to_run_without_a_form(self) -> None:
        syncs = load_yaml(ROLE / ROLE_FILE_META_SERVICES)["nodered"]["syncs"]
        for sync in syncs:
            with self.subTest(sync=sync):
                self.assertFalse(self._accepts(sync, []))
                self.assertTrue(self._accepts(sync, [{**FORM, "group": "Service"}]))

    def test_a_form_without_a_group_never_opens_every_group_of_zammad(self) -> None:
        grouped = {**FORM, "group": "Service"}
        for forms, accepted in (
            ([grouped], True),
            ([grouped, {**FORM, "title": "Other"}], False),
            ([{**FORM, "group": ""}], False),
        ):
            with self.subTest(forms=forms):
                self.assertEqual(self._accepts("nextcloud-zammad", forms), accepted)


if __name__ == "__main__":
    unittest.main()
