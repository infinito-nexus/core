# covers: roles/web-app-odoo/meta/services.yml roles/web-app-odoo/meta/volumes.yml tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-app-odoo/tests/integration/python/fixtures/start.sh
from __future__ import annotations

import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-odoo"
    service = "odoo"
    command = (str(Path(__file__).parent / "fixtures" / "start.sh"),)
    files: ClassVar[dict[str, str]] = {
        "/etc/odoo/odoo.conf": "[options]\n",
        "/var/lib/odoo/keep": "",
    }

    @unprivileged
    def test_the_server_writes_sessions_attachments_and_reports(self) -> None:
        _, done = self.start()
        self.assertEqual(
            (0, "[options]\n"), (done.returncode, done.stdout), done.stderr
        )


if __name__ == "__main__":
    unittest.main()
