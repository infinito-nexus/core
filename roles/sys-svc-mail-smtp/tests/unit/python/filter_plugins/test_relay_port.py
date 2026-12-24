import importlib.util
import unittest

from ansible.errors import AnsibleFilterError

from . import PROJECT_ROOT

PLUGIN_FILE = PROJECT_ROOT / "roles/sys-svc-mail-smtp/filter_plugins/relay_port.py"
SPEC = importlib.util.spec_from_file_location("relay_port", PLUGIN_FILE)
PLUGIN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PLUGIN)

COMPOSE = "/usr/local/bin/compose"


def _socket(protocol, address, process):
    return (
        f'{protocol} LISTEN 0 4096 {address} 0.0.0.0:* users:(("{process}",pid=7,fd=4))'
    )


class TestRelayPortDockerAddresses(unittest.TestCase):
    def test_every_address_that_covers_the_loopback_counts(self):
        for address in ("0.0.0.0:25", "*:25", "127.0.0.1:25", "[::]:25", "[::1]:25"):
            for process in ("dockerd", "docker-proxy"):
                with self.subTest(address=address, process=process):
                    self.assertEqual(
                        PLUGIN.relay_port_docker_addresses(
                            _socket("tcp", address, process)
                        ),
                        [address],
                    )

    def test_a_port_on_another_address_of_the_host_leaves_the_loopback_free(self):
        for address in ("198.51.100.7:25", "[2001:db8::7]:25"):
            with self.subTest(address=address):
                self.assertEqual(
                    PLUGIN.relay_port_docker_addresses(
                        _socket("tcp", address, "dockerd")
                    ),
                    [],
                )

    def test_postfix_another_port_and_another_protocol_pass(self):
        for line in (
            _socket("tcp", "127.0.0.1:25", "master"),
            _socket("tcp", "0.0.0.0:465", "dockerd"),
            _socket("udp", "0.0.0.0:25", "dockerd"),
            "",
        ):
            with self.subTest(line=line):
                self.assertEqual(PLUGIN.relay_port_docker_addresses(line), [])

    def test_unparsable_ss_output_is_a_filter_error(self):
        with self.assertRaises(AnsibleFilterError):
            PLUGIN.relay_port_docker_addresses("garbage")


class TestRelayPortHolders(unittest.TestCase):
    def test_a_compose_container_is_stopped_through_its_instance(self):
        self.assertEqual(
            PLUGIN.relay_port_holders("mailu\t/opt/compose/mailu\t\n", COMPOSE),
            [
                (
                    "The port belongs to container mailu. Stop it with: "
                    "/usr/local/bin/compose --chdir /opt/compose/mailu down"
                )
            ],
        )

    def test_a_swarm_task_is_stopped_through_its_stack(self):
        self.assertEqual(
            PLUGIN.relay_port_holders("stalwart.1.x\t\tstalwart\n", COMPOSE),
            [
                (
                    "The port belongs to container stalwart.1.x. "
                    "Stop it with: docker stack rm stalwart"
                )
            ],
        )

    def test_a_container_without_labels_is_stopped_by_name_for_good(self):
        self.assertEqual(
            PLUGIN.relay_port_holders("own-mail\t\t\n", COMPOSE),
            [
                (
                    "The port belongs to container own-mail. Stop it with: "
                    "container update --restart=no own-mail "
                    "&& container stop own-mail"
                )
            ],
        )

    def test_no_container_means_a_swarm_service(self):
        self.assertEqual(PLUGIN.relay_port_holders("", COMPOSE), [PLUGIN.SWARM_HOLDER])

    def test_an_unparsable_line_is_a_filter_error(self):
        with self.assertRaises(AnsibleFilterError):
            PLUGIN.relay_port_holders("only-a-name", COMPOSE)


if __name__ == "__main__":
    unittest.main()
