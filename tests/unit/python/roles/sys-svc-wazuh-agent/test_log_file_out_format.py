import re
import unittest

import jinja2

from utils import PROJECT_ROOT
from utils.cache.files import read_text

TEMPLATE = (
    PROJECT_ROOT / "roles" / "sys-svc-wazuh-agent" / "templates" / "ossec.conf.j2"
)


class TestLogFileOutFormat(unittest.TestCase):
    def render(self, sources):
        env = jinja2.Environment(undefined=jinja2.ChainableUndefined)  # noqa: S701 - renders an agent config, never HTML
        env.filters["bool"] = bool
        return env.from_string(read_text(str(TEMPLATE))).render(
            WAZUH_AGENT_LOG_FILES=sources,
            WAZUH_AGENT_RULESET={"journald": {"program": "systemd-journald"}},
            WAZUH_AGENT_FIM_SCHEDULED_IGNORE=[],
            WAZUH_AGENT_FIM_COMPOSE_VOLUMES=[],
            WAZUH_AGENT_FIM_CHECKOUT_GIT_DIRS=[],
        )

    def localfile(self, rendered, location):
        match = re.search(
            rf"<localfile>\s*<location>{re.escape(location)}</location>(.*?)</localfile>",
            rendered,
            re.DOTALL,
        )
        self.assertIsNotNone(match, f"no localfile for {location}")
        return match.group(1)

    def test_a_file_line_reaches_the_manager_under_the_app_tag(self):
        block = self.localfile(
            self.render(
                [
                    {
                        "location": "/var/lib/docker/volumes/x_logs/_data/access.log",
                        "program": "web-app-x",
                    }
                ]
            ),
            "/var/lib/docker/volumes/x_logs/_data/access.log",
        )
        self.assertIn("<log_format>syslog</log_format>", block)
        self.assertIn(
            "<out_format>$(timestamp) $(hostname) web-app-x: $(log)</out_format>", block
        )
        self.assertIn('<label key="infinito.app">web-app-x</label>', block)

    def test_without_log_files_no_file_source_is_rendered(self):
        self.assertNotIn("<out_format>", self.render([]))


if __name__ == "__main__":
    unittest.main()
