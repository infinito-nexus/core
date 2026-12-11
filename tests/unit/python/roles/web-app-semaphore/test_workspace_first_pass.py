from __future__ import annotations

import re
import unittest

from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

GROUP_VARS = "group_vars/all/00_general.yml"
POLICY = "DEPLOY_RUNS_WORKSPACE_SPECS"
PARTNER = "SEMAPHORE_PARTNER_WORKSPACE_SPECS"
SUITES = ["workspace-runners", "partners"]
GROUPS = ["web-app-semaphore", "web-app-openbao", "web-svc-seaweedfs"]
CONFIG = {
    "services.semaphore.workspaces.suites": SUITES,
    "services.workspaces-runner.enabled": True,
}
PARTNERS = {
    "web-app-keycloak": "SEMAPHORE_WORKSPACES_ENABLED",
    "web-svc-seaweedfs": "SEAWEEDFS_WORKSPACES_ENABLED",
    "web-app-gitea": "SEMAPHORE_WORKSPACES_ENABLED",
    "web-app-openbao": "SEMAPHORE_WORKSPACES_ENABLED",
}
SEMAPHORE_STRIP = f" if {POLICY} | bool else []"
PARTNER_STRIP = f" and {POLICY} | bool"


def _line(path: str, pattern: str) -> str:
    match = re.search(pattern, read_text(str(PROJECT_ROOT / path)), re.MULTILINE)
    if match is None:
        raise AssertionError(f"{path}: no line matches {pattern}")
    return match.group(1)


def expressions() -> dict[str, str]:
    """The shipped Jinja expressions the policy decides.

    Returns:
        ``{name: expression}`` for the policy, the partner switch, Semaphore's
        suites and every partner's workspace gate.
    """
    group_vars = load_yaml_any(str(PROJECT_ROOT / GROUP_VARS))
    semaphore_vars = load_yaml_any(
        str(PROJECT_ROOT / "roles/web-app-semaphore" / ROLE_FILE_VARS_MAIN)
    )
    found = {
        POLICY: group_vars[POLICY],
        PARTNER: group_vars[PARTNER],
        "web-app-semaphore": semaphore_vars["SEMAPHORE_WORKSPACES_SUITES"],
    }
    for role, key in PARTNERS.items():
        found[role] = _line(
            f"roles/{role}/templates/playwright.env.j2", rf"^{key}=(.*)$"
        )
    return found


def render(found: dict[str, str], name: str, update: bool, swarm: bool) -> object:
    """Render one expression the way a deploy pass sees it.

    Args:
        found: the output of :func:`expressions`.
        name: the key of the expression to render.
        update: ``DEPLOY_IS_UPDATE`` of the pass.
        swarm: ``IS_SWARM_MODE`` of the pass.

    Returns:
        The native value the expression renders to.
    """
    env = NativeEnvironment()
    env.filters["bool"] = lambda value: str(value).lower() in ("true", "yes", "1")
    context = {
        "DEPLOY_IS_UPDATE": update,
        "IS_SWARM_MODE": swarm,
        "group_names": GROUPS,
        "lookup": lambda _kind, _app, path, *_rest: CONFIG[path],
    }
    for variable in (POLICY, PARTNER):
        context[variable] = env.from_string(found[variable]).render(context)
    return env.from_string(found[name]).render(context)


def pass_findings(found: dict[str, str]) -> list[str]:
    """Names whose workspace specs run on a compose update deploy, or skip another pass.

    Args:
        found: the output of :func:`expressions`.
    """
    findings = []
    run, skip = (SUITES, "true"), ([], "false")
    want = {
        (False, False): run,
        (True, False): skip,
        (False, True): run,
        (True, True): run,
    }
    for (update, swarm), (suites, gate) in want.items():
        label = f"update={update} swarm={swarm}"
        if render(found, "web-app-semaphore", update, swarm) != suites:
            findings.append(f"web-app-semaphore {label}")
        findings += [
            f"{role} {label}"
            for role in PARTNERS
            if render(found, role, update, swarm) != gate
        ]
    return findings


class TestWorkspaceFirstPass(unittest.TestCase):
    def test_workspace_specs_skip_only_the_compose_update_deploy(self) -> None:
        self.assertEqual(pass_findings(expressions()), [])

    def test_negative_control_without_the_policy_the_compose_update_deploy_runs_them(
        self,
    ) -> None:
        found = expressions()
        found["web-app-semaphore"] = found["web-app-semaphore"].replace(
            SEMAPHORE_STRIP, ""
        )
        found[PARTNER] = found[PARTNER].replace(PARTNER_STRIP, "")
        label = "update=True swarm=False"
        self.assertEqual(
            pass_findings(found),
            [f"web-app-semaphore {label}", *(f"{role} {label}" for role in PARTNERS)],
        )

    def test_negative_control_a_mode_blind_policy_skips_the_swarm_update_deploy(
        self,
    ) -> None:
        found = expressions()
        found[POLICY] = "{{ not (DEPLOY_IS_UPDATE | bool) }}"
        label = "update=True swarm=True"
        self.assertEqual(
            pass_findings(found),
            [f"web-app-semaphore {label}", *(f"{role} {label}" for role in PARTNERS)],
        )


if __name__ == "__main__":
    unittest.main()
