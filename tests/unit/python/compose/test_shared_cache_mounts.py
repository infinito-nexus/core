# covers: compose.yml compose/infra-consumer.override.yml compose/swarm/cache.override.yml compose/templates/cache-consumer.yml.jinja roles/**
from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.render import cache_consumer_yml

SHARED = "INFINITO_CACHE_SHARED_HOST_PATH"
HOST_PACMAN = "INFINITO_CACHE_HOST_PACMAN_PATH"


class TestAlwaysLayeredFiles(unittest.TestCase):
    def test_the_always_layered_files_never_name_the_cache_variables(self) -> None:
        always = (
            cache_consumer_yml(),
            read_text(str(PROJECT_ROOT / "compose.yml")),
            read_text(str(PROJECT_ROOT / "compose" / "infra-consumer.override.yml")),
            read_text(str(PROJECT_ROOT / "compose" / "swarm" / "cache.override.yml")),
        )
        for text in always:
            self.assertNotIn(SHARED, text)
            self.assertNotIn(HOST_PACMAN, text)


if __name__ == "__main__":
    unittest.main()
