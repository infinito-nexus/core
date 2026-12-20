from __future__ import annotations

import re
import unittest
from typing import TYPE_CHECKING

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_TESTS, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from pathlib import Path

_ENV_TEMPLATE = "templates/test.env.j2"
_SWARM_EXTRAS = PROJECT_ROOT / "inventories" / "development" / "swarm.yml"
_CONTROLLER_CHECKOUT = "{{ lookup('path_absolute') }}"


def _load(path: Path) -> dict:
    """
    Args:
        path: a YAML file that may be absent.

    Returns:
        Its mapping, empty when the file is absent or empty.
    """
    if not path.is_file():
        return {}
    return load_yaml_any(str(path)) or {}


def host_side_cli_roles() -> list[tuple[str, str, dict]]:
    """
    Returns:
        ``(role, test.env.j2 text, vars/main.yml mapping)`` for every role
        whose CLI test may run on a deployed host, i.e. every role with a
        ``test.env.j2`` whose ``meta/tests.yml`` does not set
        ``cli.controller_only``.
    """
    roles = []
    for role_dir in sorted((PROJECT_ROOT / "roles").iterdir()):
        template = role_dir / _ENV_TEMPLATE
        if not template.is_file():
            continue
        cli = _load(role_dir / ROLE_FILE_META_TESTS).get("cli") or {}
        if cli.get("controller_only"):
            continue
        roles.append(
            (
                role_dir.name,
                read_text(str(template)),
                _load(role_dir / ROLE_FILE_VARS_MAIN),
            )
        )
    return roles


class TestCliTestEnvNodeCheckout(unittest.TestCase):
    def test_no_host_side_env_renders_the_controller_playbook_dir(self) -> None:
        offenders = [
            role
            for role, template, _role_vars in host_side_cli_roles()
            if re.search(r"\bplaybook_dir\b", template)
        ]
        self.assertEqual(
            offenders,
            [],
            f"{_ENV_TEMPLATE} renders playbook_dir, the controller's checkout, "
            "for a test that runs on the deployed host; swarm nodes keep theirs "
            "elsewhere. Render a role var defaulting to "
            f"{_CONTROLLER_CHECKOUT} and override it in {_SWARM_EXTRAS.name}.",
        )

    def test_every_controller_checkout_var_is_overridden_for_swarm(self) -> None:
        swarm_extras = _load(_SWARM_EXTRAS)
        missing = [
            f"{role}: {name}"
            for role, template, role_vars in host_side_cli_roles()
            for name, value in role_vars.items()
            if value == _CONTROLLER_CHECKOUT
            and re.search(rf"\b{re.escape(name)}\b", template)
            and name not in swarm_extras
        ]
        self.assertEqual(
            missing,
            [],
            f"{_ENV_TEMPLATE} hands the controller checkout to a test running on "
            f"the deployed host, but {_SWARM_EXTRAS} does not point it at the "
            "node checkout INFINITO_NODE_SRC_DIR.",
        )


if __name__ == "__main__":
    unittest.main()
