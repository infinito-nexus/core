"""The address of an invitation on its way from the inventory into the realm, in a real play."""

# covers: roles/web-app-keycloak/filter_plugins/invite_url.py
# covers: roles/web-app-keycloak/tasks/02_init.yml
# covers: roles/web-app-keycloak/vars/main.yml
# covers: roles/web-app-semaphore/meta/services.yml

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.utils.local_play import run_plays, write_inventory
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/web-app-keycloak"
FILTER = "kc_invite_return"
SHOP = "https://shop.example.com"
CLIENTS = [
    {"clientId": "account", "baseUrl": "/account/", "redirectUris": ["/account/*"]},
    {"clientId": "shop", "baseUrl": SHOP, "redirectUris": [f"{SHOP}/*"]},
]


def steps(result: Path) -> dict:
    """
    Args:
        result: where the play writes the clients of the realm dictionary.

    Returns:
        The play that runs the step of the init routine and tells what it did.
    """
    (step,) = [
        task
        for task in load_yaml_any(str(ROLE / "tasks/02_init.yml"))
        if FILTER in json.dumps(task)
    ]
    variables = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    names = ("KEYCLOAK_INVITE_CLIENT_ID", "KEYCLOAK_INVITE_URL")
    clients = "{{ KEYCLOAK_DICTIONARY_REALM.clients | to_json }}"
    told = {"content": clients, "dest": str(result), "mode": "0600"}
    return {
        "hosts": "all",
        "gather_facts": False,
        "vars": {
            "KEYCLOAK_DICTIONARY_REALM": {"clients": CLIENTS},
            **{name: variables[name] for name in names},
        },
        "tasks": [step, {"ansible.builtin.copy": told}],
    }


def play(**workspaces: str) -> tuple[bool, str, list[dict]]:
    """
    Args:
        workspaces: what the inventory sets under ``services.semaphore.workspaces``.

    Returns:
        Whether the step of the init routine is green, what the play printed, and
        the clients of the realm dictionary after it.
    """
    services = {"services": {"semaphore": {"workspaces": workspaces}}}
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        write_inventory(work, {}, {"server": {}})
        (work / "group_vars").symlink_to(PROJECT_ROOT / "group_vars")
        result = work / "clients.json"
        green, output = run_plays(
            work,
            [steps(result)],
            {
                "application_id": "web-app-keycloak",
                "applications": {"web-app-semaphore": services},
                "KEYCLOAK_ORGANIZATIONS_ENABLED": True,
                "KEYCLOAK_SETTINGS_CLIENT_IDS": ["shop"],
            },
            ANSIBLE_FILTER_PLUGINS=f"{ROLE / 'filter_plugins'}:{PROJECT_ROOT / 'plugins/filter'}",
        )
        clients = json.loads(read_text(str(result))) if result.exists() else []
    return green, output, clients


class TestInviteUrlInThePlay(unittest.TestCase):
    def test_the_inventory_names_the_address(self) -> None:
        url = f"{SHOP}/welcome"
        green, output, clients = play(invite_client_id="shop", invite_url=url)
        self.assertTrue(green, output)
        self.assertEqual(clients, [CLIENTS[0], CLIENTS[1] | {"baseUrl": url}])

    def test_without_the_value_the_realm_stays_as_it_is(self) -> None:
        green, output, clients = play(invite_client_id="shop")
        self.assertTrue(green, output)
        self.assertEqual(clients, CLIENTS)

    def test_a_foreign_address_stops_the_deploy_and_names_the_value(self) -> None:
        green, output, clients = play(
            invite_client_id="shop", invite_url="https://evil.example.com/"
        )
        self.assertFalse(green, output)
        self.assertIn("services.semaphore.workspaces.invite_url", output)
        self.assertEqual(clients, [])


if __name__ == "__main__":
    unittest.main()
