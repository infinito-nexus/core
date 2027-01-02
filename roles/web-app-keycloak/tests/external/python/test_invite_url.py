"""Where a real Keycloak sends somebody who accepted an invitation.

External because it pulls the images of Keycloak and PostgreSQL the roles pin. That
server alone decides which address it follows.
"""

# covers: roles/web-app-keycloak/filter_plugins/invite_url.py
# covers: roles/web-app-keycloak/files/python/realm/settings.py
# covers: roles/web-app-keycloak/files/python/workspace/members.py
# covers: roles/web-app-keycloak/templates/import/clients/consumer.json.j2

from __future__ import annotations

import importlib
import os
import tempfile
import unittest
import unittest.mock as mock
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from tests.utils.compose_lab import Stack

from ._invitee import Invitee
from ._keycloak_lab import REALM, KeycloakLab
from ._mailbox import Mailbox

ROLE = "roles.web-app-keycloak"
invite_url = importlib.import_module(f"{ROLE}.filter_plugins.invite_url")
_store = importlib.import_module(
    f"{ROLE}.tests.unit.python.templates._consumer_clients"
)
settings = importlib.import_module("realm.settings")
members = importlib.import_module("members")
workspaces = importlib.import_module("workspaces")

SHOP = _store.client_id(_store.STORE)
ORIGIN = _store.origin(_store.STORE)
WELCOME = f"{ORIGIN}/welcome?from=invite"


@unittest.skipUnless(
    os.environ.get("GITHUB_ACTIONS") == "true", "pulls and starts Keycloak"
)
class TestInviteUrl(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        stack = Stack(Path(folder.name))
        cls.lab = KeycloakLab(stack, mail=True)
        cls.addClassCleanup(stack.stop)
        stack.pull(cls("test_without_a_client_it_ends_in_the_account_page"))
        cls.lab.start()
        cls.mailbox = Mailbox(stack.gateway())
        cls.addClassCleanup(cls.mailbox.close)
        cls.lab.admin().call("PUT", "", {"smtpServer": cls.mailbox.settings()})
        cls.workspace = str(uuid.uuid4())
        cls.lab.add_workspace(cls.workspace)
        clients = _store.realm()["clients"]
        (cls.shop,) = [c for c in clients if c["clientId"] == SHOP]

    def setUp(self) -> None:
        self.name = f"guest{uuid.uuid4().hex[:8]}".replace("0", "x")
        self.address = f"{self.name}@example.com"

    def deploy(self, url: str) -> None:
        """
        Args:
            url: ``invite_url``, empty for none.
        """
        clients = [self.shop]
        if url:
            clients = invite_url.kc_invite_return(clients, SHOP, url, [SHOP])
        kc = self.lab.admin()
        catalog = {s["name"]: s["id"] for s in kc.call("GET", "client-scopes")[0]}
        existing = settings.find_client(kc, SHOP)
        settings.converge_client(kc, clients[0], existing, catalog)

    def invite(self, client_id: str) -> str:
        """
        Args:
            client_id: ``invite_client_id``.

        Returns:
            The link in the mail the shipped ``invite`` had Keycloak send.
        """
        kc = self.lab.members()
        env = {"INVITE_KEY": str(uuid.uuid4()), "KC_INVITE_CLIENT_ID": client_id}
        workspace = workspaces.Workspace.load(kc, self.workspace, "invite")
        with mock.patch.object(
            members, "staged", return_value=(self.address, "Viewer")
        ):
            members.invite(kc, workspace, env, [].append)
        return self.mailbox.links[self.address]

    def accepts(self, url: str) -> bool:
        """
        Args:
            url: an address.

        Returns:
            Whether the server takes it as a redirect URI of the shop.
        """
        query = urlencode(
            {"client_id": SHOP, "response_type": "code", "redirect_uri": url}
        )
        path = f"/realms/{REALM}/protocol/openid-connect/auth"
        return Invitee(self.lab.url()).go(f"{path}?{query}").status_code != 400

    def test_without_a_client_it_ends_in_the_account_page(self) -> None:
        self.lab.add_user(self.name)
        end = Invitee(self.lab.url()).accept(self.invite(""))
        self.assertEqual(urlsplit(end).path, f"/realms/{REALM}/account/")

    def test_without_the_value_it_ends_at_the_origin_of_the_shop(self) -> None:
        self.deploy("")
        self.lab.add_user(self.name)
        self.assertEqual(Invitee(self.lab.url()).accept(self.invite(SHOP)), ORIGIN)

    def test_the_value_reaches_a_client_the_realm_already_holds(self) -> None:
        self.deploy("")
        self.deploy(WELCOME)
        self.lab.add_user(self.name)
        self.assertEqual(Invitee(self.lab.url()).accept(self.invite(SHOP)), WELCOME)

    def test_a_new_person_ends_there_after_the_registration(self) -> None:
        self.deploy(WELCOME)
        guest = Invitee(self.lab.url())
        confirm = guest.register(self.invite(SHOP), self.name)
        self.assertIn("execution=VERIFY_EMAIL", confirm)
        invitation = self.mailbox.links.pop(self.address)
        guest.go(confirm)
        self.assertNotEqual(self.mailbox.links[self.address], invitation)
        choose = guest.go(self.mailbox.links[self.address]).headers["Location"]
        self.assertIn("execution=UPDATE_PASSWORD", choose)
        end = guest.fill(choose, "password-new", {})
        self.assertTrue(end.startswith(f"{WELCOME}&"), end)
        self.assertEqual(
            sorted(parse_qs(urlsplit(end).query)),
            ["code", "from", "iss", "session_state"],
        )

    def test_the_server_agrees_on_what_the_client_allows(self) -> None:
        self.deploy("")
        for url, allowed in (
            (ORIGIN, True),
            (f"{ORIGIN}/", True),
            (WELCOME, True),
            (f"{ORIGIN}.evil.example/", False),
            (f"{ORIGIN}:8443/", False),
            (ORIGIN.replace("https", "http"), False),
            ("https://evil.example.com/", False),
        ):
            with self.subTest(url):
                self.assertIs(self.accepts(url), allowed)
                self.assertIs(
                    any(invite_url.allows(e, url) for e in self.shop["redirectUris"]),
                    allowed,
                )


if __name__ == "__main__":
    unittest.main()
