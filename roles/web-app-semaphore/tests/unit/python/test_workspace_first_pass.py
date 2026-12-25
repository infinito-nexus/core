# covers: roles/web-app-semaphore/** roles/web-app-semaphore/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-gitea/templates/playwright.env.j2 roles/web-app-keycloak/templates/playwright.env.j2 roles/web-app-openbao/templates/playwright.env.j2 roles/web-svc-seaweedfs/templates/playwright.env.j2
from __future__ import annotations

import re
import unittest

from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

GROUP_VARS = "group_vars/all/00_general.yml"
POLICY = "DEPLOY_RUNS_WORKSPACE_SPECS"
PARTNER = "SEMAPHORE_PARTNER_WORKSPACE_SUITES"
SURVIVAL = "SEMAPHORE_WORKSPACES_SURVIVAL_SUITE"
PARTNERS = {
    "web-app-keycloak": "SEMAPHORE_WORKSPACES_ENABLED",
    "web-svc-seaweedfs": "SEAWEEDFS_WORKSPACES_ENABLED",
    "web-app-gitea": "SEMAPHORE_WORKSPACES_ENABLED",
    "web-app-openbao": "SEMAPHORE_WORKSPACES_ENABLED",
}
PARTNER_SUITES = {role: f"partners-{role.split('-', 2)[2]}" for role in PARTNERS}
GROUPS = ["web-app-semaphore", "web-app-openbao", "web-svc-seaweedfs"]
MODE_AWARE_POLICY = "{{ (IS_SWARM_MODE | bool) or not (DEPLOY_IS_UPDATE | bool) }}"


def _line(path: str, pattern: str) -> str:
    match = re.search(pattern, read_text(str(PROJECT_ROOT / path)), re.MULTILINE)
    if match is None:
        raise AssertionError(f"{path}: no line matches {pattern}")
    return match.group(1)


def expressions() -> dict[str, str]:
    """Returns:
    ``{name: expression}`` of the shipped expressions the policy decides: the
    policy, the partner suites, the survival suite, Semaphore's suites and
    every partner's workspace gate.
    """
    group_vars = load_yaml_any(str(PROJECT_ROOT / GROUP_VARS))
    semaphore_vars = load_yaml_any(
        str(PROJECT_ROOT / "roles/web-app-semaphore" / ROLE_FILE_VARS_MAIN)
    )
    found = {
        POLICY: group_vars[POLICY],
        PARTNER: group_vars[PARTNER],
        SURVIVAL: semaphore_vars[SURVIVAL],
        "web-app-semaphore": semaphore_vars["SEMAPHORE_WORKSPACES_SUITES"],
    }
    for role, key in PARTNERS.items():
        found[role] = _line(
            f"roles/{role}/templates/playwright.env.j2", rf"^{key}=(.*)$"
        )
    return found


def variant_suites(found: dict[str, str]) -> list[str]:
    """Args:
        found: the output of :func:`expressions`.

    Returns:
        A variant's suites: one runner part, the survival suite and every
        partner suite.
    """
    return ["workspace-runners-1", found[SURVIVAL], *PARTNER_SUITES.values()]


def render(
    found: dict[str, str], name: str, update: bool, swarm: bool, suites: list[str]
) -> object:
    """Args:
        found: the output of :func:`expressions`.
        name: the key of the expression to render.
        update: ``DEPLOY_IS_UPDATE`` of the pass.
        swarm: ``IS_SWARM_MODE`` of the pass.
        suites: ``services.semaphore.workspaces.suites`` of the variant.

    Returns:
        The native value the expression renders to.
    """
    env = NativeEnvironment()
    env.filters["bool"] = lambda value: str(value).lower() in ("true", "yes", "1")
    config = {
        "services.semaphore.workspaces.suites": suites,
        "services.workspaces-runner.enabled": True,
    }
    context = {
        "DEPLOY_IS_UPDATE": update,
        "IS_SWARM_MODE": swarm,
        "group_names": GROUPS,
        "lookup": lambda _kind, _app, path, *_rest: config[path],
        SURVIVAL: found[SURVIVAL],
    }
    for variable in (POLICY, PARTNER):
        context[variable] = env.from_string(found[variable]).render(context)
    return env.from_string(found[name]).render(context)


def pass_findings(found: dict[str, str]) -> list[str]:
    """Args:
        found: the output of :func:`expressions`.

    Returns:
        ``<name> update=<update> swarm=<swarm>`` per expression that renders
        otherwise: the first deploy runs every suite and every partner, the
        update deploy of either mode the survival suite alone.
    """
    suites = variant_suites(found)
    findings = []
    for update in (False, True):
        for swarm in (False, True):
            want, gate = ([found[SURVIVAL]], "false") if update else (suites, "true")
            label = f"update={update} swarm={swarm}"
            if render(found, "web-app-semaphore", update, swarm, suites) != want:
                findings.append(f"web-app-semaphore {label}")
            findings += [
                f"{role} {label}"
                for role in PARTNERS
                if render(found, role, update, swarm, suites) != gate
            ]
    return findings


def partner_findings(found: dict[str, str]) -> list[str]:
    """Args:
        found: the output of :func:`expressions`.

    Returns:
        ``<partner> with <suite>`` per first deploy of a variant listing only
        ``suite`` where the partner's gate opens for another partner's suite or
        stays closed for its own.
    """
    return [
        f"{role} with {suite}"
        for owner, suite in PARTNER_SUITES.items()
        for role in PARTNERS
        if render(found, role, False, False, [suite]) != str(role == owner).lower()
    ]


class TestWorkspaceFirstPass(unittest.TestCase):
    def test_workspace_specs_run_in_the_first_deploy_and_survival_in_both(
        self,
    ) -> None:
        self.assertEqual(pass_findings(expressions()), [])

    def test_each_partner_follows_its_own_suite(self) -> None:
        self.assertEqual(partner_findings(expressions()), [])

    def test_a_part_of_the_keycloak_suite_opens_keycloak_alone(self) -> None:
        found = expressions()
        for part in ("partners-keycloak-1", "partners-keycloak-2"):
            with self.subTest(part=part):
                self.assertEqual(
                    [
                        role
                        for role in PARTNERS
                        if render(found, role, False, False, [part]) == "true"
                    ],
                    ["web-app-keycloak"],
                )

    def test_negative_control_the_mode_aware_policy_runs_the_swarm_update_deploy(
        self,
    ) -> None:
        found = expressions()
        found[POLICY] = MODE_AWARE_POLICY
        label = "update=True swarm=True"
        self.assertEqual(
            pass_findings(found),
            [f"web-app-semaphore {label}", *(f"{role} {label}" for role in PARTNERS)],
        )

    def test_negative_control_without_the_survival_exception_the_update_runs_nothing(
        self,
    ) -> None:
        found = expressions()
        found["web-app-semaphore"] = re.sub(
            r"\belse\b.*", "else [] }}", found["web-app-semaphore"], flags=re.DOTALL
        )
        self.assertEqual(
            pass_findings(found),
            [
                "web-app-semaphore update=True swarm=False",
                "web-app-semaphore update=True swarm=True",
            ],
        )

    def test_negative_control_a_partner_reading_another_suite_is_reported(
        self,
    ) -> None:
        found = expressions()
        found["web-app-keycloak"] = found["web-app-keycloak"].replace(
            PARTNER_SUITES["web-app-keycloak"], PARTNER_SUITES["web-app-gitea"]
        )
        self.assertEqual(
            partner_findings(found),
            [
                f"web-app-keycloak with {PARTNER_SUITES['web-app-keycloak']}",
                f"web-app-keycloak with {PARTNER_SUITES['web-app-gitea']}",
            ],
        )


if __name__ == "__main__":
    unittest.main()
