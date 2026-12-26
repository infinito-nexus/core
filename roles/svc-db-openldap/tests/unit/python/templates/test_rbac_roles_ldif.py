import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text

TEMPLATE = (
    PROJECT_ROOT / "roles/svc-db-openldap/templates/ldif/groups/01_rbac_roles.ldif.j2"
)
OBJECT_CLASS = ["top", "groupOfNames"]
CONTAINER = "cn=app,ou=roles,dc=x"
ROLE_GROUP = "cn=app-administrator,ou=roles,dc=x"
OTHER = "cn=other,ou=roles,dc=x"
ENTRIES = {
    CONTAINER: {"cn": "app", "objectClass": OBJECT_CLASS, "member": [ROLE_GROUP]},
    ROLE_GROUP: {
        "cn": "app-administrator",
        "objectClass": OBJECT_CLASS,
        "member": ["uid=alice,ou=users,dc=x"],
    },
    OTHER: {"cn": "other", "objectClass": OBJECT_CLASS, "member": ["cn=e,dc=x"]},
}


def _render(entries: dict) -> str:
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
    )
    return env.from_string(read_text(str(TEMPLATE))).render(
        OPENLDAP_ROLE_ENTRIES=entries
    )


class TestRbacRolesLdif(unittest.TestCase):
    def test_the_order_of_the_applications_does_not_change_the_file(self):
        self.assertEqual(
            _render(ENTRIES), _render(dict(reversed(list(ENTRIES.items()))))
        )

    def test_a_container_comes_before_the_role_groups_it_names(self):
        names = [
            line.removeprefix("dn: ")
            for line in _render(dict(reversed(list(ENTRIES.items())))).splitlines()
            if line.startswith("dn: ")
        ]
        self.assertEqual(names, [CONTAINER, ROLE_GROUP, OTHER])


if __name__ == "__main__":
    unittest.main()
