# covers: cli/meta/ci/tested_tree/look_up.py cli/meta/ci/tested_tree/rules.py
from __future__ import annotations

import unittest
from datetime import timedelta

from cli.meta.ci.tested_tree import rules
from cli.meta.ci.tested_tree.look_up import PAGE, GreenRun, look_up
from tests.unit.python.cli.meta.ci.tested_tree._github import (
    COMMIT,
    DIGESTS,
    HEAD,
    IMAGES,
    MORNING,
    NOW,
    OTHER,
    PULL,
    PUSH,
    RUN,
    SAMPLES,
    STAMP,
    TESTED,
    GitHub,
    reused,
)

LINT = "ci-orchestrator / lint / 🧹 Lint"
UNIT = "ci-orchestrator / test / 🧪 Test unit"
AMD64 = "ci-orchestrator / build-ci-images / 💿 Images amd64"


class LookUpCase(unittest.TestCase):
    def setUp(self) -> None:
        self.github = GitHub()

    def look_up(self) -> GreenRun:
        return look_up(self.github, self.github.digest_of, PUSH, NOW)

    def assert_takes_over(self, run: int) -> None:
        self.assertEqual(self.look_up().url.rsplit("/", 1)[1], str(run))

    def assert_tests_everything(self, reason: str) -> None:
        with self.assertRaises(rules.RefusedError) as caught:
            self.look_up()
        self.assertIn(reason, str(caught.exception))


class TestATakeOver(LookUpCase):
    def test_a_green_run_on_the_same_tree_is_taken_over(self) -> None:
        self.assertEqual(
            self.look_up(),
            GreenRun(self.github.runs[0]["html_url"], PULL, DIGESTS),
        )

    def test_a_failed_installation_does_not_matter_since_main_installs_itself(
        self,
    ) -> None:
        self.github.job("ci-orchestrator / 0️⃣ Batch / a role")["conclusion"] = "failure"
        self.assert_takes_over(RUN)

    def test_an_older_run_counts_when_a_newer_one_was_cancelled(self) -> None:
        newer = RUN + 1
        self.github.runs.append(self.github.run(newer))
        self.github.jobs[newer] = self.github.green_jobs(newer)
        self.github.jobs[newer][1]["conclusion"] = "cancelled"
        self.assert_takes_over(RUN)

    def test_an_older_run_counts_for_nothing_when_a_newer_one_was_red(self) -> None:
        newer = RUN + 1
        for name in (UNIT, AMD64, rules.RECORDER):
            for conclusion in ("failure", "timed_out"):
                with self.subTest(job=name, conclusion=conclusion):
                    self.github = GitHub()
                    self.github.runs.append(self.github.run(newer))
                    jobs = {job["name"]: job for job in self.github.green_jobs(newer)}
                    jobs[LINT]["conclusion"] = "cancelled"
                    jobs[name]["conclusion"] = conclusion
                    self.github.jobs[newer] = list(jobs.values())
                    self.assert_tests_everything(name)

    def test_a_newer_green_run_counts_after_an_older_red_one(self) -> None:
        newer = RUN + 1
        self.github.runs.append(self.github.run(newer))
        self.github.jobs[newer] = self.github.green_jobs(newer)
        self.github.logs[newer] = self.github.logs[RUN]
        self.github.job(LINT)["conclusion"] = "failure"
        self.assert_takes_over(newer)

    def test_a_newer_run_that_started_nothing_does_not_hide_the_tested_one(
        self,
    ) -> None:
        idle = RUN + 1
        self.github.runs.append(self.github.run(idle))
        self.github.jobs[idle] = [
            {**job, "name": "ci-orchestrator", "conclusion": "skipped"}
            for job in self.github.green_jobs(idle)[:1]
        ]
        self.assert_takes_over(RUN)
        self.github.job(LINT)["conclusion"] = "failure"
        self.assert_tests_everything(LINT)

    def test_the_jobs_of_every_page_are_read(self) -> None:
        batches = [
            {
                "id": index,
                "name": f"ci-orchestrator / batch / {index}",
                "conclusion": "success",
                "completed_at": MORNING,
            }
            for index in range(PAGE)
        ]
        self.github.jobs[RUN] = [*batches, *self.github.jobs[RUN]]
        self.assert_takes_over(RUN)
        self.github.job(LINT)["conclusion"] = "failure"
        self.assert_tests_everything(LINT)


class TestAnotherTree(LookUpCase):
    def test_a_tree_the_pull_request_did_not_test_is_tested(self) -> None:
        self.github.trees[TESTED] = "tree-tested"
        self.assert_tests_everything("tested this very tree")

    def test_a_commit_without_a_pull_request_is_tested(self) -> None:
        self.github.pulls = []
        self.assert_tests_everything("not the merge of one pull request")

    def test_a_pull_request_that_only_contains_the_commit_is_not_its_merge(
        self,
    ) -> None:
        for change in (
            {"merge_commit_sha": OTHER},
            {"merged_at": None},
            {"base": {"ref": "next", "repo": {"full_name": "acme/core"}}},
            {"base": {"ref": "main", "repo": {"full_name": "someone/core"}}},
        ):
            with self.subTest(change=change):
                self.github = GitHub()
                self.github.pulls[0].update(change)
                self.assert_tests_everything("not the merge of one pull request")

    def test_two_pull_requests_with_the_same_merge_are_unclear(self) -> None:
        self.github.pulls *= 2
        self.assert_tests_everything("not the merge of one pull request")


class TestAForgedResult(LookUpCase):
    def test_a_fork(self) -> None:
        for repo in ({"full_name": "someone/core"}, None):
            with self.subTest(repo=repo):
                self.github.pulls[0]["head"]["repo"] = repo
                self.assert_tests_everything("comes from a fork")

    def test_a_run_of_a_fork_on_the_same_commit(self) -> None:
        self.github.runs[0]["head_repository"]["full_name"] = "someone/core"
        self.assert_tests_everything("tested this very tree")

    def test_a_changed_workflow_file_in_the_pull_request(self) -> None:
        self.github.workflows["tree-main"] = "other-flows"
        self.assert_tests_everything("changes the workflow files")

    def test_a_run_of_another_workflow_file_or_started_by_hand(self) -> None:
        for change in (
            {"event": "workflow_dispatch"},
            {"event": "push"},
            {"event": "pull_request_target"},
            {"path": ".github/workflows/entry-manual-steer.yml"},
            {"head_sha": OTHER},
        ):
            with self.subTest(change=change):
                self.github.runs = [self.github.run(RUN, **change)]
                self.assert_tests_everything("tested this very tree")

    def test_a_run_that_did_not_call_the_checks_of_the_merge(self) -> None:
        called = reused(TESTED, PULL)
        for label, workflows in (
            ("none", []),
            ("no tests", [w for w in called if "call-test.yml" not in w["path"]]),
            ("two commits", [*called, reused(OTHER, PULL)[0]]),
            ("another pull request", reused(TESTED, PULL + 1)),
        ):
            with self.subTest(called=label):
                self.github.runs = [
                    self.github.run(RUN, referenced_workflows=workflows)
                ]
                self.assert_tests_everything("tested this very tree")

    def test_an_overwritten_tag(self) -> None:
        self.github.registry[f"{IMAGES}/debian@ci-{TESTED}"] = DIGESTS["arch"]
        self.assert_tests_everything("tag of the debian image")

    def test_a_digest_that_somebody_added_to_the_record(self) -> None:
        forged = GitHub.log({"debian": "sha256:" + "9" * 64})
        self.github.logs[RUN] += f"\n{forged}"
        self.assert_tests_everything("no single digest for every image")

    def test_an_artifact_is_never_asked_for(self) -> None:
        self.look_up()
        self.assertEqual([path for path in self.github.asked if "artifact" in path], [])


class TestAResultThatIsNotGreen(LookUpCase):
    def test_a_job_of_lint_tests_or_images_without_success(self) -> None:
        for name in (LINT, UNIT, AMD64, rules.RECORDER):
            for conclusion in ("failure", "skipped", "cancelled", "neutral", None):
                with self.subTest(job=name, conclusion=conclusion):
                    self.github = GitHub()
                    self.github.job(name)["conclusion"] = conclusion
                    self.assert_tests_everything(name)

    def test_a_run_without_one_of_the_groups(self) -> None:
        for group in rules.GROUPS:
            with self.subTest(group=group):
                self.github = GitHub()
                self.github.jobs[RUN] = [
                    job
                    for job in self.github.jobs[RUN]
                    if f"/ {group} /" not in job["name"]
                ]
                self.assert_tests_everything(f"no job of {group}")

    def test_a_group_that_was_skipped_as_a_whole(self) -> None:
        self.github.jobs[RUN] = [
            job for job in self.github.jobs[RUN] if "/ test /" not in job["name"]
        ]
        self.github.jobs[RUN].append(
            {
                "id": 1,
                "name": "ci-orchestrator / test",
                "conclusion": "skipped",
                "completed_at": MORNING,
            }
        )
        self.assert_tests_everything("skipped")

    def test_a_run_that_checked_more_than_the_tree(self) -> None:
        for job in (LINT, UNIT):
            with self.subTest(job=job):
                self.github = GitHub()
                self.github.step(job, SAMPLES)["conclusion"] = "success"
                self.assert_tests_everything("sample roles")

    def test_a_lint_that_trusted_a_stamp_somebody_may_have_forged(self) -> None:
        self.github.step(LINT, STAMP)["conclusion"] = "skipped"
        self.assert_tests_everything("trusted an earlier run")

    def test_a_run_that_does_not_show_the_steps(self) -> None:
        self.github.job(LINT)["steps"] = []
        self.assert_tests_everything("trusted an earlier run")

    def test_the_oldest_job_decides_over_the_age(self) -> None:
        day = timedelta(days=1)
        for age, taken in ((day, True), (day + timedelta(seconds=1), False)):
            with self.subTest(age=age):
                self.github.job(LINT)["completed_at"] = (NOW - age).isoformat()
                if taken:
                    self.assert_takes_over(RUN)
                else:
                    self.assert_tests_everything("older than one day")


class TestImagesAndUnclearAnswers(LookUpCase):
    def test_an_image_that_is_gone(self) -> None:
        for reference in (DIGESTS["debian"], f"ci-{TESTED}"):
            with self.subTest(reference=reference):
                self.github = GitHub()
                del self.github.registry[f"{IMAGES}/debian@{reference}"]
                self.assert_tests_everything("debian image")

    def test_a_run_that_wrote_no_digest_down(self) -> None:
        for digests in (
            {},
            {"arch": DIGESTS["arch"]},
            {**DIGESTS, "gentoo": DIGESTS["arch"]},
        ):
            with self.subTest(digests=digests):
                self.github.logs[RUN] = GitHub.log(digests)
                self.assert_tests_everything("no single digest for every image")

    def test_a_list_that_github_cut_short(self) -> None:
        listed = self.github.answer

        def cut(key: str):
            def answer(path: str) -> object:
                found = listed(path)
                if isinstance(found, dict) and key in found:
                    found["total_count"] += 1
                return found

            return answer

        for key in ("workflow_runs", "jobs"):
            with self.subTest(list=key):
                self.github.answer = cut(key)
                self.assert_tests_everything("only a part")

    def test_a_push_whose_start_is_unknown_is_no_clear_answer(self) -> None:
        del self.github.trees[PUSH.before]
        with self.assertRaises(LookupError):
            self.look_up()

    def test_the_questions_are_about_the_pushed_commit_and_its_pull_request(
        self,
    ) -> None:
        self.look_up()
        self.assertIn(f"/commits/{COMMIT}/pulls", self.github.asked[0])
        [runs] = [path for path in self.github.asked if "/workflows/" in path]
        self.assertIn(f"head_sha={HEAD}", runs)


if __name__ == "__main__":
    unittest.main()
