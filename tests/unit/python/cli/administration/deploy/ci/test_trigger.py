# covers: .github/workflows/call-test-deploy.yml .github/workflows/entry-manual-steer.yml ansible.cfg meta/categories.yml meta/distros.yml meta/packages.yml roles/**
from __future__ import annotations

import os
import unittest
import unittest.mock as mock
from typing import ClassVar

from cli.administration.deploy.ci.trigger import __main__ as trigger
from tests.utils.ci.job_names import deploy_job_name
from tests.utils.ci.run_name import render
from tests.utils.ci.staged_roles import DEPLOYED, stage_roles
from tests.utils.ci.trigger import run_trigger
from utils.github.variant.migration import MIGRATION_MODES
from utils.github.variant.pools import DISTROS, FILESYSTEMS
from utils.github.variant.selection import MIGRATION_SEPARATOR

from ._trigger_fakes import (
    _AXES,
    _FAILED_TOKENS,
    _JOBS,
    _NEVER,
    _RUN_URL,
    _SOURCE_CONFIG,
    _SOURCE_RUN,
    _STILL,
    _green,
    _job,
    _refuse,
    _Stubbed,
)

_REAL_PROBLEMS = trigger.validate.problems


class TestTriggerMain(_Stubbed, unittest.TestCase):
    def test_default_triggers_all(self) -> None:
        trial = run_trigger([])
        self.assertEqual(trial.rc, 0)
        self.assertEqual(
            trial.dispatched,
            [
                {
                    "workflow": "entry-manual-steer.yml",
                    "ref": "feature/x",
                    "whitelist": "__ALL__",
                    "priority": "",
                    "config": {},
                    "repo": "o/r",
                }
            ],
        )

    def test_priority_is_dispatched_with_the_axis_overrides(self) -> None:
        self.problems.side_effect = _REAL_PROBLEMS
        trial = run_trigger(
            [
                "--priority",
                "web-app-b#1@compose  web-app-a#0@swarm",
                "--workspace",
                "false",
                "--chunk-gate",
                "false",
                "--filesystem",
                "btrfs",
            ]
        )
        self.assertEqual(trial.rc, 0)
        self.assertEqual(
            trial.dispatched[0]["priority"], "web-app-a#0@swarm web-app-b#1@compose"
        )
        self.assertEqual(
            trial.dispatched[0]["config"],
            {"workspace": "false", "chunk_gate": "false", "filesystem": "btrfs"},
        )

    def test_an_unusable_token_is_refused_before_anything_is_dispatched(self) -> None:
        self.problems.return_value = (["bad token"], [])
        trial = run_trigger(["--priority", "web-app-a#9"])
        self.assertEqual(trial.rc, 1)
        self.assertEqual(trial.dispatched, [], "a refused line must not reach CI")

    def test_priority_and_failed_cannot_both_build_the_line(self) -> None:
        self.assert_refused(
            ["--failed", "--priority", "web-app-a#0"],
            "--priority and --failed both build the priority line",
        )

    def test_apps_explicit_list(self) -> None:
        trial = run_trigger(["--apps", "web-app-a  web-app-b"])
        self.assertEqual(trial.rc, 0)
        self.assertEqual(trial.dispatched[0]["whitelist"], "web-app-a web-app-b")
        self.assertEqual(trial.dispatched[0]["priority"], "")

    def test_failed_total_sends_priority_without_whitelist(self) -> None:
        trial = run_trigger(["--failed"], last={"_jobs": _JOBS})
        self.assertEqual(trial.rc, 0)
        self.assertEqual(trial.dispatched[0]["whitelist"], "")
        self.assertEqual(trial.dispatched[0]["priority"], _FAILED_TOKENS)

    def test_a_leftover_scope_argument_no_longer_narrows_the_modes(self) -> None:
        for scope in ("swarm", "compose", "total"):
            with self.subTest(scope=scope):
                trial = run_trigger(["--failed", scope], last={"_jobs": _JOBS})
                self.assertEqual(trial.dispatched[0]["priority"], _FAILED_TOKENS)

    def test_every_failed_mode_of_one_role_comes_back_separately(self) -> None:
        both = [
            _job("docker", "web-app-x", "failure"),
            _job("swarm", "web-app-x", "failure"),
        ]
        trial = run_trigger(["--failed"], last={"_jobs": both})
        self.assertEqual(
            trial.dispatched[0]["priority"],
            f"web-app-x#0,1@compose+clearnet{_AXES}{_STILL}"
            f" web-app-x#0,1@swarm+clearnet{_AXES}&direct{_STILL}",
        )

    def test_a_meshed_swarm_row_comes_back_meshed(self) -> None:
        meshed = [_job("swarm", "web-app-x", "failure", vpn=True)]
        trial = run_trigger(["--failed"], last={"_jobs": meshed})
        self.assertEqual(
            trial.dispatched[0]["priority"],
            f"web-app-x#0,1@swarm+clearnet{_AXES}&vpn{_STILL}",
        )

    def test_never_deployed_priority_roles_join_the_retrigger(self) -> None:
        trial = run_trigger(
            ["--failed", "--run", _RUN_URL], fetched=_SOURCE_RUN, inputs=_NEVER
        )
        self.assertEqual(trial.rc, 0)
        self.assertEqual(
            trial.dispatched[0]["priority"], f"web-app-never {_FAILED_TOKENS}"
        )

    def test_an_unreadable_job_log_aborts_instead_of_dropping_the_priority(
        self,
    ) -> None:
        source = {
            "jobs": _JOBS,
            "displayTitle": render({**_SOURCE_CONFIG, "priority": "web-app-x"}),
        }
        with self.assertRaises(SystemExit):
            run_trigger(["--failed", "--run", _RUN_URL], fetched=source)

    def test_a_never_deployed_priority_role_alone_still_dispatches(self) -> None:
        green = [
            _job("docker", "web-app-x", "success"),
            _job("swarm", "web-app-x", "success"),
        ]
        trial = run_trigger(
            ["--failed", "--run", _RUN_URL],
            fetched={"jobs": green, "displayTitle": render({})},
            inputs=_NEVER,
        )
        self.assertEqual(trial.rc, 0)
        self.assertEqual(trial.dispatched[0]["priority"], "web-app-never")

    _RANKING: ClassVar[list[dict]] = [
        {
            "apps": f"web-app-{name}",
            "variant": "0",
            "mode": "compose",
            "network": "clearnet",
            "distro": DISTROS[0],
            "filesystem": FILESYSTEMS[0],
            "priority": "false",
            "clone": "false",
            "covered": "0",
            "id": str(index),
            "row": f"compose-web-app-{name}",
            "part": "",
        }
        for index, name in enumerate(("a", "b", "c"), start=1)
    ]

    def test_the_carried_offset_is_the_floor_for_the_new_one(self) -> None:
        """Without it the retrigger restarts at the head every time and
        redeploys the stretch its predecessors already proved."""
        trial = run_trigger(
            ["--failed"],
            last={"_jobs": _JOBS},
            inputs={"offset": "web-app-b#0"},
            entries=self._RANKING,
        )
        self.assertEqual(trial.dispatched[0]["config"]["offset"], "web-app-b#0")

    def test_the_green_stretch_behind_the_carried_offset_moves_it_on(self) -> None:
        trial = run_trigger(
            ["--failed"],
            last={"_jobs": [*_JOBS, _green("web-app-b"), _green("web-app-c")]},
            inputs={"offset": "web-app-b#0"},
            entries=self._RANKING,
        )
        self.assertEqual(trial.dispatched[0]["config"]["offset"], "web-app-c#0")

    _MULTI_JOBS: ClassVar[list[dict]] = [
        {
            "name": deploy_job_name("swarm", "web-app-x", "0,1", network="multi"),
            "status": "completed",
            "conclusion": "failure",
        },
        _green("web-app-b"),
        _green("web-app-c"),
    ]
    _MULTI_TOKEN = f"web-app-x#0,1@swarm+multi{_AXES}&direct{_STILL}"
    _CLEARNET_TOKEN = f"web-app-x#0,1@swarm+clearnet{_AXES}&direct{_STILL}"

    def test_a_multi_token_without_tor_is_remapped_and_the_offset_still_moves(
        self,
    ) -> None:
        self.problems.side_effect = _refuse(lambda pin: pin.network in ("tor", "multi"))
        trial = run_trigger(
            ["--failed", "--strict"],
            last={"_jobs": self._MULTI_JOBS},
            inputs={"offset": "web-app-b#0"},
            entries=self._RANKING,
        )
        self.assertEqual(trial.rc, 0)
        self.assertEqual(trial.dispatched[0]["priority"], self._CLEARNET_TOKEN)
        self.assertEqual(trial.dispatched[0]["config"]["offset"], "web-app-c#0")
        self.assertIn(
            f"remapped {self._MULTI_TOKEN} -> {self._CLEARNET_TOKEN}", trial.err
        )

    def test_a_token_no_value_repairs_is_dropped_and_nothing_is_left(self) -> None:
        self.problems.side_effect = _refuse(lambda pin: pin.architecture is not None)
        trial = run_trigger(
            ["--failed", "--strict", "--print"], last={"_jobs": self._MULTI_JOBS}
        )
        self.assertEqual(trial.rc, trigger.NOTHING_FAILED)
        self.assertEqual((trial.out, trial.dispatched), ("", []))
        self.assertIn(
            f"dropped {self._MULTI_TOKEN}: no architecture value deploys", trial.err
        )

    def test_the_regular_line_is_discovered_in_the_first_runs_own_order(
        self,
    ) -> None:
        before = os.environ.get("INFINITO_DISCOVERY_SEED")
        seeds: list[str | None] = []

        def entries(**_kwargs: object) -> list[dict]:
            seeds.append(os.environ.get("INFINITO_DISCOVERY_SEED"))
            return []

        trial = run_trigger(
            ["--failed", "--run", _RUN_URL],
            fetched=_SOURCE_RUN,
            entries=mock.Mock(side_effect=entries),
        )
        self.assertEqual(trial.rc, 0)
        self.assertEqual(seeds, ["55"])
        self.assertEqual(os.environ.get("INFINITO_DISCOVERY_SEED"), before)

    def test_print_keeps_the_resume_offset_off_stdout(self) -> None:
        trial = run_trigger(
            ["--failed", "--print"],
            last={"_jobs": [*_JOBS, _green("web-app-b"), _green("web-app-c")]},
            inputs={"offset": "web-app-b#0"},
            entries=self._RANKING,
        )
        self.assertEqual(trial.out, f"{_FAILED_TOKENS}\n")
        self.assertIn("Regular line resumes at: web-app-c#0", trial.err)

    def test_the_ranking_walks_the_migration_axis_the_validation_checks(
        self,
    ) -> None:
        token = f"web-app-a#0{MIGRATION_SEPARATOR}on"
        for mode in MIGRATION_MODES:
            with (
                self.subTest(migration=mode),
                mock.patch.object(
                    trigger.matrix, "entries_of", return_value=[]
                ) as ranked,
            ):
                config = {"migration": mode}
                trigger._entries(token, "", 0, config)
                trigger._problems(token, "", config)
                self.assertEqual(
                    ranked.call_args.kwargs["migration_mode"],
                    self.problems.call_args.kwargs["migration_mode"],
                )

    def test_failed_nothing_does_not_dispatch(self) -> None:
        green = [
            _job("docker", "web-app-x", "success"),
            _job("swarm", "web-app-x", "success"),
        ]
        trial = run_trigger(["--failed"], last={"_jobs": green})
        self.assertEqual(trial.rc, 0)
        self.assertEqual(trial.dispatched, [])

    def test_failed_with_run_url_uses_that_run(self) -> None:
        trial = run_trigger(["--failed", "--run", _RUN_URL], fetched=_SOURCE_RUN)
        self.assertEqual(trial.rc, 0)
        self.assertEqual(trial.dispatched[0]["priority"], _FAILED_TOKENS)
        self.assertEqual(trial.dispatched[0]["config"], _SOURCE_CONFIG)
        trial.fetch.assert_called_once()
        trial.find_last.assert_not_called()

    def test_failed_with_bare_run_id_resolves_against_branch_repo(self) -> None:
        trial = run_trigger(["--failed", "--run", "55"], fetched=_SOURCE_RUN)
        self.assertEqual(trial.rc, 0)
        self.assertEqual(trial.dispatched[0]["priority"], _FAILED_TOKENS)
        self.assertEqual(trial.dispatched[0]["config"], _SOURCE_CONFIG)
        trial.fetch.assert_called_once_with("55", repo="o/r")
        trial.find_last.assert_not_called()

    def test_print_writes_the_retrigger_line_and_dispatches_nothing(self) -> None:
        trial = run_trigger(
            ["--failed", "--run", _RUN_URL, "--print"],
            fetched=_SOURCE_RUN,
            inputs=_NEVER,
        )
        self.assertEqual(trial.rc, 0)
        self.assertEqual(trial.dispatched, [])
        self.assertEqual(trial.out, f"web-app-never {_FAILED_TOKENS}\n")

    def test_print_without_failed_is_refused(self) -> None:
        self.assert_refused(["--print"], "--print only applies with --failed")

    def test_apps_with_a_run_reproduces_its_configuration(self) -> None:
        trial = run_trigger(
            ["--apps", "web-app-a", "--run", _RUN_URL], fetched=_SOURCE_RUN
        )
        self.assertEqual(trial.rc, 0)
        sent = trial.dispatched[0]
        self.assertEqual(
            (sent["whitelist"], sent["priority"], sent["config"]),
            ("web-app-a", "", _SOURCE_CONFIG),
        )

    def test_chunk_gate_override_replaces_the_carried_value(self) -> None:
        trial = run_trigger(
            ["--failed", "--run", _RUN_URL, "--chunk-gate", "true"],
            fetched=_SOURCE_RUN,
        )
        self.assertEqual(trial.rc, 0)
        self.assertEqual(
            trial.dispatched[0]["config"], {**_SOURCE_CONFIG, "chunk_gate": "true"}
        )

    def test_chunk_gate_override_without_a_source_run(self) -> None:
        trial = run_trigger(["--chunk-gate", "false"])
        self.assertEqual(trial.rc, 0)
        self.assertEqual(trial.dispatched[0]["config"], {"chunk_gate": "false"})

    def test_chunk_gate_rejects_other_values(self) -> None:
        self.assert_refused(["--chunk-gate", "maybe"], "invalid choice: 'maybe'")

    def test_failed_no_run_found(self) -> None:
        trial = run_trigger(["--failed"])
        self.assertEqual(trial.rc, 1)
        self.assertEqual(trial.dispatched, [])

    def test_apps_and_failed_mutually_exclusive(self) -> None:
        self.assert_refused(["--failed", "--apps", "x"], "not allowed with argument")


class TestOutsideTheStages(_Stubbed, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        stage_roles(self, {"web-app-x": "pre-alpha", "web-app-y": "beta"})
        patcher = mock.patch.dict(os.environ, {"INFINITO_LIFECYCLES": DEPLOYED})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_typed_role_is_refused_before_anything_is_dispatched(self) -> None:
        trial = run_trigger(["--priority", "web-app-y web-app-x"])
        self.assertEqual(trial.rc, trigger.REFUSED)
        self.assertEqual(trial.dispatched, [])
        self.assertIn("add pre-alpha to the input lifecycles", trial.err)

    def test_a_failed_role_is_taken_off_the_retrigger(self) -> None:
        trial = run_trigger(["--failed"], last={"_jobs": _JOBS})
        self.assertEqual(trial.rc, 0)
        self.assertEqual(
            trial.dispatched[0]["priority"],
            f"web-app-y#0,1@compose+clearnet{_AXES}{_STILL}",
        )
        self.assertIn("not deployed: web-app-x (pre-alpha);", trial.err)

    def test_the_stages_of_this_machine_do_not_count(self) -> None:
        with mock.patch.dict(os.environ, {"INFINITO_LIFECYCLES": "stable"}):
            trial = run_trigger(["--failed"], last={"_jobs": _JOBS})
        self.assertEqual(
            trial.dispatched[0]["priority"],
            f"web-app-y#0,1@compose+clearnet{_AXES}{_STILL}",
        )

    def test_a_whitelist_without_its_last_role_does_not_turn_into_the_diff(
        self,
    ) -> None:
        source = {
            "jobs": _JOBS,
            "displayTitle": render({"whitelist": "web-app-x"}),
        }
        sent = run_trigger(["--failed", "--run", _RUN_URL], fetched=source).dispatched
        self.assertEqual(sent[0]["whitelist"], sent[0]["priority"])
        self.assertIn("web-app-y", sent[0]["whitelist"])

    def test_a_whitelist_keeps_the_roles_that_deploy(self) -> None:
        source = {
            "jobs": _JOBS,
            "displayTitle": render({"whitelist": "web-app-x web-app-z"}),
        }
        sent = run_trigger(["--failed", "--run", _RUN_URL], fetched=source).dispatched
        self.assertEqual(sent[0]["whitelist"], "web-app-z")

    def test_nothing_is_left_when_every_failed_role_goes(self) -> None:
        trial = run_trigger(
            ["--failed", "--print"],
            last={"_jobs": [_job("swarm", "web-app-x", "failure")]},
        )
        self.assertEqual(trial.rc, trigger.NOTHING_FAILED)
        self.assertEqual((trial.out, trial.dispatched), ("", []))


if __name__ == "__main__":
    unittest.main()
