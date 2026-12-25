# covers: roles/web-app-snipe-it/tasks/00_core.yml
# covers: roles/web-app-snipe-it/tasks/utils/profile_guard.yml
# covers: roles/web-app-snipe-it/tests/integration/python/fixtures/container.sh
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-snipe-it"
CONTAINER = Path(__file__).parent / "fixtures" / "container.sh"
REPLACED = "the new image is built"
FILLED = '{"ldap_phone_field": 3}'


def _steps_before_the_build() -> list[dict]:
    """Returns:
    The tasks of the role from its once flag up to the staging of the build context.
    """
    steps = []
    for task in load_yaml_any(str(ROLE / "tasks" / "00_core.yml"))[1:]:
        if "stack_host_copy" in task:
            break
        steps.append(task)
    return steps


def _deploy(at_risk: str, installed: bool = True) -> tuple[int, str]:
    """Args:
        at_risk: what the count of the accounts at risk answers.
        installed: False on a host where no Snipe-IT runs.

    Returns:
        The exit code and the output of the play.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "at_risk").write_text(at_risk, encoding="utf-8")
        (root / "installed").write_text("0" if installed else "1", encoding="utf-8")
        (root / "utils").symlink_to(ROLE / "tasks" / "utils")
        (root / "files").symlink_to(ROLE / "files")
        run = play_with_fake_container(
            root,
            CONTAINER,
            [*_steps_before_the_build(), {"ansible.builtin.debug": {"msg": REPLACED}}],
            {
                "application_id": "web-app-snipe-it",
                "DEMO": False,
                "IS_STACK_HOST": True,
                "SNIPE_IT_CONTAINER_ADDRESS": "snipe-it",
                "SNIPE_IT_LDAP_ENABLED": True,
                "SNIPE_IT_LDAP_PROFILE_USER_COLUMNS": {"ldap_phone_field": "phone"},
                "SNIPE_IT_LDAP_SETTINGS": {"ldap_phone_field": "telephonenumber"},
                "SNIPE_IT_PROFILE_LOSS_CONFIRMED": False,
                "SNIPE_IT_RBAC_PROTECTED_USERNAMES": ["administrator"],
            },
        )
    return run["rc"], run["output"]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestProfileGuard(unittest.TestCase):
    def test_filled_fields_stop_the_deploy_before_the_build(self) -> None:
        code, output = _deploy(FILLED)

        self.assertNotEqual(code, 0, output)
        self.assertIn("ldap_phone_field", output)
        self.assertNotIn(REPLACED, output)

    def test_empty_fields_and_a_first_installation_pass(self) -> None:
        for at_risk, installed in (("{}", True), (FILLED, False)):
            with self.subTest(at_risk=at_risk, installed=installed):
                code, output = _deploy(at_risk, installed)

                self.assertEqual(code, 0, output)
                self.assertIn(REPLACED, output)


if __name__ == "__main__":
    unittest.main()
