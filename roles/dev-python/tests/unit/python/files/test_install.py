import tomllib
import unittest

import jinja2

from plugins.lookup.requires_python import LookupModule as RequiresPythonLookup
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

ROLE_TASKS = PROJECT_ROOT / "roles/dev-python/tasks/00_core.yml"


class TestBoundsFromRequiresPython(unittest.TestCase):
    def test_the_role_renders_requires_python_from_pyproject(self) -> None:
        task = next(
            task
            for task in load_yaml_str(read_text(str(ROLE_TASKS)))
            if "ansible.builtin.script" in task
        )
        expression = task["environment"]["DEV_PYTHON_REQUIRES"]

        def lookup(name: str, *terms: str) -> str:
            return {"requires_python": RequiresPythonLookup}[name]().run(list(terms))[0]

        environment = jinja2.Environment(
            autoescape=jinja2.select_autoescape(default_for_string=False)
        )
        environment.globals["lookup"] = lookup
        spec = tomllib.loads(read_text(str(PROJECT_ROOT / "pyproject.toml")))[
            "project"
        ]["requires-python"]
        self.assertEqual(environment.from_string(expression).render(), spec)


if __name__ == "__main__":
    unittest.main()
