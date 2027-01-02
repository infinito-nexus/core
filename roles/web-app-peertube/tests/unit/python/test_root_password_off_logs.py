from __future__ import annotations

import secrets
import unittest

from jinja2 import (
    ChainableUndefined,
    ChoiceLoader,
    DictLoader,
    Environment,
    FunctionLoader,
)

from utils.cache.files import PROJECT_ROOT, read_text

ROLE = PROJECT_ROOT / "roles/web-app-peertube"
ENV_TEMPLATE = "roles/web-app-peertube/templates/env.j2"
PASSWORD = "Pt-" + secrets.token_hex(16)


def render_env(source: str) -> dict[str, str]:
    """
    Args:
        source: the ``env.j2`` template text to render.

    Returns:
        The ``KEY=value`` pairs of the rendered environment.
    """

    def lookup(kind, *args):
        if kind == "email":
            return {"enabled": False, "from": "peertube@example.test"}
        if kind == "objstore" and args[-1] == "enabled":
            return False
        return "stub"

    env = Environment(
        loader=ChoiceLoader(
            [DictLoader({ENV_TEMPLATE: source}), FunctionLoader(lambda _name: "")]
        ),
        undefined=ChainableUndefined,
        autoescape=True,
    )
    env.filters["bool"] = bool
    env.filters["to_json"] = str
    env.filters["regex_replace"] = lambda value, *_args: value
    env.filters["dotenv_quote"] = lambda value: value
    rendered = env.get_template(ENV_TEMPLATE).render(
        application_id="web-app-peertube",
        lookup=lookup,
        PEERTUBE_ROOT_PASSWORD=PASSWORD,
    )
    pairs = (line.partition("=") for line in rendered.splitlines() if "=" in line)
    return {key: value for key, _, value in pairs}


class TestRootPasswordOffLogs(unittest.TestCase):
    def test_no_container_variable_carries_the_root_password(self) -> None:
        environment = render_env(read_text(str(ROLE / "templates/env.j2")))
        carriers = [key for key, value in environment.items() if PASSWORD in value]
        self.assertEqual(carriers, [])


if __name__ == "__main__":
    unittest.main()
