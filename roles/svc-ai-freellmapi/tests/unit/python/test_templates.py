# covers: roles/svc-ai-freellmapi/** roles/svc-ai-freellmapi/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
import json
import shlex
import unittest
from types import SimpleNamespace

import jinja2
from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2.nativetypes import NativeEnvironment

from plugins.filter.dotenv import FilterModule
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.users import get_user_defaults
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_VARS_MAIN,
)

ROLE = PROJECT_ROOT / "roles/svc-ai-freellmapi"
MASKED = "{{ MASK_CREDENTIALS_IN_LOGS | bool }}"
ADMIN = {"email": "admin@example.test", "password": 'test$secret"\\\nvalue'}


def resolve_config(startup, *, mock_enabled):
    """Evaluate the role's FREELLMAPI_CONFIG the way Ansible's native templar does.

    Args:
        startup: services.freellmapi.startup_config.
        mock_enabled: services.mock.enabled.

    Returns:
        The mapping env.j2 serialises into FREEAPI_CONFIG_JSON.
    """
    variables = load_yaml(ROLE / ROLE_FILE_VARS_MAIN)
    mock = load_yaml(ROLE / ROLE_FILE_META_SERVICES)["mock"]
    env = NativeEnvironment(undefined=jinja2.StrictUndefined)
    env.filters.update(CoreFilters().filters())
    context = {
        "application_id": "svc-ai-freellmapi",
        "FREELLMAPI_STARTUP_CONFIG": startup,
        "FREELLMAPI_ADMIN": ADMIN,
        "FREELLMAPI_MOCK_ENABLED": mock_enabled,
        "FREELLMAPI_MOCK_CONTAINER": mock["name"],
        "FREELLMAPI_MOCK_PORT": mock["ports"]["internal"]["http"],
        "FREELLMAPI_MOCK_MODEL": mock["model"],
        "lookup": lambda kind, app, path: {"services.mock.context": mock["context"]}[
            path
        ],
    }
    context["FREELLMAPI_MOCK_PROVIDER"] = env.from_string(
        variables["FREELLMAPI_MOCK_PROVIDER"]
    ).render(**context)
    return env.from_string(variables["FREELLMAPI_CONFIG"]).render(**context)


class TestFreeLlmApiEnvironment(unittest.TestCase):
    def setUp(self):
        self.env = jinja2.Environment(
            loader=jinja2.FileSystemLoader(PROJECT_ROOT),
            undefined=jinja2.StrictUndefined,
            autoescape=jinja2.select_autoescape(default_for_string=False),
        )
        self.env.filters["dotenv_quote"] = FilterModule().filters()["dotenv_quote"]
        self.env.filters["combine"] = CoreFilters().filters()["combine"]
        self.env.filters["to_json"] = json.dumps
        self.env.filters["quote"] = CoreFilters().filters()["quote"]
        self.template = self.env.get_template(
            "roles/svc-ai-freellmapi/templates/env.j2"
        )

    def rendered_argv(self, command, *, runtime_user):
        """Render a shell task's command and split it the way the shell does.

        Args:
            command: raw value of the task's ``ansible.builtin.shell`` command.
            runtime_user: FREELLMAPI_RUNTIME_USER.

        Returns:
            The argument vector the shell passes to ``container``.
        """
        lookups = {
            "container_address": lambda app, service: f"address-of-{app}-{service}",
            "path_absolute": lambda path: str(PROJECT_ROOT / path),
            "file": lambda path: read_text(path).rstrip(),
        }
        context = {
            "application_id": "svc-ai-freellmapi",
            "FREELLMAPI_RUNTIME_USER": runtime_user,
            "lookup": lambda kind, *terms: lookups[kind](*terms),
        }
        address = load_yaml(ROLE / ROLE_FILE_VARS_MAIN)["FREELLMAPI_CONTAINER_ADDRESS"]
        context["FREELLMAPI_CONTAINER_ADDRESS"] = self.env.from_string(address).render(
            context
        )
        return shlex.split(self.env.from_string(command).render(context))

    def render(self, config, *, mock_enabled=False):
        return self.template.render(
            HOST_TIMEZONE="UTC",
            DEPLOYMENT_MODE="compose",
            FREELLMAPI_PORT=3001,
            FREELLMAPI_ENCRYPTION_KEY="a" * 64,
            FREELLMAPI_CONFIG=resolve_config(config, mock_enabled=mock_enabled),
        )

    def startup_config(self, rendered):
        line = next(
            line
            for line in rendered.splitlines()
            if line.startswith("FREEAPI_CONFIG_JSON=")
        )
        return json.loads(json.loads(line.split("=", 1)[1]).replace("$$", "$"))

    def test_empty_provider_config_still_provisions_the_platform_admin(self):
        rendered = self.render({})
        config = self.startup_config(rendered)
        self.assertEqual(
            config,
            {
                "admin": {
                    "email": "admin@example.test",
                    "password": 'test$secret"\\\nvalue',
                }
            },
        )
        self.assertIn("NODE_ENV=production", rendered)
        self.assertIn("PORT=3001", rendered)
        encryption = next(
            line for line in rendered.splitlines() if line.startswith("ENCRYPTION_KEY=")
        )
        self.assertEqual(json.loads(encryption.split("=", 1)[1]), "a" * 64)

    def test_declarative_config_keeps_credentials_in_one_dotenv_assignment(self):
        config = {
            "keys": [{"platform": "openrouter", "key": 'test$secret"\\\nvalue'}],
            "routing": {"strategy": "balanced"},
        }
        rendered = self.render(config)
        assignments = [
            line
            for line in rendered.splitlines()
            if line.startswith("FREEAPI_CONFIG_JSON=")
        ]
        self.assertEqual(len(assignments), 1)
        encoded = assignments[0].split("=", 1)[1]
        value = json.loads(encoded).replace("$$", "$")
        expected = {
            **config,
            "admin": {
                "email": "admin@example.test",
                "password": 'test$secret"\\\nvalue',
            },
        }
        self.assertEqual(json.loads(value), expected)

    def test_startup_config_cannot_replace_the_platform_admin(self):
        config = self.startup_config(
            self.render(
                {
                    "admin": {
                        "email": "other@example.test",
                        "password": "other-password",
                    },
                    "routing": {"strategy": "balanced"},
                }
            )
        )
        self.assertEqual(config["admin"]["email"], "admin@example.test")
        self.assertEqual(config["routing"], {"strategy": "balanced"})

    def test_admin_credentials_are_resolved_from_the_central_users_lookup(self):
        variables = load_yaml(ROLE / ROLE_FILE_VARS_MAIN)
        user = SimpleNamespace(
            email="central@example.test", password="central-password"
        )

        def lookup(kind, identity):
            self.assertEqual((kind, identity), ("users", "platform_administrator"))
            return user

        admin = {
            key: self.env.from_string(value).render(lookup=lookup)
            for key, value in variables["FREELLMAPI_ADMIN"].items()
        }
        self.assertEqual(admin, {"email": user.email, "password": user.password})

    def test_a_missing_encryption_key_fails_the_render(self):
        with self.assertRaises(jinja2.UndefinedError):
            self.template.render(
                HOST_TIMEZONE="UTC",
                DEPLOYMENT_MODE="compose",
                FREELLMAPI_PORT=3001,
                FREELLMAPI_CONFIG=resolve_config({}, mock_enabled=False),
            )

    def test_production_config_never_names_the_test_upstream(self):
        self.assertNotIn(
            "customProviders",
            self.startup_config(self.render({"routing": {"strategy": "balanced"}})),
        )
        self.assertIs(
            load_yaml(ROLE / ROLE_FILE_META_SERVICES)["mock"]["enabled"], False
        )

    def test_the_matrix_round_seeds_the_test_upstream_as_an_anonymous_tool_pool(self):
        operator = {"baseUrl": "http://lmstudio.example:1234/v1", "apiKey": "x"}
        config = self.startup_config(
            self.render({"customProviders": [operator]}, mock_enabled=True)
        )
        mock = load_yaml(ROLE / ROLE_FILE_META_SERVICES)["mock"]
        self.assertEqual(config["admin"]["email"], "admin@example.test")
        self.assertEqual(config["customProviders"][0], operator)
        self.assertEqual(
            config["customProviders"][1],
            {
                "baseUrl": f"http://{mock['name']}:{mock['ports']['internal']['http']}/v1",
                "apiKey": "no-key",
                "label": "Infinito.Nexus deterministic test upstream",
                "models": [
                    {
                        "model": mock["model"],
                        "contextWindow": mock["context"],
                        "supportsTools": True,
                    }
                ],
            },
        )
        self.assertIs(
            type(config["customProviders"][1]["models"][0]["contextWindow"]), int
        )

    def test_the_test_upstream_receives_no_gateway_secret(self):
        rendered = self.env.get_template(
            "roles/svc-ai-freellmapi/templates/env/mock.j2"
        ).render(
            HOST_TIMEZONE="UTC",
            FREELLMAPI_MOCK_PORT=3002,
            FREELLMAPI_MOCK_MODEL="infinito-mock",
        )
        self.assertIn("PORT=3002", rendered)
        self.assertIn("MOCK_MODEL=", rendered)
        self.assertNotIn("ENCRYPTION_KEY", rendered)
        self.assertNotIn("FREEAPI_CONFIG_JSON", rendered)

    def test_every_deploy_reconciles_after_start_and_masks_the_login_input(self):
        tasks = load_yaml_any(ROLE / "tasks/00_core.yml")
        self.assertEqual(tasks[-1]["ansible.builtin.include_tasks"], "01_admin.yml")
        self.assertTrue(tasks[-2]["vars"]["compose_handlers_flush"])
        _wait, reconcile, parse, check, report, persist = load_yaml_any(
            ROLE / "tasks/01_admin.yml"
        )
        self.assertEqual(reconcile["no_log"], MASKED)
        self.assertFalse(reconcile["failed_when"])
        self.assertEqual(parse["no_log"], MASKED)
        self.assertIn(
            "FREELLMAPI_RESULT_PREFIX",
            parse["ansible.builtin.set_fact"]["freellmapi_admin"],
        )
        self.assertEqual(report["when"], "freellmapi_admin.changed | bool")
        payload = self.env.from_string(
            reconcile["ansible.builtin.shell"]["stdin"]
        ).render(
            FREELLMAPI_ADMIN={
                "email": "admin@example.test",
                "password": "fixture-password",
            },
            FREELLMAPI_PORT=3001,
            lookup=lambda kind, seconds: seconds,
        )
        self.assertEqual(json.loads(payload)["admin"]["password"], "fixture-password")
        self.assertIn(
            "freellmapi_admin.login_verified | default(false) | bool",
            check["ansible.builtin.assert"]["that"],
        )
        self.assertEqual(persist["no_log"], MASKED)
        self.assertEqual(
            persist["ansible.builtin.include_role"]["name"], "sys-token-store"
        )
        self.assertEqual(
            persist["vars"]["sys_token_store_user_key"], "platform_administrator"
        )
        self.assertEqual(persist["vars"]["sys_token_store_app"], "{{ application_id }}")
        self.assertEqual(
            persist["vars"]["sys_token_store_token"], "{{ freellmapi_admin.api_key }}"
        )

    def test_reconcile_waits_until_the_server_owns_a_migrated_database(self):
        wait, reconcile = load_yaml_any(ROLE / "tasks/01_admin.yml")[:2]
        argv = self.rendered_argv(wait["ansible.builtin.shell"], runtime_user="node")
        exec_argv = self.rendered_argv(
            reconcile["ansible.builtin.shell"]["cmd"], runtime_user="node"
        )
        self.assertEqual(argv[:2], ["container", "inspect"])
        self.assertEqual(argv[-1], "address-of-svc-ai-freellmapi-freellmapi")
        self.assertEqual(argv[-1], exec_argv[exec_argv.index("--user") + 2])
        self.assertEqual(argv[argv.index("--format") + 1], "{{.State.Health.Status}}")
        until = self.env.from_string("{{ " + wait["until"] + " }}")
        register = wait["register"]
        verdicts = {
            status: until.render({register: {"stdout": status}})
            for status in ("starting", "unhealthy", "", "healthy\n")
        }
        self.assertEqual(
            verdicts,
            {
                "starting": "False",
                "unhealthy": "False",
                "": "False",
                "healthy\n": "True",
            },
        )
        self.assertGreaterEqual(int(wait["retries"]) * int(wait["delay"]), 120)

    def test_reconcile_runs_as_the_unprivileged_user_the_entrypoint_drops_to(self):
        reconcile = load_yaml_any(ROLE / "tasks/01_admin.yml")[1]
        users = get_user_defaults()
        runtime_user = self.env.from_string(
            load_yaml(ROLE / ROLE_FILE_VARS_MAIN)["FREELLMAPI_RUNTIME_USER"]
        ).render(lookup=lambda kind, key: {"users": users}[kind][key])
        argv = self.rendered_argv(
            reconcile["ansible.builtin.shell"]["cmd"], runtime_user=runtime_user
        )
        self.assertEqual(argv[argv.index("--user") + 1], users["node"]["username"])

    def test_reconcile_hands_the_script_to_node_as_one_unchanged_argument(self):
        reconcile = load_yaml_any(ROLE / "tasks/01_admin.yml")[1]
        argv = self.rendered_argv(
            reconcile["ansible.builtin.shell"]["cmd"], runtime_user="node"
        )
        script = read_text(str(ROLE / "files/javascript/reconcile_admin.js"))
        self.assertEqual(argv[-2:], ["-e", script.rstrip() + "\nmain();"])

    def test_marked_result_survives_image_import_output(self):
        from ansible.plugins.test.core import TestModule
        from jinja2.nativetypes import NativeEnvironment

        env = NativeEnvironment(undefined=jinja2.StrictUndefined)
        env.filters.update(CoreFilters().filters())
        env.tests.update(TestModule().tests())
        source = load_yaml_any(ROLE / "tasks/01_admin.yml")[2]
        prefix = load_yaml(ROLE / ROLE_FILE_VARS_MAIN)["FREELLMAPI_RESULT_PREFIX"]
        result = env.from_string(
            source["ansible.builtin.set_fact"]["freellmapi_admin"]
        ).render(
            FREELLMAPI_RESULT_PREFIX=prefix,
            freellmapi_admin_result={
                "stdout_lines": [
                    "◇ injected env (0) from .env",
                    prefix + json.dumps({"ok": True, "changed": False}),
                ]
            },
        )
        self.assertEqual(result, {"ok": True, "changed": False})
