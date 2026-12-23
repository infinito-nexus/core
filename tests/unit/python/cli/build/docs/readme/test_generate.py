# covers: .mailmap default.env group_vars/all/00_general.yml meta/categories.yml meta/distros.yml meta/licenses.yml roles/** templates/roles/README.md.j2.tmpl
from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from cli.build.docs.readme.generate import generate_readme
from utils.cache.files import PROJECT_ROOT
from utils.manager.credential_key import override_key
from utils.roles.guide_secrets import guide_secrets
from utils.roles.mapping import (
    ROLE_FILE_META_SECRETS,
    ROLE_FILE_TASKS_MAIN,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

ROLE = "web-app-sample"
READS_COUNTRY = 'SAMPLE_COUNTRY: "{{ service_provider.company.address.country }}"\n'
COUNTRY_VARS = (
    '\\"service_provider\\": {\\"company\\": {\\"address\\": '
    '{\\"country\\": \\"$COUNTRY\\"}}}, '
)
PLAIN_SECRET = (
    'credentials:\n  sample_key:\n    description: Sample.\n    default: ""\n'
)
MARKED_SECRET = f"{PLAIN_SECRET}    obtain_from: https://keys.example.org/new\n"
STORED = re.compile(r'"(applications\.[^="]+)=\$([A-Z_]+)"')


def _production_block(files: dict[str, str]) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        role_dir = Path(tmp) / ROLE
        for rel, content in files.items():
            path = role_dir / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        text, _ = generate_readme(role_dir, ROLE)
    return text.split("### Production", 1)[1].split("## Credits", 1)[0]


class TestServiceProviderCountry(unittest.TestCase):
    def test_stack_role_reading_the_country_in_vars_asks_for_it(self) -> None:
        block = _production_block(
            {ROLE_FILE_TEMPL_COMPOSE: "", ROLE_FILE_VARS_MAIN: READS_COUNTRY}
        )

        self.assertIn('COUNTRY="<your-country>"', block)
        self.assertIn('-e COUNTRY="$COUNTRY"', block)
        self.assertIn(COUNTRY_VARS, block)

    def test_role_reading_the_country_in_tasks_asks_for_it(self) -> None:
        block = _production_block(
            {ROLE_FILE_TEMPL_COMPOSE: "", ROLE_FILE_TASKS_MAIN: READS_COUNTRY}
        )

        self.assertIn('COUNTRY="<your-country>"', block)
        self.assertIn(COUNTRY_VARS, block)

    def test_host_role_reading_the_country_asks_for_it(self) -> None:
        block = _production_block({ROLE_FILE_VARS_MAIN: READS_COUNTRY})

        self.assertIn("--host localhost", block)
        self.assertIn('COUNTRY="<your-country>"', block)
        self.assertIn(COUNTRY_VARS, block)

    def test_role_rendering_the_country_only_in_a_template_does_not_ask(
        self,
    ) -> None:
        block = _production_block(
            {
                ROLE_FILE_TEMPL_COMPOSE: "",
                "templates/imprint.html.j2": READS_COUNTRY,
            }
        )

        self.assertNotIn("COUNTRY", block)
        self.assertNotIn("service_provider", block)


class TestGuideSecrets(unittest.TestCase):
    def test_both_shapes_store_the_value_they_ask_for(self) -> None:
        for shape in ({ROLE_FILE_TEMPL_COMPOSE: ""}, {}):
            with self.subTest(shape=shape):
                block = _production_block(
                    {**shape, ROLE_FILE_META_SECRETS: MARKED_SECRET}
                )
                self.assertEqual(
                    STORED.findall(block),
                    [(override_key(ROLE, "sample_key"), "SAMPLE_KEY")],
                )
                self.assertLess(
                    block.index('SAMPLE_KEY="<your-sample-key>"'),
                    block.index("inventory credentials"),
                )

    def test_an_unmarked_credential_leaves_the_guide_unchanged(self) -> None:
        for shape in ({ROLE_FILE_TEMPL_COMPOSE: ""}, {ROLE_FILE_VARS_MAIN: ""}):
            with self.subTest(shape=shape):
                self.assertEqual(
                    _production_block({**shape, ROLE_FILE_META_SECRETS: PLAIN_SECRET}),
                    _production_block(shape),
                )

    def test_mirofish_names_its_value_before_the_first_command(self) -> None:
        role_dir = PROJECT_ROOT / "roles" / "web-app-mirofish"
        text, _ = generate_readme(role_dir, role_dir.name)
        intro = text.split("### Production", 1)[1].split("```bash", 1)[0]
        needed = guide_secrets(role_dir)

        self.assertTrue(needed)
        for secret in needed:
            for part in ("placeholder", "description", "obtain_from"):
                self.assertIn(secret[part], intro)


class TestGuideCompanions(unittest.TestCase):
    def test_backup_nfs_guide_deploys_the_export_it_backs_up(self) -> None:
        role = "svc-bkp-nfs-2-local"
        text, _ = generate_readme(PROJECT_ROOT / "roles" / role, role)
        block = text.split("### Production", 1)[1].split("## Credits", 1)[0]
        apps = re.search(r"^APP=(\S+)$", block, re.MULTILINE)

        self.assertIsNotNone(apps)
        self.assertEqual(apps.group(1).split(","), [role, "svc-storage-nfs-server"])


if __name__ == "__main__":
    unittest.main()
