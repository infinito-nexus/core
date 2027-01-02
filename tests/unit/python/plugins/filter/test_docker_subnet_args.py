# covers: plugins/filter/docker/subnet_args.py
from __future__ import annotations

import unittest

from ansible.errors import AnsibleFilterError

from plugins.filter.docker.subnet_args import docker_subnet_args


class TestDockerSubnetArgs(unittest.TestCase):
    def test_an_ipv4_subnet_renders_the_legacy_flags(self):
        self.assertEqual(
            docker_subnet_args(["10.192.5.0/24"]), ["--subnet", "10.192.5.0/24"]
        )

    def test_a_64_after_it_turns_ipv6_on(self):
        self.assertEqual(
            docker_subnet_args(["10.192.5.0/24", "fd3c:9a51:7e02:5::/64"]),
            [
                "--ipv6",
                "--subnet",
                "10.192.5.0/24",
                "--subnet",
                "fd3c:9a51:7e02:5::/64",
            ],
        )

    def test_any_other_shape_is_refused(self):
        for subnets in (
            [],
            ["fd3c:9a51:7e02:5::/64"],
            ["fd3c:9a51:7e02:5::/64", "10.192.5.0/24"],
            ["10.192.5.0/24", "10.192.6.0/24"],
            ["10.192.5.0/24", "fd3c:9a51:7e02:5::/64", "fd3c:9a51:7e02:6::/64"],
            ["not-a-network"],
        ):
            with self.subTest(subnets=subnets), self.assertRaises(AnsibleFilterError):
                docker_subnet_args(subnets)


if __name__ == "__main__":
    unittest.main()
