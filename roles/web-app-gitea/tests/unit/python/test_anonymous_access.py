# covers: roles/web-app-gitea/** utils/** group_vars/** templates/** roles/sys-svc-container/templates/env.j2
from __future__ import annotations

import unittest

from jinja2 import Environment, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text

ROLE_DIR = PROJECT_ROOT / "roles" / "web-app-gitea"
KEY = "GITEA__service__REQUIRE_SIGNIN_VIEW"
CONFIG_PATH = "services.gitea.configuration.service.require_signin_view"
GO_BOOLEANS = {"true": True, "1": True, "false": False, "0": False}


def rendered(value) -> str:
    """
    Args:
        value: what the inventory or the role sets.

    Returns:
        What the container gets in its environment.
    """
    line = next(
        line
        for line in read_text(str(ROLE_DIR / "templates" / "env.j2")).splitlines()
        if line.startswith(KEY)
    )
    env = Environment(autoescape=select_autoescape(default_for_string=False))
    env.globals["lookup"] = lambda *terms: {
        ("config", "web-app-gitea", CONFIG_PATH): value
    }[terms]
    return (
        env.from_string(line).render(application_id="web-app-gitea").partition("=")[2]
    )


def gitea_reads(text: str) -> tuple[bool, bool]:
    """Read the value as modules/setting/service.go of Gitea does.

    Args:
        text: the value in the environment.

    Returns:
        ``(everything needs a sign-in, expensive pages need a sign-in)``.
    """
    if text in GO_BOOLEANS:
        return GO_BOOLEANS[text], False
    if text == "expensive":
        return False, True
    raise ValueError(f"Gitea does not start with {text!r}")


class TestAnonymousAccess(unittest.TestCase):
    def test_the_inventory_can_open_or_close_everything(self) -> None:
        self.assertEqual(gitea_reads(rendered(False)), (False, False))
        self.assertEqual(gitea_reads(rendered(True)), (True, False))


if __name__ == "__main__":
    unittest.main()
