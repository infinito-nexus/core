import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT

TEMPLATE_DIR = PROJECT_ROOT / "roles/sys-ctl-alm-email/templates"

EMPTY_REPLY = "sendmail: the server sent an empty reply"

EXTERNAL_ADMINISTRATOR = {"email": "administrator@example.test", "secondary_email": ""}


def rendered_script(administrator=EXTERNAL_ADMINISTRATOR) -> str:
    """Render the alarm script.

    Args:
        administrator: the record lookup('users', 'platform_administrator') answers.
    """

    def lookup(name, *_args):
        return {
            "email": {"from": "no-reply@example.test", "timeout": "30"},
            "users": administrator,
        }[name]

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    return env.get_template("script.sh.j2").render(lookup=lookup, HOST_CS="utf-8")


class TestAlmEmailRecipient(unittest.TestCase):
    def test_the_external_policy_alerts_the_primary_address(self):
        self.assertIn("\nTo: administrator@example.test\n", rendered_script())

    def test_the_mailbox_policy_alerts_the_secondary_address(self):
        script = rendered_script(
            {
                "email": "administrator@example.test",
                "secondary_email": "admin@example.org",
            }
        )
        self.assertIn("\nTo: admin@example.org\n", script)


if __name__ == "__main__":
    unittest.main()
