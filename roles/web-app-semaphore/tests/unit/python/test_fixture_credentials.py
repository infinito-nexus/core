# covers: roles/web-app-semaphore/** roles/web-app-semaphore/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** cli/__init__.py cli/administration/__init__.py cli/administration/inventory/__init__.py cli/administration/inventory/credentials/__init__.py cli/administration/inventory/credentials/__main__.py cli/administration/inventory/credentials/emit.py cli/administration/inventory/credentials/openbao.py cli/administration/inventory/credentials/overrides.py cli/administration/inventory/credentials/prompts.py cli/administration/inventory/credentials/schema.py cli/administration/inventory/credentials/vault.py cli/administration/inventory/gateway/__init__.py cli/administration/inventory/gateway/plan.py cli/administration/inventory/onion/__init__.py cli/administration/inventory/provision/__init__.py cli/administration/inventory/provision/cli.py cli/administration/inventory/provision/credentials_generator.py cli/administration/inventory/provision/email_policy.py cli/administration/inventory/provision/filters.py cli/administration/inventory/provision/host_vars.py cli/administration/inventory/provision/inventory_generator.py cli/administration/inventory/provision/mirror_overrides.py cli/administration/inventory/provision/network_mode.py cli/administration/inventory/provision/passwords.py cli/administration/inventory/provision/project.py cli/administration/inventory/provision/remote_gateway.py cli/administration/inventory/provision/role_resolver.py cli/administration/inventory/provision/services/__init__.py cli/administration/inventory/provision/services/disabler.py cli/administration/inventory/provision/subprocess_runner.py cli/administration/inventory/provision/tor_node.py cli/administration/inventory/provision/users_generator.py cli/administration/inventory/provision/yaml_io.py cli/administration/inventory/ruamel_io.py cli/administration/inventory/user_renames.py cli/meta/__init__.py cli/meta/roles/__init__.py cli/meta/roles/applications/__init__.py cli/meta/roles/applications/role_name/__init__.py cli/meta/roles/applications/role_name/__main__.py roles/**
from __future__ import annotations

import importlib.util
import unittest

import jinja2
from ansible.errors import AnsibleFilterError
from ansible.plugins.filter.core import FilterModule as CoreFilters

from tests.utils.openbao_stub import OpenBaoStub
from utils import openbao_client
from utils.cache import ROLES_DIR
from utils.cache.users import openbao as openbao_users
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.services.database import has_single_database_service
from utils.roles.mapping import (
    ROLE_FILE_META_SECRETS,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_USERS,
    ROLE_FILE_VARS_MAIN,
)

from ._gates import gated_tasks

ROLE = ROLES_DIR / "web-app-semaphore"
INPUTS = ROLE / "tasks" / "utils" / "project" / "inputs.yml"
IDENTITY = ROLE / "tasks" / "utils" / "workspaces" / "identity.yml"
ROOT = "fixture/platform"
RUNNING = ["web-app-openbao", "web-app-semaphore", "web-svc-seaweedfs"]
CONSUMERS = ["web-app-nextcloud"]
TOKEN = "s.fixture-reader"
DATABASE_PASSWORD = "database_password"


def _load():
    path = ROLE / "filter_plugins" / "semaphore_fixture.py"
    spec = importlib.util.spec_from_file_location("semaphore_fixture", str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fixture = _load()


def environment():
    jinja = jinja2.Environment(
        autoescape=jinja2.select_autoescape(default_for_string=False)
    )
    jinja.filters.update(CoreFilters().filters())
    return jinja


def role_vars(role):
    return load_yaml_any(str(role / ROLE_FILE_VARS_MAIN))


def declared():
    return role_vars(ROLE)["SEMAPHORE_DEPLOY_FIXTURE_PLATFORM_CREDENTIALS"]


def secrets(running=RUNNING, consumers=CONSUMERS):
    return fixture.semaphore_fixture_secrets(declared(), ROOT, running, consumers)


def generated_credentials(application_id):
    """Args:
        application_id: the role whose inventory credentials are wanted.

    Returns:
        The credential names the inventory generates for the role: its
        ``meta/secrets.yml`` credentials plus ``database_password`` when it
        consumes exactly one database, as ``utils/manager/inventory.py`` adds it.
    """
    role = ROLES_DIR / application_id
    names = set(load_yaml_any(str(role / ROLE_FILE_META_SECRETS))["credentials"])
    services = load_yaml_any(str(role / ROLE_FILE_META_SERVICES)) or {}
    applications = {application_id: {"services": services}}
    if has_single_database_service(applications, application_id):
        names.add(DATABASE_PASSWORD)
    return names


def _tasks(node):
    if isinstance(node, list):
        for item in node:
            yield from _tasks(item)
    elif isinstance(node, dict):
        yield node
        for key in ("block", "rescue", "always"):
            yield from _tasks(node.get(key))


class TestFixtureSecrets(unittest.TestCase):
    def test_the_layout_follows_127_decision_3(self):
        found = {entry["path"]: entry["fields"] for entry in secrets()}
        self.assertEqual(
            found,
            {
                "fixture/platform/users/platform_administrator": ["password"],
                "fixture/platform/apps/web-app-openbao": [
                    "approle_role_id",
                    "approle_secret_id",
                ],
                "fixture/platform/apps/web-app-semaphore": sorted(
                    declared()["applications"]["web-app-semaphore"]
                ),
            },
        )

    def test_an_objstore_consumer_the_platform_runs_adds_its_key(self):
        found = secrets(running=[*RUNNING, *CONSUMERS])
        self.assertIn(
            {
                "kind": "apps",
                "name": "web-app-nextcloud",
                "path": "fixture/platform/apps/web-app-nextcloud",
                "fields": ["objstore_secret_key"],
            },
            found,
        )

    def test_negative_control_an_application_the_platform_does_not_run_is_left_out(
        self,
    ):
        paths = [entry["path"] for entry in secrets(running=["web-app-openbao"])]
        self.assertNotIn("fixture/platform/apps/svc-dns-knot", paths)
        self.assertNotIn("fixture/platform/apps/web-app-semaphore", paths)

    def test_every_declared_credential_is_one_its_role_declares(self):
        for application_id, names in declared()["applications"].items():
            with self.subTest(application_id=application_id):
                self.assertEqual(
                    sorted(set(names) - generated_credentials(application_id)), []
                )

    def test_negative_control_a_role_without_a_database_gets_no_database_password(
        self,
    ):
        self.assertIn(DATABASE_PASSWORD, generated_credentials("web-app-semaphore"))
        self.assertNotIn(DATABASE_PASSWORD, generated_credentials("svc-dns-knot"))
        users = set()
        for path in ROLES_DIR.glob(f"*/{ROLE_FILE_META_USERS}"):
            users |= set(load_yaml_any(str(path)) or {})
        self.assertEqual(sorted(set(declared()["users"]) - users), [])

    def test_the_fields_refuse_a_credential_the_application_lacks(self):
        entry = next(e for e in secrets() if e["name"] == "web-app-openbao")
        values = {"approle_role_id": "r", "approle_secret_id": "s", "seal_key": "k"}
        self.assertEqual(
            fixture.semaphore_fixture_fields(values, entry),
            {"approle_role_id": "r", "approle_secret_id": "s"},
        )
        with self.assertRaises(AnsibleFilterError) as caught:
            fixture.semaphore_fixture_fields({"approle_role_id": "r"}, entry)
        self.assertIn("approle_secret_id", str(caught.exception))
        self.assertNotIn("'r'", str(caught.exception))


class TestFixtureReferences(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stub = OpenBaoStub(tokens={TOKEN: ["platform/fixture/"]}, logins={})
        cls.addClassCleanup(cls.stub.close)

    def references(self):
        mount = role_vars(ROLE)["SEMAPHORE_DEPLOY_FIXTURE_BAO_MOUNT"]
        return fixture.semaphore_fixture_references(secrets(), mount)

    def test_the_references_hold_no_value_and_parse_as_openbao_references(self):
        built = self.references()
        self.assertEqual(
            built["users"]["platform_administrator"]["password"],
            {
                "openbao": "platform/fixture/platform/users/platform_administrator#password"
            },
        )
        self.assertEqual(
            [
                ".".join(parts)
                for parts, _ in openbao_users.user_references(built["users"])
            ],
            ["users.platform_administrator.password"],
        )
        for application_id, config in built["applications"].items():
            credentials = config["secrets"]["credentials"]
            with self.subTest(application_id=application_id):
                found = dict(openbao_client.references(credentials))
                self.assertEqual(sorted(found), sorted(credentials))

    def test_each_reference_reads_the_kv_v2_entry_the_writer_fills(self):
        for entry in secrets():
            self.stub.put(
                f"platform/{entry['path']}",
                {field: f"value-of-{field}" for field in entry["fields"]},
            )
        client = openbao_client.OpenBaoClient(self.stub.addr, self.stub.cafile, TOKEN)
        built = self.references()
        leaves = [
            *(ref for _, ref in openbao_users.user_references(built["users"])),
            *(
                ref
                for config in built["applications"].values()
                for _, ref in openbao_client.references(
                    config["secrets"]["credentials"]
                )
            ),
        ]
        for reference in leaves:
            with self.subTest(reference=str(reference)):
                self.assertEqual(client.read(reference), f"value-of-{reference.field}")
        self.assertTrue(
            all(
                path.startswith("platform/data/fixture/platform/")
                for method, path, _ in self.stub.requests
                if method == "GET"
            )
        )


class TestFixtureWriter(unittest.TestCase):
    def test_everything_but_the_resolver_waits_for_the_fixture(self):
        include = next(
            task
            for task in gated_tasks(load_yaml_any(str(INPUTS)))
            if "fixture/credentials.yml"
            in str(task.get("ansible.builtin.include_tasks"))
        )
        self.assertIn("SEMAPHORE_DEPLOY_FIXTURE_ENABLED | bool", include["when"])
        reader = next(
            task
            for task in _tasks(load_yaml_any(str(IDENTITY)))
            if "semaphore_fixture_reader_identity"
            in (task.get("ansible.builtin.set_fact") or {})
        )
        self.assertEqual(reader["when"], "SEMAPHORE_DEPLOY_FIXTURE_ENABLED | bool")
        role = role_vars(ROLE)["SEMAPHORE_WORKSPACES_VARIABLES"]["BAO_FIXTURE_ROLE"]
        template = environment().from_string(role)
        for enabled, expected in ((True, "workspace-fixture"), (False, "")):
            with self.subTest(enabled=enabled):
                self.assertEqual(
                    template.render(
                        SEMAPHORE_WORKSPACES_FIXTURE_BAO_ROLE="workspace-fixture",
                        SEMAPHORE_DEPLOY_FIXTURE_ENABLED=enabled,
                    ),
                    expected,
                )


class TestTheReaderIdentity(unittest.TestCase):
    def test_the_reader_binds_the_workspace_and_the_rotation_template(self):
        task = next(
            task
            for task in _tasks(load_yaml_any(str(IDENTITY)))
            if "semaphore_fixture_reader_identity"
            in (task.get("ansible.builtin.set_fact") or {})
        )
        identity = task["ansible.builtin.set_fact"]["semaphore_fixture_reader_identity"]
        jinja = environment()
        facts = {
            "semaphore_workspaces_identity": {
                "project_id": 3,
                "templates": {
                    "workspace": {"template_id": 30},
                    "members": {"template_id": 31},
                },
            },
            "semaphore_store_rotation_identity": {"project_id": 3, "template_id": 32},
        }
        self.assertEqual(jinja.from_string(identity["project_id"]).render(**facts), "3")
        self.assertEqual(
            [
                jinja.from_string(value).render(**facts)
                for value in identity["template_ids"]
            ],
            ["30", "32"],
        )


if __name__ == "__main__":
    unittest.main()
