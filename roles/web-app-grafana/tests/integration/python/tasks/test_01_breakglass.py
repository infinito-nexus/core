# covers: roles/web-app-grafana/tasks/01_breakglass.yml roles/web-app-grafana/vars/main.yml roles/sys-svc-compose/tasks/utils/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml plugins/** utils/** roles/web-app-grafana/tests/integration/python/tasks/** roles/web-app-dashboard/tests/integration/python/tasks/** roles/sys-svc-compose/tests/integration/python/fixtures/** roles/sys-svc-container/tests/integration/python/files/**

from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.modes import KUBERNETES

_play = importlib.import_module(
    "roles.web-app-dashboard.tests.integration.python.tasks._play"
)

ROLE = "web-app-grafana"
TASKS = PROJECT_ROOT / "roles" / ROLE / "tasks/01_breakglass.yml"
PROGRAM = Path(__file__).parent / "fixtures/grafana.sh"
PASSWORD = 'pa"ss\\w rd'


@unittest.skipUnless(_play.PLAYBOOK.is_file(), f"{_play.PLAYBOOK} is required")
class TestBreakGlass(unittest.TestCase):
    def test_the_password_reaches_the_pod_of_an_image_without_python(self) -> None:
        with tempfile.TemporaryDirectory() as image:
            Path(image, "grafana").symlink_to(PROGRAM)
            path = os.pathsep.join([image, os.environ["PATH"]])
            with patch.dict(os.environ, {"PATH": path}):
                ended = _play.outcome(
                    ROLE,
                    [{"ansible.builtin.include_tasks": str(TASKS)}],
                    KUBERNETES,
                    "grafana",
                    {
                        "MASK_CREDENTIALS_IN_LOGS": False,
                        "GRAFANA_BREAKGLASS_PASSWORD": PASSWORD,
                        "applications": {ROLE: {}},
                        "grafana_instance": {"network": "clearnet", "label": ""},
                    },
                    "GRAFANA_LOCAL_CID",
                )
            self.assertEqual("grafana.web-app-grafana.svc", ended)
            self.assertEqual(PASSWORD, read_text(str(Path(image, "password"))).strip())


if __name__ == "__main__":
    unittest.main()
