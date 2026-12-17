import importlib
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN
from utils.roles.swarm_loopback_reads import flattened, loopback_names, read_pattern

_unit = importlib.import_module(
    "tests.unit.python.roles.web-svc-loki.files.test_loki_probe"
)
loki_probe = _unit.loki_probe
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


class TestAlertLine(unittest.TestCase):
    def test_the_shipped_critical_pattern_matches_the_line(self) -> None:
        services = load_yaml_any(str(ROLE_DIR / ROLE_FILE_META_SERVICES))
        pattern = services["loki"]["alerting"]["critical_pattern"]
        self.assertRegex(loki_probe.ALERT_LINE.format(run_id="1234"), pattern)


if __name__ == "__main__":
    unittest.main()
