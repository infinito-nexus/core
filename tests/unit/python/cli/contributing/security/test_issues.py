# covers: meta/distros.yml roles/sys-ctl-hlth-runtime/files/python/script.py
from __future__ import annotations

import json
import subprocess
from unittest import TestCase, main

import cli.contributing.security.issues.__main__ as issues_main
from cli.contributing.security.issues.body import BODY_LIMIT
from cli.contributing.security.issues.tracker import Lifecycle

MIRROR = issues_main.MIRROR
ROW = {
    "engine": "grype",
    "role": "web-app-roundcube",
    "service": "roundcube",
    "image": "docker.io/roundcube/roundcubemail:1.7.5-apache",
    "mirror": "ghcr.io/o/r/mirror/docker.io/roundcube/roundcubemail",
    "digest": "sha256:abc",
    "id": "CVE-2026-109618",
    "ids": ["CVE-2026-109618"],
    "severity": "CRITICAL",
    "package": "php-cli",
    "installed": "8.4.26",
    "fixed": "8.4.27",
    "suppressed_until": None,
}
SUPPRESSED = {**ROW, "id": "CVE-2026-109619", "suppressed_until": "2026-12-03"}
TITLE = "🛡️ docker.io/roundcube/roundcubemail:1.7.5-apache"
OTHER_IMAGE = "docker.io/library/nginx:1.31.8-alpine"
OLD_IMAGE = "docker.io/roundcube/roundcubemail:1.7.4-apache"
OLD_TITLE = f"🛡️ {OLD_IMAGE}"
SWARM_TITLE = f"🛡️ web-app-roundcube-swarm-mgr-01:5000/{OLD_IMAGE}"
SCAN_ERROR = "x: the mirror served no digest"
NEW_URL = "https://github.invalid/o/r/issues/42\n"


LEGACY_TITLE = f"legacy {TITLE}"
UNCOVERED = {"findings": [], "errors": ["x: the engine failed"], "pinned": []}


def body(rows):
    return issues_main.body(rows, MIRROR)


def report(findings, errors, pinned):
    return {"findings": findings, "errors": errors, "pinned": pinned}


def superseded_by(name):
    return f"Superseded by {name}: this run no longer scans this tag."


def stamped(text, day):
    return f"{text}\n<!-- seen {day} -->"


def lifecycle(day="2", seen=False, stale=None, merge=None):
    return Lifecycle(
        key=lambda name: name.removeprefix("legacy "),
        stamp=lambda text: stamped(text, day),
        seen=lambda _report, _title: seen,
        stale=stale or (lambda _title, _issue: None),
        merge=merge or (lambda kept, _duplicate: kept["body"]),
    )


def tracked(life):
    return MIRROR._replace(lifecycle=life)


def argument(call, flag):
    return call[call.index(flag) + 1]


class FakeGh:
    def __init__(self, open_issues, hang=()):
        self.open_issues = open_issues
        self.hang = [list(verb) for verb in hang]
        self.calls = []

    def __call__(self, args):
        if list(args[:2]) in self.hang:
            raise subprocess.TimeoutExpired(["gh", *args], 120)
        self.calls.append(list(args))
        if args[:2] == ["issue", "list"]:
            return json.dumps(self.open_issues)
        return ""

    def verbs(self):
        return [
            call[:2] for call in self.calls if call[0] == "issue" and call[1] != "list"
        ]

    def closes(self):
        return {
            call[2]: call[call.index("--comment") + 1]
            for call in self.calls
            if call[:2] == ["issue", "close"]
        }


class FilingGh(FakeGh):
    def __call__(self, args):
        out = super().__call__(args)
        return NEW_URL if list(args[:2]) == ["issue", "create"] else out


class TestSync(TestCase):
    def test_a_new_finding_opens_one_issue(self):
        gh = FakeGh([])
        issues_main.sync(
            {"findings": [ROW, {**ROW, "engine": "trivy"}], "errors": [], "pinned": []},
            "o/r",
            gh,
            MIRROR,
        )
        self.assertEqual(gh.verbs(), [["issue", "create"]])

    def test_a_changed_image_gets_a_comment_and_an_updated_body(self):
        gh = FakeGh([{"number": 7, "title": TITLE, "body": "old table"}])
        issues_main.sync(
            {"findings": [ROW], "errors": [], "pinned": []}, "o/r", gh, MIRROR
        )
        self.assertEqual(gh.verbs(), [["issue", "comment"], ["issue", "edit"]])
        comment = gh.calls[-2]
        self.assertIn("Still unresolved:", comment[comment.index("--body") + 1])
        self.assertIn(ROW["id"], comment[comment.index("--body") + 1])

    def test_an_unchanged_image_leaves_its_issue_alone(self):
        current = body([ROW])
        gh = FakeGh([{"number": 7, "title": TITLE, "body": current + "\r\n"}])
        actions = issues_main.sync(
            {"findings": [ROW], "errors": [], "pinned": []}, "o/r", gh, MIRROR
        )
        self.assertEqual((gh.verbs(), actions), ([], [f"unchanged #7 {TITLE}"]))

    def test_a_second_open_issue_of_one_image_closes_as_duplicate(self):
        current = body([ROW])
        gh = FakeGh(
            [
                {"number": 9, "title": TITLE, "body": current},
                {"number": 7, "title": TITLE, "body": current},
            ]
        )
        actions = issues_main.sync(
            {"findings": [ROW], "errors": [], "pinned": []}, "o/r", gh, MIRROR
        )
        self.assertEqual(gh.verbs(), [["issue", "close"]])
        self.assertEqual(gh.calls[-1][2], "9")
        self.assertIn(f"unchanged #7 {TITLE}", actions)

    def test_a_fixed_finding_closes_its_issue(self):
        gh = FakeGh([{"number": 7, "title": TITLE}])
        actions = issues_main.sync(
            {"findings": [], "errors": [], "pinned": []}, "o/r", gh, MIRROR
        )
        self.assertEqual(actions, [f"closed #7 {TITLE}"])

    def test_a_suppressed_finding_keeps_its_issue_open(self):
        gh = FakeGh([{"number": 7, "title": TITLE, "body": "old table"}])
        actions = issues_main.sync(
            {"findings": [SUPPRESSED], "errors": [], "pinned": []}, "o/r", gh, MIRROR
        )
        self.assertEqual(gh.verbs(), [["issue", "comment"], ["issue", "edit"]])
        self.assertNotIn(f"closed #7 {TITLE}", actions)

    def test_a_scan_error_closes_nothing(self):
        gh = FakeGh([{"number": 7, "title": TITLE}])
        issues_main.sync(
            {
                "findings": [],
                "errors": ["x: the mirror served no digest"],
                "pinned": [],
            },
            "o/r",
            gh,
            MIRROR,
        )
        self.assertEqual(gh.verbs(), [])

    def test_a_failed_issue_call_is_reported_and_the_others_still_run(self):
        other = {**ROW, "image": OTHER_IMAGE}
        gh = FakeGh([{"number": 7, "title": TITLE}], hang=[("issue", "edit")])
        actions = issues_main.sync(
            {"findings": [ROW, other], "errors": [], "pinned": []}, "o/r", gh, MIRROR
        )
        failed = [action for action in actions if action.startswith("failed ")]
        self.assertEqual(len(failed), 1)
        self.assertTrue(failed[0].startswith(f"failed updated #7 {TITLE}"))
        self.assertEqual(gh.verbs(), [["issue", "create"], ["issue", "comment"]])

    def test_every_cve_of_one_image_shares_one_issue(self):
        gh = FakeGh([])
        actions = issues_main.sync(
            {
                "findings": [ROW, {**ROW, "id": "CVE-2026-109619"}],
                "errors": [],
                "pinned": [],
            },
            "o/r",
            gh,
            MIRROR,
        )
        self.assertEqual(actions, [f"opened {TITLE}"])

    def test_the_issue_is_labelled(self):
        gh = FakeGh([])
        issues_main.sync(
            {"findings": [ROW], "errors": [], "pinned": []}, "o/r", gh, MIRROR
        )
        create = gh.calls[-1]
        self.assertEqual(create[create.index("--label") + 1], issues_main.LABEL)


class TestSuperseded(TestCase):
    def issue(self, number, title):
        return {"number": number, "title": title, "body": "old"}

    def test_opening_a_new_tag_closes_the_older_tag_naming_the_new_issue(self):
        gh = FilingGh([self.issue(5, OLD_TITLE)])
        actions = issues_main.sync(
            report([ROW], [SCAN_ERROR], [ROW["image"]]), "o/r", gh, MIRROR
        )
        self.assertEqual(gh.closes(), {"5": superseded_by(f"#42 {TITLE}")})
        self.assertIn(f"closed superseded #5 {OLD_TITLE}", actions)

    def test_updating_the_new_tag_closes_the_older_tag_naming_its_issue(self):
        gh = FakeGh([self.issue(7, TITLE), self.issue(5, OLD_TITLE)])
        issues_main.sync(report([ROW], [SCAN_ERROR], [ROW["image"]]), "o/r", gh, MIRROR)
        self.assertEqual(gh.closes(), {"5": superseded_by(f"#7 {TITLE}")})

    def test_two_tags_side_by_side_stay_open_and_both_name_the_older_tag(self):
        newer = {**ROW, "image": "docker.io/roundcube/roundcubemail:1.7.6-apache"}
        newer_title = f"🛡️ {newer['image']}"
        gh = FakeGh(
            [
                self.issue(7, TITLE),
                self.issue(8, newer_title),
                self.issue(5, OLD_TITLE),
            ]
        )
        issues_main.sync(
            report([ROW, newer], [SCAN_ERROR], [ROW["image"], newer["image"]]),
            "o/r",
            gh,
            MIRROR,
        )
        self.assertEqual(
            gh.closes(), {"5": superseded_by(f"#7 {TITLE}, #8 {newer_title}")}
        )

    def test_a_tag_scanned_clean_closes_the_older_tag_naming_that_tag(self):
        gh = FakeGh([self.issue(5, OLD_TITLE)])
        issues_main.sync(report([], [], [ROW["image"]]), "o/r", gh, MIRROR)
        self.assertEqual(gh.closes(), {"5": superseded_by(TITLE)})

    def test_negative_control_a_tag_a_role_still_pins_stays_open(self):
        gh = FilingGh([self.issue(5, OLD_TITLE)])
        issues_main.sync(
            report([ROW], [SCAN_ERROR], [ROW["image"], OLD_IMAGE]), "o/r", gh, MIRROR
        )
        self.assertEqual(gh.closes(), {})

    def test_negative_control_a_report_without_the_repository_closes_nothing(self):
        other = {**ROW, "image": OTHER_IMAGE}
        gh = FilingGh([self.issue(5, OLD_TITLE)])
        issues_main.sync(
            report([other], [SCAN_ERROR], [OTHER_IMAGE]), "o/r", gh, MIRROR
        )
        self.assertEqual(gh.closes(), {})

    def test_negative_control_a_failed_open_closes_nothing(self):
        gh = FilingGh([self.issue(5, OLD_TITLE)], hang=[("issue", "create")])
        issues_main.sync(report([ROW], [SCAN_ERROR], [ROW["image"]]), "o/r", gh, MIRROR)
        self.assertEqual(gh.closes(), {})

    def test_a_failed_open_keeps_the_older_tag_open_without_a_scan_error(self):
        gh = FilingGh([self.issue(5, OLD_TITLE)], hang=[("issue", "create")])
        issues_main.sync(report([ROW], [], [ROW["image"]]), "o/r", gh, MIRROR)
        self.assertEqual(gh.closes(), {})

    def test_negative_control_a_failed_open_of_another_repository_closes_the_tag(
        self,
    ):
        other = {**ROW, "image": OTHER_IMAGE}
        gh = FilingGh([self.issue(5, OLD_TITLE)], hang=[("issue", "create")])
        issues_main.sync(report([other], [], [OTHER_IMAGE]), "o/r", gh, MIRROR)
        self.assertEqual(gh.closes(), {"5": MIRROR.gone})

    def test_negative_control_a_failed_update_closes_nothing(self):
        gh = FakeGh(
            [self.issue(7, TITLE), self.issue(5, OLD_TITLE)], hang=[("issue", "edit")]
        )
        issues_main.sync(report([ROW], [SCAN_ERROR], [ROW["image"]]), "o/r", gh, MIRROR)
        self.assertEqual(gh.closes(), {})

    def test_negative_control_a_title_without_the_shield_never_closes_as_superseded(
        self,
    ):
        gh = FilingGh([self.issue(5, OLD_IMAGE)])
        issues_main.sync(report([ROW], [SCAN_ERROR], [ROW["image"]]), "o/r", gh, MIRROR)
        self.assertEqual(gh.closes(), {})

    def test_negative_control_a_swarm_registry_copy_is_another_repository(self):
        gh = FilingGh([self.issue(5, SWARM_TITLE)])
        issues_main.sync(report([ROW], [SCAN_ERROR], [ROW["image"]]), "o/r", gh, MIRROR)
        self.assertEqual(gh.closes(), {})


class TestImageRepository(TestCase):
    def test_the_tag_splits_off_after_a_registry_port(self):
        self.assertEqual(
            issues_main.image_repository(
                "web-app-wordpress-swarm-mgr-01:5000/postgres_custom:18"
            ),
            ("web-app-wordpress-swarm-mgr-01:5000/postgres_custom", "18"),
        )

    def test_no_tag_is_latest_even_behind_a_registry_port(self):
        images = (
            "local_discourse/discourse",
            "web-app-wordpress-swarm-mgr-01:5000/simpleicons-server",
        )
        self.assertEqual(
            [issues_main.image_repository(image) for image in images],
            [(image, "latest") for image in images],
        )

    def test_a_digest_is_dropped(self):
        digest = "@sha256:" + "a" * 64
        self.assertEqual(
            [
                issues_main.image_repository(f"docker.io/library/nginx{tag}{digest}")
                for tag in (":1.31-alpine", "")
            ],
            [
                ("docker.io/library/nginx", "1.31-alpine"),
                ("docker.io/library/nginx", "latest"),
            ],
        )

    def test_the_host_scan_of_each_distro_is_its_own_repository(self):
        self.assertNotEqual(
            issues_main.image_repository("host debian")[0],
            issues_main.image_repository("host ubuntu")[0],
        )


class TestBody(TestCase):
    def _table(self, text):
        return [line for line in text.splitlines() if line.startswith("| CVE-")]

    def test_every_engine_gets_a_row(self):
        text = body([ROW, {**ROW, "engine": "trivy"}])
        self.assertEqual(len(self._table(text)), 2)

    def test_critical_rows_come_first(self):
        high = {**ROW, "id": "CVE-2026-000001", "severity": "HIGH"}
        table = self._table(body([high, ROW]))
        self.assertIn("| CRITICAL |", table[0])

    def test_a_suppressed_cve_is_listed_after_the_failing_ones_with_its_until(self):
        text = body([SUPPRESSED, ROW])
        table = self._table(text)
        self.assertEqual(
            (table[0].endswith("| - |"), table[1].endswith("| 2026-12-03 |")),
            (True, True),
        )
        self.assertIn(
            "carries 2 CVE(s) at the scan threshold, 1 of them suppressed: CRITICAL 2.",
            text,
        )

    def test_the_head_line_counts_each_severity_most_severe_first(self):
        rows = [
            {**ROW, "id": "CVE-2026-000001", "severity": "HIGH"},
            {**ROW, "id": "CVE-2026-000002", "severity": "HIGH"},
            {**ROW, "engine": "trivy"},
        ]
        head = body(rows).splitlines()[0]
        self.assertTrue(head.endswith(": CRITICAL 1, HIGH 2."), head)

    def test_the_mirror_body_names_its_mirror_copy(self):
        self.assertIn(f"Mirror: `{ROW['mirror']}@{ROW['digest']}`", body([ROW]))

    def test_a_large_image_stays_under_the_body_limit(self):
        rows = [{**ROW, "id": f"CVE-2026-{index:06d}"} for index in range(2000)]
        text = body(rows)
        self.assertLessEqual(len(text), BODY_LIMIT)
        hidden = 2000 - len(self._table(text))
        self.assertGreater(hidden, 0)
        self.assertIn(f"{hidden} more row(s)", text)


class TestLifecycle(TestCase):
    @staticmethod
    def writes_on(gh, number):
        return [
            call
            for call in gh.calls
            if call[0] == "issue" and call[1] != "list" and call[2] == str(number)
        ]

    @staticmethod
    def issue(number, name, text):
        return {"number": number, "title": name, "body": text}

    def test_an_opened_issue_is_filed_with_its_stamp(self):
        gh = FakeGh([])
        issues_main.sync(report([ROW], [], []), "o/r", gh, tracked(lifecycle()))
        self.assertEqual(argument(gh.calls[-1], "--body"), stamped(body([ROW]), "2"))

    def test_a_changed_image_is_filed_with_its_stamp(self):
        gh = FakeGh([self.issue(7, TITLE, "old table")])
        issues_main.sync(report([ROW], [], []), "o/r", gh, tracked(lifecycle()))
        self.assertEqual(argument(gh.calls[-1], "--body"), stamped(body([ROW]), "2"))

    def test_a_changed_image_is_commented_without_the_stamp(self):
        gh = FakeGh([self.issue(7, TITLE, "old table")])
        issues_main.sync(report([ROW], [], []), "o/r", gh, tracked(lifecycle()))
        self.assertEqual(
            argument(gh.calls[-2], "--body"), f"Still unresolved:\n\n{body([ROW])}"
        )

    def test_an_old_stamp_on_an_unchanged_table_is_renewed_without_a_comment(self):
        gh = FakeGh([self.issue(7, TITLE, stamped(body([ROW]), "1"))])
        actions = issues_main.sync(
            report([ROW], [], []), "o/r", gh, tracked(lifecycle())
        )
        self.assertEqual(
            (gh.verbs(), actions), ([["issue", "edit"]], [f"seen #7 {TITLE}"])
        )
        self.assertEqual(argument(gh.calls[-1], "--body"), stamped(body([ROW]), "2"))

    def test_negative_control_the_current_stamp_leaves_the_issue_alone(self):
        gh = FakeGh([self.issue(7, TITLE, stamped(body([ROW]), "2"))])
        actions = issues_main.sync(
            report([ROW], [], []), "o/r", gh, tracked(lifecycle())
        )
        self.assertEqual((gh.verbs(), actions), ([], [f"unchanged #7 {TITLE}"]))

    def legacy_pair(self, tracker):
        current = stamped(body([ROW]), "2")
        gh = FakeGh(
            [self.issue(5, TITLE, current), self.issue(3, LEGACY_TITLE, current)]
        )
        issues_main.sync(report([ROW], [], []), "o/r", gh, tracker)
        return gh

    def test_issues_sharing_a_key_close_as_duplicates_of_the_oldest(self):
        gh = self.legacy_pair(tracked(lifecycle()))
        self.assertEqual([call[1] for call in self.writes_on(gh, 5)], ["close"])

    def test_the_oldest_issue_of_a_key_takes_the_key_as_its_title(self):
        gh = self.legacy_pair(tracked(lifecycle()))
        retitle = self.writes_on(gh, 3)
        self.assertEqual(
            [(call[1], argument(call, "--title")) for call in retitle],
            [("edit", TITLE)],
        )

    def test_the_oldest_issue_takes_the_merged_body_before_its_age_is_judged(self):
        life = lifecycle(
            stale=lambda _title, issue: None if issue["body"] == "new" else "aged out",
            merge=lambda _kept, duplicate: duplicate["body"],
        )
        gh = FakeGh([self.issue(5, TITLE, "new"), self.issue(3, LEGACY_TITLE, "old")])
        actions = issues_main.sync(UNCOVERED, "o/r", gh, tracked(life))
        self.assertEqual(
            actions,
            [
                f"merged #3 {TITLE}",
                f"closed duplicate #5 {TITLE}",
                f"retitled #3 {TITLE}",
            ],
        )
        self.assertEqual(argument(self.writes_on(gh, 3)[0], "--body"), "new")

    def test_negative_control_without_a_lifecycle_titles_are_never_rekeyed(self):
        gh = FakeGh([self.issue(5, TITLE, "old"), self.issue(3, LEGACY_TITLE, "old")])
        issues_main.sync(UNCOVERED, "o/r", gh, MIRROR)
        self.assertEqual(gh.verbs(), [])

    def test_a_sighted_issue_without_rows_renews_its_stamp(self):
        gh = FakeGh([self.issue(7, TITLE, stamped(body([ROW]), "1"))])
        actions = issues_main.sync(UNCOVERED, "o/r", gh, tracked(lifecycle(seen=True)))
        self.assertEqual(actions, [f"seen #7 {TITLE}"])
        self.assertEqual(argument(gh.calls[-1], "--body"), stamped(body([ROW]), "2"))

    def test_negative_control_a_sighted_issue_with_the_current_stamp_is_kept(self):
        gh = FakeGh([self.issue(7, TITLE, stamped(body([ROW]), "2"))])
        issues_main.sync(UNCOVERED, "o/r", gh, tracked(lifecycle(seen=True)))
        self.assertEqual(gh.verbs(), [])

    def test_an_unsighted_stale_issue_closes_with_the_lifecycle_comment(self):
        life = lifecycle(stale=lambda _title, _issue: "aged out")
        gh = FakeGh([self.issue(7, TITLE, "old")])
        actions = issues_main.sync(UNCOVERED, "o/r", gh, tracked(life))
        self.assertEqual(actions, [f"expired #7 {TITLE}"])
        self.assertEqual(argument(gh.calls[-1], "--comment"), "aged out")

    def test_negative_control_an_unsighted_issue_the_lifecycle_keeps_stays_open(self):
        gh = FakeGh([self.issue(7, TITLE, "old")])
        issues_main.sync(UNCOVERED, "o/r", gh, tracked(lifecycle()))
        self.assertEqual(gh.verbs(), [])

    def test_staleness_is_judged_per_issue(self):
        other = f"🛡️ {OTHER_IMAGE}"
        life = lifecycle(
            stale=lambda _title, issue: "aged out" if issue["updatedAt"] < "2" else None
        )
        gh = FakeGh(
            [
                {**self.issue(7, TITLE, "old"), "updatedAt": "1"},
                {**self.issue(8, other, "old"), "updatedAt": "3"},
            ]
        )
        actions = issues_main.sync(UNCOVERED, "o/r", gh, tracked(life))
        self.assertEqual(actions, [f"expired #7 {TITLE}"])

    def test_a_sighted_issue_never_expires(self):
        life = lifecycle(seen=True, stale=lambda _title, _issue: "aged out")
        gh = FakeGh([self.issue(7, TITLE, stamped("old", "2"))])
        issues_main.sync(UNCOVERED, "o/r", gh, tracked(life))
        self.assertEqual(gh.verbs(), [])

    def test_a_covered_issue_closes_with_the_tracker_comment_despite_a_sighting(self):
        gh = FakeGh([self.issue(7, TITLE, stamped("old", "1"))])
        actions = issues_main.sync(
            report([], [], []), "o/r", gh, tracked(lifecycle(seen=True))
        )
        self.assertEqual(actions, [f"closed #7 {TITLE}"])
        self.assertEqual(argument(gh.calls[-1], "--comment"), MIRROR.gone)


class TestContent(TestCase):
    def test_hidden_comment_lines_are_dropped(self):
        self.assertEqual(issues_main.content("a\n<!-- seen 1 -->\nb"), "a\nb")

    def test_an_indented_hidden_line_is_dropped(self):
        self.assertEqual(issues_main.content("a\n  <!-- seen 1 -->\n"), "a")

    def test_negative_control_a_comment_beside_text_is_kept(self):
        self.assertEqual(issues_main.content("a <!-- x -->"), "a <!-- x -->")

    def test_line_endings_and_trailing_blanks_are_ignored(self):
        self.assertEqual(issues_main.content("a  \r\nb\r\n"), "a\nb")

    def test_two_stamps_of_one_text_share_one_content(self):
        text = body([ROW])
        self.assertEqual(
            issues_main.content(stamped(text, "1")),
            issues_main.content(stamped(text, "2")),
        )


if __name__ == "__main__":
    main()
