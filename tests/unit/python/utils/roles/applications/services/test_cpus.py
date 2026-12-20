# covers: utils/roles/applications/services/cpus.py
from __future__ import annotations

import unittest

from utils.roles.applications.services.cpus import resolve_cpus


class TestResolveCpus(unittest.TestCase):
    def test_a_share_of_the_host(self):
        for value, expected in (
            ("100%", 20.0),
            ("50%", 10.0),
            ("25%", 5.0),
            ("  10%  ", 2.0),
            ("2.5%", 0.5),
        ):
            with self.subTest(value=value):
                self.assertEqual(resolve_cpus(value, 20), expected)

    def test_a_full_share_lands_on_the_docker_ceiling(self):
        self.assertEqual(resolve_cpus("100%", 20), 20.0)

    def test_the_host_count_may_arrive_as_a_string(self):
        self.assertEqual(resolve_cpus("50%", "20"), 10.0)

    def test_a_share_is_rounded_to_dockers_granularity(self):
        self.assertEqual(resolve_cpus("33%", 20), 6.6)
        self.assertEqual(resolve_cpus("1%", 3), 0.03)

    def test_a_share_never_falls_below_the_smallest_docker_takes(self):
        self.assertEqual(resolve_cpus("0%", 20), 0.01)

    def test_a_plain_value_is_returned_unchanged(self):
        for value in (2, 0.5, "1.5"):
            with self.subTest(value=value):
                self.assertEqual(resolve_cpus(value, 20), value)

    def test_a_bare_zero_is_refused_as_uncapped(self):
        for value in (0, 0.0, "0", " 0.0 "):
            with self.subTest(value=value), self.assertRaises(ValueError):
                resolve_cpus(value, 20)

    def test_more_than_the_host_has_is_refused(self):
        with self.assertRaises(ValueError):
            resolve_cpus("120%", 20)

    def test_a_negative_share_is_refused(self):
        with self.assertRaises(ValueError):
            resolve_cpus("-5%", 20)

    def test_an_unreadable_percentage_is_refused(self):
        with self.assertRaises(ValueError):
            resolve_cpus("half%", 20)

    def test_false_is_not_a_zero(self):
        self.assertIs(resolve_cpus(False, 20), False)


if __name__ == "__main__":
    unittest.main()
