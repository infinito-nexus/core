# covers: ansible.cfg meta/categories.yml meta/distros.yml meta/packages.yml roles/**
from __future__ import annotations

import io
import os
import unittest
import unittest.mock as mock
from contextlib import redirect_stderr, redirect_stdout

from cli.meta.ci import validate
from tests.utils.ci.sized_roles import size_roles
from tests.utils.ci.staged_roles import DEPLOYED, OUTSIDE, stage_roles
from utils.github.variant import axes, network

_ROWS = [
    {"name": "web-app-a", "variant": 0, "test_compose": True, "test_swarm": True},
    {"name": "web-app-a", "variant": 1, "test_compose": True, "test_swarm": False},
    {"name": "web-app-b", "variant": 0, "test_compose": False, "test_swarm": True},
]

_VARIANTS = {
    "web-app-a": [
        {"services": {"tor": {"enabled": True}}},
        {"services": {"tor": {"enabled": False}}},
    ],
    "web-app-b": [
        {
            "services": {"tor": {"enabled": True}},
            "networks": {"reachability": {"single_mode": True}},
        }
    ],
}

_NOTHING_DEPLOYED = ((), ())


def _problems(
    tokens: str,
    *,
    network_input: str = "auto",
    vpn_mode: str = "auto",
    whitelist: bool = False,
) -> tuple[list[str], list[str]]:
    with (
        mock.patch.object(validate.query, "discover_rows", return_value=_ROWS),
        mock.patch.object(validate, "get_variants", return_value=_VARIANTS),
        mock.patch.object(
            validate.matrix, "deployed_rounds", return_value=_NOTHING_DEPLOYED
        ),
    ):
        return validate.problems(
            tokens,
            modes=("compose", "swarm", "host"),
            network_input=network_input,
            vpn_mode=vpn_mode,
            distros=axes.DISTROS,
            filesystems=axes.FILESYSTEMS,
            lifecycles="",
            label="whitelist" if whitelist else "priority",
            priority=not whitelist,
        )


_NOTHING_LEFT = "leaves no (mode, network, mesh) combination"


class TestProblems(unittest.TestCase):
    def test_nothing_to_check_is_not_a_problem(self) -> None:
        self.assertEqual(_problems(""), ([], []))

    def test_a_token_the_branch_can_deploy_passes(self) -> None:
        self.assertEqual(_problems("web-app-a#0@swarm+tor"), ([], []))

    def test_a_variant_the_role_no_longer_declares_is_an_error(self) -> None:
        errors, warnings = _problems("web-app-a#7@compose+tor")
        self.assertEqual(warnings, [])
        self.assertIn("matches no discovered row", errors[0])
        self.assertIn("2 variant(s)", errors[0])

    def test_a_bare_role_that_matches_nothing_only_warns(self) -> None:
        errors, warnings = _problems("web-app-gone")
        self.assertEqual(errors, [])
        self.assertIn("web-app-gone", warnings[0])

    def test_a_pinned_role_the_run_never_discovers_only_warns(self) -> None:
        errors, warnings = _problems("web-app-gone#0,2")
        self.assertEqual(errors, [])
        self.assertIn("web-app-gone", warnings[0])

    def test_every_warning_names_a_role_the_run_never_discovers(self) -> None:
        errors, warnings = _problems(
            "web-app-a#7@compose+tor web-app-gone#0@swarm web-app-a#1@swarm+tor"
        )
        self.assertEqual(len(errors), 2)
        self.assertEqual(len(warnings), 1)
        self.assertIn("'web-app-gone#0@swarm' matches no discovered row", warnings[0])

    def test_a_bare_role_the_run_discovers_is_silent(self) -> None:
        self.assertEqual(_problems("web-app-a"), ([], []))

    def test_a_bare_role_is_judged_on_existence_not_on_variant_zero(self) -> None:
        rows = [{"name": "web-app-c", "variant": 4, "test_compose": True}]
        with (
            mock.patch.object(validate.query, "discover_rows", return_value=rows),
            mock.patch.object(
                validate, "get_variants", return_value={"web-app-c": [{"services": {}}]}
            ),
            mock.patch.object(
                validate.matrix, "deployed_rounds", return_value=_NOTHING_DEPLOYED
            ),
        ):
            errors, warnings = validate.problems(
                "web-app-c",
                modes=("compose",),
                network_input="auto",
                vpn_mode="auto",
                distros=axes.DISTROS,
                filesystems=axes.FILESYSTEMS,
                lifecycles="",
                label="priority",
            )
        self.assertEqual((errors, warnings), ([], []))

    def _bondless_multi(
        self, listed: list[str], deployed: tuple[str, ...]
    ) -> tuple[list[str], list[str]]:
        rows = [
            {
                "name": "web-app-c",
                "variant": 0,
                "test_compose": True,
                "services": listed,
            }
        ]
        with (
            mock.patch.object(validate.query, "discover_rows", return_value=rows),
            mock.patch.object(
                validate, "get_variants", return_value={"web-app-c": [{"services": {}}]}
            ),
            mock.patch.object(
                validate.matrix, "deployed_rounds", return_value=(deployed,)
            ),
        ):
            return validate.problems(
                "web-app-c#0@compose+multi",
                modes=("compose",),
                network_input="auto",
                vpn_mode="auto",
                distros=axes.DISTROS,
                filesystems=axes.FILESYSTEMS,
                lifecycles="",
                label="priority",
            )

    def test_a_role_without_a_bond_may_pin_multi_when_its_deploy_pulls_tor(
        self,
    ) -> None:
        tor = network.tor_provider()
        self.assertEqual(self._bondless_multi([tor], (tor,)), ([], []))

    def test_multi_is_judged_on_what_the_variant_deploys_not_on_discovery(
        self,
    ) -> None:
        errors, _warnings = self._bondless_multi([network.tor_provider()], ())
        self.assertIn("pinned network mode 'multi' is impossible", errors[0])

    def test_a_warning_still_separates_a_missing_role_from_a_present_one(self) -> None:
        _errors, warnings = _problems("web-app-a web-app-gone web-app-b")
        self.assertEqual(len(warnings), 1)
        self.assertIn("web-app-gone", warnings[0])

    def test_a_mode_the_row_does_not_offer_is_an_error(self) -> None:
        errors, _warnings = _problems("web-app-a#1@swarm+clearnet")
        self.assertIn("pinned mode 'swarm' is not available", errors[0])

    def test_a_network_mode_the_variant_rules_out_is_an_error(self) -> None:
        errors, _warnings = _problems("web-app-a#1@compose+tor")
        self.assertIn("pinned network mode 'tor' is impossible", errors[0])

    def test_a_network_mode_the_runs_network_axis_rules_out_is_an_error(self) -> None:
        errors, _warnings = _problems(
            "web-app-a#0@compose+clearnet", network_input="tor"
        )
        self.assertIn("pinned network mode 'clearnet' is impossible", errors[0])

    def test_a_network_mode_the_roles_reachability_rules_out_is_an_error(self) -> None:
        self.assertEqual(_problems("web-app-b#0@swarm+tor"), ([], []))
        errors, _warnings = _problems("web-app-b#0@swarm+multi")
        self.assertIn("pinned network mode 'multi' is impossible", errors[0])

    def test_a_mesh_state_the_mode_rules_out_is_an_error(self) -> None:
        errors, _warnings = _problems("web-app-a#0@compose+clearnet&vpn")
        self.assertIn("pinned mesh state vpn is impossible", errors[0])

    def test_a_mesh_state_the_mode_allows_passes(self) -> None:
        self.assertEqual(_problems("web-app-a#0@swarm+clearnet&vpn"), ([], []))

    def test_every_offender_is_reported_not_just_the_first(self) -> None:
        errors, _warnings = _problems(
            "web-app-a#7@compose+tor web-app-a#1@swarm+tor web-app-b#9@swarm+tor"
        )
        self.assertEqual(len(errors), 3)

    def test_a_csv_token_is_checked_variant_by_variant(self) -> None:
        errors, _warnings = _problems("web-app-a#0,7@compose+clearnet")
        self.assertEqual(len(errors), 1)
        self.assertIn("matches no discovered row", errors[0])

    def test_a_priority_variant_the_network_axis_leaves_nothing_is_an_error(
        self,
    ) -> None:
        errors, _warnings = _problems("web-app-b#0@swarm", network_input="multi")
        self.assertEqual(len(errors), 1)
        self.assertIn(_NOTHING_LEFT, errors[0])

    def test_the_same_priority_variant_under_a_network_it_can_take_passes(
        self,
    ) -> None:
        self.assertEqual(_problems("web-app-b#0@swarm", network_input="auto"), ([], []))

    def test_a_bare_priority_role_no_variant_can_deploy_is_an_error(self) -> None:
        errors, _warnings = _problems("web-app-b", network_input="multi")
        self.assertEqual(len(errors), 1)
        self.assertIn(_NOTHING_LEFT, errors[0])

    def test_a_bare_priority_role_passes_while_one_variant_can_deploy(self) -> None:
        self.assertEqual(_problems("web-app-a", network_input="tor"), ([], []))

    def test_a_whitelist_token_is_not_held_to_the_priority_rule(self) -> None:
        self.assertEqual(
            _problems("web-app-b#0@swarm", network_input="multi", whitelist=True),
            ([], []),
        )


class TestMain(unittest.TestCase):
    def _main(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(validate.query, "discover_rows", return_value=_ROWS),
            mock.patch.object(validate, "get_variants", return_value=_VARIANTS),
            mock.patch.object(
                validate.matrix, "deployed_rounds", return_value=_NOTHING_DEPLOYED
            ),
            mock.patch.object(validate, "baseline_tag", return_value=""),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = validate.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_a_valid_selection_exits_zero(self) -> None:
        code, out, _err = self._main(["--priority", "web-app-a#0@swarm+tor"])
        self.assertEqual(code, 0)
        self.assertIn("valid for this branch", out)

    def test_an_unusable_selection_exits_non_zero(self) -> None:
        code, _out, err = self._main(["--priority", "web-app-a#7"])
        self.assertEqual(code, 1)
        self.assertIn("::error::", err)

    def test_the_network_flag_is_the_runs_network_axis(self) -> None:
        code, _out, err = self._main(
            ["--network", "clearnet", "--priority", "web-app-a#0@swarm+tor"]
        )
        self.assertEqual(code, 1)
        self.assertIn("pinned network mode 'tor' is impossible", err)

    def test_both_inputs_are_checked_and_named_in_the_message(self) -> None:
        code, _out, err = self._main(
            ["--whitelist", "web-app-a#7", "--priority", "web-app-b#9"]
        )
        self.assertEqual(code, 1)
        self.assertIn("whitelist:", err)
        self.assertIn("priority:", err)

    def test_a_priority_token_left_without_a_combination_fails_the_run(
        self,
    ) -> None:
        code, _out, err = self._main(
            ["--network", "multi", "--priority", "web-app-b#0@swarm"]
        )
        self.assertEqual(code, 1)
        self.assertIn(_NOTHING_LEFT, err)

    def test_the_same_token_in_the_whitelist_does_not_fail_the_run(self) -> None:
        code, _out, _err = self._main(
            ["--network", "multi", "--whitelist", "web-app-b#0@swarm"]
        )
        self.assertEqual(code, 0)

    def test_a_selection_the_planner_refuses_fails_the_run(self) -> None:
        with mock.patch.object(
            validate.matrix, "candidates", side_effect=SystemExit("refused")
        ):
            code, _out, err = self._main(["--whitelist", "web-app-a#0@swarm+tor"])
        self.assertEqual(code, 1)
        self.assertIn("refuses them: refused", err)

    def test_a_whitelist_pin_the_priority_line_leads_passes(self) -> None:
        code, _out, err = self._main(
            [
                "--priority",
                "web-app-a#0@swarm+tor",
                "--whitelist",
                "web-app-a#0@compose web-app-a#1",
            ]
        )
        self.assertEqual((code, err), (0, ""))

    def test_a_warning_alone_does_not_fail_the_run(self) -> None:
        code, out, _err = self._main(["--whitelist", "web-app-gone"])
        self.assertEqual(code, 0)
        self.assertIn("::warning::", out)

    def test_require_discovery_refuses_a_row_the_run_never_discovers(self) -> None:
        code, out, err = self._main(
            ["--require-discovery", "--whitelist", "web-app-gone#0@swarm"]
        )
        self.assertEqual(code, 1)
        self.assertIn("::error::whitelist: 'web-app-gone#0@swarm'", err)
        self.assertNotIn("::warning::", out)
        self.assertIn("1 selection(s) name a role this run never discovers", err)
        self.assertNotIn("abort a chunk's discovery", err)

    def test_require_discovery_passes_a_row_the_run_discovers(self) -> None:
        code, out, err = self._main(
            ["--require-discovery", "--whitelist", "web-app-a#0@swarm+tor"]
        )
        self.assertEqual(code, 0)
        self.assertIn("valid for this branch", out)
        self.assertEqual(err, "")

    def test_each_cause_gets_its_own_summary(self) -> None:
        code, _out, err = self._main(
            [
                "--require-discovery",
                "--whitelist",
                "web-app-gone#0@swarm",
                "--priority",
                "web-app-a#7",
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("1 unusable selection(s). Every one of them would abort", err)
        self.assertIn("1 selection(s) name a role this run never discovers", err)

    def _staged(self, event: str, *argv: str) -> tuple[int, str, str]:
        stage_roles(self, {"web-app-a": "beta", **OUTSIDE})
        with mock.patch.dict(os.environ, {"GITHUB_EVENT_NAME": event}):
            return self._main(["--lifecycles", DEPLOYED, *argv])

    _CHANGED = ("--priority", "web-app-mirofish dsk-mcp-remote web-app-a")
    _CLOSURE = ("--whitelist", "dsk-mcp-remote web-app-a web-app-mirofish")

    def test_a_pull_request_names_all_dropped_roles_in_one_warning(self) -> None:
        code, out, err = self._staged("pull_request", *self._CHANGED, *self._CLOSURE)
        self.assertEqual((code, err), (0, ""))
        [warning] = [line for line in out.splitlines() if "::warning::" in line]
        self.assertIn(
            "not deployed: web-app-mirofish (pre-alpha), dsk-mcp-remote (pre-alpha);",
            warning,
        )

    def test_a_manual_run_refuses_a_dropped_role_on_the_priority_line(self) -> None:
        code, out, err = self._staged("workflow_dispatch", *self._CHANGED)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("::error::not deployed: web-app-mirofish (pre-alpha), ", err)
        self.assertIn("add pre-alpha to the input lifecycles", err)

    def test_a_manual_run_refuses_a_dropped_role_on_the_whitelist(self) -> None:
        code, _out, err = self._staged("workflow_dispatch", *self._CLOSURE)
        self.assertEqual(code, 1)
        self.assertIn("add pre-alpha to the input lifecycles", err)

    def test_require_discovery_refuses_a_dropped_role_in_any_run(self) -> None:
        code, _out, err = self._staged(
            "pull_request", "--require-discovery", *self._CLOSURE
        )
        self.assertEqual(code, 1)
        self.assertIn("add pre-alpha to the input lifecycles", err)

    def test_a_dropped_role_does_not_hide_another_problem(self) -> None:
        code, _out, err = self._staged(
            "workflow_dispatch", "--priority", "web-app-mirofish web-app-a#7"
        )
        self.assertEqual(code, 1)
        self.assertIn("'web-app-a#7' matches no discovered row", err)
        self.assertIn("not deployed: web-app-mirofish (pre-alpha);", err)

    def _sized(self, event: str, *argv: str) -> tuple[int, str, str]:
        size_roles(self, {"web-app-a": "80GB", "web-app-b": "2GB"})
        with mock.patch.dict(os.environ, {"GITHUB_EVENT_NAME": event}):
            return self._main([*argv])

    def test_a_manual_run_refuses_a_role_above_the_storage_limit(self) -> None:
        for line in ("--priority", "--whitelist"):
            with self.subTest(line=line):
                code, _out, err = self._sized("workflow_dispatch", line, "web-app-a")
                self.assertEqual(code, 1)
                self.assertRegex(
                    err, r"::error::not deployed: web-app-a \(needs 80 GB\);.* 60 GB"
                )

    def test_a_pull_request_warns_of_a_role_above_the_storage_limit(self) -> None:
        code, out, err = self._sized(
            "pull_request", "--priority", "web-app-a web-app-b"
        )
        self.assertEqual((code, err), (0, ""))
        [warning] = [line for line in out.splitlines() if "::warning::" in line]
        self.assertRegex(warning, r"not deployed: web-app-a \(needs 80 GB\);.* 60 GB")

    def test_a_run_that_drops_no_role_reports_nothing(self) -> None:
        for event in ("pull_request", "workflow_dispatch"):
            with self.subTest(event=event):
                self.assertEqual(
                    self._staged(
                        event, "--priority", "web-app-a", "--whitelist", "web-app-a"
                    ),
                    (0, "Selection inputs are valid for this branch.\n", ""),
                )


if __name__ == "__main__":
    unittest.main()
