from __future__ import annotations

import ast
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-svc-assistant"
GUARD = "ASSISTANT_MODELS_NAMED"
UNNAMED = {"end_user": "", "consultant": "", "embedding": ""}


def named(models: dict) -> bool:
    """Render the role's guard for *models*.

    Args:
        models: model role (``end_user``, ``consultant``, ``embedding``) to reference.
    """
    expression = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))[GUARD]
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    return ast.literal_eval(env.from_string(expression).render(ASSISTANT_MODELS=models))


class TestModelGuard(unittest.TestCase):
    def test_no_named_model_keeps_the_role_off(self) -> None:
        self.assertFalse(named(UNNAMED))

    def test_a_blank_reference_names_no_model(self) -> None:
        self.assertFalse(named({**UNNAMED, "end_user": "  "}))

    def test_any_named_model_runs_the_role_into_the_pin_check(self) -> None:
        self.assertTrue(named({**UNNAMED, "embedding": "assistant-embedding:1.0.0"}))


if __name__ == "__main__":
    unittest.main()
