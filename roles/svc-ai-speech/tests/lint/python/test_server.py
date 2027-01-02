from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

SERVICES = load_yaml(
    str(PROJECT_ROOT / "roles/svc-ai-speech" / ROLE_FILE_META_SERVICES)
)


class TestSynthesisServer(unittest.TestCase):
    def test_the_health_probe_has_the_transcription_server_shape(self) -> None:
        self.assertEqual(
            SERVICES["piper"]["healthcheck"], SERVICES["speech"]["healthcheck"]
        )


if __name__ == "__main__":
    unittest.main()
