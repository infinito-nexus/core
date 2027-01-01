# covers: roles/web-svc-xmpp/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes import _render
from utils.cache.yaml import load_yaml_str

ROLE = "web-svc-xmpp"
SERVICE = "ejabberd"


class TestPodPrograms(unittest.TestCase):
    def test_the_pod_copies_the_programs_of_the_version_it_runs(self) -> None:
        _, _, result = _render.render((ROLE, 1))
        image = load_yaml_str(result["text"])["services"][SERVICE]["image"]
        version = image.rpartition(":")[2]
        self.assertIn(f"/opt/ejabberd-{version}", result["rights"][SERVICE].filled)


if __name__ == "__main__":
    unittest.main()
