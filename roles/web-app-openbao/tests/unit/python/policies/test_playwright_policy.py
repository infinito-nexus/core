# covers: ** reason: observe recorded it reading the repository as a whole
from __future__ import annotations

import ast
import re
import unittest
from typing import TYPE_CHECKING, Any

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN
from utils.software import SOFTWARE_VARS

from .._policy_support import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    ROLE_DIR,
    effective,
    parse,
    planted,
    render,
    template_source,
)
from ._task_includes import (
    STAGE_FILE,
    STAGE_INCLUDER,
    WRITER,
    include_key,
    included_file,
    role_stages,
    wiring_findings,
)

if TYPE_CHECKING:
    from collections.abc import Callable

TOKEN_LOOKUP_GRANTS = {
    "auth/token/accessors": {"list", "sudo"},
    "auth/token/lookup-accessor": {"update"},
    "sys/capabilities-accessor": {"update"},
}
PLAYWRIGHT_GRANTS = {
    "tenant/data/+/proxmox": {"read"},
    "tenant/data/+/incus": {"read"},
    "tenant/data/+/s3": {"read"},
    "tenant/data/+/dns": {"read"},
    "platform/data/provision/proxmox-*": {"read"},
    "platform/data/provision/incus-*": {"read"},
    "platform/data/provision/transit/ws-*": {"read"},
    "transit/keys/ws-*": {"read"},
    "platform/data/fixture/+/workspace-ssh": {"read"},
    "platform/data/playwright/semaphore": {"read"},
    "platform/data/playwright/store": {"read"},
    "auth/token/revoke-self": {"update"},
    **TOKEN_LOOKUP_GRANTS,
}
PLAYWRIGHT_PROBES = {
    "tenant/data/ws-0a-provision/proxmox": {"read"},
    "tenant/data/ws-0a-provision/incus": {"read"},
    "tenant/data/ws-0a-provision/s3": {"read"},
    "tenant/data/ws-0a-provision/dns": {"read"},
    "platform/data/provision/proxmox-echoserver": {"read"},
    "platform/data/provision/incus-echoserver": {"read"},
    "platform/data/provision/transit/ws-0a": {"read"},
    "transit/keys/ws-0a-provision": {"read"},
    "transit/datakey/plaintext/ws-0a-provision": set(),
    "transit/decrypt/ws-0a-provision": set(),
    "transit/export/encryption-key/ws-0a-provision": set(),
    "transit/backup/ws-0a-provision": set(),
    "platform/metadata/provision/transit/ws-0a": set(),
    "platform/data/fixture/platform/workspace-ssh": {"read"},
    "platform/data/fixture/platform/apps/web-app-semaphore": set(),
    "platform/data/fixture/platform/users/platform_administrator": set(),
    "platform/data/fixture/platform/workspace-ssh/extra": set(),
    "platform/metadata/fixture/platform/workspace-ssh": set(),
    "platform/data/playwright/semaphore": {"read"},
    "platform/data/playwright/store": {"read"},
    "tenant/data/ws-0a/probe/alpha": set(),
    "tenant/data/ws-0a-provision/proxmox/extra": set(),
    "tenant/metadata/ws-0a-provision/proxmox": set(),
    "platform/data/store/gitea": set(),
    "platform/data/store/semaphore": set(),
    "platform/data/provision/hetzner": set(),
    "platform/data/provision/cloudflare/example.org": set(),
    "platform/data/provision/cloudflare-zones": set(),
    "platform/data/workspaces/route53": set(),
    "platform/data/playwright/other": set(),
    "platform/metadata/playwright/store": set(),
    "auth/approle/role/store/secret-id": set(),
    "auth/approle/role/playwright/secret-id": set(),
    "sys/policies/acl/playwright": set(),
    "auth/token/accessors": {"list", "sudo"},
    "auth/token/accessors/x": set(),
    "auth/token/lookup-accessor": {"update"},
    "sys/capabilities-accessor": {"update"},
    "auth/token/revoke-accessor": set(),
    "auth/token/lookup": set(),
    "auth/token/lookup-self": set(),
    "auth/token/create": set(),
    "auth/token/create/ws-0a-transit-child": set(),
    "sys/capabilities": set(),
}
RUNTIME_GATE = re.compile(r"RUNTIME in \[[^\]]*\]")
PLANTED_GATE = "OPENBAO_WORKSPACES_ENABLED | bool"
PATH_ABSOLUTE_WRITER = (
    "{{ lookup('path_absolute', 'roles/web-app-openbao/tasks/utils/playwright.yml') }}"
)


def playwright_findings(grants: dict[str, set[str]]) -> list[str]:
    findings = [] if grants == PLAYWRIGHT_GRANTS else [f"grants {grants}"]
    findings.extend(
        f"{path}: {sorted(effective(grants, path))} != {sorted(expected)}"
        for path, expected in PLAYWRIGHT_PROBES.items()
        if effective(grants, path) != expected
    )
    return findings


def playwright_config() -> dict:
    services = load_yaml_any(str(ROLE_DIR / ROLE_FILE_META_SERVICES))
    return services["openbao"]["workspaces"]["playwright"]


def role_vars() -> dict[str, Any]:
    return load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))


def playwright_gate() -> str:
    return role_vars()["OPENBAO_PLAYWRIGHT_ENABLED"]


def runner_runtimes() -> list[str]:
    """
    Returns:
        The runtimes ``OPENBAO_PLAYWRIGHT_ENABLED`` names, those of the test
        runner.
    """
    gate = RUNTIME_GATE.search(playwright_gate())
    if gate is None:
        raise AssertionError("OPENBAO_PLAYWRIGHT_ENABLED names no runtime")
    return ast.literal_eval(gate[0].removeprefix("RUNTIME in "))


def playwright_enabled(runtime: str) -> bool:
    """
    Args:
        runtime: the ``RUNTIME`` of a deploy with workspaces.

    Returns:
        ``OPENBAO_PLAYWRIGHT_ENABLED`` of that deploy, evaluated from the role
        vars.
    """
    expression = playwright_gate().strip().removeprefix("{{").removesuffix("}}")
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    return env.compile_expression(expression)(
        RUNTIME=runtime, OPENBAO_WORKSPACES_ENABLED=True
    )


def deployed_grants(runtime: str) -> dict[str, set[str]]:
    """
    Args:
        runtime: see ``playwright_enabled``.

    Returns:
        The grants of the policy ``playwright`` OpenBao holds after a deploy in
        that runtime: the rendered template while ``08_playwright.yml``
        includes its writer, none once it withdraws the policy.
    """
    return parse(render("playwright")) if playwright_enabled(runtime) else {}


def stage_include_changed(change: Callable[[dict], dict]) -> dict[str, Any]:
    """
    Args:
        change: turns the include of ``08_playwright.yml`` into a planted one.

    Returns:
        The role stages with that include of ``01_init.yml`` replaced.
    """
    stages = role_stages()
    stages[STAGE_INCLUDER] = [
        change(task) if included_file(task) == STAGE_FILE else task
        for task in stages[STAGE_INCLUDER]
    ]
    return stages


def gated_apply(task: dict) -> dict:
    key = include_key(task)
    target = task[key]
    return {**task, key: {**target, "apply": {**target["apply"], "when": PLANTED_GATE}}}


class TestThePlaywrightPolicy(unittest.TestCase):
    def test_the_policy_reads_exactly_the_paths_the_specs_read(self) -> None:
        self.assertEqual(playwright_findings(parse(render("playwright"))), [])

    def test_control_a_widened_tenant_path_fails(self) -> None:
        grants = planted(
            "playwright",
            'path "tenant/data/*" {\n  capabilities = ["read"]\n}',
        )
        self.assertNotEqual(playwright_findings(grants), [])

    def test_control_a_widened_fixture_read_fails(self) -> None:
        grants = planted(
            "playwright",
            'path "platform/data/fixture/*" {\n  capabilities = ["read"]\n}',
        )
        self.assertNotEqual(playwright_findings(grants), [])

    def test_control_an_added_write_capability_fails(self) -> None:
        source = template_source("playwright").replace(
            '["read"]', '["create", "read"]', 1
        )
        self.assertNotEqual(source, template_source("playwright"))
        self.assertNotEqual(
            playwright_findings(parse(render("playwright", source))), []
        )

    def test_control_a_transit_data_key_grant_fails(self) -> None:
        grants = planted(
            "playwright",
            'path "transit/datakey/plaintext/ws-*" {\n  capabilities = ["update"]\n}',
        )
        self.assertNotEqual(playwright_findings(grants), [])

    def test_control_a_widened_transit_key_read_fails(self) -> None:
        grants = planted(
            "playwright",
            'path "transit/*" {\n  capabilities = ["read"]\n}',
        )
        self.assertNotEqual(playwright_findings(grants), [])

    def test_control_a_store_secret_id_grant_fails(self) -> None:
        grants = planted(
            "playwright",
            'path "auth/approle/role/store/secret-id" {\n  capabilities = ["update"]\n}',
        )
        self.assertNotEqual(playwright_findings(grants), [])

    def test_control_a_revoke_by_accessor_fails(self) -> None:
        grants = planted(
            "playwright",
            'path "auth/token/revoke-accessor" {\n  capabilities = ["update"]\n}',
        )
        self.assertNotEqual(playwright_findings(grants), [])

    def test_control_a_token_create_fails(self) -> None:
        grants = planted(
            "playwright",
            'path "auth/token/create" {\n  capabilities = ["update"]\n}',
        )
        self.assertNotEqual(playwright_findings(grants), [])


class TestTheTokenLookupGrant(unittest.TestCase):
    def test_a_test_runtime_deploy_grants_the_token_lookup(self) -> None:
        for runtime in runner_runtimes():
            grants = deployed_grants(runtime)
            for path, capabilities in TOKEN_LOOKUP_GRANTS.items():
                with self.subTest(runtime=runtime, path=path):
                    self.assertEqual(effective(grants, path), capabilities)

    def test_negative_control_a_production_deploy_grants_no_token_lookup(
        self,
    ) -> None:
        runtime = load_yaml_any(str(SOFTWARE_VARS))["RUNTIME"]
        self.assertNotIn(runtime, runner_runtimes())
        grants = deployed_grants(runtime)
        for path in TOKEN_LOOKUP_GRANTS:
            with self.subTest(path=path):
                self.assertEqual(effective(grants, path), set())

    def test_every_deploy_reaches_the_gated_writer_or_the_withdrawal(self) -> None:
        self.assertEqual(wiring_findings(role_stages()), [])

    def test_negative_control_a_second_includer_of_the_writer_is_caught(
        self,
    ) -> None:
        stages = {
            **role_stages(),
            "planted.yml": [{"ansible.builtin.include_tasks": {"file": WRITER}}],
        }
        self.assertEqual(wiring_findings(stages), [f"planted.yml includes {WRITER}"])

    def test_negative_control_a_path_absolute_include_of_the_writer_is_caught(
        self,
    ) -> None:
        stages = {
            **role_stages(),
            "planted.yml": [
                {"ansible.builtin.include_tasks": {"file": PATH_ABSOLUTE_WRITER}}
            ],
        }
        self.assertEqual(wiring_findings(stages), [f"planted.yml includes {WRITER}"])

    def test_negative_control_a_role_include_of_the_writer_is_caught(self) -> None:
        stages = {
            **role_stages(),
            "planted.yml": [
                {
                    "ansible.builtin.include_role": {
                        "name": "web-app-openbao",
                        "tasks_from": WRITER.removesuffix(".yml"),
                    }
                }
            ],
        }
        self.assertEqual(wiring_findings(stages), [f"planted.yml includes {WRITER}"])

    def test_negative_control_a_gated_stage_include_is_caught(self) -> None:
        expected = [f"{STAGE_INCLUDER} includes {STAGE_FILE} under {PLANTED_GATE}"]
        for kind, change in (
            ("when", lambda task: {**task, "when": PLANTED_GATE}),
            ("block", lambda task: {"block": [task], "when": PLANTED_GATE}),
            ("apply", gated_apply),
        ):
            with self.subTest(kind=kind):
                self.assertEqual(
                    wiring_findings(stage_include_changed(change)), expected
                )


class TestThePlaywrightLogins(unittest.TestCase):
    def test_the_policy_reads_exactly_the_configured_logins(self) -> None:
        config = playwright_config()
        prefix = f"{config['mount']}/data/playwright/"
        self.assertEqual(
            {
                pattern
                for pattern in parse(render("playwright"))
                if pattern.startswith(prefix)
            },
            {f"{config['mount']}/data/{path}" for path in config["logins"].values()},
        )

    def test_the_deploy_writes_and_withdraws_every_login(self) -> None:
        config = playwright_config()
        grants = parse(render("ansible-admin"))
        for path in config["logins"].values():
            with self.subTest(path=path):
                self.assertLessEqual(
                    {"create", "update"},
                    effective(grants, f"{config['mount']}/data/{path}"),
                )
                self.assertLessEqual(
                    {"delete"}, effective(grants, f"{config['mount']}/metadata/{path}")
                )


if __name__ == "__main__":
    unittest.main()
