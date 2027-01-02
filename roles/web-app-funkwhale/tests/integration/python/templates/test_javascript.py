# covers: roles/web-app-funkwhale/templates/javascript.js.j2 roles/sys-front-inj-javascript/templates/profile_lock.js.j2 roles/sys-front-inj-javascript/tests/integration/python/test_profile_lock.py roles/sys-front-inj-javascript/tests/unit/python/test_profile_lock.py
from __future__ import annotations

import importlib
import shutil
import unittest

from jinja2 import Environment, FunctionLoader, StrictUndefined, select_autoescape

from plugins.filter.text_filters import to_inline_js, to_one_liner
from tests.utils import PROJECT_ROOT
from utils.cache.files import read_text

LOCK = "roles/sys-front-inj-javascript/templates/profile_lock.js.j2"
BROWSER = "roles/web-app-funkwhale/tests/integration/python/templates/fixtures/browser_without_sheets.js.j2"
lock_unit = importlib.import_module(
    "roles.sys-front-inj-javascript.tests.unit.python.test_profile_lock"
)
lock_run = importlib.import_module(
    "roles.sys-front-inj-javascript.tests.integration.python.test_profile_lock"
)


def _script() -> str:
    """Returns:
    The script of the role as the injector serves it, in a browser that
    knows no constructed style sheets.
    """
    lock = lock_unit._render(lock_unit.SELECTORS, lock_unit.CATALOGUE)
    environment = Environment(
        loader=FunctionLoader(
            lambda name: (
                f"{{% raw %}}{lock}{{% endraw %}}"
                if name == LOCK
                else read_text(str(PROJECT_ROOT / name))
            )
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False, default=False),
    )
    environment.filters["to_inline_js"] = to_inline_js
    return to_one_liner(
        environment.get_template(BROWSER).render(FUNKWHALE_ICONS_URL="/icons")
    )


@unittest.skipUnless(shutil.which("node"), "node is not available in PATH")
class TestJavascript(unittest.TestCase):
    def test_a_browser_that_refuses_the_icon_sheet_still_locks_the_profile(
        self,
    ) -> None:
        selector = lock_unit.SELECTORS["name"]
        page = lock_run._run(_script(), "en", "en", {selector: ["INPUT"]}, batches=1)
        self.assertTrue(page["fields"][selector][0]["readOnly"])


if __name__ == "__main__":
    unittest.main()
