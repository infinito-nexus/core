# covers: roles/web-app-lam/meta/services.yml roles/web-app-lam/files/Dockerfile tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-lam/tests/integration/python/fixtures/start.sh roles/web-app-lam/tests/integration/python/fixtures/setcap.sh
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged
from utils import PROJECT_ROOT
from utils.cache.files import read_text

if TYPE_CHECKING:
    from collections.abc import Mapping

FIXTURES = Path(__file__).parent / "fixtures"
DOCKERFILE = PROJECT_ROOT / "roles/web-app-lam/files/Dockerfile"
WEB_SERVER = "/usr/sbin/apache2"
CAPABILITY = f"{WEB_SERVER}.capability"
PUBLISHED = {
    WEB_SERVER: '#!/bin/sh\nexec cat "$@"\n',
    CAPABILITY: "cap_net_bind_service=ep\n",
    "/etc/php/8.4/apache2/php.ini": "memory_limit = 128M\n",
    "/var/lib/ldap-account-manager/config/unix.sample.conf": "the sample profile\n",
}


def built(published: Mapping[str, str]) -> dict[str, str]:
    """
    Args:
        published: the files of the published image, by their path from ``/``.

    Returns:
        The files after the build steps of the role that act on the web server.
    """
    steps = read_text(str(DOCKERFILE)).replace("\\\n", " ").splitlines()
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch, "image")
        tools = Path(scratch, "tools")
        tools.mkdir()
        (tools / "setcap").symlink_to(FIXTURES / "setcap.sh")
        for path, text in published.items():
            file = root / path.strip("/")
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text)
        for step in steps:
            if step.startswith("RUN ") and WEB_SERVER in step:
                subprocess.run(
                    [
                        "sh",
                        "-c",
                        step.removeprefix("RUN ").replace(
                            WEB_SERVER, f"{root}{WEB_SERVER}"
                        ),
                    ],
                    env={"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"},
                    check=True,
                )
        return {
            path: text
            for path, text in published.items()
            if (root / path.strip("/")).exists()
        }


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-lam"
    service = "lam"
    command = (str(FIXTURES / "start.sh"),)
    files: ClassVar[dict[str, str]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.files = built(PUBLISHED)

    @unprivileged
    def test_the_pod_starts_the_web_server_of_the_built_image(self) -> None:
        _, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "memory_limit = 256M\nthe sample profile\n")


if __name__ == "__main__":
    unittest.main()
