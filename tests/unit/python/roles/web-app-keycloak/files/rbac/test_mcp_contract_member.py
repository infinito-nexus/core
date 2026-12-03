from __future__ import annotations

import io
import json
import shlex
import sys
import unittest
import unittest.mock as mock
import urllib.parse
from contextlib import redirect_stdout

from jinja2 import Environment

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

sys.path.insert(0, str(PROJECT_ROOT / "roles/web-app-keycloak/files/python"))
sys.path.insert(0, str(PROJECT_ROOT / "roles/web-app-keycloak/files/python/rbac"))

import mcp_contract_member as m
from keycloak_admin import KeycloakHTTPError

CLIENT = "contract"
FOREIGN = ("/roles/app-c/administrator", "/roles/app-c/mcp/extra", "/other")


def mcp(app: str) -> str:
    """
    Args:
        app: an application id.

    Returns:
        The path of its mcp role group.
    """
    return f"/roles/{app}/{m.ROLE}"


def applied(wanted: list[str], held: list[str], plan=m.plan) -> set[str]:
    """
    Args:
        wanted: the mcp group paths the service account holds afterwards.
        held: the group paths it holds now.
        plan: the planning function.

    Returns:
        The group paths it holds once the plan ran.
    """
    join, leave = plan(wanted, held)
    return (set(held) | set(join)) - set(leave)


def exactness_findings(wanted: list[str], held: list[str], plan=m.plan) -> list[str]:
    """
    Args:
        wanted: the mcp group paths the service account holds afterwards.
        held: the group paths it holds now.
        plan: the planning function.

    Returns:
        What keeps the result from exactly the wanted mcp groups and every foreign group held.
    """
    after = applied(wanted, held, plan)
    groups = {path for path in after if m.is_mcp_group(path)}
    findings = [] if groups == set(wanted) else [f"mcp groups are {sorted(groups)}"]
    findings.extend(
        f"lost {path}"
        for path in held
        if not m.is_mcp_group(path) and path not in after
    )
    return findings


class TestPlan(unittest.TestCase):
    def test_the_plan_leaves_exactly_the_wanted_mcp_groups(self) -> None:
        for wanted, held in (
            ([mcp("app-a"), mcp("app-b")], []),
            ([mcp("app-a")], [mcp("app-a"), mcp("app-b"), *FOREIGN]),
            ([], [mcp("app-a"), *FOREIGN]),
            ([mcp("app-b")], [mcp("app-a")]),
        ):
            with self.subTest(wanted=wanted, held=held):
                self.assertEqual(exactness_findings(wanted, held), [])

    def test_a_converged_account_plans_nothing(self) -> None:
        held = [mcp("app-a"), *FOREIGN]
        self.assertEqual(m.plan([mcp("app-a")], held), ([], []))

    def test_negative_control_a_plan_without_leave_fails_the_check(self) -> None:
        def join_only(wanted, held):
            return m.plan(wanted, held)[0], []

        self.assertTrue(
            exactness_findings([mcp("app-a")], [mcp("app-b")], plan=join_only)
        )

    def test_negative_control_a_plan_leaving_every_group_fails_the_check(
        self,
    ) -> None:
        def leave_all(wanted, held):
            return m.plan(wanted, held)[0], sorted(set(held) - set(wanted))

        self.assertTrue(
            exactness_findings([mcp("app-a")], [mcp("app-a"), *FOREIGN], leave_all)
        )


class FakeRealm:
    """
    Args:
        held: group paths the service account holds.
        existing: group paths the realm holds.
    """

    def __init__(self, held: list[str], existing: list[str]) -> None:
        self.ids = {path: f"g{index}" for index, path in enumerate(existing)}
        self.held = set(held)

    def call(self, method, path, payload=None, timeout=60):
        route, _, query = path.partition("?")
        paths = {group: path for path, group in self.ids.items()}
        if route == "clients":
            wanted = urllib.parse.parse_qs(query)["clientId"][0]
            return [{"id": "uuid", "clientId": wanted}], ""
        if route == "clients/uuid/service-account-user":
            return {"id": "sa"}, ""
        if route == "users/sa/groups":
            first = int(urllib.parse.parse_qs(query)["first"][0])
            groups = [{"id": self.ids[p], "path": p} for p in sorted(self.held)]
            return groups[first:], ""
        if route.startswith("group-by-path/"):
            wanted = "/" + urllib.parse.unquote(route.removeprefix("group-by-path/"))
            if wanted not in self.ids:
                raise KeycloakHTTPError(method, route, 404)
            return {"id": self.ids[wanted]}, ""
        if route.startswith("users/sa/groups/"):
            group = paths[route.rsplit("/", 1)[1]]
            if method == "PUT":
                self.held.add(group)
            else:
                self.held.discard(group)
            return None, ""
        raise AssertionError(f"unexpected {method} {route}")


def run_main(kc: FakeRealm, wanted: list[str]) -> tuple[int, list[str]]:
    """
    Args:
        kc: the fake realm.
        wanted: the mcp group paths on stdin.

    Returns:
        The exit status and output lines of one ``main`` run.
    """
    env = {"KC_URL": "http://kc", "KC_PID": "1", "KC_REALM": "example.com"}
    out = io.StringIO()
    stdin = io.StringIO(json.dumps({"client": CLIENT, "groups": wanted}))
    with (
        mock.patch.dict(m.os.environ, env, clear=True),
        mock.patch.object(m, "container_credentials", lambda path: ("admin", "pw")),
        mock.patch.object(m, "Keycloak", lambda *args: kc),
        mock.patch.object(m.sys, "stdin", stdin),
        redirect_stdout(out),
    ):
        status = m.main()
    return status, out.getvalue().splitlines()


class TestMain(unittest.TestCase):
    def test_main_converges_the_account_and_a_second_run_changes_nothing(
        self,
    ) -> None:
        wanted = [mcp("app-a")]
        kc = FakeRealm([mcp("app-b"), *FOREIGN], [mcp("app-a"), mcp("app-b"), *FOREIGN])
        status, lines = run_main(kc, wanted)
        self.assertEqual(status, 0)
        self.assertEqual(kc.held, {*wanted, *FOREIGN})
        self.assertEqual(lines[-1], "summary changed=2")
        self.assertEqual(run_main(kc, wanted), (0, ["summary changed=0"]))

    def test_negative_control_a_missing_group_fails_the_run(self) -> None:
        kc = FakeRealm([], [mcp("app-a")])
        status, lines = run_main(kc, [mcp("app-a"), mcp("app-z")])
        self.assertEqual(status, 1)
        self.assertIn(f"missing group {mcp('app-z')}", lines)
        self.assertEqual(kc.held, {mcp("app-a")})


ROLE_DIR = PROJECT_ROOT / "roles/web-app-keycloak"
ROUTINES = ROLE_DIR / "tasks/03_manager_ops/update_routines.yml"
CONTRACT_DIR = "18_mcp_contract_client"
JINJA = Environment(autoescape=True)
JINJA.filters["bool"] = bool
JINJA.filters["quote"] = shlex.quote
JINJA.filters["kcadm_json"] = json.loads


def contract_routines_run(routines: list[dict], enabled: bool) -> list[str]:
    """
    Args:
        routines: the update routines.
        enabled: the value of ``MCP_CONTRACT_CLIENT_ENABLED``.

    Returns:
        The contract client routine files that run in that state.
    """
    return [
        str(task["include_tasks"]).rsplit("/", 1)[-1]
        for task in routines
        if f"{CONTRACT_DIR}/" in str(task.get("include_tasks", ""))
        and JINJA.compile_expression(str(task["when"]))(
            MCP_CONTRACT_CLIENT_ENABLED=enabled
        )
    ]


def client_enabled(expression: str, providers: list[str], runtime: str) -> bool:
    """
    Args:
        expression: the ``MCP_CONTRACT_CLIENT_ENABLED`` expression.
        providers: the value of ``MCP_ADAPTER_OIDC_PROVIDERS``.
        runtime: the value of ``RUNTIME``.

    Returns:
        Whether the expression enables the contract client.
    """
    test_runtime = JINJA.from_string(ai_var("MCP_TEST_RUNTIME")).render(RUNTIME=runtime)
    rendered = JINJA.from_string(expression).render(
        MCP_ADAPTER_OIDC_PROVIDERS=providers,
        RUNTIME=runtime,
        MCP_TEST_RUNTIME=test_runtime == "True",
    )
    return rendered == "True"


def gate_mismatches(expression: str) -> list[str]:
    """
    Args:
        expression: the ``MCP_CONTRACT_CLIENT_ENABLED`` expression.

    Returns:
        Every case the expression decides otherwise than the test-only rule.
    """
    cases = {
        "ci with an opt-in": (["web-app-gitea"], "github", True),
        "act with an opt-in": (["web-app-gitea"], "act", True),
        "production host with an opt-in": (["web-app-gitea"], "host", False),
        "ci without an opt-in": ([], "github", False),
    }
    return [
        name
        for name, (providers, runtime, expected) in cases.items()
        if client_enabled(expression, providers, runtime) is not expected
    ]


def realm_of(argv: list[str]) -> str:
    """
    Args:
        argv: a rendered kcadm command.

    Returns:
        The realm its ``-r`` names, or "" without one.
    """
    return argv[argv.index("-r") + 1] if "-r" in argv else ""


def client_paths(argv: list[str]) -> list[str]:
    """
    Args:
        argv: a rendered kcadm command.

    Returns:
        Every ``clients/...`` resource it addresses.
    """
    return [arg for arg in argv if arg.startswith("clients/")]


def ai_var(name: str) -> str:
    return load_yaml_any(str(PROJECT_ROOT / "group_vars/all/16_ai.yml"))[name]


def gate_expression() -> str:
    return ai_var("MCP_CONTRACT_CLIENT_ENABLED")


class TestContractClientSwitch(unittest.TestCase):
    def test_exactly_one_routine_runs_per_switch_state(self) -> None:
        routines = load_yaml_any(str(ROUTINES))
        for enabled, expected in ((True, ["enabled.yml"]), (False, ["disabled.yml"])):
            with self.subTest(enabled=enabled):
                self.assertEqual(expected, contract_routines_run(routines, enabled))

    def test_the_switch_off_deletes_exactly_the_contract_client_it_found(self) -> None:
        lookup, delete = load_yaml_any(
            str(ROLE_DIR / "tasks/update" / CONTRACT_DIR / "disabled.yml")
        )
        context = {
            "KEYCLOAK_EXEC_KCADM": "kcadm",
            "KEYCLOAK_REALM": "realm",
            "MCP_CONTRACT_CLIENT_ID": CLIENT,
        }
        queried = shlex.split(
            JINJA.from_string(lookup["ansible.builtin.shell"]).render(**context)
        )
        self.assertIn(f"clientId={CLIENT}", queried)
        self.assertEqual("realm", realm_of(queried))
        for stdout, ids in (("[]", []), ('[{"id": "c1"}, {"id": "c2"}]', ["c1", "c2"])):
            with self.subTest(stdout=stdout):
                found = JINJA.compile_expression(
                    str(delete["loop"]).strip().removeprefix("{{").removesuffix("}}")
                )(kc_mcp_contract_client_found={"stdout": stdout})
                for item in found:
                    argv = shlex.split(
                        JINJA.from_string(delete["ansible.builtin.shell"]).render(
                            **context, item=item
                        )
                    )
                    self.assertIn("delete", argv)
                    self.assertEqual("realm", realm_of(argv))
                    self.assertEqual([f"clients/{item['id']}"], client_paths(argv))
                self.assertEqual(ids, [item["id"] for item in found])

    def test_the_client_exists_only_in_test_runtimes_with_an_opt_in(self) -> None:
        self.assertEqual([], gate_mismatches(gate_expression()))

    def test_negative_control_a_gate_without_the_runtime_check_is_caught(
        self,
    ) -> None:
        ungated = "{{ MCP_ADAPTER_OIDC_PROVIDERS | length > 0 }}"
        self.assertIn("production host with an opt-in", gate_mismatches(ungated))


if __name__ == "__main__":
    unittest.main()
