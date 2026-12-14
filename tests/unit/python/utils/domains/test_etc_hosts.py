import unittest

from utils.domains.etc_hosts import block_lines, entry_errors


def resolve(lines: list[str], name: str) -> str | None:
    """Args:
        lines: the hosts file lines.
        name: the host name to look up, case-insensitive.

    Returns:
        The address of the first line listing the name, ``None`` without one.
    """
    for line in lines:
        address, *names = line.split()
        if name.lower() in (listed.lower() for listed in names):
            return address
    return None


LAN = {"ip": "192.168.178.20", "names": ["nas.lan", "printer.lan"]}


class TestEntryErrors(unittest.TestCase):
    def test_valid_ipv4_and_ipv6_entries_pass(self):
        self.assertEqual(
            entry_errors([LAN, {"ip": "fd00::1", "names": ["router.lan"]}]), []
        )

    def test_an_empty_list_passes(self):
        self.assertEqual(entry_errors([]), [])

    def test_an_invalid_ip_is_reported(self):
        errors = entry_errors([{"ip": "192.168.1.300", "names": ["a.lan"]}])
        self.assertEqual(len(errors), 1)
        self.assertIn("entries[0].ip", errors[0])

    def test_a_missing_ip_is_reported(self):
        self.assertEqual(len(entry_errors([{"names": ["a.lan"]}])), 1)

    def test_an_empty_name_list_is_reported(self):
        errors = entry_errors([LAN, {"ip": "10.0.0.1", "names": []}])
        self.assertEqual(len(errors), 1)
        self.assertIn("entries[1].names", errors[0])

    def test_a_name_with_whitespace_is_reported(self):
        errors = entry_errors([{"ip": "10.0.0.1", "names": ["a.lan b.lan"]}])
        self.assertIn("entries[0].names[0]", errors[0])

    def test_a_name_that_starts_a_comment_is_reported(self):
        self.assertEqual(
            len(entry_errors([{"ip": "10.0.0.1", "names": ["#a.lan"]}])), 1
        )

    def test_an_unknown_key_is_reported(self):
        errors = entry_errors([{**LAN, "comment": "x"}])
        self.assertIn("unknown keys comment", errors[0])

    def test_a_non_list_value_is_reported(self):
        self.assertEqual(len(entry_errors({"ip": "10.0.0.1"})), 1)


class TestBlockLines(unittest.TestCase):
    def test_nothing_to_manage_renders_no_line(self):
        self.assertEqual(block_lines([], []), [])

    def test_every_self_resolve_domain_resolves_to_loopback(self):
        domains = ["hotel.domodekosmopolitoj", "cloud.hotel.domodekosmopolitoj"]
        lines = block_lines([], domains)
        for domain in domains:
            self.assertEqual(resolve(lines, domain), "127.0.0.1")

    def test_manual_entries_resolve_to_their_address(self):
        lines = block_lines([LAN], [])
        self.assertEqual(resolve(lines, "printer.lan"), "192.168.178.20")

    def test_a_manual_address_wins_over_self_resolution(self):
        lines = block_lines(
            [{"ip": "10.0.0.5", "names": ["Cloud.hotel.lan"]}],
            ["cloud.hotel.lan", "hotel.lan"],
        )
        self.assertEqual(resolve(lines, "cloud.hotel.lan"), "10.0.0.5")
        self.assertEqual(resolve(lines, "hotel.lan"), "127.0.0.1")
        listing = [line for line in lines if "cloud.hotel.lan" in line.lower().split()]
        self.assertEqual(len(listing), 1)

    def test_a_domain_listed_twice_renders_one_line(self):
        self.assertEqual(len(block_lines([], ["a.lan", "a.lan"])), 1)


if __name__ == "__main__":
    unittest.main()
