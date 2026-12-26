# covers: utils/networks/gwbridge.py
import unittest

from utils.networks.gwbridge import gateway_action


class TestGatewayAction(unittest.TestCase):
    def test_standard(self):
        self.assertEqual(gateway_action("", True), "create")
        self.assertEqual(gateway_action("false", True), "replace")
        self.assertEqual(gateway_action("true", True), "")

    def test_legacy(self):
        self.assertEqual(gateway_action("", False), "")
        self.assertEqual(gateway_action("false", False), "")
        self.assertEqual(gateway_action("true", False), "replace")

    def test_an_unknown_probe_is_refused(self):
        with self.assertRaisesRegex(ValueError, "unexpected docker_gwbridge probe"):
            gateway_action("true\nfalse", True)


if __name__ == "__main__":
    unittest.main()
