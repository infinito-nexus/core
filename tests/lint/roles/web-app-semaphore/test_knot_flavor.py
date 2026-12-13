from __future__ import annotations

import importlib
import json
import re
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.test_knot_flavor"
)
flavor_tasks = _unit.flavor_tasks
delegate_includes = _unit.delegate_includes
delegation_step = _unit.delegation_step

KNOT_TERM = re.compile(r"svc-dns-knot|semaphore_knot_|\bknot_\w+")
PRE_WHEN_KEYS = ("delegate_to", "loop", "run_once", "throttle", "any_errors_fatal")
SECTIONS = ("block", "rescue", "always")
KNOT_GUARD = "(groups.get('svc-dns-knot') or []) | length > 0"
GATES = (
    "IS_STACK_HOST | bool",
    "DNS_PROVIDER == 'cloudflare'",
    KNOT_GUARD,
    "run_once_svc_dns_knot) is defined",
)


def flavor_findings(flavors):
    """Args:
        flavors: ``{flavor: tasks}`` of ``tasks/flavors/dns/<flavor>.yml``.

    Returns:
        One message per flavor other than ``knot`` that writes the knot
        delegation, one when ``knot`` does not include ``knot/delegate.yml``
        exactly once, and one per gate that include lacks.
    """
    findings = []
    for flavor, tasks in flavors.items():
        includes = delegate_includes(tasks)
        if flavor != "knot" and (includes or "knot_delegation" in json.dumps(tasks)):
            findings.append(f"{flavor}: writes the knot delegation")
        if flavor == "knot" and len(includes) != 1:
            findings.append(f"knot: {len(includes)} delegation includes, expected one")
        for include in includes:
            conditions = " ".join(include.get("when", []))
            findings += [
                f"{flavor}: the include lacks {gate}"
                for gate in GATES
                if gate not in conditions
            ]
    return findings


def walk(tasks):
    for task in tasks:
        yield task
        for section in SECTIONS:
            yield from walk(task.get(section, []))


def ungated_terms(tasks):
    """Args:
        tasks: the tasks of a flavor file.

    Returns:
        ``<task>: <key>`` for every key Ansible templates before the ``when``
        of a task, ``delegate_to``, ``loop`` and ``with_*`` in the task
        executor and ``run_once``, ``throttle`` and ``any_errors_fatal`` in the
        strategy, that names the knot group, a ``semaphore_knot_*`` variable
        or a knot filter. ``vars`` is templated lazily, never before the
        ``when``. Only a file the gated include loads may name them, as
        Ansible loads it after the gate passed.
    """
    return [
        f"{task.get('name')}: {key}"
        for task in walk(tasks)
        for key in task
        if (key in PRE_WHEN_KEYS or key.startswith("with_"))
        and KNOT_TERM.search(json.dumps(task[key]))
    ]


def r4_layout(tasks):
    """Args:
        tasks: the tasks of ``knot.yml``.

    Returns:
        ``knot.yml`` as round 4 laid it out: the tasks of ``knot/delegate.yml``
        inline in a block that carries the gate of the include.
    """
    return [
        {**delegation_step(), "when": task["when"]}
        if delegate_includes([task])
        else task
        for task in tasks
    ]


class TestKnotFlavorGate(unittest.TestCase):
    def test_only_the_knot_flavor_includes_the_delegation_behind_its_gates(self):
        flavors = flavor_tasks()
        self.assertIn("knot", flavors)
        self.assertEqual(flavor_findings(flavors), [])

    def test_negative_control_the_route53_flavor_yields_no_knot_records(self):
        flavors = flavor_tasks()
        planted = {**flavors, "route53": flavors["route53"] + flavors["knot"]}
        self.assertIn("route53: writes the knot delegation", flavor_findings(planted))

    def test_negative_control_an_ungated_include_is_found(self):
        for gate in GATES:
            with self.subTest(gate=gate):
                planted = flavor_tasks()
                (include,) = delegate_includes(planted["knot"])
                include["when"] = [c for c in include["when"] if gate not in c]
                self.assertIn(
                    f"knot: the include lacks {gate}", flavor_findings(planted)
                )

    def test_no_flavor_templates_the_knot_group_before_the_gate(self):
        findings = {
            flavor: ungated_terms(tasks) for flavor, tasks in flavor_tasks().items()
        }
        self.assertEqual({f: t for f, t in findings.items() if t}, {})

    def test_negative_control_the_r4_inline_block_templates_it_before_the_gate(self):
        findings = ungated_terms(r4_layout(flavor_tasks()["knot"]))
        keys = {finding.rsplit(": ", 1)[1] for finding in findings}
        self.assertEqual(keys, {"delegate_to", "loop"})


if __name__ == "__main__":
    unittest.main()
