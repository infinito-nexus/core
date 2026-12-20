from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT, read_text

SWITCHES = (
    "xwiki_oidc_enabled_switch",
    "xwiki_ldap_enabled_switch",
    "xwiki_blobstore_s3_enabled_switch",
)


class TestRenderStages(unittest.TestCase):
    def test_only_the_role_templates_read_the_switches(self) -> None:  # nocheck: test.text-presence -- repository-wide lint over every role template  # fmt: skip
        readers = {
            str(path.relative_to(PROJECT_ROOT))
            for path in PROJECT_ROOT.glob("roles/*/templates/**/*.j2")
            if any(name in read_text(str(path)) for name in SWITCHES)
        }
        self.assertTrue(readers)
        self.assertEqual(
            {path for path in readers if not path.startswith("roles/web-app-xwiki/")},
            set(),
            "render_compose stubs every include as empty, which holds only "
            "while no template outside web-app-xwiki reads a switch",
        )


if __name__ == "__main__":
    unittest.main()
