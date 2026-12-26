# covers: plugins/filter/aaaa_published.py
import unittest

from ansible.errors import AnsibleFilterError

from plugins.filter.aaaa_published import FilterModule, aaaa_published

REFUSED = {"wiki.example.org": "ConnectionRefusedError: [Errno 111] Connection refused"}
PROBES = (None, {}, REFUSED)


class TestAaaaPublished(unittest.TestCase):
    def test_no_global_address_publishes_in_either_flavor(self):
        for ipv6_active in (False, True):
            for unanswered in PROBES:
                with self.subTest(ipv6_active=ipv6_active, unanswered=unanswered):
                    self.assertFalse(aaaa_published(False, ipv6_active, unanswered))

    def test_legacy_publishes_a_global_address_whatever_the_probe(self):
        for unanswered in PROBES:
            with self.subTest(unanswered=unanswered):
                self.assertTrue(aaaa_published(True, False, unanswered))

    def test_standard_publishes_once_every_domain_answered(self):
        self.assertTrue(aaaa_published(True, True, {}))

    def test_standard_withholds_while_no_probe_ran(self):
        self.assertFalse(aaaa_published(True, True, None))

    def test_standard_withholds_when_one_domain_got_no_response(self):
        self.assertFalse(aaaa_published(True, True, REFUSED))

    def test_gates_must_be_booleans(self):
        for args in (("True", True, {}), (True, "False", {}), (1, True, {})):
            with self.subTest(args=args), self.assertRaises(AnsibleFilterError):
                aaaa_published(*args)

    def test_unanswered_must_be_a_mapping_or_none(self):
        for unanswered in ([], ["wiki.example.org"], ""):
            with (
                self.subTest(unanswered=unanswered),
                self.assertRaises(AnsibleFilterError),
            ):
                aaaa_published(True, True, unanswered)

    def test_the_filter_is_registered(self):
        self.assertIs(FilterModule().filters()["aaaa_published"], aaaa_published)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
