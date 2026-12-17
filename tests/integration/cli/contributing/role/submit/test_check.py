from __future__ import annotations

import unittest

from cli.contributing.role.repository.render import LICENSE_FILE
from cli.contributing.role.submit.check import (
    Submission,
    changed,
    submission_errors,
)
from tests.integration.cli.contributing.role.submit._fixtures import (
    JOB_LIST,
    TAG,
    TaggedCase,
    git,
)
from tests.unit.python.cli.contributing.role.repository._fixtures import OTHER_COMMIT


class TestSubmission(TaggedCase, unittest.TestCase):
    def fields(self, entry: dict, run: dict, job_list: bytes) -> list[str]:
        submission = Submission(self.role, entry, self.root, run, job_list)
        errors = submission_errors(submission, self.tree)
        return [error.split(":", 1)[0] for error in errors]

    def changed_entry(self, **changes) -> list[str]:
        return self.fields({**self.entry(), **changes}, self.green(), JOB_LIST)

    def test_an_entry_the_submit_cli_writes_passes(self):
        self.assertEqual([], self.changed_entry())

    def test_a_commit_the_tag_does_not_resolve_to_is_refused(self):
        self.assertEqual(["commit"], self.changed_entry(commit="e" * 40))

    def test_a_licence_other_than_the_role_names_is_refused(self):
        self.assertEqual(["license"], self.changed_entry(license="GPL-3.0-only"))

    def test_a_description_other_than_the_role_names_is_refused(self):
        self.assertEqual(["description"], self.changed_entry(description="x"))

    def test_a_core_pin_other_than_infinito_yml_is_refused(self):
        pin = {"version": "v17.0.0", "commit": OTHER_COMMIT}
        self.assertEqual(["infinito"], self.changed_entry(infinito=pin))

    def test_a_job_list_other_than_the_recorded_hash_is_refused(self):
        fields = self.fields(self.entry(), self.green(), b"[]")
        self.assertEqual(["verified"], fields)

    def test_a_run_at_a_forged_core_ref_is_refused(self):
        run = self.green()
        run["referenced_workflows"][0]["sha"] = OTHER_COMMIT
        self.assertEqual(["run"], self.fields(self.entry(), run, JOB_LIST))

    def test_a_tag_without_licence_fails_the_audit(self):
        (self.root / LICENSE_FILE).unlink()
        self.commit_all("drop licence")
        git(self.root, "tag", "-f", TAG)
        self.commit = git(self.root, "rev-parse", "HEAD").strip()
        self.assertEqual(["audit"], self.changed_entry())

    def test_a_checkout_past_the_tag_is_refused(self):
        entry = self.entry()
        (self.root / "NOTES.md").write_text("x\n", encoding="utf-8")
        self.commit_all("later")
        self.assertEqual(["commit"], self.fields(entry, self.green(), JOB_LIST))

    def test_an_invalid_entry_stops_before_any_check(self):
        self.assertEqual([self.role], self.changed_entry(status="great"))


class TestChanged(TaggedCase, unittest.TestCase):
    def test_an_unchanged_registry_has_no_row(self):
        registry = {self.role: self.entry()}
        self.assertEqual(([], []), changed(registry, registry))

    def test_an_added_entry_is_one_row(self):
        rows, errors = changed({}, {self.role: self.entry()})
        self.assertEqual([], errors)
        self.assertEqual(
            [(self.role, self.slug, self.root.name, TAG, "v17.0.0", "7")],
            [
                (
                    r["role"],
                    r["slug"],
                    r["directory"],
                    r["version"],
                    r["core_version"],
                    r["run_id"],
                )
                for r in rows
            ],
        )

    def test_a_deprecated_prefix_entry_is_no_submission(self):
        self.assertEqual(([], []), changed({}, {"web-app-cst-notes": {"url": "x"}}))

    def test_values_a_workflow_would_read_are_checked(self):
        entry = self.entry()
        cases = {
            "run of another repository": {
                **entry,
                "verified": {
                    **entry["verified"],
                    "run": "https://github.com/a/b/actions/runs/7",  # nocheck: url
                },
            },
            "url of another repository": {
                **entry,
                "url": "https://github.com/a/i8-role-other.git",
            },
            "version with a shell payload": {**entry, "version": "v1.0.0;id"},
        }
        for case, broken in cases.items():
            with self.subTest(case=case):
                rows, errors = changed({}, {self.role: broken})
                self.assertEqual((0, 1), (len(rows), len(errors)))


if __name__ == "__main__":
    unittest.main()
