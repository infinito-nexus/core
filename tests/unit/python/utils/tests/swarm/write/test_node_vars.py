# covers: cli/administration/inventory/ruamel_io.py utils/tests/swarm/write/node_vars.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.administration.inventory.ruamel_io import load_document
from utils.tests.swarm.write.node_vars import hand_down, main


def _host_vars(address: str, cipher: str, token: str) -> str:
    vault = f"!vault |\n            $ANSIBLE_VAULT;1.1;AES256\n            {cipher}\n"
    return f"""\
ansible_host: {address}
ansible_connection: ssh
ansible_user: administrator
applications:
  svc-net-wireguard:
    networks:
      meshes:
        - name: swarm
          subnet: 10.100.0.0/24
      interfaces:
        - name: swarm
          address: {address}
    secrets:
      credentials:
        mesh_private_key: {vault}  web-app-kept:
    secrets:
      credentials:
        token: {token}
"""


MANAGER = _host_vars("10.100.0.1", "3131", "fresh")
WORKER = _host_vars("10.100.0.2", "3232", "stale")
BARE_WORKER = (
    "applications:\n  web-app-kept:\n    secrets:\n      credentials:\n"
    "        token: stale\n"
)


def _parsed(text: str) -> dict:
    with tempfile.TemporaryDirectory() as raw:
        path = Path(raw) / "host.yml"
        path.write_text(text, encoding="utf-8")
        return load_document(path)


def _mesh(document: dict) -> dict:
    return document["applications"]["svc-net-wireguard"]


def _private_key(document: dict) -> str:
    return _mesh(document)["secrets"]["credentials"]["mesh_private_key"].value


def _token(document: dict) -> str:
    return document["applications"]["web-app-kept"]["secrets"]["credentials"]["token"]


def _handed(existing: str | None) -> tuple[dict, str]:
    """Args:
        existing: the worker's host_vars before the hand-down; ``None`` for
            a worker that has none yet.

    Returns:
        the worker's host_vars document and text after the hand-down.
    """
    with tempfile.TemporaryDirectory() as raw:
        host_vars = Path(raw)
        (host_vars / "mgr.yml").write_text(MANAGER, encoding="utf-8")
        worker = host_vars / "wrk.yml"
        if existing is not None:
            worker.write_text(existing, encoding="utf-8")
        hand_down(host_vars, "mgr", ["wrk"])
        text = worker.read_text(encoding="utf-8")  # nocheck: cache-read -- tempdir
        return load_document(worker), text


class TestHandDown(unittest.TestCase):
    def test_an_existing_node_keeps_its_transport_and_mesh_identity(self) -> None:
        document = _handed(WORKER)[0]
        self.assertEqual(document["ansible_host"], "10.100.0.2")
        self.assertEqual(
            _mesh(document)["networks"]["interfaces"][0]["address"], "10.100.0.2"
        )
        self.assertEqual(_private_key(document), _private_key(_parsed(WORKER)))
        self.assertNotEqual(_private_key(document), _private_key(_parsed(MANAGER)))

    def test_an_existing_node_takes_everything_else_from_the_manager(self) -> None:
        document = _handed(WORKER)[0]
        self.assertEqual(_token(document), _token(_parsed(MANAGER)))
        self.assertEqual(
            _mesh(document)["networks"]["meshes"],
            _mesh(_parsed(MANAGER))["networks"]["meshes"],
        )

    def test_a_fresh_node_gets_the_manager_copy(self) -> None:
        self.assertEqual(_handed(None)[1], MANAGER)

    def test_negative_control_a_node_without_identity_inherits_none(self) -> None:
        document = _handed(BARE_WORKER)[0]
        self.assertNotIn("ansible_host", document)
        self.assertNotIn("interfaces", _mesh(document)["networks"])
        self.assertNotIn("mesh_private_key", _mesh(document)["secrets"]["credentials"])
        self.assertEqual(_token(document), _token(_parsed(MANAGER)))

    def test_a_missing_manager_aborts(self) -> None:
        with (
            tempfile.TemporaryDirectory() as raw,
            self.assertRaises(SystemExit) as raised,
        ):
            main([raw, "mgr", "wrk"])
        self.assertIn("mgr.yml", str(raised.exception.code))


if __name__ == "__main__":
    unittest.main()
