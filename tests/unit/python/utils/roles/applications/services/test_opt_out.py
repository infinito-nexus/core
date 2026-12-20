import unittest

from utils.roles.applications.services.opt_out import (
    declares_service,
    service_opt_outs,
)

APPLICATIONS = {
    "web-app-chat": {"services": {"hlth_csp": {"enabled": False}}},
    "web-app-wiki": {"services": {"stack": {"enabled": True}}},
    "web-app-blog": {"services": {"hlth_csp": {"enabled": True, "shared": True}}},
    "web-app-docs": {"services": {"hlth_csp": {"enabled": True, "shared": False}}},
    "web-app-mail": {"services": {"hlth_csp": {"shared": True}}},
    "web-app-bare": {},
}


class TestServiceOptOuts(unittest.TestCase):
    def test_an_app_switching_the_key_off_is_dropped_and_the_others_stay(self):
        self.assertEqual(
            service_opt_outs(APPLICATIONS, "hlth_csp"),
            ["web-app-chat", "web-app-docs"],
        )

    def test_an_app_that_declares_nothing_is_never_dropped(self):
        self.assertEqual(
            service_opt_outs(APPLICATIONS, "hlth_csp", ["web-app-wiki", "web-app-bare"]),
            [],
        )

    def test_the_scope_limits_the_judged_apps(self):
        self.assertEqual(
            service_opt_outs(APPLICATIONS, "hlth_csp", ["web-app-chat"]),
            ["web-app-chat"],
        )

    def test_an_unknown_app_in_the_scope_is_not_dropped(self):
        self.assertEqual(service_opt_outs(APPLICATIONS, "hlth_csp", ["web-app-x"]), [])

    def test_another_key_is_judged_on_its_own(self):
        self.assertEqual(service_opt_outs(APPLICATIONS, "hlth_webserver"), [])

    def test_a_host_only_key_cannot_be_switched_off_per_app(self):
        with self.assertRaises(ValueError):
            service_opt_outs(APPLICATIONS, "hlth_runtime")


class TestDeclaresService(unittest.TestCase):
    def test_enabled_makes_a_declaration(self):
        self.assertTrue(declares_service(APPLICATIONS, "web-app-chat", ["hlth_csp"]))

    def test_shared_alone_is_no_declaration(self):
        self.assertFalse(declares_service(APPLICATIONS, "web-app-mail", ["hlth_csp"]))


if __name__ == "__main__":
    unittest.main()
