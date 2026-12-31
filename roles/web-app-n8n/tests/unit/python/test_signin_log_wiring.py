"""n8n loads the sign-in log hook, from a file the role stages and mounts.

n8n refuses to start when a file of ``EXTERNAL_HOOK_FILES`` is missing, and it
logs no sign-in when the hook is not listed.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from ansible.plugins.filter.core import path_join
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from plugins.filter.dotenv import FilterModule as DotenvFilters
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_VARS_MAIN,
)

ROLE = PROJECT_ROOT / "roles" / "web-app-n8n"
VARS = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))
VOLUMES = load_yaml(str(ROLE / ROLE_FILE_META_VOLUMES))
SERVICES = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))
TASKS = load_yaml_any(str(ROLE / "tasks" / "00_core.yml"))
HOOK = ROLE / "files" / "javascript" / "signin_log.js"
INSTANCE_DIR = "/opt/compose/n8n"


class Deployment:
    """
    Args:
        sso: whether the role signs its users in through Keycloak.
    """

    def __init__(self, sso: bool) -> None:
        self.sso = sso
        self.env = NativeEnvironment(undefined=StrictUndefined)
        self.env.filters.update(path_join=path_join, bool=bool)
        self.env.globals["lookup"] = self.lookup
        self.variables = {"application_id": VARS["application_id"]}
        self.variables["N8N_SSO_ENABLED"] = sso
        for name in (
            "N8N_HOOKS_FILE_HOST",
            "N8N_HOOKS_FILE_CONTAINER",
            "N8N_SIGNIN_LOG_FILE_HOST",
            "N8N_SIGNIN_LOG_FILE_CONTAINER",
            "N8N_HOOK_FILES",
        ):
            self.variables[name] = self.rendered(VARS[name])

    def lookup(self, kind: str, *terms: str):
        if kind == "container":
            return INSTANCE_DIR
        if kind == "path_absolute":
            return terms[0]
        if kind == "volume":
            return SimpleNamespace(target=VOLUMES[terms[1]]["mounts"][0]["target"])
        if kind == "email":
            return SimpleNamespace(enabled=False)
        if kind == "users":
            return SimpleNamespace(username="administrator")
        if terms[-1] == "services.sso.enabled":
            return self.sso
        if terms[-1] == "services.n8n.signin_log.field_limit":
            return SERVICES["n8n"]["signin_log"]["field_limit"]
        return ""

    def rendered(self, text: str):
        return self.env.from_string(text).render(self.variables)

    def mounts(self) -> dict[str, str]:
        """Return the host file of each config mount this deployment has."""
        return {
            mount["target"]: self.rendered(entry["source"])
            for entry in VOLUMES.values()
            if entry["type"] == "config"
            for mount in entry["mounts"]
            if "when" not in mount or self.rendered(mount["when"])
        }

    def staged(self) -> dict[str, str]:
        """Return the repository file behind each host file this deployment writes."""
        return {
            self.rendered(entry["dest"]): self.rendered(entry["src"])
            for task in TASKS
            for entry in task.get("vars", {}).get("role_templates", [])
            if self.rendered(f"{{{{ {task.get('when', True)} }}}}")
        }

    def environment(self) -> dict[str, str]:
        """Return the variables ``env.j2`` hands to the container."""
        env = Environment(
            loader=DictLoader(
                {
                    "env.j2": read_text(str(ROLE / "templates" / "env.j2")),
                    "roles/sys-svc-container/templates/env.j2": "",
                }
            ),
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        env.filters.update(DotenvFilters().filters())
        env.filters["bool"] = bool
        env.globals["lookup"] = self.lookup
        text = env.get_template("env.j2").render(
            {
                **self.variables,
                "DEPLOYMENT_MODE": "compose",
                "HOST_TIMEZONE": "UTC",
                "N8N_ENCRYPTION_KEY": "key",
                "N8N_HOSTNAME": "n8n.example.test",
                "N8N_INSTANCE_MCP_ENABLED": False,
                "N8N_INTERNAL_PORT": 5678,
                "N8N_LITELLM_ENABLED": False,
                "N8N_SSO_PROXY_SECRET": "secret",
                "N8N_WEB_PROTOCOL": "https",
            }
        )
        return dict(
            line.split("=", 1) for line in text.splitlines() if "=" in line.strip()
        )


class TestSigninLogWiring(unittest.TestCase):
    def test_n8n_loads_the_sign_in_hook_with_and_without_keycloak(self) -> None:
        for sso in (True, False):
            with self.subTest(sso=sso):
                deployment = Deployment(sso)
                mounts, staged = deployment.mounts(), deployment.staged()
                loaded = [
                    PROJECT_ROOT / staged[mounts[target]]
                    for target in deployment.environment()["EXTERNAL_HOOK_FILES"].split(
                        ":"
                    )
                ]
                self.assertIn(HOOK, loaded)
                self.assertTrue(all(source.is_file() for source in loaded))

    def test_the_hook_passes_the_template_module_unchanged(self) -> None:
        source = read_text(str(HOOK))
        env = Environment(autoescape=select_autoescape(default_for_string=False))
        self.assertEqual(env.from_string(source).render(), source.rstrip("\n"))


if __name__ == "__main__":
    unittest.main()
