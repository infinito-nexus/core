# covers: roles/web-app-openbao/** roles/web-app-openbao/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-keycloak/vars/main.yml roles/web-app-semaphore/vars/main.yml
from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from .._policy_support import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    effective,
    parse,
    render,
    template_source,
)

DEPLOY_WRITES = {
    "tenant/data/ws-0a-provision/s3": {"create", "read", "update"},
    "tenant/data/ws-0a-provision/dns": {"create", "read", "update"},
    "platform/data/workspaces/route53": {"create", "read", "update"},
    "platform/data/provision/cloudflare/example.org": {"create", "read", "update"},
    "platform/data/provision/cloudflare-zones": {"create", "read", "update"},
    "platform/metadata/provision/cloudflare-zones": {"delete"},
    "platform/metadata/provision/cloudflare/example.org": set(),
    "platform/data/provision/proxmox-echoserver": {"create", "read", "update"},
    "platform/data/provision/incus-echoserver": {"create", "read", "update"},
    "platform/data/provision/hetzner": set(),
    "tenant/data/ws-0a-provision/proxmox": {"create", "read", "update"},
    "tenant/metadata/ws-0a-provision/proxmox": {"list", "delete"},
    "tenant/config": {"read", "update"},
    "platform/config": set(),
    "platform/data/fixture/infinito.example/workspace-ssh": {
        "create",
        "read",
        "update",
    },
    "platform/metadata/fixture/infinito.example/workspace-ssh": set(),
    "platform/data/store/semaphore/workspaces": {"create", "read", "update"},
    "platform/data/store/semaphore": set(),
    "platform/data/store/invites/ws-0a/3f2a": set(),
    "platform/data/store/erpnext/api-identity": {"create", "read", "update"},
    "platform/data/store/erpnext": set(),
    "platform/data/store/rotation": set(),
    "platform/data/export/mail": {"create", "read", "update"},
    "platform/metadata/export/mail": {"delete"},
    "platform/data/export/s3": {"create", "read", "update"},
    "platform/data/export/keycloak": {"create", "read", "update"},
    "platform/data/export/other": set(),
    "platform/metadata/export/s3": set(),
    "platform/data/provision/dns-scope/ws-0a": {"create", "read", "update"},
    "platform/metadata/provision/dns-scope/ws-0a": {"read", "delete"},
}


EXPORT_LOGINS = (
    ("web-app-semaphore", "SEMAPHORE_EXPORT_MAIL_LOGIN"),
    ("web-app-semaphore", "SEMAPHORE_EXPORT_S3_LOGIN"),
    ("web-app-keycloak", "KEYCLOAK_EXPORT_CLIENT_LOGIN"),
)


class TestTheAnsiblePolicy(unittest.TestCase):
    def test_the_deploy_writes_exactly_its_workspace_entries(self) -> None:
        grants = parse(render("ansible-admin"))
        for path, expected in DEPLOY_WRITES.items():
            with self.subTest(path=path):
                self.assertEqual(effective(grants, path), expected)

    def test_the_deploy_may_write_every_export_login_the_roles_hand_over(
        self,
    ) -> None:
        grants = parse(render("ansible-admin"))
        for role, name in EXPORT_LOGINS:
            login = load_yaml_any(
                str(PROJECT_ROOT / "roles" / role / ROLE_FILE_VARS_MAIN)
            )[name]
            path = f"{login['mount']}/data/{login['path']}"
            with self.subTest(login=name, path=path):
                self.assertEqual(
                    effective(grants, path) & {"create", "read", "update"},
                    {"create", "read", "update"},
                )

    def test_control_a_deploy_that_cannot_write_tenant_data_fails(self) -> None:
        source = template_source("ansible-admin").replace(
            'path "{{ OPENBAO_TENANT_MOUNT }}/data/*" {\n'
            '  capabilities = ["create", "read", "update"]\n}\n',
            "",
        )
        self.assertNotEqual(source, template_source("ansible-admin"))
        grants = parse(render("ansible-admin", source))
        self.assertEqual(effective(grants, "tenant/data/ws-0a-provision/s3"), set())


if __name__ == "__main__":
    unittest.main()
