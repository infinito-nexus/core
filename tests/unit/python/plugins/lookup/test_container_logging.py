from __future__ import annotations

import unittest
import unittest.mock

from plugins.lookup import container_logging
from plugins.lookup.container_logging import LookupModule


class _Templar:
    def template(self, value):
        return value


def _run(flag):
    config = unittest.mock.Mock()
    config.run.return_value = [flag]
    lookup = LookupModule()
    lookup._templar = _Templar()
    lookup._loader = None
    with unittest.mock.patch.object(
        container_logging.lookup_loader, "get", return_value=config
    ):
        result = lookup.run([], variables={"application_id": "web-app-pixelfed"})
    return result, config.run.call_args.args[0]


class TestContainerLoggingLookup(unittest.TestCase):
    def test_reads_the_wazuh_opt_in_of_the_current_application(self):
        _, terms = _run(False)
        self.assertEqual(terms, ["web-app-pixelfed", "services.wazuh.enabled", False])

    def test_opted_out_is_plain_journald(self):
        for flag in (False, "False", "false"):
            with self.subTest(flag=flag):
                self.assertEqual(_run(flag)[0], ["logging:\n  driver: journald"])

    def test_opted_in_tags_with_the_entity_name(self):
        for flag in (True, "True"):
            with self.subTest(flag=flag):
                self.assertEqual(
                    _run(flag)[0],
                    ['logging:\n  driver: journald\n  options:\n    tag: "pixelfed"'],
                )


if __name__ == "__main__":
    unittest.main()
