import json
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

SCRIPT = PROJECT_ROOT / "roles/web-app-keycloak/files/shell/ensure_realm_user.sh"
CALLER = PROJECT_ROOT / "roles/web-app-keycloak/tasks/update/06_users/realm.yml"
USER_ID = "0f0e0d0c-0b0a-0908-0706-050403020100"
PASSWORDS = (
    "S3cr3t with space",
    "S3cr3t'single\"double",
    "S3cr3t$HOME$(id)`id`",
    "S3cr3t\\back\\slash",
    "S3cr3t trailing  ",
)


class TestRealmUserCaller(unittest.TestCase):
    def _task(self) -> dict:
        return next(
            task
            for task in load_yaml_any(str(CALLER))
            if "ensure_realm_user.sh" in task["ansible.builtin.shell"]["cmd"]
        )

    def test_the_caller_hands_the_credential_on_stdin(self) -> None:
        environment = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        environment.filters["to_json"] = json.dumps
        for password in PASSWORDS:
            with self.subTest(password=password):
                rendered = environment.from_string(
                    self._task()["ansible.builtin.shell"]["stdin"]
                ).render(item={"value": {"password": password}})
                self.assertEqual(json.loads(rendered)["value"], password)
                self.assertNotIn("\n", rendered)

    def test_the_caller_environment_carries_no_password(self) -> None:
        environment = self._task()["environment"]
        self.assertNotIn("password", " ".join(map(str, environment.values())))
        self.assertNotIn("PASSWORD", " ".join(environment))


if __name__ == "__main__":
    unittest.main()
