import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.roles.swarm.loopback_reads import flattened, loopback_names, read_pattern

ROLE_DIR = PROJECT_ROOT / "roles" / "web-svc-loki"


class TestCliTestScript(unittest.TestCase):
    def test_the_env_template_reads_no_loopback_port(self) -> None:
        values = flattened(load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN)))
        pattern = read_pattern(loopback_names(values))
        template = read_text(str(ROLE_DIR / "templates" / "test.env.j2"))
        self.assertEqual(
            [],
            [line for line in template.splitlines() if pattern.search(line)],
            "swarm publishes no local port, so the CLI test MUST NOT reach "
            "Loki through one",
        )


if __name__ == "__main__":
    unittest.main()
