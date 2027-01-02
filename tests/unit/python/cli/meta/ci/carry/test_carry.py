# covers: roles/**
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.administration.inventory.ruamel_io import load_document
from cli.administration.inventory.validate.applications import (
    RoleContract,
    compare_application_keys,
)
from cli.administration.inventory.validate.users import compare_user_keys
from cli.meta.ci.carry.__main__ import carry, inventories_of, main


def _vault(indent: int) -> str:
    pad = " " * indent
    return f"!vault |\n{pad}$ANSIBLE_VAULT;1.1;AES256\n{pad}3132\n"


HOST_VARS = f"""\
ansible_become_password: {_vault(2)}design: dark
applications:
  web-app-kept:
    services:
      css:
        enabled: true
    secrets:
      credentials:
        admin_password: {_vault(10)}        stale: legacy
  web-svc-css:
    secrets:
      credentials:
        token: gone
  web-app-plain:
    services:
      css:
        enabled: true
users:
  administrator:
    password: {_vault(6)}    email: admin@example.invalid
  retired:
    password: gone
"""
APPLICATIONS = {"web-app-kept": {}, "web-app-plain": {}}
CONTRACT = RoleContract(defaults=APPLICATIONS, variants={}, open_paths={}, pulled=())
USERS = {"administrator": {"username": "administrator"}}
MESH_NODE = f"""\
ansible_host: 10.100.0.2
ansible_connection: ssh
ansible_python_interpreter: /usr/bin/python3
applications:
  svc-net-wireguard:
    networks:
      meshes:
        - name: swarm
      interfaces:
        - name: swarm
          address: 10.100.0.2
    secrets:
      credentials:
        mesh_private_key: {_vault(10)}"""


KEYCLOAK = """\
applications:
  web-app-keycloak:
    services:
      keycloak:
        email:
          policy: mailbox
          switch: false
          secondary_required: true
"""


def _carried_email(applications: dict) -> dict | None:
    """
    Args:
        applications: applications the tree under test knows.

    Returns:
        the email settings of Keycloak left after the carry, None without the
        application.
    """
    with tempfile.TemporaryDirectory() as raw:
        host_vars = Path(raw) / "host_vars" / "localhost.yml"
        host_vars.parent.mkdir()
        host_vars.write_text(KEYCLOAK, encoding="utf-8")
        carry(Path(raw), applications, USERS)
        document = load_document(host_vars)
    keycloak = (document.get("applications") or {}).get("web-app-keycloak")
    return keycloak and dict(keycloak["services"]["keycloak"]["email"])


def _tree(root: Path) -> Path:
    """Args:
        root: directory the stand-in baseline inventory tree lands in.

    Returns:
        its host_vars file.
    """
    host_vars = root / "round" / "host_vars"
    host_vars.mkdir(parents=True)
    (host_vars / "localhost.yml").write_text(HOST_VARS, encoding="utf-8")
    (root / "round" / "devices.yml").write_text(
        "web-svc-css:\n  hosts:\n    localhost: {}\n", encoding="utf-8"
    )
    (root / "round" / ".password").write_text("ci-vault-password\n", encoding="utf-8")
    return host_vars / "localhost.yml"


def _carried() -> tuple[dict, str, list[str]]:
    """
    Returns:
        the carried host_vars document, its text, and which of the vault
        password file and devices.yml are left in the tree.
    """
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        host_vars = _tree(root)
        carry(root, APPLICATIONS, USERS)
        document = load_document(host_vars)
        text = host_vars.read_text(encoding="utf-8")  # nocheck: cache-read -- tempdir
        files = [
            name
            for name in ("round/.password", "round/devices.yml")
            if (root / name).is_file()
        ]
    return document, text, files


def _carried_mesh_node() -> dict:
    """
    Returns:
        the host_vars of a node the baseline moved onto a mesh, as carried
        for a tree that knows svc-net-wireguard.
    """
    with tempfile.TemporaryDirectory() as raw:
        host_vars = Path(raw) / "host_vars" / "wrk.yml"
        host_vars.parent.mkdir()
        host_vars.write_text(MESH_NODE, encoding="utf-8")
        carry(Path(raw), {"svc-net-wireguard": {}}, USERS)
        return load_document(host_vars)


def _inventories(*names: str) -> list[str]:
    """Args:
        names: directories created beside each other before the lookup.

    Returns:
        the names inventories_of finds for the base inventory ``github``.
    """
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        for name in names:
            (root / name).mkdir()
        return [path.name for path in inventories_of(root / "github")]


class TestCarry(unittest.TestCase):
    def test_a_known_application_keeps_only_its_credentials(self) -> None:
        apps = _carried()[0]["applications"]
        self.assertEqual(list(apps), ["web-app-kept"])
        self.assertEqual(list(apps["web-app-kept"]), ["secrets"])
        self.assertEqual(
            sorted(apps["web-app-kept"]["secrets"]["credentials"]),
            ["admin_password", "stale"],
        )

    def test_the_become_password_and_known_user_secrets_survive(self) -> None:
        document = _carried()[0]
        self.assertIn("ansible_become_password", document)
        self.assertNotIn("design", document)
        self.assertEqual(list(document["users"]), ["administrator"])
        self.assertEqual(list(document["users"]["administrator"]), ["password"])

    def test_vault_tags_survive_the_rewrite(self) -> None:
        self.assertEqual(_carried()[1].count("!vault"), 3)

    def test_other_yaml_goes_and_the_vault_password_file_stays(self) -> None:
        self.assertEqual(_carried()[2], ["round/.password"])

    def test_the_carried_inventory_meets_the_key_contract(self) -> None:
        document = _carried()[0]
        self.assertEqual(
            compare_application_keys(document["applications"], "carried", CONTRACT),
            [],
        )
        self.assertEqual(compare_user_keys(document["users"], USERS, "carried"), [])

    def test_negative_control_the_raw_baseline_breaks_the_key_contract(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            document = load_document(_tree(Path(raw)))
        errors = compare_application_keys(document["applications"], "raw", CONTRACT)
        self.assertIn("raw: Unknown application 'web-svc-css'", errors)
        self.assertIn("raw: Missing default for web-app-kept: services.css", errors)

    def test_a_mesh_node_keeps_its_transport_and_mesh_identity(self) -> None:
        document = _carried_mesh_node()
        mesh = document["applications"]["svc-net-wireguard"]
        self.assertEqual(document["ansible_host"], "10.100.0.2")
        self.assertEqual(document["ansible_connection"], "ssh")
        self.assertEqual(mesh["networks"]["interfaces"][0]["address"], "10.100.0.2")
        self.assertIn("mesh_private_key", mesh["secrets"]["credentials"])

    def test_negative_control_the_rest_of_a_mesh_node_goes(self) -> None:
        document = _carried_mesh_node()
        self.assertNotIn("ansible_python_interpreter", document)
        self.assertNotIn(
            "meshes", document["applications"]["svc-net-wireguard"]["networks"]
        )

    def test_the_email_policy_the_realm_holds_survives(self) -> None:
        self.assertEqual(
            {"policy": "mailbox", "switch": False},
            _carried_email({"web-app-keycloak": {}}),
        )

    def test_negative_control_an_unknown_keycloak_carries_no_policy(self) -> None:
        self.assertIsNone(_carried_email({}))

    def test_main_refuses_a_missing_tree(self) -> None:
        with (
            tempfile.TemporaryDirectory() as raw,
            self.assertRaises(SystemExit) as raised,
        ):
            main([str(Path(raw) / "absent")])
        self.assertNotEqual(raised.exception.code, 0)


class TestInventoriesOf(unittest.TestCase):
    def test_the_base_inventory_is_carried(self) -> None:
        self.assertEqual(_inventories("github"), ["github"])

    def test_the_round_inventories_beside_the_base_are_carried(self) -> None:
        self.assertEqual(_inventories("github-0", "github-1"), ["github-0", "github-1"])

    def test_negative_control_other_inventories_beside_it_stay_untouched(
        self,
    ) -> None:
        self.assertEqual(
            _inventories("github", "github-act", "act", "localhost"), ["github"]
        )


if __name__ == "__main__":
    unittest.main()
