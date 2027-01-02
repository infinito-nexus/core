"""Contract of the swarm convergence gate's callers.

Both callers poll the same ``stack_ready.sh`` for the same stack, so a budget
that fits one fits the other. They drifted once - the handler was overridable
while post_deploy kept a hardcoded 150 - and the shorter one then killed a
healthy-but-slow stack. Pinned here: both read the single declared budget, both
give up at once on the gate's terminal rc 2 instead of waiting it out, the
worst-case wall clock of one gate stays inside the sweep budget, and a role
re-declares the budget only to raise it, by no more polls than its longest
healthcheck ``start_period`` covers, inside the sweep minus its teardown
reserve.
"""

from __future__ import annotations

import contextlib
import re
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from tests.utils.healthcheck import healthcheck_entries
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.docker.healthcheck.compose import compose, timing_rank
from utils.docker.healthcheck.probes import TIMING_DEFAULTS
from utils.env.parser import parse_static_env
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

COMPOSE = PROJECT_ROOT / "roles" / "sys-svc-compose"
CALLERS = (
    COMPOSE / "tasks" / "utils" / "startup" / "converged.yml",
    COMPOSE / "tasks" / "utils" / "post_deploy.yml",
)
GATE = COMPOSE / "files" / "shell" / "swarm" / "stack_ready.sh"
BUDGET = PROJECT_ROOT / "group_vars" / "all" / "18_swarm.yml"


def _gate_tasks(path):
    return [
        task
        for task in (load_yaml_any(str(path), default_if_missing=[]) or [])
        if "stack_ready.sh" in str(task.get("ansible.builtin.script", ""))
    ]


def _stops_polling(task, rc):
    """Args:
        task: a parsed gate task.
        rc: the exit code of one ``stack_ready.sh`` poll.

    Returns:
        Whether the task's ``until`` ends the retries on that exit code.
    """
    templar = Templar(loader=DataLoader(), variables={task["register"]: {"rc": rc}})
    return templar.evaluate_conditional(trust_as_template(task["until"]))


def _sweep_seconds(name):
    """Args:
        name: a ``default.env`` key holding seconds.

    Returns:
        Its value as an int.
    """
    return int(parse_static_env(PROJECT_ROOT / "default.env")[name])


def _poll_timeout():
    """Returns:
    The longest per-call ``timeout`` inside the gate script, the time one
    hung docker call adds to a poll.
    """
    return max(int(s) for s in re.findall(r"\btimeout (\d+)\b", read_text(str(GATE))))


def _inherited_start_period(flavor):
    """Args:
        flavor: the ``healthcheck.flavor`` value, empty for an explicit test.

    Returns:
        The ``start_period`` a healthcheck inherits when it declares none.
    """
    if flavor:
        with contextlib.suppress(Exception):
            return compose(flavor).start_period
    return TIMING_DEFAULTS["start_period"]


def _boot_window(role):
    """Args:
        role: a role directory.

    Returns:
        The longest ``start_period`` in seconds any healthcheck of the role
        declares or inherits, 0 when it has none.
    """
    services = (
        load_yaml_any(str(role / ROLE_FILE_META_SERVICES), default_if_missing={}) or {}
    )
    windows = [0.0]
    for key, entry in services.items():
        if not isinstance(entry, dict):
            continue
        for _, health in healthcheck_entries(services, key):
            if isinstance(health, dict):
                period = health.get(
                    "start_period", _inherited_start_period(health.get("flavor"))
                )
                windows.append(timing_rank(period))
    return max(windows)


def raise_findings(shadow, declared, delay, boot_window, poll_timeout, sweep):
    """Args:
        shadow: the retries a role re-declares.
        declared: the retries the group vars declare.
        delay: seconds the gate tasks sleep between polls.
        boot_window: the role's longest healthcheck ``start_period`` in seconds.
        poll_timeout: the gate's longest per-call ``timeout`` in seconds.
        sweep: the sweep budget minus its teardown reserve, in seconds.

    Returns:
        Why the re-declaration breaks the contract, empty when it holds.
    """
    findings = []
    if shadow < declared:
        findings.append(f"{shadow} lowers the declared {declared}")
    if (shadow - declared) * delay > boot_window:
        findings.append(
            f"{shadow - declared} added polls of {delay}s outlast the "
            f"{boot_window:.0f}s start_period"
        )
    if shadow * (delay + poll_timeout) >= sweep:
        findings.append(
            f"{shadow} polls of {delay + poll_timeout}s do not leave the "
            f"sweep's {sweep}s"
        )
    return findings


class TestSwarmConvergeBudget(unittest.TestCase):
    def test_every_caller_reads_the_declared_budget(self) -> None:
        for path in CALLERS:
            tasks = _gate_tasks(path)
            self.assertEqual(len(tasks), 1, f"{path} does not call the gate once")
            self.assertEqual(
                tasks[0]["retries"], "{{ swarm_stack_converge_retries }}", str(path)
            )

    def test_every_caller_gives_up_on_a_terminal_gate_verdict(self) -> None:
        for path in CALLERS:
            task = _gate_tasks(path)[0]
            with self.subTest(path=str(path)):
                self.assertEqual(
                    [rc for rc in (0, 1, 2) if _stops_polling(task, rc)], [0, 2]
                )

    def test_every_caller_passes_the_declared_grace(self) -> None:
        for path in CALLERS:
            self.assertEqual(
                _gate_tasks(path)[0]["environment"]["FATAL_GRACE"],
                "{{ swarm_stack_fatal_grace }}",
                str(path),
            )

    def test_the_budget_is_declared_once_and_fits_the_sweep(self) -> None:
        retries = load_yaml_any(str(BUDGET), default_if_missing={})[
            "swarm_stack_converge_retries"
        ]
        delay = _gate_tasks(CALLERS[0])[0]["delay"]
        sweep = _sweep_seconds("INFINITO_CI_DISTRO_BUDGET_SECONDS")
        self.assertLess(retries * delay, sweep)

    def test_the_grace_fits_inside_the_budget(self) -> None:
        declared = load_yaml_any(str(BUDGET), default_if_missing={})
        delay = _gate_tasks(CALLERS[0])[0]["delay"]
        self.assertLess(
            declared["swarm_stack_fatal_grace"],
            declared["swarm_stack_converge_retries"] * delay,
        )

    def test_no_role_shadows_the_budget_below_the_declaration_or_past_its_boot(
        self,
    ) -> None:
        declared = load_yaml_any(str(BUDGET), default_if_missing={})[
            "swarm_stack_converge_retries"
        ]
        delay = _gate_tasks(CALLERS[0])[0]["delay"]
        sweep = _sweep_seconds("INFINITO_CI_DISTRO_BUDGET_SECONDS") - _sweep_seconds(
            "INFINITO_SWARM_TEARDOWN_RESERVE_SECONDS"
        )
        poll_timeout = _poll_timeout()
        for role in sorted((PROJECT_ROOT / "roles").iterdir()):
            path = role / ROLE_FILE_VARS_MAIN
            if not path.is_file():
                continue
            shadow = (load_yaml_any(str(path), default_if_missing={}) or {}).get(
                "swarm_stack_converge_retries"
            )
            if shadow is not None:
                with self.subTest(path=str(path)):
                    self.assertEqual(
                        raise_findings(
                            shadow,
                            declared,
                            delay,
                            _boot_window(role),
                            poll_timeout,
                            sweep,
                        ),
                        [],
                    )

    def test_a_raise_past_the_boot_window_is_refused_even_inside_the_sweep(
        self,
    ) -> None:
        self.assertEqual(
            raise_findings(10199, 600, 2, 1800, 0, 20400),
            ["9599 added polls of 2s outlast the 1800s start_period"],
        )

    def test_a_raise_whose_hung_polls_eat_the_teardown_reserve_is_refused(
        self,
    ) -> None:
        self.assertEqual(
            raise_findings(1150, 600, 2, 1800, 15, 19500),
            ["1150 polls of 17s do not leave the sweep's 19500s"],
        )


if __name__ == "__main__":
    unittest.main()
