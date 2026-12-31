# covers: docs/administration/minio-to-seaweedfs.md roles/svc-bkp-volume-2-local/Restore.md roles/svc-db-postgres/Upgrade.md
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unicodedata
import unittest
from pathlib import Path
from urllib.parse import quote

from utils import PROJECT_ROOT
from utils.cache.files import read_text

GUIDE = PROJECT_ROOT / "docs" / "administration" / "minio-to-seaweedfs.md"
STAND_IN = Path(__file__).parent / "fixtures" / "server.sh"
STOOD_IN = ("docker", "git", "infinito", "make", "nano", "systemctl")
TOOLS = ("bash", "cp", "diff", "grep", "ls", "mkdir", "mv", "paste", "sed")
SERVER_PATHS = ("/etc/infinito.nexus/", "/root/", "/var/lib/infinito/")
INVENTORY = "etc/infinito.nexus/inventories/production"

BEFORE = "Before You Start"
TO_THE_FIRST_DEPLOY = (BEFORE, "Step 1:", "Step 2:", "Step 3:")

UPLOAD = "storage/org/flow/upload.pdf"
PICTURE = "ab/cd/abcdpicture"
POSTMARKS_DATA = "containers/web-app-postmarks/layer/app/.data"
WEBMAIL_DB = "containers/stalwart_webmail/layer/var/roundcube/db/sqlite.db"
ADDRESS_BOOK = "alice@example.org\n"
COPIED = ("flowise", "decidim", "web-app-postmarks", "stalwart_webmail")


def _commands(chapters: tuple[str, ...]) -> str:
    """
    Args:
        chapters: how the headings of the wanted chapters begin.

    Returns:
        The shell commands of these chapters, in the order of the page.
    """
    found = re.split(r"^## ", read_text(str(GUIDE)), flags=re.MULTILINE)
    text = "".join(chapter for chapter in found if chapter.startswith(chapters))
    return "".join(re.findall(r"^```bash\n(.*?)^```$", text, re.MULTILINE | re.DOTALL))


def _anchors(page: Path) -> set[str]:
    """
    Args:
        page: a Markdown file.

    Returns:
        The address GitHub gives each heading, without the ``#``. The variation
        selector behind some emoji stays in it, percent-encoded.
    """
    headings = re.findall(r"^#+ (.+)$", read_text(str(page)), re.MULTILINE)
    return {
        quote(
            "".join(
                "-" if character == " " else character
                for character in heading.lower()
                if character in " -_" or unicodedata.category(character)[0] in "LMN"
            )
        )
        for heading in headings
    }


class TestJumps(unittest.TestCase):
    def test_every_jump_reaches_a_heading(self) -> None:
        jumps = re.findall(r"\]\(([^)#:]*)#([^)]+)\)", read_text(str(GUIDE)))
        self.assertTrue(jumps)
        lost = [
            f"{page}#{anchor}"
            for page, anchor in jumps
            if anchor not in _anchors(GUIDE.parent / page if page else GUIDE)
        ]
        self.assertEqual([], lost)


class TestMoveFromRelease17(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.server = Path(folder.name)
        self.bin = self.server / "bin"
        self.bin.mkdir()
        for name in STOOD_IN:
            (self.bin / name).symlink_to(STAND_IN)
        for name in TOOLS:
            (self.bin / name).symlink_to(str(shutil.which(name)))
        (self.server / "root").mkdir()
        self._write(f"{INVENTORY}/devices.yml", "all:\n  children:\n    web-app-x:\n")
        self._write("volumes/minio_data/gitea/file", "a file of Gitea")
        self._write("volumes/flowise_data.owner", "root:root\n")
        (self.server / "volumes/flowise_data").mkdir()
        self._container("flowise", "flowise:18", "/root/.flowise flowise_data\n")
        self._write(f"containers/flowise/layer/home/node/.flowise/{UPLOAD}", "a plan")
        self._container(
            "decidim", "decidim:0.31.6", "/app/public/uploads decidim_uploads\n"
        )
        self._write(f"containers/decidim/layer/code/storage/{PICTURE}", "a picture")
        self._container("web-app-postmarks", "node:26-slim", "")
        self._write(f"{POSTMARKS_DATA}/bookmarks.db", "a bookmark")
        self._container("stalwart_webmail", "roundcube:1.7", "/var/www/html webmail\n")
        self._write(WEBMAIL_DB, ADDRESS_BOOK)

    def _write(self, name: str, content: str) -> None:
        path = self.server / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def _read(self, name: str) -> str:
        path = self.server / name
        self.assertTrue(path.is_file(), f"{name} is gone")
        return read_text(str(path))

    def _container(self, name: str, image: str, mounts: str) -> None:
        """Args:
        name: the name `docker ps` shows.
        image: the image `docker ps` shows.
        mounts: one line with the mount point and the volume per mount.
        """
        self._write(f"containers/{name}/image", image)
        self._write(f"containers/{name}/mounts", mounts)
        self._write(f"containers/{name}/state", "running\n")
        (self.server / "containers" / name / "layer").mkdir()

    def _follow(self, chapters: tuple[str, ...]) -> list[str]:
        """Args:
            chapters: how the headings of the chapters to follow begin.

        Returns:
            The lines the terminal shows.
        """
        commands = _commands(chapters)
        for path in SERVER_PATHS:
            commands = commands.replace(path, f"{self.server}{path}")
        terminal = subprocess.run(
            [str(self.bin / "bash"), "-c", commands],
            capture_output=True,
            text=True,
            check=False,
            cwd=self.server,
            env={"PATH": str(self.bin), "SERVER": str(self.server)},
        )
        if (self.server / "refused.log").exists():
            self.fail(f"{self._read('refused.log')}\n{terminal.stderr}")
        return terminal.stdout.splitlines()

    def test_uploads_of_flowise_reach_its_volume(self) -> None:
        self._follow(TO_THE_FIRST_DEPLOY)

        self.assertEqual("a plan", self._read(f"volumes/flowise_data/{UPLOAD}"))
        self.assertEqual("node:node\n", self._read("volumes/flowise_data.owner"))

    def test_uploads_of_decidim_reach_its_volume(self) -> None:
        self._follow(TO_THE_FIRST_DEPLOY)

        self.assertEqual("a picture", self._read(f"volumes/decidim_uploads/{PICTURE}"))

    def test_bookmarks_of_postmarks_survive_the_deploy(self) -> None:
        self._follow(TO_THE_FIRST_DEPLOY)

        self.assertEqual("a bookmark", self._read(f"{POSTMARKS_DATA}/bookmarks.db"))
        self.assertEqual("appuser:appuser\n", self._read(f"{POSTMARKS_DATA}.owner"))

    def test_address_books_of_the_webmail_survive_the_deploy(self) -> None:
        self._follow(TO_THE_FIRST_DEPLOY)

        self.assertEqual(ADDRESS_BOOK, self._read(WEBMAIL_DB))

    def _assert_the_copied_applications_run(self) -> None:
        for name in COPIED:
            with self.subTest(name):
                state = self._read(f"containers/{name}/state")
                self.assertEqual("running\n", state)

    def test_the_applications_run_again_after_the_copy(self) -> None:
        self._follow(("Step 2:",))

        self._assert_the_copied_applications_run()

    def test_the_applications_run_again_after_the_deploy(self) -> None:
        self._follow(TO_THE_FIRST_DEPLOY)

        self._assert_the_copied_applications_run()

    def test_the_repairs_are_committed_before_the_first_deploy(self) -> None:
        self._follow(TO_THE_FIRST_DEPLOY)

        self.assertTrue((self.server / "committed").exists())
        self.assertFalse((self.server / "staged").exists())

    def test_the_version_is_not_installed_without_its_repairs(self) -> None:
        self._write("no_repairs", "")

        with self.assertRaises(self.failureException):
            self._follow(("Step 3:",))

        self.assertNotIn("make install", self._read("calls.log"))

    def test_backup_and_checked_inventory_come_before_the_first_deploy(self) -> None:
        self._follow(TO_THE_FIRST_DEPLOY)

        steps = (
            "systemctl start",
            "infinito administration inventory provision",
            f"infinito administration inventory validate {self.server}/{INVENTORY}",
            "infinito administration deploy",
        )
        calls = self._read("calls.log").splitlines()
        taken = [step for call in calls for step in steps if call.startswith(step)]
        self.assertEqual(list(steps), taken)

    def test_the_guide_finds_an_application_with_its_own_postgresql(self) -> None:
        self._container("postgres", "postgres:18", "")
        self._container("taiga-database", "postgres:18", "")
        self._container("joomla-database", "mariadb:13.0", "")

        shown = self._follow((BEFORE,))

        own = [line for line in shown if " " in line]
        self.assertEqual(["taiga-database postgres:18"], own)


if __name__ == "__main__":
    unittest.main()
