import tempfile
import unittest
from pathlib import Path

from cli.contributing.changelog.extract.jumps import Jump, extract
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from ._repo import FixtureRepo

SERVICES = f"roles/web-app-demo/{ROLE_FILE_META_SERVICES}"


class TestExtract(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = FixtureRepo(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _release(self, before: dict[str, str], after: dict[str, str]) -> list[Jump]:
        for path, text in before.items():
            self.repo.write(path, text)
        self.repo.commit("base")
        self.repo.tag("v1.0.0")
        for path, text in after.items():
            self.repo.write(path, text)
        self.repo.commit("next")
        return extract(self.repo.root, "v1.0.0", "HEAD")

    def test_role_meta_pins_jump(self) -> None:
        jumps = self._release(
            {SERVICES: "demo:\n  version: 1.0.0\n  ref: '{{ X }}'\n"},
            {SERVICES: "demo:\n  version: 1.2.0\n  ref: '{{ Y }}'\n"},
        )
        self.assertEqual(jumps, [Jump("web-app-demo", "demo", "1.0.0", "1.2.0")])

    def test_only_the_net_jump_counts(self) -> None:
        self.repo.write(SERVICES, "demo:\n  version: 1.0.0\n")
        self.repo.commit("base")
        self.repo.tag("v1.0.0")
        self.repo.write(SERVICES, "demo:\n  version: 1.1.0\n")
        self.repo.commit("bump")
        self.repo.write(SERVICES, "demo:\n  version: 1.0.0\n")
        self.repo.commit("revert")
        self.assertEqual(extract(self.repo.root, "v1.0.0", "HEAD"), [])

    def test_requirements_collections_jump(self) -> None:
        path = "requirements/requirements.galaxy.yml"
        jumps = self._release(
            {path: "collections:\n  - name: community.general\n    version: 13.5.0\n"},
            {path: "collections:\n  - name: community.general\n    version: 14.0.0\n"},
        )
        self.assertEqual(
            jumps, [Jump("Ansible", "community.general", "13.5.0", "14.0.0")]
        )

    def test_pyproject_pins_jump_and_a_new_pin_is_added(self) -> None:
        jumps = self._release(
            {
                "pyproject.toml": '[project]\ndependencies = ["ruff==0.1.0", "ansible"]\n'
            },
            {
                "pyproject.toml": '[project]\ndependencies = ["ruff==0.2.0", "ansible==14.4.0"]\n'
            },
        )
        self.assertEqual(
            jumps,
            [
                Jump("Python", "ansible", None, "14.4.0"),
                Jump("Python", "ruff", "0.1.0", "0.2.0"),
            ],
        )

    def test_role_dockerfile_pins_jump(self) -> None:
        path = "roles/web-app-demo/files/Dockerfile"
        jumps = self._release(
            {path: "FROM python:3.12-slim\nRUN pip install aiosmtpd==1.4.5\n"},
            {path: "FROM python:3.13-slim\nRUN pip install aiosmtpd==1.4.6\n"},
        )
        self.assertEqual(
            jumps,
            [
                Jump("web-app-demo", "aiosmtpd", "1.4.5", "1.4.6"),
                Jump("web-app-demo", "python", "3.12-slim", "3.13-slim"),
            ],
        )

    def test_a_dockerfile_that_became_a_template_compares_its_old_path(self) -> None:
        stable = "".join(f"RUN echo step {index}\n" for index in range(12))
        given = "ENV APP_VERSION={{ APP }}\n"
        jumps = self._release(
            {
                "roles/web-app-demo/files/Dockerfile": f"FROM python:3.12-slim\n{stable}",
                "roles/web-app-other/templates/Dockerfile.j2": f"FROM node:25\n{given}",
            },
            {
                "roles/web-app-other/templates/Dockerfile.j2": f"FROM node:26\n{given}",
            },
        )
        other = Jump("web-app-other", "node", "25", "26")
        self.assertEqual(jumps, [other])
        (self.repo.root / "roles/web-app-demo/templates").mkdir()
        moved = "roles/web-app-demo/templates/Dockerfile.j2"
        self.repo.git("mv", "roles/web-app-demo/files/Dockerfile", moved)
        self.repo.write(moved, f"FROM python:3.13-slim\n{given}{stable}")
        self.repo.commit("move")
        self.assertEqual(
            extract(self.repo.root, "v1.0.0", "HEAD"),
            [Jump("web-app-demo", "python", "3.12-slim", "3.13-slim"), other],
        )

    def test_a_renamed_role_compares_its_old_path(self) -> None:
        stable = "".join(f"  key_{index}: value {index}\n" for index in range(12))
        jumps = self._release(
            {
                f"roles/web-svc-css/{ROLE_FILE_META_SERVICES}": f"css:\n{stable}  version: 1.0.0\n"
            },
            {},
        )
        self.assertEqual(jumps, [])
        self.repo.git("mv", "roles/web-svc-css", "roles/web-svc-design")
        self.repo.write(
            f"roles/web-svc-design/{ROLE_FILE_META_SERVICES}",
            f"css:\n{stable}  version: 1.1.0\n",
        )
        self.repo.commit("rename")
        self.assertEqual(
            extract(self.repo.root, "v1.0.0", "HEAD"),
            [Jump("web-svc-design", "css", "1.0.0", "1.1.0")],
        )

    def test_a_renamed_pin_key_keeps_its_old_value(self) -> None:
        jumps = self._release(
            {SERVICES: "demo:\n  webui:\n    version: v1.0.11\n"},
            {SERVICES: "demo:\n  web:\n    version: v2.0.5\n"},
        )
        self.assertEqual(
            jumps,
            [Jump("web-app-demo", "demo.web (was demo.webui)", "v1.0.11", "v2.0.5")],
        )

    def test_a_version_inside_a_url_jumps(self) -> None:
        jumps = self._release(
            {SERVICES: "demo:\n  archive: https://example.invalid/demo/v0.3.0.zip\n"},
            {SERVICES: "demo:\n  archive: https://example.invalid/demo/v0.4.0.zip\n"},
        )
        self.assertEqual(
            jumps, [Jump("web-app-demo", "demo.archive", "v0.3.0", "v0.4.0")]
        )

    def test_a_new_role_adds_no_rows(self) -> None:
        jumps = self._release(
            {SERVICES: "demo:\n  version: 1.0.0\n"},
            {
                f"roles/web-app-new/{ROLE_FILE_META_SERVICES}": "new:\n  version: 2.0.0\n"
            },
        )
        self.assertEqual(jumps, [])


if __name__ == "__main__":
    unittest.main()
