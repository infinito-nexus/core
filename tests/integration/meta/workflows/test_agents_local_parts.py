"""The rows of ``call-test-agents-local.yml`` split the agents bundle without testing less.

Each row deploys one part of the bundle. Taken together the rows must give what
one deploy of the whole bundle gives: every role at the same variant with the
same services, every CLI test, every MCP client next to every server it
reaches, and every role next to each one it asks for in ``group_names``.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import re
import unittest
from functools import cache
from typing import TYPE_CHECKING, Any, NamedTuple

from tests.utils.ci.matrix import include_rows, init_vars, render
from utils.cache.applications import get_variants
from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.cache.yaml import load_yaml_any
from utils.inventory.bundle_apps import resolve
from utils.roles.applications.mcp import (
    MCP_SERVER_DIRECTIONS,
    declared_mcp_consumers,
    derive_allowed_consumers,
)
from utils.roles.applications.variants import resolve_round
from utils.roles.mapping import ROLE_FILE_META_MCP, ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    from collections.abc import Mapping

    from utils.roles.applications.variants import ResolvedRound

WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "call-test-agents-local.yml"
JOB = "agents-local"
BUNDLE = "agents"
ROLES = PROJECT_ROOT / "roles"
FILTER = ROLES / "test-e2e-cli" / "filter_plugins" / "discover_cli_roles.py"
SKIP = "TEST_E2E_CLI_SKIP_ROLES"
GUIDE = "web-app-docs"
STEP_LIMIT_MINUTES = 240
VARIANT = "0"
ASKING = ("defaults", "handlers", "meta/addons", "tasks", "templates", "vars")
BROWSER_ENV = "playwright.env.j2"
# Exception: the orchestrator only reports the zammad entry of its channel list.
# It sends through the first entry, and that is web-app-matrix.
UNTESTED_PAIRS = {("svc-ai-agent-orchestrator", "web-app-zammad")}
_DEPLOY = re.compile(r"\bmake\s+compose-deploy\b")
_APPS = re.compile(r'\sapps="([^"]*)"')
_VARIANT = re.compile(r"\svariant=(\S+)")
_PART = re.compile(r"matrix\.part\s*==\s*'([^']+)'")
_GROUP = re.compile(r"['\"]([a-z0-9-]+)['\"] (?:not )?in group_names")


class Part(NamedTuple):
    apps: list[str]
    skipped: set[str]
    variant: str


def deploy_step(job: Mapping[str, Any]) -> dict[str, Any]:
    """Return the step of the job that deploys.

    Args:
        job: the parsed agents-local job.
    """
    return next(s for s in job["steps"] if _DEPLOY.search(str(s.get("run"))))


def parts(job: Mapping[str, Any]) -> dict[str, Part]:
    """Return what each row of the job deploys and which CLI tests it skips.

    Args:
        job: the parsed agents-local job.

    Returns:
        The part per name. A deploy step that names no apps deploys the whole
        bundle.
    """
    found = {}
    for row in include_rows(job):
        run = render(deploy_step(job)["run"], row)
        apps = _APPS.search(run)
        found[row["part"] if apps else BUNDLE] = Part(
            apps=apps[1].split(",") if apps else resolve([BUNDLE]),
            skipped=set(init_vars(job, row)[SKIP]),
            variant=_VARIANT.search(run)[1],
        )
    return found


@cache
def _round(apps: tuple[str, ...]) -> ResolvedRound:
    return resolve_round(
        roles_dir=str(ROLES),
        round_index=int(VARIANT),
        primary_app_variants=dict.fromkeys(apps, int(VARIANT)),
        variants_per_app=get_variants(roles_dir=str(ROLES), readonly=True),
    )


def _services(resolved: ResolvedRound, role: str) -> dict:
    settled = resolved.services_overrides.get(role)
    if settled is not None:
        return settled
    path = ROLES / role / ROLE_FILE_META_SERVICES
    return load_yaml_any(str(path), default_if_missing={}) or {}


def _alike(part: ResolvedRound, whole: ResolvedRound) -> set[str]:
    return {
        role
        for role in set(part.include) & set(whole.include)
        if part.active_index.get(role) == whole.active_index.get(role)
        and _services(part, role) == _services(whole, role)
    }


@cache
def _cli_tests(roles: tuple[str, ...]) -> set[str]:
    spec = importlib.util.spec_from_file_location("discover_cli_roles", FILTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return set(
        module.discover_cli_roles(str(PROJECT_ROOT), only_roles=roles, mode="compose")
    )


@cache
def _asked_for(role: str) -> set[str]:
    return {
        peer
        for path in iter_project_files(
            extensions=(".yml", ".j2"),
            globs=[f"roles/{role}/{folder}/**" for folder in ASKING],
        )
        if not path.endswith(f"/{BROWSER_ENV}")
        for peer in _GROUP.findall(read_text(path))
    }


def _pairs(resolved: ResolvedRound) -> set[tuple[str, str]]:
    """Return the roles of a round that only work together while both are deployed.

    Args:
        resolved: one settled round.
    """
    services = {role: _services(resolved, role) for role in resolved.include}
    consumers = declared_mcp_consumers(services)
    pairs = set()
    for role, own in services.items():
        path = ROLES / role / ROLE_FILE_META_MCP
        block = load_yaml_any(str(path), default_if_missing={}) or {}
        if str(block.get("direction")).lower() in MCP_SERVER_DIRECTIONS:
            pairs |= {
                (client, role)
                for client in derive_allowed_consumers(role, services, consumers)
            }
        asked = _asked_for(role) | set(_GROUP.findall(str(own)))
        pairs |= {(role, peer) for peer in asked if peer in services}
    return pairs


def _step_problems(job: Mapping[str, Any]) -> list[str]:
    deploy = deploy_step(job)
    names = {row.get("part") for row in include_rows(job)}
    waited_for = {
        name for step in job["steps"] for name in _PART.findall(str(step.get("if")))
    }
    found = [f"a step waits for the unknown part {n}" for n in waited_for - names]
    if "matrix." in str(deploy.get("if")):
        found.append("the deploy step leaves out a part")
    if deploy["timeout-minutes"] > STEP_LIMIT_MINUTES:
        found.append(f"a part may deploy for {deploy['timeout-minutes']} minutes")
    return found


def _part_problems(name: str, part: Part, whole: ResolvedRound) -> list[str]:
    own = _round(tuple(part.apps))
    found = [
        f"{name} deploys {role} unlike the bundle, name it in its apps"
        for role in sorted(set(own.include) - _alike(own, whole))
    ]
    if set(own.include) >= set(whole.include):
        found.append(f"{name} deploys the whole bundle")
    if part.variant != VARIANT:
        found.append(f"{name} deploys variant {part.variant}, not {VARIANT}")
    return found


def problems(workflow: Mapping[str, Any]) -> list[str]:
    """Return why the rows do not split the bundle, or test less than it does.

    Args:
        workflow: the parsed agents-local workflow.
    """
    job = workflow["jobs"][JOB]
    bundle = resolve([BUNDLE])
    whole = _round(tuple(bundle))
    found = _step_problems(job)
    named: set[str] = set()
    deployed: set[str] = set()
    tested: set[str] = set()
    paired = set(UNTESTED_PAIRS)
    for name, part in parts(job).items():
        found.extend(_part_problems(name, part, whole))
        own = _round(tuple(part.apps))
        alike = _alike(own, whole)
        passengers = set(bundle).difference(part.apps)
        named |= set(part.apps)
        deployed |= alike
        tested |= (_cli_tests(own.include) & alike) - part.skipped - passengers
        paired |= _pairs(own)
    found.extend(f"no part names {role}" for role in bundle if role not in named)
    found.extend(f"no part deploys {r}" for r in whole.include if r not in deployed)
    found.extend(
        f"no part runs the CLI test of {role}"
        for role in sorted(_cli_tests(whole.include) - tested - {GUIDE})
    )
    found.extend(
        f"no part deploys {role} next to {peer}"
        for role, peer in sorted(_pairs(whole) - paired)
    )
    return found


class TestAgentsLocalParts(unittest.TestCase):
    def test_the_parts_test_all_of_the_bundle_and_none_deploys_it_whole(self) -> None:
        self.assertEqual(problems(load_yaml_any(str(WORKFLOW))), [])


class TestProblems(unittest.TestCase):
    def setUp(self) -> None:
        self.workflow = copy.deepcopy(load_yaml_any(str(WORKFLOW)))
        job = self.workflow["jobs"][JOB]
        self.rows = job["strategy"]["matrix"]["include"]
        self.deploy = deploy_step(job)

    def _drop(self, app: str) -> None:
        for row in self.rows:
            row["apps"] = ",".join(a for a in row["apps"].split(",") if a != app)

    def _add(self, name: str, apps: list[str], skipped: list[str]) -> None:
        self.rows.append(
            {"part": name, "apps": ",".join(apps), "cli_skip": json.dumps(skipped)}
        )

    def _found(self) -> list[str]:
        return problems(self.workflow)

    def test_a_part_with_the_whole_bundle_is_reported(self) -> None:
        self._add("all", resolve([BUNDLE]), [GUIDE])
        self.assertEqual(self._found(), ["all deploys the whole bundle"])

    def test_a_role_in_no_part_is_reported(self) -> None:
        self._drop("web-app-zammad")
        found = self._found()
        self.assertIn("no part names web-app-zammad", found)
        self.assertIn("no part deploys web-app-zammad", found)
        self.assertIn("no part runs the CLI test of web-app-zammad", found)

    def test_a_cli_test_every_part_skips_is_reported(self) -> None:
        for row in self.rows:
            row["cli_skip"] = json.dumps([*json.loads(row["cli_skip"]), "svc-ai-s1"])
        self.assertIn("no part runs the CLI test of svc-ai-s1", self._found())

    def test_a_cli_test_only_run_where_its_app_is_a_dependency_is_reported(
        self,
    ) -> None:
        self._drop("web-app-stalwart")
        self._add("mail", ["web-app-stalwart"], ["web-app-stalwart"])
        self.assertIn("no part runs the CLI test of web-app-stalwart", self._found())

    def test_a_server_away_from_its_mcp_clients_is_reported(self) -> None:
        self._drop("web-app-gitea")
        self._add("forge", ["web-app-gitea"], [])
        found = self._found()
        for client in ("web-app-hermes", "web-app-openclaw", "web-app-openwebui"):
            with self.subTest(client=client):
                self.assertIn(f"no part deploys {client} next to web-app-gitea", found)

    def test_a_role_away_from_one_its_vars_ask_for_is_reported(self) -> None:
        self._drop("web-app-matrix")
        self._add("chat", ["web-app-matrix"], [])
        self.assertIn(
            "no part deploys svc-ai-agent-orchestrator next to web-app-matrix",
            self._found(),
        )

    def test_a_role_with_other_services_than_in_the_bundle_is_reported(self) -> None:
        self._add("bare", ["web-app-keycloak"], [])
        self.assertIn(
            "bare deploys web-app-dashboard unlike the bundle, name it in its apps",
            self._found(),
        )

    def test_another_variant_is_reported(self) -> None:
        self.deploy["run"] = self.deploy["run"].replace("variant=0", "variant=1")
        self.assertEqual(
            self._found(),
            [f"{row['part']} deploys variant 1, not 0" for row in self.rows],
        )

    def test_a_deploy_step_for_some_parts_only_is_reported(self) -> None:
        self.deploy["if"] = "${{ matrix.part != 'none' }}"
        self.assertEqual(self._found(), ["the deploy step leaves out a part"])

    def test_a_step_for_a_part_that_is_gone_is_reported(self) -> None:
        for row in self.rows:
            row["part"] = f"new-{row['part']}"
        self.assertEqual(self._found(), ["a step waits for the unknown part platform"])

    def test_a_higher_limit_is_reported(self) -> None:
        self.deploy["timeout-minutes"] = STEP_LIMIT_MINUTES + 1
        self.assertEqual(self._found(), ["a part may deploy for 241 minutes"])


if __name__ == "__main__":
    unittest.main()
