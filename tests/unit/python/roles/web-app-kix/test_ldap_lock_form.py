from __future__ import annotations

import base64
import importlib.util
import json
import unittest
import xml.etree.ElementTree as ET

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import read_text
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.templating.ansible import _trust_as_template

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-kix"
VARS = ROLE / ROLE_FILE_VARS_MAIN
LOCK_TEMPLATE = ROLE / "templates" / "auth_ldap.conf.j2"
XML_TEMPLATE = ROLE / "templates" / "zzz_auth_ldap.xml.j2"
FILTER = ROLE / "filter_plugins" / "kix_ldap_lock.py"
SINK = "KIX_LDAP_SETTINGS"
ADMINISTRATOR = "Authentication###100-Infinito-LDAP"
USER = "Authentication###200-Infinito-LDAP-User"
PROBE_SECRET = "probe'pw\\with$specials"
SETTINGS = {
    "host": "ldap.example",
    "port": 636,
    "base_dn": "ou=users,dc=example",
    "search_user_dn": "cn=administrator,dc=example",
    "uid": "uid",
    "access_attr": "member",
    "administrator_group_dn": "cn=web-app-kix-administrator,ou=roles,dc=example",
    "user_group_dn": "cn=web-app-kix-user,ou=roles,dc=example",
    "contact_sync": {
        "Email": "mail",
        "UserLogin": "uid",
        "PrimaryOrganisationID": "SET:1",
    },
}


def _filter():
    spec = importlib.util.spec_from_file_location("kix_ldap_lock", FILTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.kix_ldap_lock_fields


def _render(path) -> str:
    variables = DataLoader().load_from_file(str(VARS), trusted_as_template=True)
    variables.update(
        {
            SINK: SETTINGS,
            "KIX_LDAP_BIND_PW": PROBE_SECRET,
            "KIX_LDAP_ROLE_SYNC": {},
            "KIX_LDAP_USAGE_CONTEXT_SYNC": {},
            "SOFTWARE_NAME": "Infinito.Nexus",
        }
    )
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(read_text(str(path))))


class TestTheLockedFileCarriesTheSink(unittest.TestCase):
    def test_each_backend_takes_its_managed_fields_from_the_sink(self) -> None:
        held = json.loads(
            base64.b64decode(
                _render(LOCK_TEMPLATE).split("decode_base64('")[1].split("'")[0]
            )
        )
        administrator = held[ADMINISTRATOR][0]["Config"]
        self.assertEqual(SETTINGS["host"], administrator["Host"])
        self.assertEqual(SETTINGS["port"], administrator["Params"]["port"])
        self.assertEqual(SETTINGS["uid"], administrator["AuthAttr"])
        self.assertEqual(SETTINGS["administrator_group_dn"], administrator["GroupDN"])
        self.assertEqual(SETTINGS["user_group_dn"], held[USER][0]["Config"]["GroupDN"])
        self.assertEqual(PROBE_SECRET, administrator["SearchUserPw"])

    def test_both_backends_sync_the_contact_by_the_map_of_the_sink(self) -> None:
        held = json.loads(
            base64.b64decode(
                _render(LOCK_TEMPLATE).split("decode_base64('")[1].split("'")[0]
            )
        )
        for option in (ADMINISTRATOR, USER):
            with self.subTest(option=option):
                (sync,) = held[option][0]["Sync"]
                self.assertEqual(
                    SETTINGS["contact_sync"], sync["Config"]["ContactUserSync"]
                )

    def test_the_read_returns_exactly_what_the_write_put_in(self) -> None:
        rendered = _render(LOCK_TEMPLATE).encode("utf-8")
        fields = _filter()({"content": base64.b64encode(rendered).decode("ascii")})
        self.assertEqual(SETTINGS, fields)
        self.assertNotIn(PROBE_SECRET, json.dumps(fields))

    def test_a_missing_or_foreign_file_reports_no_field(self) -> None:
        read = _filter()
        foreign = base64.b64encode(b"('Foo' => 1)").decode("ascii")
        for slurped in ({"failed": True}, {"content": ""}, {"content": foreign}):
            with self.subTest(slurped=slurped):
                self.assertEqual({}, read(slurped))

    def test_the_xml_default_holds_the_same_backends(self) -> None:
        root = ET.fromstring(_render(XML_TEMPLATE))  # noqa: S314 - parses the role's own template rendered from test values, no untrusted input
        locked = json.loads(
            base64.b64decode(
                _render(LOCK_TEMPLATE).split("decode_base64('")[1].split("'")[0]
            )
        )
        for item in root.iter("ConfigItem"):
            with self.subTest(option=item.get("Name")):
                self.assertEqual(
                    locked[item.get("Name")],
                    json.loads(item.find("Setting/Object").text),
                )


if __name__ == "__main__":
    unittest.main()
