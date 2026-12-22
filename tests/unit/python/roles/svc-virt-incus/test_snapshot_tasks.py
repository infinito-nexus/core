from __future__ import annotations

import copy
import json
import unittest

from tests.utils.ansible_assert import assert_task
from utils.cache.yaml import load_yaml_any

from ._incus import (
    INCUS,
    PI,
    ROLE,
    ROUTING,
    SCRIPTLET,
    UPLINK,
    VARS,
    evaluate,
    holds,
    render,
)

CORE = "00_core.yml"
TASKS = ROLE / "tasks" / CORE
SNAPSHOT = ROLE / "tasks" / "snapshot.yml"
APPLY = ("snapshot.yml", "instances.yml")
DISK_ONLY_GUARD = assert_task(
    TASKS, "🛑 Refuse snapshot certificates on an Incus without disk-only restore"
)
FOREIGN = assert_task(
    SNAPSHOT, "🛑 Refuse to replace an authorization the role did not write"
)
INVALID = assert_task(TASKS, "🛑 Refuse an invalid persistent instance")
_SNAPSHOT_TASKS = {
    task["name"]: task for task in load_yaml_any(str(SNAPSHOT), default_if_missing=[])
}
RECONCILE = _SNAPSHOT_TASKS["🔐 Reconcile the authorization of restricted certificates"]
REVOKE = _SNAPSHOT_TASKS["🗑️ Revoke the snapshot certificates no instance opts in to"]
OWNER_LINE = render(
    VARS["INCUS_SNAPSHOT_OWNER_LINE"],
    {"INCUS_SNAPSHOT_MARKER": VARS["INCUS_SNAPSHOT_MARKER"]},
)
HELPER_SCOPE = {
    **{
        key: VARS[key]
        for key in (
            "INCUS_SNAPSHOT_MARKER",
            "INCUS_SNAPSHOT_CERT_PREFIX",
            "INCUS_INSTANCE_PROJECT_PREFIX",
            "INCUS_SNAPSHOT_RESTORE_PREFIX",
            "INCUS_SNAPSHOT_DISK_ONLY",
        )
    },
    "INCUS_INSTANCE_NETWORK": INCUS["instance_network"],
    "INCUS_INSTANCE_UPLINK": UPLINK,
    "INCUS_SNAPSHOT_INSTANCES": ["pi"],
    "INCUS_SNAPSHOT_KEEP_ARGS": ["pi=10"],
    "INCUS_SNAPSHOT_PROTECT_ARGS": ["pi=3"],
    "INCUS_HELPER_PAUSE_FILE": render(
        VARS["INCUS_HELPER_PAUSE_FILE"], {"system_service_id": "svc-virt-incus"}
    ),
}


def _scriptlet_scope(opted: bool, current: str, routing: str | None = None) -> dict:
    now = {
        "": "",
        "own": f"{OWNER_LINE}\nGRANTS = {{}}",
        "foreign": "def authorize(details, object, entitlement):\n    return True",
    }[current]
    return {
        "INCUS_SNAPSHOT_INSTANCES": ["pi"] if opted else [],
        "INCUS_SNAPSHOT_OWNER_LINE": OWNER_LINE,
        "INCUS_AUTHORIZATION_CONFIG": {
            ROUTING: "scriptlet" if opted else "",
            SCRIPTLET: f"{OWNER_LINE}\nGRANTS = {{'a': 1}}" if opted else "",
        },
        "svc_virt_incus_authorization_now": {
            ROUTING: ("scriptlet" if now else "") if routing is None else routing,
            SCRIPTLET: now,
        },
    }


def _check_foreign(case: unittest.TestCase, task: dict) -> None:
    for opted, current, routing, admitted in (
        (True, "foreign", None, False),
        (True, "", "openfga", False),
        (True, "", None, True),
        (True, "own", None, True),
        (True, "", "scriptlet", True),
        (False, "foreign", "openfga", True),
    ):
        case.assertEqual(
            holds(task, _scriptlet_scope(opted, current, routing)),
            admitted,
            (opted, current, routing),
        )


def _check_ownership(case: unittest.TestCase, when: list) -> None:
    for opted, current, reconciles in (
        (False, "", False),
        (False, "foreign", False),
        (False, "own", True),
        (True, "", True),
        (True, "own", True),
    ):
        scope = _scriptlet_scope(opted, current)
        case.assertEqual(
            all(bool(evaluate(str(term), scope)) for term in when),
            reconciles,
            (opted, current),
        )


def _tasks(name: str, files: dict) -> list:
    if name in files:
        return files[name]
    path = ROLE / "tasks" / name
    return load_yaml_any(str(path), default_if_missing=[]) if path.is_file() else []


def _expand(tasks: list, files: dict) -> list:
    flat = []
    for task in tasks:
        flat.append(task)
        for section in ("block", "rescue", "always"):
            flat += _expand(task.get(section, []), files)
        include = task.get("ansible.builtin.include_tasks")
        if isinstance(include, dict):
            include = include["file"]
        if include:
            flat += _expand(_tasks(include, files), files)
    return flat


def _helper_timer(task: dict, state: str) -> bool:
    return (task.get("ansible.builtin.systemd_service") or {}).get("state") == state


def _helper_pause_argument() -> str:
    args = evaluate(VARS["INCUS_HELPER_ARGS"], HELPER_SCOPE)
    return args[args.index("--pause-file") + 1]


def _pause_file(task: dict, state: str) -> bool:
    module = task.get("ansible.builtin.file") or {}
    return module.get("state") == state and "INCUS_HELPER_PAUSE_FILE" in str(
        module.get("path")
    )


def _check_disk_only(case: unittest.TestCase, task: dict) -> None:
    extension = VARS["INCUS_SNAPSHOT_DISK_ONLY"]
    for opted, extensions, admitted in (
        (True, [extension, "projects"], True),
        (True, ["projects"], False),
        (True, [], False),
        (False, None, True),
    ):
        read = (
            {"skipped": True}
            if extensions is None
            else {"stdout": json.dumps({"api_extensions": extensions})}
        )
        scope = {
            "INCUS_SNAPSHOT_INSTANCES": ["pi"] if opted else [],
            "INCUS_SNAPSHOT_DISK_ONLY": extension,
            "svc_virt_incus_extensions": read,
        }
        case.assertEqual(holds(task, scope), admitted, (opted, extensions))


def _check_helper_pause(case: unittest.TestCase, files: dict) -> None:
    paused = next(
        task
        for task in _tasks(CORE, files)
        if any(
            child.get("ansible.builtin.include_tasks") == "instances.yml"
            for child in _expand(task.get("block", []), files)
        )
    )
    block = _expand(paused["block"], files)
    always = _expand(paused.get("always", []), files)

    def first(tasks: list, matches) -> int:
        return next((i for i, task in enumerate(tasks) if matches(task)), len(tasks))

    def unit(task: dict, timer: bool) -> bool:
        name = task["ansible.builtin.systemd_service"]["name"]
        return ("'.timer'" in name) == timer

    held = first(block, lambda t: _pause_file(t, "touch"))
    timer = first(block, lambda t: _helper_timer(t, "stopped") and unit(t, True))
    wait = first(block, lambda t: "until" in t)
    service = first(block, lambda t: _helper_timer(t, "stopped") and unit(t, False))
    apply = first(block, lambda t: t.get("ansible.builtin.include_tasks") in APPLY)
    case.assertLess(max(held, timer), wait)
    case.assertLess(wait, service)
    case.assertLess(service, apply)
    case.assertLess(apply, len(block))
    case.assertEqual(
        render(block[held]["ansible.builtin.file"]["path"], HELPER_SCOPE),
        _helper_pause_argument(),
    )
    case.assertLess(first(always, lambda t: _pause_file(t, "absent")), len(always))
    resume = always[first(always, lambda t: _helper_timer(t, "started"))]
    for instances, resumes in (({"pi": {}}, True), ({}, False)):
        case.assertEqual(
            bool(
                evaluate(str(resume.get("when", True)), {"INCUS_INSTANCES": instances})
            ),
            resumes,
        )
    until = block[wait]["until"]
    for state, done in (
        ("activating", False),
        ("active", False),
        ("deactivating", False),
        ("inactive", True),
        ("failed", True),
    ):
        scope = {"svc_virt_incus_helper_run": {"stdout": f"{state}\n"}}
        case.assertEqual(bool(evaluate(until, scope)), done, state)


def _check_grant_order(case: unittest.TestCase, files: dict) -> None:
    included = [
        task["ansible.builtin.include_tasks"]
        for task in _expand(_tasks(CORE, files), files)
        if "ansible.builtin.include_tasks" in task
    ]
    trust = included.index("instances.yml")
    case.assertIn("snapshot.yml", included[:trust])
    case.assertIn("snapshot.yml", included[trust + 1 :])
    names = [
        task["name"] for task in load_yaml_any(str(SNAPSHOT), default_if_missing=[])
    ]
    case.assertLess(names.index(FOREIGN["name"]), names.index(RECONCILE["name"]))


REISSUE = next(
    task["ansible.builtin.set_fact"]["svc_virt_incus_snap_issue"]
    for task in _tasks("instances/certificate.yml", {})
    if "svc_virt_incus_snap_issue" in task.get("ansible.builtin.set_fact", {})
)
CERTIFICATE = "-----BEGIN CERTIFICATE-----\nA\n-----END CERTIFICATE-----"


def _argv(task: dict) -> list:
    return (task.get("ansible.builtin.command") or {}).get("argv") or []


def _check_reissue(case: unittest.TestCase, decide: str, issue: list) -> None:
    valid = [
        {
            "restricted": True,
            "projects": ["home-pi"],
            "certificate": CERTIFICATE,
            "fingerprint": "a",
        }
    ]
    unreadable = {"rc": 1, "stdout": ""}
    for state, trust, present, issues in (
        ("STOPPED", valid, unreadable, False),
        ("STOPPED", [], unreadable, False),
        ("RUNNING", valid, {"rc": 0, "stdout": CERTIFICATE}, False),
        ("RUNNING", valid, unreadable, True),
        ("RUNNING", valid, {"rc": 0, "stdout": "other"}, True),
        ("RUNNING", [], unreadable, True),
    ):
        scope = {
            "svc_virt_incus_snap_state": {"stdout": f"{state}\n"},
            "svc_virt_incus_snap_trust": trust,
            "svc_virt_incus_snap_present": present,
            "svc_virt_incus_home_project": "home-pi",
        }
        case.assertEqual(bool(evaluate(decide, scope)), issues, (state, present))
    pushed = next(i for i, task in enumerate(issue) if "push" in _argv(task))
    dropped = next(i for i, task in enumerate(issue) if "remove" in _argv(task))
    case.assertLess(pushed, dropped)


class TestCertificateReissue(unittest.TestCase):
    def test_a_stopped_instance_keeps_its_trust_entry_until_the_push(self):
        _check_reissue(self, REISSUE, _tasks("instances/issue.yml", {}))

    def test_a_decision_blind_to_the_state_fails_the_check(self):
        blind = (
            "not (svc_virt_incus_snap_trust | length == 1"
            " and svc_virt_incus_snap_present.rc == 0)"
        )
        with self.assertRaises(AssertionError):
            _check_reissue(self, blind, _tasks("instances/issue.yml", {}))

    def test_a_revocation_before_the_push_fails_the_check(self):
        issue = _tasks("instances/issue.yml", {})
        with self.assertRaises(AssertionError):
            _check_reissue(self, REISSUE, issue[-1:] + issue[:-1])


class TestGrantOrder(unittest.TestCase):
    def test_the_routing_is_guarded_and_set_before_a_certificate_is_trusted(self):
        _check_grant_order(self, {})

    def test_routing_only_after_the_trust_fails_the_check(self):
        converge = _tasks("converge.yml", {})
        first = next(
            index
            for index, task in enumerate(converge)
            if task.get("ansible.builtin.include_tasks") == "snapshot.yml"
        )
        files = {"converge.yml": converge[:first] + converge[first + 1 :]}
        with self.assertRaises(AssertionError):
            _check_grant_order(self, files)


class TestHelperPause(unittest.TestCase):
    def test_the_deploy_waits_out_the_helper_and_resumes_it(self):
        _check_helper_pause(self, {})

    def test_an_apply_without_waiting_for_a_running_pass_fails_the_check(self):
        pause = [t for t in _tasks("helper/pause.yml", {}) if "until" not in t]
        with self.assertRaises(AssertionError):
            _check_helper_pause(self, {"helper/pause.yml": pause})

    def test_a_resume_skipped_by_a_failed_apply_fails_the_check(self):
        core = copy.deepcopy(_tasks(CORE, {}))
        for task in core:
            task["block"] = task.get("block", []) + task.pop("always", [])
        with self.assertRaises(AssertionError):
            _check_helper_pause(self, {CORE: core})

    def test_a_pause_that_leaves_a_queued_start_fails_the_check(self):
        pause = [
            t
            for t in _tasks("helper/pause.yml", {})
            if not ("ansible.builtin.systemd_service" in t and "'.timer'" not in str(t))
        ]
        with self.assertRaises(AssertionError):
            _check_helper_pause(self, {"helper/pause.yml": pause})

    def test_a_pause_without_the_pause_file_fails_the_check(self):
        pause = [
            t for t in _tasks("helper/pause.yml", {}) if not _pause_file(t, "touch")
        ]
        with self.assertRaises(AssertionError):
            _check_helper_pause(self, {"helper/pause.yml": pause})

    def test_a_resume_before_the_retirement_fails_the_check(self):
        resume = copy.deepcopy(_tasks("helper/resume.yml", {}))
        for task in resume:
            task.pop("when", None)
        with self.assertRaises(AssertionError):
            _check_helper_pause(self, {"helper/resume.yml": resume})


class TestDiskOnlyRestore(unittest.TestCase):
    def test_an_opt_in_needs_disk_only_restore(self):
        _check_disk_only(self, DISK_ONLY_GUARD)

    def test_a_check_blind_to_the_extension_fails(self):
        blind = {
            "ansible.builtin.assert": {"that": ["INCUS_SNAPSHOT_INSTANCES is defined"]}
        }
        with self.assertRaises(AssertionError):
            _check_disk_only(self, blind)


class TestScriptletOwnership(unittest.TestCase):
    def test_the_role_touches_only_its_own_scriptlet(self):
        _check_ownership(self, RECONCILE["when"])

    def test_a_reconcile_on_every_host_fails_the_check(self):
        with self.assertRaises(AssertionError):
            _check_ownership(self, RECONCILE["when"][1:])

    def test_an_operator_authorization_refuses_the_opt_in(self):
        _check_foreign(self, FOREIGN)

    def test_a_check_blind_to_the_routing_key_fails(self):
        that = FOREIGN["ansible.builtin.assert"]["that"]
        blind = {"ansible.builtin.assert": {"that": that[:1]}}
        with self.assertRaises(AssertionError):
            _check_foreign(self, blind)

    def test_only_role_trust_entries_are_revoked(self):
        marker = VARS["INCUS_SNAPSHOT_MARKER"]
        trust = [
            {"name": "snap-pi", "fingerprint": "a", "description": marker},
            {"name": "snap-op", "fingerprint": "b", "description": "operator"},
            {"name": "snap-old", "fingerprint": "c"},
        ]
        revoked = evaluate(
            REVOKE["loop"],
            {
                "svc_virt_incus_snapshot_trust": {"stdout": json.dumps(trust)},
                "INCUS_SNAPSHOT_MARKER": marker,
                "INCUS_SNAPSHOT_GRANTS": [],
            },
        )
        self.assertEqual([entry["fingerprint"] for entry in revoked], ["a"])


class TestSnapshotKeep(unittest.TestCase):
    def test_the_helper_keeps_each_instances_own_count(self):
        instances = {"pi": {**PI, "snapshot_keep": 3}, "vm": PI}
        pairs = evaluate(
            VARS["INCUS_SNAPSHOT_KEEP_ARGS"],
            {
                "INCUS_INSTANCES": instances,
                "INCUS_SNAPSHOT_INSTANCES": ["pi", "vm"],
                "INCUS_SNAPSHOT_KEEP": VARS["INCUS_SNAPSHOT_KEEP"],
            },
        )
        self.assertEqual(pairs, ["pi=3", f"vm={VARS['INCUS_SNAPSHOT_KEEP']}"])
        args = evaluate(
            VARS["INCUS_HELPER_ARGS"],
            {**HELPER_SCOPE, "INCUS_SNAPSHOT_KEEP_ARGS": pairs},
        )
        self.assertEqual(
            args[args.index("--keep") + 1 : args.index("--protect")], pairs
        )

    def test_the_helper_protects_each_instances_own_count(self):
        instances = {"pi": {**PI, "snapshot_protect": 0}, "vm": PI}
        pairs = evaluate(
            VARS["INCUS_SNAPSHOT_PROTECT_ARGS"],
            {
                "INCUS_INSTANCES": instances,
                "INCUS_SNAPSHOT_INSTANCES": ["pi", "vm"],
                "INCUS_SNAPSHOT_PROTECT": VARS["INCUS_SNAPSHOT_PROTECT"],
            },
        )
        self.assertEqual(pairs, ["pi=0", f"vm={VARS['INCUS_SNAPSHOT_PROTECT']}"])
        args = evaluate(
            VARS["INCUS_HELPER_ARGS"],
            {**HELPER_SCOPE, "INCUS_SNAPSHOT_PROTECT_ARGS": pairs},
        )
        self.assertEqual(args[args.index("--protect") + 1 :], pairs)

    def test_a_count_below_one_or_not_a_number_is_refused(self):
        for keep, admitted in ((3, True), (0, False), ("3", False), (True, False)):
            scope = {"INCUS_INSTANCES": {"pi": {**PI, "snapshot_keep": keep}}}
            self.assertEqual(holds(INVALID, scope), admitted, keep)

    def test_a_protected_count_below_zero_or_not_a_number_is_refused(self):
        for protect, admitted in ((0, True), (-1, False), ("3", False), (True, False)):
            scope = {"INCUS_INSTANCES": {"pi": {**PI, "snapshot_protect": protect}}}
            self.assertEqual(holds(INVALID, scope), admitted, protect)


if __name__ == "__main__":
    unittest.main()
