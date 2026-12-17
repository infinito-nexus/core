# covers: meta/categories.yml meta/distros.yml meta/lifecycle.yml roles/**
"""Unit tests for the `cli.meta.roles.design` work queue."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from cli.meta.roles.design import (
    DesignCommit,
    GitError,
    RoleFacts,
    build_queue,
    candidate_roles,
    not_due,
    reason_of,
    state_of,
    version_gap,
)
from cli.meta.roles.design.__main__ import main as cli_main
from utils.cache.yaml import dump_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

NEVER_DESIGNED = RoleFacts(
    role="web-app-fresh",
    created=100,
    changed=100,
    designed=None,
    in_review=False,
    base_changed=False,
    designed_version=None,
    current_version="1.0.0",
    proposed=False,
)
DESIGNED = replace(
    NEVER_DESIGNED,
    role="web-app-designed",
    designed=DesignCommit(sha="a" * 40, timestamp=150),
    designed_version="1.0.0",
)


class TestVersionGap(unittest.TestCase):
    def test_leading_v_is_ignored(self) -> None:
        self.assertEqual(version_gap("v1.2.3", "1.4.0"), (0, 2, 3))

    def test_short_version_is_padded(self) -> None:
        self.assertEqual(version_gap("2.0", "1.9.9"), (1, 9, 9))

    def test_suffix_behind_the_number_is_ignored(self) -> None:
        self.assertEqual(version_gap("17-3.5", "18-3.5"), (1, 0, 0))

    def test_different_non_numeric_versions_have_the_minimal_gap(self) -> None:
        self.assertEqual(version_gap("latest", "stable"), (0, 0, 1))

    def test_equal_versions_have_no_gap(self) -> None:
        self.assertEqual(version_gap("1.2.3", "1.2.3"), (0, 0, 0))

    def test_equal_non_numeric_versions_have_no_gap(self) -> None:
        self.assertEqual(version_gap("latest", "latest"), (0, 0, 0))

    def test_missing_version_has_the_minimal_gap(self) -> None:
        self.assertEqual(version_gap(None, "1.2.3"), (0, 0, 1))

    def test_two_missing_versions_have_no_gap(self) -> None:
        self.assertEqual(version_gap(None, None), (0, 0, 0))

    def test_change_behind_the_number_has_the_minimal_gap(self) -> None:
        self.assertEqual(version_gap("2.4.0p32", "2.4.0p33"), (0, 0, 1))

    def test_change_in_the_fourth_component_has_the_minimal_gap(self) -> None:
        self.assertEqual(version_gap("1.2.3.4", "1.2.3.9"), (0, 0, 1))


class TestStateOf(unittest.TestCase):
    def test_role_without_design_commit_is_new(self) -> None:
        self.assertEqual(state_of(NEVER_DESIGNED), "new")

    def test_uncommitted_spec_is_in_review(self) -> None:
        self.assertEqual(state_of(replace(NEVER_DESIGNED, in_review=True)), "review")

    def test_review_outranks_a_stale_design(self) -> None:
        facts = replace(DESIGNED, in_review=True, base_changed=True)
        self.assertEqual(state_of(facts), "review")

    def test_base_change_alone_makes_a_design_stale(self) -> None:
        self.assertEqual(state_of(replace(DESIGNED, base_changed=True)), "stale")

    def test_version_gap_alone_makes_a_design_stale(self) -> None:
        self.assertEqual(state_of(replace(DESIGNED, current_version="1.0.1")), "stale")

    def test_unchanged_design_is_current(self) -> None:
        self.assertEqual(state_of(DESIGNED), "current")

    def test_a_proposal_on_an_unchanged_design_is_proposed(self) -> None:
        self.assertEqual(state_of(replace(DESIGNED, proposed=True)), "proposed")

    def test_new_and_stale_outrank_a_proposal(self) -> None:
        self.assertEqual(state_of(replace(NEVER_DESIGNED, proposed=True)), "new")
        stale = replace(DESIGNED, base_changed=True, proposed=True)
        self.assertEqual(state_of(stale), "stale")

    def test_a_proposed_role_names_the_tune_design_run(self) -> None:
        self.assertEqual(
            reason_of(replace(DESIGNED, proposed=True)),
            "tune-design proposal awaits a design pass",
        )


class TestReasonOf(unittest.TestCase):
    def test_new_role_was_never_designed(self) -> None:
        self.assertEqual(reason_of(NEVER_DESIGNED), "never designed")

    def test_version_gap_names_both_versions(self) -> None:
        facts = replace(DESIGNED, current_version="2.0.0")
        self.assertEqual(reason_of(facts), "version 1.0.0 -> 2.0.0")

    def test_base_change_is_named(self) -> None:
        facts = replace(DESIGNED, base_changed=True)
        self.assertEqual(reason_of(facts), "design base changed")

    def test_version_gap_and_base_change_are_joined(self) -> None:
        facts = replace(DESIGNED, current_version="2.0.0", base_changed=True)
        self.assertEqual(
            reason_of(facts), "version 1.0.0 -> 2.0.0, design base changed"
        )

    def test_undeclared_version_is_shown_as_none(self) -> None:
        facts = replace(DESIGNED, designed_version=None, current_version="2.0.0")
        self.assertEqual(reason_of(facts), "version none -> 2.0.0")


class TestBuildQueue(unittest.TestCase):
    @staticmethod
    def _roles(facts: list[RoleFacts]) -> list[str]:
        return [entry.role for entry in build_queue(facts)]

    def test_new_roles_come_before_stale_roles(self) -> None:
        stale = replace(
            DESIGNED, role="web-app-a", current_version="9.0.0", changed=999
        )
        new = replace(NEVER_DESIGNED, role="web-app-z", created=1, changed=1)
        self.assertEqual(self._roles([stale, new]), ["web-app-z", "web-app-a"])

    def test_new_roles_are_ordered_newest_first(self) -> None:
        older = replace(NEVER_DESIGNED, role="web-app-a", created=100, changed=900)
        newer = replace(NEVER_DESIGNED, role="web-app-b", created=200, changed=200)
        self.assertEqual(self._roles([older, newer]), ["web-app-b", "web-app-a"])

    def test_stale_roles_are_ordered_by_version_gap_with_base_only_last(self) -> None:
        patch_gap = replace(DESIGNED, role="web-app-patch", current_version="1.0.9")
        major_gap = replace(DESIGNED, role="web-app-major", current_version="2.0.0")
        base_only = replace(
            DESIGNED, role="web-app-base", base_changed=True, changed=999
        )
        minor_gap = replace(DESIGNED, role="web-app-minor", current_version="1.5.0")
        self.assertEqual(
            self._roles([patch_gap, major_gap, base_only, minor_gap]),
            ["web-app-major", "web-app-minor", "web-app-patch", "web-app-base"],
        )

    def test_tie_falls_to_the_most_recently_changed_role(self) -> None:
        quiet = replace(DESIGNED, role="web-app-a", base_changed=True, changed=100)
        busy = replace(DESIGNED, role="web-app-b", base_changed=True, changed=200)
        self.assertEqual(self._roles([quiet, busy]), ["web-app-b", "web-app-a"])

    def test_tie_on_the_change_time_falls_to_the_role_name(self) -> None:
        second = replace(NEVER_DESIGNED, role="web-app-b")
        first = replace(NEVER_DESIGNED, role="web-app-a")
        self.assertEqual(self._roles([second, first]), ["web-app-a", "web-app-b"])

    def test_role_without_commit_sorts_behind_committed_new_roles(self) -> None:
        uncommitted = replace(
            NEVER_DESIGNED, role="web-app-a", created=None, changed=None
        )
        committed = replace(NEVER_DESIGNED, role="web-app-b")
        self.assertEqual(
            self._roles([uncommitted, committed]), ["web-app-b", "web-app-a"]
        )

    def test_review_and_current_roles_are_left_out(self) -> None:
        review = replace(NEVER_DESIGNED, role="web-app-review", in_review=True)
        self.assertEqual(
            self._roles([review, DESIGNED, NEVER_DESIGNED]), ["web-app-fresh"]
        )

    def test_ranks_count_from_one(self) -> None:
        entries = build_queue([replace(DESIGNED, base_changed=True), NEVER_DESIGNED])
        self.assertEqual([entry.rank for entry in entries], [1, 2])

    def test_proposed_roles_follow_the_stale_roles_newest_change_first(self) -> None:
        quiet = replace(DESIGNED, role="web-app-quiet", proposed=True, changed=100)
        busy = replace(DESIGNED, role="web-app-busy", proposed=True, changed=200)
        stale = replace(DESIGNED, role="web-app-stale", base_changed=True)
        self.assertEqual(
            self._roles([quiet, busy, DESIGNED, stale]),
            ["web-app-stale", "web-app-busy", "web-app-quiet"],
        )


class TestNotDue(unittest.TestCase):
    def test_review_roles_come_before_current_roles_without_a_rank(self) -> None:
        review = replace(NEVER_DESIGNED, role="web-app-review", in_review=True)
        entries = not_due([DESIGNED, NEVER_DESIGNED, review])
        self.assertEqual(
            [(entry.rank, entry.role, entry.state) for entry in entries],
            [
                (None, "web-app-review", "review"),
                (None, "web-app-designed", "current"),
            ],
        )


class TestCandidateRoles(unittest.TestCase):
    CONSUMER: ClassVar[dict[str, bool]] = {"enabled": True}

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.roles_dir = Path(tmp.name)

    def _role(self, name: str, services: dict[str, dict]) -> None:
        dump_yaml(self.roles_dir / name / ROLE_FILE_META_SERVICES, services)

    def test_ui_roles_inside_the_tested_envelope_are_candidates(self) -> None:
        self._role(
            "web-app-demo", {"demo": {"lifecycle": "beta"}, "design": self.CONSUMER}
        )
        self._role("web-svc-demo", {"demo": {"lifecycle": "beta"}})
        self.assertEqual(
            candidate_roles(self.roles_dir), ["web-app-demo", "web-svc-demo"]
        )

    def test_role_without_design_service_is_a_candidate(self) -> None:
        self._role("web-app-demo", {"demo": {"lifecycle": "beta"}})
        self.assertEqual(candidate_roles(self.roles_dir), ["web-app-demo"])

    def test_role_outside_the_tested_envelope_is_skipped(self) -> None:
        self._role(
            "web-app-demo", {"demo": {"lifecycle": "eol"}, "design": self.CONSUMER}
        )
        self.assertEqual(candidate_roles(self.roles_dir), [])

    def test_role_without_lifecycle_is_skipped(self) -> None:
        self._role("web-app-demo", {"demo": {}, "design": self.CONSUMER})
        self.assertEqual(candidate_roles(self.roles_dir), [])

    def test_role_that_switches_design_off_is_skipped(self) -> None:
        self._role(
            "web-svc-cdn", {"cdn": {"lifecycle": "beta"}, "design": {"enabled": False}}
        )
        self.assertEqual(candidate_roles(self.roles_dir), [])

    def test_templated_design_flag_keeps_the_role(self) -> None:
        flag = "{{ 'web-svc-design' in group_names }}"
        self._role(
            "web-app-demo", {"demo": {"lifecycle": "beta"}, "design": {"enabled": flag}}
        )
        self.assertEqual(candidate_roles(self.roles_dir), ["web-app-demo"])

    def test_design_provider_is_skipped(self) -> None:
        self._role("web-svc-design", {"design": {"lifecycle": "beta"}})
        self.assertEqual(candidate_roles(self.roles_dir), [])

    def test_roles_outside_the_ui_categories_are_skipped(self) -> None:
        for name in ("svc-db-demo", "drv-demo", "web-opt-rdr-demo", "update"):
            self._role(name, {"demo": {"lifecycle": "beta"}, "design": self.CONSUMER})
        self._role("sys-front-inj-design", {"design": {"lifecycle": "beta"}})
        self.assertEqual(candidate_roles(self.roles_dir), [])

    def test_directory_without_services_file_is_skipped(self) -> None:
        (self.roles_dir / "web-app-demo").mkdir()
        self.assertEqual(candidate_roles(self.roles_dir), [])


class TestCLIMain(unittest.TestCase):
    FACTS: ClassVar[list[RoleFacts]] = [
        replace(DESIGNED, role="web-app-stale", current_version="2.0.0"),
        replace(NEVER_DESIGNED, role="web-app-review", in_review=True),
        DESIGNED,
        NEVER_DESIGNED,
    ]

    def _run(
        self,
        argv: list[str],
        facts: list[RoleFacts],
        proposed: frozenset[str] = frozenset(),
    ) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with (
            patch(
                "cli.meta.roles.design.__main__.repository_root",
                return_value=Path("/repo"),
            ),
            patch("cli.meta.roles.design.__main__.collect_facts", return_value=facts),
            patch(
                "cli.meta.roles.design.__main__.proposed_apps", return_value=proposed
            ),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = cli_main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_a_filed_proposal_queues_its_current_role(self) -> None:
        _, out, _ = self._run([], self.FACTS, frozenset({"web-app-designed"}))
        self.assertEqual(
            out.splitlines()[3],
            "3     web-app-designed  proposed  tune-design proposal awaits a design pass",
        )

    def test_next_prints_nothing_when_no_role_is_due(self) -> None:
        self.assertEqual(self._run(["--next"], [DESIGNED]), (0, "", ""))

    def test_next_prints_the_first_due_role(self) -> None:
        self.assertEqual(self._run(["--next"], self.FACTS), (0, "web-app-fresh\n", ""))

    def test_table_lists_the_due_queue_and_the_summary(self) -> None:
        _, out, _ = self._run([], self.FACTS)
        self.assertEqual(
            out.splitlines(),
            [
                "rank  role           state  reason",
                "1     web-app-fresh  new    never designed",
                "2     web-app-stale  stale  version 1.0.0 -> 2.0.0",
                "",
                "due: 2, in review: 1, current: 1",
            ],
        )

    def test_all_appends_the_roles_that_are_not_due(self) -> None:
        _, out, _ = self._run(["--all"], self.FACTS)
        self.assertEqual(
            out.splitlines()[3:5],
            [
                "      web-app-review    review   design spec awaits approval",
                "      web-app-designed  current  up to date",
            ],
        )

    def test_json_emits_the_queue_fields(self) -> None:
        stale = replace(DESIGNED, role="web-app-stale", current_version="2.1.0")
        _, out, _ = self._run(["--format", "json"], [stale])
        self.assertEqual(
            json.loads(out),
            [
                {
                    "rank": 1,
                    "role": "web-app-stale",
                    "state": "stale",
                    "reason": "version 1.0.0 -> 2.1.0",
                    "version_gap": [1, 1, 0],
                    "created": 100,
                    "changed": 100,
                }
            ],
        )

    def test_git_failure_exits_non_zero_with_a_message(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        with (
            patch(
                "cli.meta.roles.design.__main__.repository_root",
                side_effect=GitError("cannot run git"),
            ),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = cli_main([])
        self.assertEqual((code, out.getvalue()), (1, ""))
        self.assertIn("cannot run git", err.getvalue())


if __name__ == "__main__":
    unittest.main()
