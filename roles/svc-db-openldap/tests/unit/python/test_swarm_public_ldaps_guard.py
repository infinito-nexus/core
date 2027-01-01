"""The guard that stops a swarm deploy with public LDAPS before OpenLDAP runs.

Public LDAPS relays through the stream module of openresty. In swarm that relay
has no live proof that it reaches slapd, so a deploy that switches
``services.openldap.network.public`` on in swarm stops right after the run-once
flag, before any other task of the role. Every compose deploy and every swarm
deploy without public LDAPS passes.
"""

from __future__ import annotations

import copy
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.templating.ansible import _trust_as_template

CORE = PROJECT_ROOT / "roles/svc-db-openldap/tasks/00_core.yml"
REQUIREMENT_TITLE = "OpenLDAP LDAPS through openresty in swarm"


def _tasks() -> list[dict]:
    return load_yaml_any(str(CORE), default_if_missing=[])


def _mutated(old: str, new: str) -> list[dict]:
    """Load the real core tasks with one textual edit applied.

    Args:
      old: text that must occur in the real file.
      new: its replacement.
    """
    source = read_text(str(CORE))
    if old not in source:
        raise AssertionError(f"{CORE} no longer contains {old!r}")
    return load_yaml_str(source.replace(old, new, 1))


def _is_guard(task: dict) -> bool:
    assertion = task.get("ansible.builtin.assert") or {}
    return REQUIREMENT_TITLE in str(assertion.get("fail_msg", ""))


def _guard(tasks: list[dict]) -> dict:
    return next(task for task in tasks if _is_guard(task))


def _holds(condition: str, facts: dict) -> bool:
    templar = Templar(loader=DataLoader(), variables=facts)
    return templar.template(_trust_as_template("{{ (" + condition + ") | bool }}"))


def _passes(task: dict, *, swarm: object, public: object) -> bool:
    """Evaluate the guard the way Ansible's assert does.

    Args:
      task: the assert task.
      swarm: the value IS_CLUSTER_MODE renders to.
      public: the value OPENLDAP_NETWORK_SWITCH_PUBLIC renders to.

    Returns:
      whether every condition of the assert holds.
    """
    facts = {"IS_CLUSTER_MODE": swarm, "OPENLDAP_NETWORK_SWITCH_PUBLIC": public}
    conditions = task["ansible.builtin.assert"]["that"]
    return all(_holds(condition, facts) for condition in conditions)


class TestTheGuardStopsOnlyPublicLdapsInSwarm(unittest.TestCase):
    def test_a_swarm_deploy_with_public_ldaps_stops(self):
        self.assertFalse(_passes(_guard(_tasks()), swarm=True, public=True))

    def test_a_swarm_deploy_reads_string_flags_the_same_way(self):
        self.assertFalse(_passes(_guard(_tasks()), swarm="True", public="true"))

    def test_a_swarm_deploy_without_public_ldaps_passes(self):
        self.assertTrue(_passes(_guard(_tasks()), swarm=True, public=False))

    def test_a_compose_deploy_with_public_ldaps_passes(self):
        self.assertTrue(_passes(_guard(_tasks()), swarm=False, public=True))

    def test_a_compose_deploy_without_public_ldaps_passes(self):
        self.assertTrue(_passes(_guard(_tasks()), swarm=False, public=False))


class TestNegativeControl(unittest.TestCase):
    def test_a_guard_without_its_condition_lets_public_ldaps_through(self):
        guard = copy.deepcopy(_guard(_tasks()))
        guard["ansible.builtin.assert"]["that"] = ["true"]
        self.assertTrue(_passes(guard, swarm=True, public=True))

    def test_a_guard_that_ignores_the_mode_stops_compose_too(self):
        guard = copy.deepcopy(_guard(_tasks()))
        guard["ansible.builtin.assert"]["that"] = [
            "not (OPENLDAP_NETWORK_SWITCH_PUBLIC | bool)"
        ]
        self.assertFalse(_passes(guard, swarm=False, public=True))


class TestMutationsOfTheRealFileFailTheChecks(unittest.TestCase):
    def test_dropping_the_mode_from_the_condition_stops_compose(self):
        guard = _guard(_mutated("IS_CLUSTER_MODE | bool and ", ""))
        self.assertFalse(_passes(guard, swarm=False, public=True))

    def test_dropping_the_switch_from_the_condition_stops_every_swarm_deploy(self):
        guard = _guard(_mutated(" and OPENLDAP_NETWORK_SWITCH_PUBLIC | bool", ""))
        self.assertFalse(_passes(guard, swarm=True, public=False))

    def test_negating_the_condition_lets_public_ldaps_through_in_swarm(self):
        guard = _guard(_mutated("- not (IS_CLUSTER_MODE", "- (IS_CLUSTER_MODE"))
        self.assertTrue(_passes(guard, swarm=True, public=True))

    def test_a_message_without_the_requirement_title_is_no_guard(self):
        tasks = _mutated("'OpenLDAP LDAPS", "'LDAPS")
        with self.assertRaises(StopIteration):
            _guard(tasks)


if __name__ == "__main__":
    unittest.main()
