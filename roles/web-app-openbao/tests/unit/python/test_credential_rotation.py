from __future__ import annotations

import json
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"
TASKS_DIR = ROLE_DIR / "tasks"


def _bind_any(name: str, application_id: str, port: str) -> str:
    if name != "bind_any":
        raise KeyError(name)
    return f"{application_id}:{port}"


HCL_CONTEXT = {
    "application_id": "web-app-openbao",
    "lookup": _bind_any,
    "OPENBAO_LOG_LEVEL": "info",
    "OPENBAO_DATA_DOCKER": "/openbao/file",
    "OPENBAO_NAME": "openbao",
    "container_port": "8200",
    "OPENBAO_SEAL_KEY_ID": "0123456789abcdef",
    "OPENBAO_TRUSTED_PROXIES": ["192.0.2.1"],
    "OPENBAO_SEAL_KEY_PREVIOUS_ID": "fedcba9876543210",
    "OPENBAO_BASE_URL": "https://bao.example.com",
    "OPENBAO_AUDIT_PATH": "stdout",
}

ENV_CONTEXT = {
    "OPENBAO_SEAL_KEY": "current-key",
    "OPENBAO_SEAL_KEY_PREVIOUS": "previous-key",
    "container_port": "8200",
}


def jinja_env(searchpath) -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(searchpath)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    env.filters["dotenv_quote"] = lambda value: f'"{value}"'
    env.filters["to_json"] = json.dumps
    return env


def leaf_tasks_of(name: str) -> list[dict]:
    """Leaf tasks of a file, each carrying the conditions it inherits.

    A guard shared by consecutive siblings lives on a `block:`, so a leaf's
    own `when:` is only part of what gates it. Ansible prepends the parent's
    conditions, and so does this.

    Returns: leaves whose `when` is the accumulated condition list, absent
    when nothing gates the task.
    """

    def walk(tasks: list[dict], inherited: list[str]) -> list[dict]:
        leaves: list[dict] = []
        for task in tasks or []:
            own = task.get("when", [])
            own = [own] if isinstance(own, str) else list(own)
            conditions = inherited + own
            if isinstance(task.get("block"), list):
                leaves.extend(walk(task["block"], conditions))
                continue
            leaf = {k: v for k, v in task.items() if k != "when"}
            if conditions:
                leaf["when"] = conditions
            leaves.append(leaf)
        return leaves

    return walk(load_yaml_any(str(TASKS_DIR / name)), [])


class TestSealStanzaRotation(unittest.TestCase):
    def _render(self, rotating: bool) -> str:
        env = jinja_env(ROLE_DIR / "templates")
        return env.get_template("openbao.hcl.j2").render(
            OPENBAO_SEAL_ROTATING=rotating, **HCL_CONTEXT
        )

    def test_the_previous_key_is_offered_while_the_keys_differ(self):
        rendered = self._render(True)
        self.assertIn('previous_key_id = "fedcba9876543210"', rendered)
        self.assertIn('previous_key    = "env://OPENBAO_SEAL_KEY_PREVIOUS"', rendered)

    def test_no_previous_key_is_offered_on_a_first_deploy(self):
        rendered = self._render(False)
        self.assertNotIn("previous_key", rendered)
        self.assertIn('current_key_id = "0123456789abcdef"', rendered)


class TestEnvCarriesThePreviousKey(unittest.TestCase):
    """The shared sys-svc-container include needs a live Ansible context.

    Only the role's own lines are rendered here; the include is dropped, which
    leaves the conditional under test intact.
    """

    def _render(self, rotating: bool) -> str:
        source = read_text(str(ROLE_DIR / "templates/env.j2"))
        body = "\n".join(
            line for line in source.splitlines() if "{% include" not in line
        )
        env = jinja_env(ROLE_DIR / "templates")
        return env.from_string(body).render(
            OPENBAO_SEAL_ROTATING=rotating, **ENV_CONTEXT
        )

    def test_the_previous_key_reaches_the_container_while_rotating(self):
        rendered = self._render(True)
        self.assertIn('OPENBAO_SEAL_KEY_PREVIOUS="previous-key"', rendered)
        self.assertIn('OPENBAO_SEAL_KEY="current-key"', rendered)

    def test_no_previous_key_is_exported_on_a_first_deploy(self):
        rendered = self._render(False)
        self.assertNotIn("OPENBAO_SEAL_KEY_PREVIOUS", rendered)
        self.assertIn('OPENBAO_SEAL_KEY="current-key"', rendered)
