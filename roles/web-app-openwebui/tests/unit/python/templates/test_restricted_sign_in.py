from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE_ID = "web-app-openwebui"
ROLE = PROJECT_ROOT / "roles" / ROLE_ID
ROLES_OU = "ou=roles,dc=example,dc=test"
USER_GROUP = f"/roles/{ROLE_ID}/user"
SETTINGS = {
    "OAUTH_ALLOWED_ROLES": "OPENWEBUI_OIDC_ALLOWED_ROLES",
    "LDAP_SEARCH_FILTER": "OPENWEBUI_LDAP_SEARCH_FILTER",
}


def rendered(name: str, restricted: bool) -> object:
    """
    Args:
        name: a variable of the role's ``vars/main.yml``.
        restricted: ``services.openwebui.restricted_sign_in``.

    Returns:
        The variable as Ansible renders it.
    """
    variables = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    env = NativeEnvironment(undefined=StrictUndefined)
    env.filters["bool"] = bool
    env.globals["lookup"] = lambda _kind, *, application_id, role: (
        f"roles/{application_id}/{role}"
    )
    return env.from_string(variables[name]).render(
        application_id=ROLE_ID,
        OPENWEBUI_RESTRICTED=restricted,
        LDAP={
            "USER": {"ATTRIBUTES": {"MEMBER_OF": "memberOf"}},
            "DN": {"OU": {"ROLES": ROLES_OU}},
        },
    )


def refusal() -> dict:
    return next(
        task
        for task in load_yaml_any(str(ROLE / "tasks/00_core.yml"))
        if task.get("when") == "OPENWEBUI_RESTRICTED | bool"
    )


def admitted(default_role: str, first_admin: bool, registration: bool) -> bool:
    """
    Args:
        default_role: ``services.openwebui.default_user_role``.
        first_admin: whether a grant step creates the first administrator.
        registration: whether visitors may register.

    Returns:
        Whether the deploy goes on with a limited sign-in.
    """
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    return all(
        env.compile_expression(str(that))(
            OPENWEBUI_SETTINGS={"default_user_role": default_role},
            OPENWEBUI_API_KEY_NEEDED=first_admin,
            OPENWEBUI_LOGIN_REGISTRATION=registration,
        )
        for that in refusal()["ansible.builtin.assert"]["that"]
    )


class TestRestrictedSignIn(unittest.TestCase):
    def test_the_env_takes_both_limits_from_the_variables(self) -> None:
        template = read_text(str(ROLE / "templates/env.j2"))
        jinja = NativeEnvironment(undefined=StrictUndefined)
        jinja.filters["dotenv_quote"] = str
        for key, variable in SETTINGS.items():
            with self.subTest(key=key):
                line = next(
                    raw for raw in template.splitlines() if raw.startswith(f"{key}=")
                )
                self.assertEqual(
                    f"{key}=limit", jinja.from_string(line).render({variable: "limit"})
                )

    def test_only_the_role_group_signs_in_through_keycloak(self) -> None:
        self.assertEqual(USER_GROUP, rendered("OPENWEBUI_OIDC_ALLOWED_ROLES", True))

    def test_only_the_role_groups_sign_in_through_the_directory(self) -> None:
        self.assertEqual(
            f"(|(memberOf=cn={ROLE_ID}-administrator,{ROLES_OU})"
            f"(memberOf=cn={ROLE_ID}-user,{ROLES_OU}))",
            rendered("OPENWEBUI_LDAP_SEARCH_FILTER", True),
        )

    def test_without_the_limit_everybody_signs_in(self) -> None:
        self.assertEqual("*", rendered("OPENWEBUI_OIDC_ALLOWED_ROLES", False))
        self.assertEqual(
            "(objectClass=*)", rendered("OPENWEBUI_LDAP_SEARCH_FILTER", False)
        )

    def test_the_limit_is_refused_while_another_way_in_stays_open(self) -> None:
        self.assertTrue(admitted("pending", True, False))
        for case in (
            ("user", True, False),
            ("admin", True, False),
            ("pending", False, False),
            ("pending", True, True),
        ):
            with self.subTest(case=case):
                self.assertFalse(admitted(*case))


if __name__ == "__main__":
    unittest.main()
