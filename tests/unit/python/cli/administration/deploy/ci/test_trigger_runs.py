# covers: .github/workflows/call-test-deploy.yml .github/workflows/entry-manual-steer.yml ansible.cfg meta/categories.yml meta/distros.yml meta/packages.yml roles/**
from __future__ import annotations

import json
import pathlib
import subprocess
import tempfile
import unittest
import unittest.mock as mock
from typing import TYPE_CHECKING, ClassVar

from cli.administration.deploy.ci import gh
from cli.administration.deploy.ci.trigger import __main__ as trigger
from cli.administration.deploy.ci.trigger import ledger
from cli.meta.ci import matrix
from tests.utils.ci.job_names import deploy_job_name
from tests.utils.ci.run_name import render
from tests.utils.ci.trigger import run_trigger

from ._trigger_fakes import _AXES, _RUN_URL, _STILL, _green, _job, _row, _Stubbed

if TYPE_CHECKING:
    from collections.abc import Callable


_FORK_URL = "https://github.com/fork/r/actions/runs/1"  # nocheck: url
_UPSTREAM_URL = "https://github.com/up/r/actions/runs/2"  # nocheck: url
_FORK_CONFIG = {"distros": "arch", "mode": "swarm", "chunk_gate": "false"}
_UPSTREAM_CONFIG = {"distros": "centos", "mode": "compose", "chunk_gate": "true"}


class TestSeveralRuns(_Stubbed):
    _FORK_JOBS: ClassVar[list[dict]] = [
        _job("swarm", "web-app-x", "failure"),
        _job("docker", "web-app-y", "failure"),
    ]
    _UPSTREAM_JOBS: ClassVar[list[dict]] = [
        _job("swarm", "web-app-x", "failure"),
        _job("docker", "web-app-z", "failure"),
        _job("docker", "web-app-aborted", "cancelled"),
    ]

    def _fetched(
        self, jobs: dict[str, list[dict]] | None = None
    ) -> Callable[..., dict]:
        """Args:
        jobs: the jobs per run id that replace the class defaults.

        Returns:
            a ``gh.fetch_run`` stand-in answering both runs.
        """
        jobs = {"1": self._FORK_JOBS, "2": self._UPSTREAM_JOBS, **(jobs or {})}
        titles = {"1": render(_FORK_CONFIG), "2": render(_UPSTREAM_CONFIG)}
        return lambda run_id, **_kwargs: {
            "jobs": jobs[run_id],
            "displayTitle": titles[run_id],
        }

    def test_the_line_is_the_sorted_union_of_every_run(self) -> None:
        trial = run_trigger(
            ["--failed", "--strict", "--run", _FORK_URL, "--run", _UPSTREAM_URL],
            fetched=self._fetched(),
        )
        self.assertEqual(trial.rc, 0)
        self.assertEqual(
            trial.dispatched[0]["priority"],
            f"web-app-x#0,1@swarm+clearnet{_AXES}&direct{_STILL}"
            f" web-app-y#0,1@compose+clearnet{_AXES}{_STILL}"
            f" web-app-z#0,1@compose+clearnet{_AXES}{_STILL}",
        )

    def test_the_ledger_chain_stands_in_for_the_hand_listed_runs(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        path = str(pathlib.Path(scratch.name) / "ledger.json")
        ledger.record(
            path,
            repo="o/r",
            branch="feature/x",
            output=f"{_FORK_URL}\n",
            sources=[_UPSTREAM_URL],
            tokens=2,
        )
        dispatched = "https://github.com/o/r/actions/runs/3"  # nocheck: url
        trial = run_trigger(
            ["--failed", "--strict", "--ledger", path],
            fetched=self._fetched(),
            dispatch_output=f"{dispatched}\n",
        )
        self.assertEqual(trial.rc, 0)
        self.assertEqual(len(trial.dispatched[0]["priority"].split()), 3)
        self.assertEqual(trial.dispatched[0]["config"], _FORK_CONFIG)
        self.assertEqual(
            ledger.chain(path, "o/r", "feature/x"),
            [dispatched, _FORK_URL, _UPSTREAM_URL],
        )
        text = pathlib.Path(path).read_text(encoding="utf-8")  # nocheck: cache-read
        recorded = json.loads(text)[-1]
        self.assertEqual(recorded["tokens"], 3)

    def test_an_empty_or_unfailed_ledger_is_refused(self) -> None:
        for argv, message in (
            (["--failed", "--ledger", " "], "--ledger was empty"),
            (["--ledger", "l.json"], "--ledger only applies with --failed"),
        ):
            with self.subTest(argv=argv):
                self.assert_refused(argv, message)

    def test_the_configuration_comes_from_the_first_run(self) -> None:
        for first, second, config in (
            (_FORK_URL, _UPSTREAM_URL, _FORK_CONFIG),
            (_UPSTREAM_URL, _FORK_URL, _UPSTREAM_CONFIG),
        ):
            with self.subTest(first=first):
                trial = run_trigger(
                    ["--failed", "--strict", "--run", first, "--run", second],
                    fetched=self._fetched(),
                )
                self.assertEqual(trial.dispatched[0]["config"], config)

    def test_the_dispatch_targets_the_branch_repo_and_logs_their_own(self) -> None:
        trial = run_trigger(
            ["--failed", "--run", _FORK_URL, "--run", _UPSTREAM_URL],
            fetched=self._fetched(),
        )
        self.assertEqual(trial.dispatched[0]["repo"], "o/r")
        self.assertEqual(
            {call.args[1] for call in trial.read_logs.call_args_list},
            {"fork/r", "up/r"},
        )

    def test_a_row_another_run_did_not_finish_stays_unproven(self) -> None:
        ranking = mock.Mock(return_value=[_row("b", "false"), _row("c", "false")])
        fork = [_green("web-app-b"), _green("web-app-c"), *self._FORK_JOBS]
        upstream = [_job("docker", "web-app-c", "cancelled")]
        upstream[0]["name"] = deploy_job_name("docker", "web-app-c", "0")
        alone = run_trigger(
            ["--failed", "--run", _FORK_URL],
            fetched=self._fetched({"1": fork}),
            inputs={"offset": "web-app-b#0"},
            entries=ranking,
        )
        both = run_trigger(
            ["--failed", "--strict", "--run", _FORK_URL, "--run", _UPSTREAM_URL],
            fetched=self._fetched({"1": fork, "2": upstream}),
            inputs={"offset": "web-app-b#0"},
            entries=ranking,
        )
        self.assertEqual(alone.dispatched[0]["config"]["offset"], "web-app-c#0")
        self.assertEqual(both.dispatched[0]["config"]["offset"], "web-app-b#0")

    def test_the_window_is_anchored_on_the_first_runs_own_proof(self) -> None:
        ranking = mock.Mock(
            return_value=[_row("a", "false"), _row("b", "false"), _row("c", "false")]
        )
        fork = [_green("web-app-b"), _green("web-app-c"), *self._FORK_JOBS]
        upstream = [_job("docker", "web-app-b", "cancelled")]
        upstream[0]["name"] = deploy_job_name("docker", "web-app-b", "0")
        trial = run_trigger(
            ["--failed", "--strict", "--run", _FORK_URL, "--run", _UPSTREAM_URL],
            fetched=self._fetched({"1": fork, "2": upstream}),
            inputs={"offset": "web-app-gone#0"},
            entries=ranking,
        )
        self.assertEqual(trial.dispatched[0]["config"]["offset"], "web-app-b#0")

    def test_print_with_nothing_failed_leaves_stdout_empty(self) -> None:
        green = [_green("web-app-b")]
        trial = run_trigger(
            ["--failed", "--strict", "--run", _FORK_URL, "--print"],
            fetched=self._fetched({"1": green}),
        )
        self.assertEqual(trial.rc, trigger.NOTHING_FAILED)
        self.assertEqual(trial.out, "")
        self.assertIn("Nothing failed in that run", trial.err)

    def test_print_reports_a_planner_abort_apart_from_a_refusal(self) -> None:
        with mock.patch.object(
            matrix, "chunks_of", side_effect=SystemExit("too many chunk blocks")
        ):
            trial = run_trigger(
                ["--failed", "--strict", "--run", _FORK_URL, "--print"],
                fetched=self._fetched(),
            )
        self.assertEqual(trial.rc, trigger.PLAN_ABORTED)
        self.assertNotEqual(trigger.PLAN_ABORTED, trigger.REFUSED)
        self.assertEqual(trial.out, "")
        self.assertIn("the planner aborted on this line: too many", trial.err)
        self.assertNotIn("Priority tokens", trial.err)

    def test_print_plans_against_the_carried_whitelist(self) -> None:
        entries = mock.Mock(return_value=[])
        run_trigger(
            ["--failed", "--strict", "--run", _FORK_URL, "--print"],
            fetched=self._fetched(),
            inputs={"whitelist": "web-app-q"},
            entries=entries,
        )
        planned = [
            call.kwargs for call in entries.call_args_list if call.kwargs["priority"]
        ]
        self.assertEqual([kwargs["whitelist"] for kwargs in planned], ["web-app-q"])

    def test_print_reports_an_unreadable_run_with_its_own_status(self) -> None:
        def unreachable(*_args: object, **_kwargs: object) -> dict:
            raise SystemExit(4)

        for argv, fetched in (
            (["--run", _FORK_URL], unreachable),
            (["--run", "https://example.invalid/nope"], self._fetched()),
        ):
            with self.subTest(argv=argv):
                trial = run_trigger(
                    ["--failed", "--strict", *argv, "--print"], fetched=fetched
                )
                self.assertEqual(trial.rc, trigger.SOURCE_FAILED)
                self.assertEqual(trial.out, "")
                self.assertIn(f"error: cannot read run {argv[1]}", trial.err)

    def test_an_unreadable_run_still_fails_as_gh_did_without_print(self) -> None:
        def unreachable(*_args: object, **_kwargs: object) -> dict:
            raise SystemExit(4)

        with self.assertRaises(SystemExit) as ctx:
            run_trigger(["--failed", "--run", _FORK_URL], fetched=unreachable)
        self.assertEqual(ctx.exception.code, 4)

    def test_nothing_failed_names_every_run_read(self) -> None:
        green = [_green("web-app-b")]
        trial = run_trigger(
            ["--failed", "--run", _FORK_URL, "--run", _UPSTREAM_URL, "--print"],
            fetched=self._fetched({"1": green, "2": green}),
        )
        self.assertIn("Nothing failed in those 2 runs", trial.err)

    def test_print_without_a_deploy_run_has_its_own_status(self) -> None:
        trial = run_trigger(["--failed", "--print"])
        self.assertEqual(trial.rc, trigger.NO_RUN)
        self.assertEqual(trial.out, "")

    def test_print_summarises_on_stderr_and_keeps_stdout_the_line(self) -> None:
        planned = [_row("x", "true"), _row("y", "true")]

        def entries(**kwargs: object) -> list[dict]:
            return planned if kwargs["priority"] else []

        argv = ["--failed", "--strict", "--run", _FORK_URL, "--run", _UPSTREAM_URL]
        with mock.patch.object(matrix, "chunks_of", return_value=[planned[:1]]):
            trial = run_trigger(
                [*argv, "--print"],
                fetched=self._fetched(),
                entries=mock.Mock(side_effect=entries),
            )
        self.assertEqual(trial.rc, 0)
        self.assertEqual(trial.dispatched, [])
        self.assertEqual(len(trial.out.splitlines()), 1)
        self.assertEqual(len(trial.out.split()), 3)
        for line in (
            f"Run {_FORK_URL}: 2 failed, 0 never deployed",
            f"Run {_UPSTREAM_URL}: 2 failed, 0 never deployed",
            "Priority tokens: 3 (union, deduplicated)",
            "Priority rows planned: 1 of 2 discovered",
            "Regular line starts at the head",
            "Carried configuration: distros=arch, mode=swarm, chunk_gate=false",
            "Dispatch target: o/r@feature/x",
        ):
            self.assertIn(line, trial.err)

    def test_print_refuses_an_unusable_line_with_an_empty_stdout(self) -> None:
        self.problems.return_value = (["bad token"], [])
        trial = run_trigger(
            ["--failed", "--run", _FORK_URL, "--print"], fetched=self._fetched()
        )
        self.assertEqual(trial.rc, 1)
        self.assertEqual(trial.dispatched, [])
        self.assertEqual(trial.out, "")
        self.assertIn("error: bad token", trial.err)

    def test_argument_errors(self) -> None:
        for argv, message in (
            (
                ["--apps", "web-app-a", "--run", _FORK_URL, "--run", _UPSTREAM_URL],
                "--run is repeatable only with --failed",
            ),
            (["--run", "1", "--run", "2"], "--run is repeatable only with --failed"),
            (["--failed", "--run", " "], "--run was empty"),
            (["--apps", "  "], "--apps was empty"),
            (["--priority", " "], "--priority was empty"),
        ):
            with self.subTest(argv=argv):
                self.assert_refused(argv, message)


class TestAnyAxes(_Stubbed):
    _JOBS: ClassVar[list[dict]] = [
        _job("docker", "web-app-green", "success"),
        _job("swarm", "web-app-red", "failure"),
        _job("docker", "web-app-aborted", "cancelled"),
        {
            "name": deploy_job_name("swarm", "web-app-pending", "0,1"),
            "status": "in_progress",
            "conclusion": None,
        },
    ]
    _SOURCE_PRIORITY = "web-app-green web-app-never#1@swarm+tor"
    _BARE = "web-app-aborted web-app-never web-app-pending web-app-red"

    def _priority(self, *flags: str) -> str:
        trial = run_trigger(
            ["--failed", *flags, "--run", _RUN_URL],
            fetched={"jobs": self._JOBS, "displayTitle": render({})},
            inputs={"priority": self._SOURCE_PRIORITY},
        )
        self.assertEqual(trial.rc, 0)
        return trial.dispatched[0]["priority"]

    def test_every_role_that_was_not_green_comes_back_by_bare_name(self) -> None:
        self.assertEqual(self._priority("--any-axes"), self._BARE)

    def test_without_it_some_entry_keeps_its_axes(self) -> None:
        for flags in ((), ("--roles-only",), ("--strict", "--roles-only")):
            with self.subTest(flags=flags):
                self.assertNotEqual(self._priority(*flags), self._BARE)

    def test_it_refuses_strict_and_roles_only(self) -> None:
        for flag in ("--strict", "--roles-only"):
            with self.subTest(flag=flag):
                self.assert_refused(
                    ["--failed", "--any-axes", flag],
                    "--any-axes cannot be combined with --strict or --roles-only",
                )

    def test_it_only_applies_with_failed(self) -> None:
        self.assert_refused(["--any-axes"], "--any-axes only applies with --failed")


class TestBranchRemote(unittest.TestCase):
    def _resolve(self, upstream: str | None, push_default: str | None) -> str:
        remotes = "fork\norigin"

        def fake_run(args: list[str]) -> str:
            if args[1] == "rev-parse":
                if upstream is None:
                    raise subprocess.CalledProcessError(128, args)
                return upstream
            if args[1] == "remote" and len(args) == 2:
                return remotes
            if args[1] == "config":
                if push_default is None:
                    raise subprocess.CalledProcessError(1, args)
                return push_default
            raise AssertionError(f"unexpected git call: {args}")

        with mock.patch.object(gh, "_run", side_effect=fake_run):
            return gh._branch_remote()

    def test_tracking_remote_wins(self) -> None:
        self.assertEqual(self._resolve("origin/main", "fork"), "origin")

    def test_push_default_beats_origin_without_upstream(self) -> None:
        self.assertEqual(self._resolve(None, "fork"), "fork")

    def test_origin_when_no_upstream_and_no_push_default(self) -> None:
        self.assertEqual(self._resolve(None, None), "origin")

    def test_unknown_push_default_is_ignored(self) -> None:
        self.assertEqual(self._resolve(None, "gone"), "origin")


if __name__ == "__main__":
    unittest.main()
