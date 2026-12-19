from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.testing import patch_module_args

from utils.cache.files import PROJECT_ROOT, read_text

if TYPE_CHECKING:
    from types import ModuleType

MODULE_PATH = PROJECT_ROOT / "library" / "stack_host_contents.py"
ROLES = PROJECT_ROOT / "roles"
TODAY_TEMPLATES = (
    ROLES / "sys-front-tls" / "templates" / "http.conf.j2",
    ROLES / "sys-front-inj-all" / "templates" / "body_filter.lua.j2",
    *sorted((ROLES / "sys-svc-proxy" / "templates" / "vhost").glob("*.conf.j2")),
    *sorted(ROLES.glob("*/templates/proxy.conf.j2")),
)


def _load_stack_host_contents() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "library_stack_host_contents", str(MODULE_PATH)
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load: {MODULE_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[attr-defined]
    return mod


_MOD = _load_stack_host_contents()


class WriteFileTemplateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "redirect.conf"

    def tearDown(self):
        self._tmp.cleanup()

    def _module(self, *, check_mode=False):
        args = {
            "files": [],
            "mode": "0644",
            "diff_paths": [],
            "_ansible_check_mode": check_mode,
        }
        with patch_module_args(args):
            return AnsibleModule(
                argument_spec=_MOD.ARGUMENT_SPEC, supports_check_mode=True
            )

    def _write(self, content, *, check_mode=False):
        return _MOD.write_file(
            self._module(check_mode=check_mode), str(self.path), content, "0644"
        )

    def _content(self):
        return self.path.read_text(
            encoding="utf-8"
        )  # nocheck: cache-read the file under test changes between reads

    def test_todays_templates_written_as_text_stay_unchanged(self):
        self.assertGreater(len(TODAY_TEMPLATES), 20)
        for source in TODAY_TEMPLATES:
            content = read_text(str(source))
            with self.subTest(template=str(source.relative_to(PROJECT_ROOT))):
                self.path.write_text(content, encoding="utf-8")
                self.assertEqual(self._content(), content)
                self.assertFalse(self._write(content))


if __name__ == "__main__":
    unittest.main()
