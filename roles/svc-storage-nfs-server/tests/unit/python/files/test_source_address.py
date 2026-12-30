from __future__ import annotations

import contextlib
import importlib.util
import io
import socket
import unittest
import unittest.mock

from . import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT
    / "roles"
    / "svc-storage-nfs-server"
    / "files"
    / "python"
    / "source_address.py"
)
ROUTED = "127.0.0.1"
UNROUTED = "255.255.255.255"


def _module():
    spec = importlib.util.spec_from_file_location("nfs_source_address", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(mount_source: str, resolved: list[str]) -> tuple[str, str]:
    """
    Args:
        mount_source: the argument of the script.
        resolved: the addresses the server's name resolves to; none fails the
            resolution.

    Returns:
        The server the script resolved and what it printed.
    """

    def resolve(server, port, **kwargs):
        asked.append(server)
        if not resolved:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return [
            (socket.AF_INET, socket.SOCK_DGRAM, 0, "", (address, port))
            for address in resolved
        ]

    asked: list[str] = []
    printed = io.StringIO()
    module = _module()
    with (
        unittest.mock.patch.object(module.socket, "getaddrinfo", resolve),
        contextlib.redirect_stdout(printed),
    ):
        module.main([str(SCRIPT), mount_source])
    return asked[0], printed.getvalue()


class TestSourceAddress(unittest.TestCase):
    def test_the_address_towards_the_server_is_printed(self):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            _module().main([str(SCRIPT), f"{ROUTED}:/"])
        self.assertEqual(printed.getvalue(), f"{ROUTED}\n")

    def test_the_server_is_read_from_every_form_of_a_mount_source(self):
        for mount_source, server in (
            ("nfs.example.org:/", "nfs.example.org"),
            ("10.0.0.2:/srv/nfs/infinito-state", "10.0.0.2"),
            ("[2001:db8::2]:/srv/nfs/infinito-state", "2001:db8::2"),
            ("[2001:db8::]:/", "2001:db8::"),
            ("2001:db8::2:/srv/nfs/infinito-state", "2001:db8::2"),
            ("2001:db8:::/", "2001:db8::"),
        ):
            with self.subTest(mount_source=mount_source):
                asked, _ = _run(mount_source, [ROUTED])
                self.assertEqual(asked, server)

    def test_an_address_without_a_route_is_skipped(self):
        _, printed = _run("nfs.example.org:/", [UNROUTED, ROUTED])
        self.assertEqual(printed, f"{ROUTED}\n")

    def test_a_server_out_of_reach_stops_with_its_name(self):
        for resolved in ([], [UNROUTED]):
            with (
                self.subTest(resolved=resolved),
                self.assertRaisesRegex(SystemExit, "nfs\\.example\\.org"),
            ):
                _run("nfs.example.org:/", resolved)


if __name__ == "__main__":
    unittest.main()
