# covers: roles/web-app-gitea/files/shell/start_unprivileged.sh roles/web-app-gitea/meta/services.yml roles/web-app-gitea/meta/volumes.yml roles/web-app-gitea/templates/** roles/web-app-gitea/vars/main.yml roles/sys-svc-compose/files/shell/kubernetes/fill_volumes.sh tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_render.py tests/integration/infrastructure/kubernetes/_start.py tests/integration/infrastructure/kubernetes/_unpublished.py roles/web-app-gitea/tests/integration/python/fixtures/**
from __future__ import annotations

import unittest
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from tests.integration.infrastructure.kubernetes._render import render, templated
from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.integration.infrastructure.kubernetes._unpublished import unpublished
from tests.utils.pod_image import PodImage
from tests.utils.unprivileged import unprivileged
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.modes import COMPOSE
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE

if TYPE_CHECKING:
    import subprocess

ROLE = "web-app-gitea"
SERVICE = "gitea"
HOME = PROJECT_ROOT / "roles" / ROLE
FIXTURES = Path(__file__).parent / "fixtures"
START = load_yaml(str(HOME / ROLE_FILE_META_SERVICES))[SERVICE]["start"]
PAGE = f"{START['overlay']}/templates/home.tmpl"
DATA = "/data"
CUSTOM = f"{DATA}/gitea"
VARIANTS = range(3)


class TestTheStartWithoutRoot(StartCase, unittest.TestCase):
    role = ROLE
    service = SERVICE
    tools = FIXTURES / "image"
    files: ClassVar[dict[str, str]] = {
        START["setup"]: read_text(str(FIXTURES / "setup.sh")),
        "/app/gitea/gitea": "of the image\n",
        PAGE: "corporate page\n",
    }

    def again(self, image: PodImage) -> subprocess.CompletedProcess[str]:
        """
        Args:
            image: the image of a pod.

        Returns:
            The finished start of its container, which finds what an earlier one left.
        """
        at = image.root
        return image.run(
            [
                str(HOME / "files/shell/start_unprivileged.sh"),
                f"{at}{START['overlay']}",
                f"{at}{START['setup']}",
            ],
            "/",
            {"GITEA_CUSTOM": f"{at}{CUSTOM}"},
            self.tools,
        )

    def start(
        self, without: str = ""
    ) -> tuple[PodImage, subprocess.CompletedProcess[str]]:
        image = PodImage(self, self.role, self.service, self.files, without)
        return image, self.again(image)

    @unprivileged
    def test_gitea_starts_with_its_settings_and_the_corporate_page(self) -> None:
        _, done = self.start()
        self.assertEqual(
            (0, "settings\napplied\ncorporate page\nweb\n"),
            (done.returncode, done.stdout),
            done.stderr,
        )

    @unprivileged
    def test_a_container_restarted_in_its_pod_starts_the_same_way(self) -> None:
        image, first = self.start()
        second = self.again(image)
        self.assertEqual(
            (0, first.stdout), (second.returncode, second.stdout), second.stderr
        )

    @unprivileged
    def test_gitea_starts_without_a_corporate_design(self) -> None:
        files = {path: text for path, text in self.files.items() if path != PAGE}
        done = self.again(PodImage(self, ROLE, SERVICE, files))
        self.assertEqual(
            (0, "settings\napplied\nweb\n"), (done.returncode, done.stdout), done.stderr
        )

    @unprivileged
    def test_no_page_is_left_once_the_corporate_design_is_off(self) -> None:
        image, _ = self.start()
        page = Path(f"{image.root}{CUSTOM}/templates/home.tmpl")
        self.assertTrue(page.is_symlink())
        overlay = Path(f"{image.root}{START['overlay']}")
        overlay.parent.chmod(0o755)
        self.addCleanup(overlay.with_name("off").rename, overlay)
        overlay.rename(overlay.with_name("off"))
        done = self.again(image)
        self.assertEqual(
            (0, "settings\napplied\nweb\n"), (done.returncode, done.stdout), done.stderr
        )
        self.assertFalse(page.is_symlink())

    @unprivileged
    def test_gitea_does_not_start_when_the_image_made_no_settings(self) -> None:
        broken = read_text(str(FIXTURES / "broken_setup.sh"))
        files = {**self.files, START["setup"]: broken}
        done = self.again(PodImage(self, ROLE, SERVICE, files))
        self.assertNotEqual(0, done.returncode)
        self.assertEqual("", done.stdout)


class TestThePod(unittest.TestCase):
    def test_no_file_is_mounted_inside_the_data_volume_after_a_look_at_compose(
        self,
    ) -> None:
        self.assertIn(
            f"{CUSTOM}/public/", templated(ROLE, ROLE_FILE_TEMPL_COMPOSE, COMPOSE)
        )
        inside = {}
        for variant in VARIANTS:
            _, _, result = render((ROLE, variant))
            service = load_yaml_str(result["text"])["services"][SERVICE]
            inside[variant] = [
                item["target"]
                for item in service.get("configs", ())
                if item["target"].startswith(f"{DATA}/")
            ]
            self.assertIn(
                HOME.joinpath("files/shell/start_unprivileged.sh").name,
                service["command"][0],
            )
        self.assertEqual({variant: [] for variant in VARIANTS}, inside)

    def test_a_network_without_a_policy_is_the_only_reason_beside_the_port(
        self,
    ) -> None:
        for variant in VARIANTS:
            with self.subTest(variant=variant):
                _, refused = unpublished((ROLE, variant), SERVICE)
                self.assertIn("'giteamcpupstream_net' is written by hand", refused)


if __name__ == "__main__":
    unittest.main()
