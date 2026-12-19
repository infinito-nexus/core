import importlib.util
import unittest

from utils import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "sys-svc-wazuh-agent"
_spec = importlib.util.spec_from_file_location(
    "wazuh_agent_log_files", ROLE / "filter_plugins" / "wazuh_agent_log_files.py"
)
module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(module)


class TestWazuhAgentLogFiles(unittest.TestCase):
    def test_every_declared_file_is_read_from_its_volume_with_the_app_label(self):
        collected = [
            {
                "program": "web-app-decidim",
                "files": [{"volume": "decidim_logs", "pattern": "production.log"}],
            },
            {"program": "web-app-pixelfed", "files": []},
        ]
        self.assertEqual(
            module.wazuh_agent_log_files(collected, "/var/lib/docker"),
            [
                {
                    "location": "/var/lib/docker/volumes/decidim_logs/_data/production.log",
                    "program": "web-app-decidim",
                    "rotate": False,
                }
            ],
        )

    def test_a_host_path_is_read_as_is_and_keeps_its_rotate_flag(self):
        collected = [
            {
                "program": "web-app-discourse",
                "files": [
                    {"path": "/var/discourse/log/nginx/access.log", "rotate": False}
                ],
            },
            {
                "program": "web-app-pretix",
                "files": [{"volume": "p", "pattern": "access.log", "rotate": True}],
            },
        ]
        self.assertEqual(
            [
                (s["location"], s["rotate"])
                for s in module.wazuh_agent_log_files(collected, "/d")
            ],
            [
                ("/var/discourse/log/nginx/access.log", False),
                ("/d/volumes/p/_data/access.log", True),
            ],
        )

    def test_a_moved_data_root_is_followed(self):
        collected = [{"program": "app", "files": [{"volume": "v", "pattern": "*.log"}]}]
        self.assertEqual(
            module.wazuh_agent_log_files(collected, "/srv/docker")[0]["location"],
            "/srv/docker/volumes/v/_data/*.log",
        )


if __name__ == "__main__":
    unittest.main()
