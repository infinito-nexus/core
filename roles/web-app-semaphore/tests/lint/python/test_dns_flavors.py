from __future__ import annotations

import copy
import importlib
import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

_unit = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.test_dns_flavors"
)
is_include = _unit.is_include
order_findings = _unit.order_findings
ROUTE53_STEPS = ("admin", "zone", "place", "policy", "read", "user", "write")
ROLE_DIR = PROJECT_ROOT / "roles" / "web-app-semaphore"
APPLY_DIR = ROLE_DIR / "tasks" / "flavors" / "dns" / "workspace"
KV_UTIL = load_yaml_str(
    read_text(
        str(PROJECT_ROOT / "roles" / "web-app-openbao" / "tasks" / "utils" / "kv.yml")
    )
)
DNS_WRITES = load_yaml_str(
    read_text(str(ROLE_DIR / "tasks" / "utils" / "dns_credentials.yml"))
)
MASKED = "{{ MASK_CREDENTIALS_IN_LOGS | bool }}"
SECRET_REFERENCES = re.compile(r"openbao_kv_data|openbao_kv_login|secret_id")
COMMANDS = frozenset(
    {
        "ansible.builtin.command",
        "ansible.builtin.shell",
        "ansible.builtin.raw",
        "ansible.builtin.script",
        "command",
        "shell",
        "raw",
        "script",
    }
)
INCLUDES = frozenset(
    {
        "ansible.builtin.include_role",
        "ansible.builtin.include_tasks",
        "include_role",
        "include_tasks",
    }
)
CREDENTIAL = re.compile(
    r"\b(?:semaphore_route53_admin|semaphore_route53_user|openbao_kv_current"
    r"|held_access_key_id|admin_access_key_id|admin_secret_access_key)\b"
)


def apply_tasks(name):
    return load_yaml_str(read_text(str(APPLY_DIR / f"{name}.yml")))


def route53_files():
    """Returns:
    ``{label: tasks}`` of ``route53.yml``, ``route53/admin.yml`` and
    ``route53/destroy.yml``.
    """
    return {
        name: apply_tasks(name)
        for name in ("route53", "route53/admin", "route53/destroy")
    }


def credential_write_findings(writes, util):
    """Args:
        writes: the parsed ``web-app-semaphore/tasks/utils/dns_credentials.yml``.
        util: the parsed ``web-app-openbao/tasks/utils/kv.yml``.

    Returns:
        One message per write that bypasses the shared KV util or shows its
        data in a loop label, per secret on a command line, and per task that
        hands a value on stdin without the masking idiom.
    """
    findings = []
    for task in writes:
        name = task.get("name", "")
        include = task.get("ansible.builtin.include_role", {})
        if include != {"name": "web-app-openbao", "tasks_from": "utils/kv_handoff.yml"}:
            findings.append(f"{name}: writes past web-app-openbao utils/kv_handoff.yml")
        if task.get("vars", {}).get("openbao_kv_state") != "present":
            findings.append(f"{name}: no state present")
        label = str(task.get("loop_control", {}).get("label", ""))
        if not label or "data" in label or label.strip("{} ") == "semaphore_dns_write":
            findings.append(f"{name}: the loop label shows the data")
    stdin_data = False
    for task in util:
        shell = task.get("ansible.builtin.shell")
        if not isinstance(shell, dict):
            continue
        name = task.get("name", "")
        if SECRET_REFERENCES.search(str(shell.get("cmd", ""))):
            findings.append(f"{name}: a secret on the command line")
        stdin = str(shell.get("stdin", ""))
        stdin_data |= "openbao_kv_data" in stdin
        if stdin and task.get("no_log") != MASKED:
            findings.append(f"{name}: stdin without no_log {MASKED}")
    if not stdin_data:
        findings.append("no task hands openbao_kv_data on stdin")
    return findings


def credential_task_findings(files):
    """Args:
        files: ``{label: tasks}`` of the route53 workspace steps.

    Returns:
        One message per task that runs a command, handles the AWS credential,
        the workspace key or the record without the masking idiom, or refuses
        with a hidden message or on a credential value.
    """
    findings = []
    for label, tasks in files.items():
        for task in tasks:
            name = task.get("name", "")
            if COMMANDS & set(task):
                findings.append(f"{label}: {name} runs a command")
            if INCLUDES & set(task):
                continue
            if "ansible.builtin.assert" in task:
                if "no_log" in task:
                    findings.append(f"{label}: {name} hides its message")
                if CREDENTIAL.search(str(task)):
                    findings.append(f"{label}: {name} asserts on a credential")
                continue
            if CREDENTIAL.search(str(task)) and task.get("no_log") != MASKED:
                findings.append(f"{label}: {name} handles a credential unmasked")
    return findings


def route53_order_findings(tasks):
    """Args:
        tasks: the route53 apply tasks.

    Returns:
        One message when a route53 step is missing or runs out of order: the
        credential before the zone, the zone before the policy, the record
        read before the user takes its key, the user before the write.
    """
    order = {}
    for index, task in enumerate(tasks):
        fact = task.get("ansible.builtin.set_fact", {})
        state = (task.get("vars") or {}).get("openbao_kv_state")
        for step, found in (
            ("admin", is_include(task, "route53/admin.yml")),
            ("zone", "semaphore_route53_zone_info" in task),
            ("place", "workspace_dns" in fact),
            ("policy", "semaphore_workspace_route53_policy" in fact),
            ("read", state == "read"),
            ("user", "semaphore_route53_user" in task),
            ("write", state == "present"),
        ):
            if found:
                order[step] = index
    return order_findings("the route53 steps", order, ROUTE53_STEPS)


class TestRoute53Apply(unittest.TestCase):
    def setUp(self):
        self.tasks = apply_tasks("route53")

    def test_apply_reads_the_credential_then_the_zone_then_the_record_then_the_user(
        self,
    ):
        self.assertEqual(route53_order_findings(self.tasks), [])

    def test_negative_control_a_user_before_the_record_read_fails(self):
        planted = copy.deepcopy(self.tasks)
        read = next(
            t
            for t in planted
            if (t.get("vars") or {}).get("openbao_kv_state") == "read"
        )
        planted.remove(read)
        planted.insert(len(planted) - 1, read)
        self.assertEqual(
            route53_order_findings(planted),
            [
                (
                    "the route53 steps: run as "
                    "['admin', 'zone', 'place', 'policy', 'user', 'read', 'write']"
                )
            ],
        )


class TestCredentialWrites(unittest.TestCase):
    def test_the_writes_keep_values_off_argv_and_out_of_the_log(self):
        self.assertEqual(credential_write_findings(DNS_WRITES, KV_UTIL), [])

    def test_negative_control_a_value_on_argv_fails(self):
        util = copy.deepcopy(KV_UTIL)
        write = next(t for t in util if "openbao_kv_data" in str(t))
        write["ansible.builtin.shell"]["cmd"] += " {{ openbao_kv_data | to_json }}"
        self.assertNotEqual(credential_write_findings(DNS_WRITES, util), [])

    def test_negative_control_an_unmasked_stdin_task_fails(self):
        util = copy.deepcopy(KV_UTIL)
        next(t for t in util if "openbao_kv_data" in str(t)).pop("no_log")
        self.assertNotEqual(credential_write_findings(DNS_WRITES, util), [])

    def test_negative_control_a_label_with_the_data_fails(self):
        writes = copy.deepcopy(DNS_WRITES)
        writes[0]["loop_control"]["label"] = "{{ semaphore_dns_write }}"
        self.assertNotEqual(credential_write_findings(writes, KV_UTIL), [])

    def test_negative_control_a_write_past_the_shared_util_fails(self):
        writes = copy.deepcopy(DNS_WRITES)
        writes[0]["ansible.builtin.include_role"]["tasks_from"] = "utils/kv_put.yml"
        self.assertNotEqual(credential_write_findings(writes, KV_UTIL), [])


class TestRoute53ApplyMasks(unittest.TestCase):
    def test_every_task_that_handles_the_aws_credential_is_masked(self):
        self.assertEqual(credential_task_findings(route53_files()), [])

    def test_negative_control_an_unmasked_or_command_line_credential_fails(self):
        files = route53_files()
        user = next(t for t in files["route53"] if "semaphore_route53_user" in t)
        user.pop("no_log")
        files["route53/destroy"].append(
            {
                "name": "aws",
                "ansible.builtin.shell": (
                    "aws iam delete-user {{ semaphore_route53_admin.secret_access_key }}"
                ),
                "no_log": MASKED,
            }
        )
        guard = next(t for t in files["route53/admin"] if "ansible.builtin.assert" in t)
        guard["no_log"] = MASKED
        self.assertEqual(
            credential_task_findings(files),
            [
                f"route53: {user['name']} handles a credential unmasked",
                f"route53/admin: {guard['name']} hides its message",
                "route53/destroy: aws runs a command",
            ],
        )


if __name__ == "__main__":
    unittest.main()
