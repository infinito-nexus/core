from __future__ import annotations

import datetime as dt
import json
import re
import tempfile
import unittest
from pathlib import Path

import cli.contributing.security.issues.__main__ as issues_main
from cli.contributing.security.issues.body import COLUMNS
from cli.meta.ci import runtime_vulnerabilities as rv
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.security.pipeline import pipeline

P = pipeline()
PREFIX = "mirror"
TODAY = dt.date(2026, 11, 12)
UNTIL = dt.date(2026, 12, 31)
NGINX = "ghcr.io/infinito-nexus/core/mirror/docker.io/nginx:1.31-alpine"
CADVISOR = "ghcr.io/infinito-nexus/core/mirror/ghcr.io/google/cadvisor:v0.60.6"
LOCAL = "openresty_custom:1.31.8.1-alpine"
CLEAN = "ghcr.io/infinito-nexus/core/mirror/docker.io/library/redis:8.4-alpine"
OWNER = ("openresty", "openresty")
PROMETHEUS = ("prometheus", "cadvisor")
NGINX_TITLE = "🛡️ docker.io/library/nginx:1.31-alpine"
CADVISOR_TITLE = "🛡️ ghcr.io/google/cadvisor:v0.60.6"
LOCAL_TITLE = f"🛡️ {LOCAL}"
CLEAN_TITLE = "🛡️ docker.io/library/redis:8.4-alpine"
HOST_TITLE = "🛡️ host debian"
PREFIX_LINE = "Nov 12 05:10:34 node hlth-runtime.17.0.0.infinito.nexus[42]: "
MARKS = ("❌", "⚠️", "ℹ️")
CI_LINE = (
    "❌ grype container prometheus/blackbox-exporter "
    "ghcr.io/infinito-nexus/core/mirror/docker.io/prom/blackbox-exporter:v0.29.1: "
    "CVE-2026-111497 CRITICAL github.com/andybalholm/brotli v1.2.6 (fixed in 1.2.7)"
)
ENGINE_ERROR = "❌ osv sbom: no OSV database for Wolfi"
LOCAL_BASE = "docker.io/openresty/openresty:1.31.8.1-alpine"
PINS = rv.Pins(
    sources=frozenset({"docker.io/library/nginx:1.31-alpine", LOCAL_BASE}),
    bases={LOCAL: (LOCAL_BASE,)},
)
NODE = "web-app-x-swarm-mgr-01:5000"
NEW_NUMBER = 99
OLD_NGINX = "docker.io/library/nginx:1.30-alpine"
OLD_NGINX_TITLE = f"🛡️ {OLD_NGINX}"
SWARM_NGINX_TITLE = (
    f"🛡️ {NODE}/ghcr.io/infinito-nexus/core/mirror/docker.io/nginx:1.30-alpine"
)


def target(key, label, owner):
    return P.Target(
        key=key,
        kind="container",
        ref=f"sha256:{key}",
        label=label,
        owners=(owner,),
        owner_tags=((owner, P.image_tag(label)),),
    )


def finding(key, cve, severity, fixed, package="zlib"):
    return P.Finding(
        engine="grype",
        target=key,
        package=package,
        installed="1.3.2-r1",
        fixed=fixed,
        ids=(cve,),
        severity=severity,
    )


def journal(engine_errors=0):
    nginx = target("n", NGINX, OWNER)
    cadvisor = target("c", CADVISOR, PROMETHEUS)
    local = target("l", LOCAL, OWNER)
    clean = target("r", CLEAN, ("baserow", "redis"))
    host = P.host_target("node")
    tag = P.Suppression(id=None, image_tag="v0.60.6", until=UNTIL)
    judged = [
        P.Verdict(
            finding("n", "CVE-2026-4738", "CRITICAL", "1.4-r0"),
            nginx,
            OWNER,
            None,
            False,
            "warn",
        ),
        P.Verdict(
            finding("n", "CVE-2026-0001", "HIGH", ""), nginx, OWNER, None, False, "warn"
        ),
        P.Verdict(
            finding("c", "CVE-2026-0002", "CRITICAL", "1.4-r0"),
            cadvisor,
            PROMETHEUS,
            tag,
            True,
            "warn",
        ),
        P.Verdict(
            finding("c", "CVE-2026-0003", "HIGH", ""),
            cadvisor,
            PROMETHEUS,
            tag,
            True,
            "warn",
        ),
        P.Verdict(
            finding("l", "CVE-2026-0004", "CRITICAL", "2.0"),
            local,
            OWNER,
            None,
            False,
            "fail",
        ),
        P.Verdict(
            finding("host", "CVE-2025-22871", "CRITICAL", "1.24.2", "stdlib"),
            host,
            (None, None),
            None,
            False,
            "warn",
        ),
    ]
    failures, warnings, infos = P.report_lines(judged)
    run = P.Run(
        id="r",
        started=dt.datetime(2026, 11, 12, tzinfo=dt.UTC),
        host="node",
        environment="development",
    )
    outcome = P.Outcome(
        run=run,
        targets=(nginx, cadvisor, local, clean, host),
        records=tuple(P.record(verdict, run) for verdict in judged),
        errors=tuple(f"osv: broken {index}" for index in range(engine_errors)),
        engines=("grype",),
        failed=bool(failures),
        finished=0.0,
    )
    lines = [
        *(f"{MARKS[2]} {line}" for line in infos),
        *(f"{MARKS[1]} {line}" for line in warnings),
        *(f"{MARKS[0]} {line}" for line in failures),
        CI_LINE,
        ENGINE_ERROR,
        *(
            json.dumps(event)
            for event in [*outcome.target_events(), outcome.summary_event()]
        ),
    ]
    return "".join(f"{PREFIX_LINE}{line}\n" for line in lines)


def write_bundle(
    root,
    name="rescue-diagnostics-compose-svc-x-0-debian-ext4-amd64",
    engine_errors=0,
    node="",
):
    text = journal(engine_errors)
    if node:
        mirror = "ghcr.io/infinito-nexus/"
        text = text.replace(mirror, f"{node}/{mirror}").replace(
            LOCAL, f"{node}/{LOCAL}"
        )
    base = Path(root) / name / "debian" / "svc-x"
    for relative in (
        "svc-x-20261112051034Z-1/journal.txt",
        "ci-host/svc-x-20261112051203Z-2/containers/infinito_nexus_debian.journal.txt",
    ):
        path = base / relative
        path.parent.mkdir(parents=True)
        path.write_text(text, encoding="utf-8")


def write_unsummarized(root, name):
    text = "".join(
        line
        for line in journal().splitlines(keepends=True)
        if "hlth_runtime.summary" not in line
    )
    path = Path(root) / name / "debian" / "svc-y" / "svc-y-1" / "journal.txt"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")


def collected(engine_errors=0, node=""):
    with tempfile.TemporaryDirectory() as root:
        write_bundle(root, engine_errors=engine_errors, node=node)
        return rv.collect(Path(root), PREFIX, PINS)


def rows_of(report, title):
    return [row for row in report["findings"] if issues_main.title(row) == title]


class FakeGh:
    def __init__(self, issues=(), bundle=None, default_branch="main"):
        self.issues = list(issues)
        self.bundle = bundle
        self.default_branch = default_branch
        self.calls = []

    def __call__(self, args):
        args = list(args)
        self.calls.append(args)
        if args[0] == "api":
            return f"{self.default_branch}\n"
        if args[:2] == ["run", "download"]:
            self.bundle(args[args.index("-D") + 1])
        if args[:2] == ["issue", "list"]:
            label = args[args.index("--label") + 1]
            return json.dumps(
                [issue for issue in self.issues if label in issue["labels"]]
            )
        if args[:2] == ["issue", "create"]:
            return f"https://github.com/o/r/issues/{NEW_NUMBER}\n"
        return ""

    def writes(self):
        return [call for call in self.calls if call[0] == "issue" and call[1] != "list"]

    def touched(self, number):
        return [call for call in self.writes() if call[2] == str(number)]


class TestParse(unittest.TestCase):
    def test_a_mirror_finding_becomes_a_row_with_every_column(self):
        rows = rows_of(collected(), NGINX_TITLE)
        critical = next(row for row in rows if row["severity"] == "CRITICAL")
        self.assertEqual(
            {key: critical[key] for key in COLUMNS},
            {
                "id": "CVE-2026-4738",
                "severity": "CRITICAL",
                "engine": "grype",
                "role": "svc-prx-openresty",
                "service": "openresty",
                "package": "zlib",
                "installed": "1.3.2-r1",
                "fixed": "1.4-r0",
                "suppressed_until": None,
            },
        )

    def test_a_real_ci_line_parses_and_an_engine_error_line_does_not(self):
        report = collected()
        self.assertEqual(
            [
                row["package"]
                for row in rows_of(report, "🛡️ docker.io/prom/blackbox-exporter:v0.29.1")
            ],
            ["github.com/andybalholm/brotli"],
        )
        self.assertFalse(
            [row for row in report["findings"] if "Wolfi" in json.dumps(row)]
        )

    def test_the_two_journals_of_one_bundle_yield_each_finding_once(self):
        self.assertEqual(len(rows_of(collected(), NGINX_TITLE)), 2)

    def test_an_image_tag_suppression_fills_every_row_it_covers(self):
        report = collected()
        covered = rows_of(report, CADVISOR_TITLE)
        self.assertEqual(
            [row["suppressed_until"] for row in covered], ["2026-12-31"] * 2
        )
        uncovered = rows_of(report, NGINX_TITLE)
        self.assertEqual({row["suppressed_until"] for row in uncovered}, {None})

    def test_a_local_build_keeps_its_name_and_the_host_one_title_per_distro(self):
        report = collected()
        self.assertEqual(len(rows_of(report, LOCAL_TITLE)), 1)
        host = rows_of(report, HOST_TITLE)
        self.assertEqual(
            [(row["role"], row["service"]) for row in host], [(rv.ROLE, "grype")]
        )


class TestBody(unittest.TestCase):
    def _cells(self, text, cve):
        line = next(line for line in text.splitlines() if line.startswith(f"| {cve} "))
        return dict(
            zip(
                COLUMNS,
                (cell.strip() for cell in line.strip("|").split("|")),
                strict=True,
            )
        )

    def test_the_head_line_counts_each_severity(self):
        text = issues_main.body(rows_of(collected(), NGINX_TITLE), rv.RUNTIME)
        self.assertTrue(text.splitlines()[0].endswith(": CRITICAL 1, HIGH 1."), text)
        self.assertIn(
            "Runtime: `ghcr.io/infinito-nexus/core/mirror/docker.io/nginx:1.31-alpine`",
            text,
        )

    def test_fixed_is_a_dash_without_a_fix_and_the_version_with_one(self):
        text = issues_main.body(rows_of(collected(), NGINX_TITLE), rv.RUNTIME)
        self.assertEqual(self._cells(text, "CVE-2026-0001")["fixed"], "-")
        self.assertEqual(self._cells(text, "CVE-2026-4738")["fixed"], "1.4-r0")

    def test_a_suppressed_row_shows_its_day_and_an_open_one_a_dash(self):
        report = collected()
        suppressed = issues_main.body(rows_of(report, CADVISOR_TITLE), rv.RUNTIME)
        self.assertEqual(
            self._cells(suppressed, "CVE-2026-0003")["suppressed_until"], "2026-12-31"
        )
        open_body = issues_main.body(rows_of(report, NGINX_TITLE), rv.RUNTIME)
        self.assertEqual(
            self._cells(open_body, "CVE-2026-0001")["suppressed_until"], "-"
        )


class TestLabels(unittest.TestCase):
    def mirror_issue(self):
        return {
            "number": 1,
            "title": NGINX_TITLE,
            "body": "mirror table",
            "labels": [issues_main.LABEL],
        }

    def test_a_runtime_sync_never_touches_a_mirror_issue(self):
        gh = FakeGh(
            [
                self.mirror_issue(),
                {**self.mirror_issue(), "number": 2, "title": CLEAN_TITLE},
            ]
        )
        actions = issues_main.sync(collected(), "o/r", gh, rv.RUNTIME)
        self.assertEqual((gh.touched(1), gh.touched(2)), ([], []))
        labels = {
            call[call.index("--label") + 1] for call in gh.calls if "--label" in call
        }
        self.assertEqual(labels, {rv.RUNTIME.label})
        self.assertIn(f"opened {NGINX_TITLE}", actions)

    def test_negative_control_the_mirror_sync_does_close_its_own_issue(self):
        gh = FakeGh([self.mirror_issue()])
        issues_main.sync(
            {"findings": [], "errors": [], "pinned": []}, "o/r", gh, issues_main.MIRROR
        )
        self.assertEqual([call[1] for call in gh.touched(1)], ["close"])

    def test_a_mirror_sync_never_touches_a_runtime_issue(self):
        runtime = {
            "number": 3,
            "title": NGINX_TITLE,
            "body": "x",
            "labels": [rv.RUNTIME.label],
        }
        gh = FakeGh([runtime])
        issues_main.sync(
            {"findings": [], "errors": [], "pinned": []}, "o/r", gh, issues_main.MIRROR
        )
        self.assertEqual(gh.touched(3), [])


class TestClose(unittest.TestCase):
    def issue(self, number, title):
        return {
            "number": number,
            "title": title,
            "body": "old",
            "labels": [rv.RUNTIME.label],
        }

    def test_a_scanned_image_without_findings_closes_its_issue(self):
        gh = FakeGh([self.issue(5, CLEAN_TITLE)])
        actions = issues_main.sync(collected(), "o/r", gh, rv.RUNTIME)
        self.assertIn(f"closed #5 {CLEAN_TITLE}", actions)
        close = gh.touched(5)[0]
        self.assertEqual(close[close.index("--comment") + 1], rv.RUNTIME.gone)

    def test_negative_control_an_image_this_run_did_not_scan_stays_open(self):
        title = "🛡️ docker.io/library/postgres:16-alpine"
        gh = FakeGh([self.issue(6, title)])
        issues_main.sync(collected(), "o/r", gh, rv.RUNTIME)
        self.assertEqual(gh.touched(6), [])

    def test_negative_control_a_scan_with_engine_errors_closes_nothing(self):
        report = collected(engine_errors=1)
        gh = FakeGh([self.issue(5, CLEAN_TITLE)])
        issues_main.sync(report, "o/r", gh, rv.RUNTIME)
        self.assertEqual((gh.touched(5), report["scanned"]), ([], []))
        self.assertTrue(report["errors"])


class TestSuperseded(unittest.TestCase):
    def issue(self, number, title):
        return {
            "number": number,
            "title": title,
            "body": "old",
            "labels": [rv.RUNTIME.label],
        }

    def comment(self, gh, number):
        close = next(call for call in gh.touched(number) if call[1] == "close")
        return close[close.index("--comment") + 1]

    def test_a_filed_tag_closes_the_issue_of_a_tag_no_journal_names(self):
        gh = FakeGh([self.issue(8, OLD_NGINX_TITLE)])
        actions = issues_main.sync(collected(), "o/r", gh, rv.RUNTIME)
        self.assertEqual(
            self.comment(gh, 8),
            f"Superseded by #{NEW_NUMBER} {NGINX_TITLE}: "
            "this run no longer scans this tag.",
        )
        self.assertIn(f"closed superseded #8 {OLD_NGINX_TITLE}", actions)

    def test_negative_control_a_tag_a_role_still_pins_stays_open(self):
        gh = FakeGh([self.issue(8, OLD_NGINX_TITLE)])
        issues_main.sync({**collected(), "pinned": [OLD_NGINX]}, "o/r", gh, rv.RUNTIME)
        self.assertEqual(gh.touched(8), [])

    def test_negative_control_a_tag_a_journal_with_engine_errors_names_stays_open(
        self,
    ):
        failed = collected(engine_errors=1)
        self.assertEqual(failed["scanned"], [])
        self.assertIn(NGINX_TITLE, failed["present"])
        report = collected()
        report["present"] = [*report["present"], OLD_NGINX_TITLE]
        gh = FakeGh([self.issue(8, OLD_NGINX_TITLE)])
        issues_main.sync(report, "o/r", gh, rv.RUNTIME)
        self.assertEqual(gh.touched(8), [])

    def test_negative_control_a_run_that_never_ran_the_repository_closes_nothing(
        self,
    ):
        titles = ("🛡️ docker.io/library/mariadb:11.0", "🛡️ host ubuntu")
        gh = FakeGh([self.issue(8 + index, name) for index, name in enumerate(titles)])
        issues_main.sync(collected(), "o/r", gh, rv.RUNTIME)
        self.assertEqual((gh.touched(8), gh.touched(9)), ([], []))

    def test_negative_control_a_swarm_registry_copy_waits_for_its_own_cluster(self):
        gh = FakeGh([self.issue(8, SWARM_NGINX_TITLE)])
        issues_main.sync(collected(), "o/r", gh, rv.RUNTIME)
        self.assertEqual(gh.touched(8), [])


class TestIncompleteRun(unittest.TestCase):
    UNSUMMARIZED = "rescue-diagnostics-compose-svc-y"

    def test_a_journal_without_a_summary_blocks_its_targets(self):
        with tempfile.TemporaryDirectory() as root:
            write_unsummarized(root, self.UNSUMMARIZED)
            report = rv.collect(Path(root), PREFIX, PINS)
        self.assertEqual((report["scanned"], report["complete"]), ([], False))
        self.assertIn(NGINX_TITLE, report["present"])

    def test_an_artifact_without_a_journal_marks_the_run_incomplete(self):
        with tempfile.TemporaryDirectory() as root:
            write_bundle(root)
            (Path(root) / "rescue-diagnostics-compose-svc-z" / "debian").mkdir(
                parents=True
            )
            report = rv.collect(Path(root), PREFIX, PINS)
        self.assertEqual(
            (report["complete"], report["errors"]),
            (
                False,
                [
                    "rescue-diagnostics-compose-svc-z: no journal with a hlth-runtime summary"
                ],
            ),
        )

    def test_an_unfinished_journal_beside_a_summarized_one_marks_the_run_incomplete(
        self,
    ):
        name = "rescue-diagnostics-compose-svc-x-0-debian-ext4-amd64"
        with tempfile.TemporaryDirectory() as root:
            write_bundle(root, name=name)
            self.assertTrue(rv.collect(Path(root), PREFIX, PINS)["complete"])
            write_unsummarized(root, name)
            report = rv.collect(Path(root), PREFIX, PINS)
        self.assertFalse(report["complete"])
        self.assertIn(
            f"{name}: a journal names targets without a hlth-runtime summary",
            report["errors"],
        )

    def test_negative_control_an_incomplete_run_supersedes_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            write_bundle(root)
            write_unsummarized(root, self.UNSUMMARIZED)
            report = rv.collect(Path(root), PREFIX, PINS)
        gh = FakeGh(
            [
                {
                    "number": 8,
                    "title": OLD_NGINX_TITLE,
                    "body": "old",
                    "labels": [rv.RUNTIME.label],
                }
            ]
        )
        issues_main.sync(report, "o/r", gh, rv.RUNTIME)
        self.assertEqual(gh.touched(8), [])


EMPTY = {
    "findings": [],
    "errors": [],
    "scanned": [],
    "present": [],
    "complete": False,
}
POSTGRES_TITLE = "🛡️ docker.io/library/postgres:16-alpine"
LEGACY_TITLE = f"🛡️ {NODE}/{CLEAN}"


def runtime_issue(number, title, body="old", updated=TODAY):
    return {
        "number": number,
        "title": title,
        "body": body,
        "updatedAt": f"{updated.isoformat()}T00:00:00Z",
        "labels": [rv.RUNTIME.label],
    }


def lifecycle_sync(report, issues, pinned=PINS):
    gh = FakeGh(issues)
    actions = issues_main.sync(report, "o/r", gh, rv.tracker(PREFIX, pinned, TODAY))
    return gh, actions


def argument(call, flag):
    return call[call.index(flag) + 1]


def stamp(text, day):
    return rv.lifecycle(PREFIX, PINS, day).stamp(text)


def ago(days):
    return TODAY - dt.timedelta(days=days)


class TestKeys(unittest.TestCase):
    def test_a_node_registry_prefix_files_every_target_under_its_upstream_key(self):
        plain, prefixed = collected(), collected(node=NODE)
        self.assertEqual(prefixed["present"], plain["present"])
        self.assertEqual(
            sorted(issues_main.grouped(prefixed["findings"])),
            sorted(issues_main.grouped(plain["findings"])),
        )

    def test_legacy_prefixed_issues_collapse_onto_the_oldest_under_the_key(self):
        gh, _ = lifecycle_sync(
            EMPTY, [runtime_issue(1, LEGACY_TITLE), runtime_issue(2, CLEAN_TITLE)]
        )
        self.assertEqual([call[1] for call in gh.touched(2)], ["close"])
        self.assertEqual(argument(gh.touched(1)[0], "--title"), CLEAN_TITLE)

    def test_negative_control_without_a_lifecycle_legacy_titles_stay_apart(self):
        gh = FakeGh([runtime_issue(1, LEGACY_TITLE), runtime_issue(2, CLEAN_TITLE)])
        issues_main.sync(EMPTY, "o/r", gh, rv.RUNTIME)
        self.assertEqual(gh.writes(), [])


class TestLifecycle(unittest.TestCase):
    def nginx_text(self, report):
        return issues_main.body(rows_of(report, NGINX_TITLE), rv.RUNTIME)

    def test_an_opened_issue_carries_the_day_it_was_seen(self):
        gh, _ = lifecycle_sync(collected(), [])
        create = next(
            call
            for call in gh.writes()
            if call[1] == "create" and argument(call, "--title") == NGINX_TITLE
        )
        self.assertEqual(rv.last_seen({"body": argument(create, "--body")}), TODAY)

    def test_an_unchanged_table_renews_an_old_stamp_without_a_comment(self):
        report = collected()
        old = stamp(self.nginx_text(report), ago(3))
        gh, _ = lifecycle_sync(report, [runtime_issue(7, NGINX_TITLE, old)])
        self.assertEqual([call[1] for call in gh.touched(7)], ["edit"])
        renewed = argument(gh.touched(7)[0], "--body")
        self.assertEqual(rv.last_seen({"body": renewed}), TODAY)

    def test_negative_control_a_stamp_of_today_leaves_the_issue_alone(self):
        report = collected()
        current = stamp(self.nginx_text(report), TODAY)
        gh, _ = lifecycle_sync(report, [runtime_issue(7, NGINX_TITLE, current)])
        self.assertEqual(gh.touched(7), [])

    def test_a_target_whose_scan_failed_is_still_sighted(self):
        report = collected(engine_errors=1)
        gh, _ = lifecycle_sync(report, [runtime_issue(5, CLEAN_TITLE, "old", ago(30))])
        self.assertEqual([call[1] for call in gh.touched(5)], ["edit"])

    def unseen(self, title, updated, body="old", pinned=PINS):
        gh, _ = lifecycle_sync(
            EMPTY, [runtime_issue(6, title, body, updated)], pinned=pinned
        )
        return [call[1] for call in gh.touched(6)]

    def test_an_issue_unseen_for_the_stale_days_expires(self):
        self.assertEqual(self.unseen(POSTGRES_TITLE, ago(rv.STALE_DAYS)), ["close"])

    def test_negative_control_one_day_less_keeps_it_open(self):
        self.assertEqual(self.unseen(POSTGRES_TITLE, ago(rv.STALE_DAYS - 1)), [])

    def test_negative_control_a_pinned_image_stays_open_however_long_unseen(self):
        pinned = PINS._replace(
            sources=PINS.sources | {POSTGRES_TITLE.removeprefix(rv.HEAD)}
        )
        self.assertEqual(self.unseen(POSTGRES_TITLE, ago(30), pinned=pinned), [])

    def test_a_local_build_stays_open_while_built_and_expires_once_dropped(self):
        self.assertEqual(self.unseen(LOCAL_TITLE, ago(30)), [])
        dropped = PINS._replace(bases={})
        self.assertEqual(self.unseen(LOCAL_TITLE, ago(30), pinned=dropped), ["close"])

    def test_a_host_issue_stays_open_however_long_unseen(self):
        self.assertEqual(self.unseen(HOST_TITLE, ago(30)), [])

    def legacy_pair(self, kept_seen, duplicate_seen):
        gh, _ = lifecycle_sync(
            EMPTY,
            [
                runtime_issue(1, LEGACY_TITLE, stamp("old", kept_seen), ago(30)),
                runtime_issue(2, CLEAN_TITLE, stamp("old", duplicate_seen), ago(30)),
            ],
        )
        return gh.touched(1)

    def test_a_newer_sighting_on_a_duplicate_keeps_the_oldest_issue_open(self):
        writes = self.legacy_pair(ago(30), ago(1))
        self.assertNotIn("close", [call[1] for call in writes])
        self.assertEqual(rv.last_seen({"body": argument(writes[0], "--body")}), ago(1))

    def test_negative_control_an_older_duplicate_leaves_the_oldest_to_expire(self):
        writes = self.legacy_pair(ago(30), ago(40))
        self.assertEqual([call[1] for call in writes], ["edit", "close"])

    def test_a_recent_stamp_outranks_an_old_update(self):
        recent = stamp("old", ago(1))
        self.assertEqual(self.unseen(POSTGRES_TITLE, ago(30), recent), [])
        stale = stamp("old", ago(30))
        self.assertEqual(self.unseen(POSTGRES_TITLE, TODAY, stale), ["close"])


class TestBacklog(unittest.TestCase):
    def issues(self):
        return [
            runtime_issue(1, LEGACY_TITLE, "old", ago(30)),
            runtime_issue(2, CLEAN_TITLE, "old", ago(30)),
            runtime_issue(3, LOCAL_TITLE, "old", ago(30)),
        ]

    def run_backlog(self, gh):
        return rv.backlog(repo="o/r", prefix=PREFIX, pinned=PINS, day=TODAY, gh=gh)

    def test_the_dry_run_only_lists_and_counts_what_it_would_do(self):
        gh = FakeGh(self.issues())
        lines = self.run_backlog(rv.readonly(gh))
        self.assertEqual({tuple(call[:2]) for call in gh.calls}, {("issue", "list")})
        self.assertEqual(
            rv.counts(lines), ["closed duplicate: 1", "expired: 1", "retitled: 1"]
        )

    def test_negative_control_the_real_run_writes_what_the_dry_run_counted(self):
        gh = FakeGh(self.issues())
        lines = self.run_backlog(gh)
        self.assertEqual(len(gh.writes()), len(lines))
        self.assertEqual(gh.touched(3), [])

    def test_a_dry_run_without_the_backlog_is_refused(self):
        with self.assertRaises(SystemExit):
            rv.main(
                [
                    *("--repo", "o/r", "--run-id", "9", "--ref", "refs/heads/main"),
                    *("--dir", "d", "--dry-run"),
                ]
            )


class TestCustomBuilds(unittest.TestCase):
    def test_a_local_build_row_names_the_base_its_role_builds_from(self):
        row = rows_of(collected(), LOCAL_TITLE)[0]
        self.assertEqual(row["base"], (LOCAL_BASE,))
        self.assertNotEqual(
            rv.RUNTIME.source(row), rv.RUNTIME.source({**row, "base": None})
        )

    def test_a_build_of_several_possible_bases_names_each(self):
        row = rows_of(collected(), LOCAL_TITLE)[0]
        variant = {**row, "base": (LOCAL_BASE, f"{LOCAL_BASE}-cuda")}
        self.assertNotEqual(rv.RUNTIME.source(variant), rv.RUNTIME.source(row))

    def test_negative_control_a_pulled_image_has_no_base(self):
        self.assertEqual(
            {row["base"] for row in rows_of(collected(), NGINX_TITLE)}, {None}
        )


class TestMainGuard(unittest.TestCase):
    def run_report(self, ref, default_branch="trunk"):
        gh = FakeGh(bundle=write_bundle, default_branch=default_branch)
        with tempfile.TemporaryDirectory() as dest:
            actions = rv.report(
                run_id="9",
                repo="o/r",
                ref=ref,
                dest=Path(dest),
                prefix=PREFIX,
                pinned=PINS,
                day=TODAY,
                gh=gh,
            )
        return gh, actions

    def test_a_run_of_any_other_ref_files_nothing(self):
        for ref in ("refs/pull/7/merge", "refs/heads/main", "refs/heads/feature"):
            gh, actions = self.run_report(ref)
            self.assertEqual([call[0] for call in gh.calls], ["api"])
            self.assertTrue(actions[0].startswith(f"skipped: {ref}"))

    def test_negative_control_a_default_branch_run_downloads_and_files(self):
        gh, actions = self.run_report("refs/heads/trunk")
        self.assertEqual(gh.calls[1][:2], ["run", "download"])
        self.assertIn(f"opened {NGINX_TITLE}", actions)

    def test_an_unreadable_default_branch_files_nothing(self):
        def broken(args):
            raise rv.GH_FAILURES[0](1, ["gh", *args])

        actions = rv.report(
            run_id="9",
            repo="o/r",
            ref="refs/heads/trunk",
            dest=Path("unused"),
            prefix=PREFIX,
            pinned=PINS,
            day=TODAY,
            gh=broken,
        )
        self.assertTrue(actions[0].startswith("failed resolving"))

    @staticmethod
    def report_job():
        workflow = PROJECT_ROOT / ".github" / "workflows" / "call-orchestrator.yml"
        return load_yaml(str(workflow))["jobs"]["report-main-failures"]

    @staticmethod
    def sync_step(job):
        return next(
            step
            for step in job["steps"]
            if "runtime_vulnerabilities" in step.get("run", "")
        )

    def guarded(self, job):
        return (
            "github.ref == 'refs/heads/main'" in job["if"]
            and '--ref "${GITHUB_REF}"' in self.sync_step(job)["run"]
        )

    def test_the_workflow_job_runs_only_on_main_and_hands_the_ref_on(self):
        job = self.report_job()
        self.assertTrue(self.guarded(job))
        self.assertFalse(self.guarded({**job, "if": "${{ always() }}"}))

    @staticmethod
    def sync_runs(condition, results):
        wanted = re.findall(r"contains\(needs\.\*\.result, '(\w+)'\)", condition)
        return not wanted or any(result in wanted for result in results)

    def test_the_sync_runs_only_after_a_deploy_chunk_ran(self):
        job = self.report_job()
        condition = self.sync_step(job)["if"]
        skipped = ["skipped"] * len(job["needs"])
        self.assertFalse(self.sync_runs(condition, skipped))
        for result in ("success", "failure", "cancelled"):
            self.assertTrue(self.sync_runs(condition, [result, *skipped[1:]]))

    def test_negative_control_an_unguarded_sync_runs_without_any_deploy(self):
        skipped = ["skipped"] * len(self.report_job()["needs"])
        self.assertTrue(self.sync_runs("${{ !cancelled() }}", skipped))


if __name__ == "__main__":
    unittest.main()
