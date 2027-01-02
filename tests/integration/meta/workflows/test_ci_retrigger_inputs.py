"""A retrigger reproduces its source run in every input but the selection.

``infinito administration deploy ci trigger --failed`` (the ``i8cifail``
family) re-dispatches ``entry-manual-steer.yml``. Two things have to hold, and
neither is visible in a green run:

* **Every dispatch input travels.** An input the source run set and the
  retrigger drops silently falls back to the workflow default, so the rerun
  deploys under a configuration nobody chose -- a swarm-only run coming back as
  a full rotation, a tor-only run coming back on the clearnet. The carried
  set is therefore derived from the workflow itself, and this test walks the
  same declaration: adding an input to the form without teaching the trigger
  fails here rather than in a run three hours later.
* **The priority line names what actually failed.** Aggregated to a role id, a
  retrigger redeploys whichever variant/mode/network combination the rotation
  picks next, which need not be the one that broke. Each failed job comes back
  as its own selection token instead.
"""

from __future__ import annotations

import unittest

from cli.administration.deploy.ci import runs
from tests.utils.ci.job_names import deploy_job_name
from tests.utils.ci.trigger import run_trigger
from utils.github.variant.pools import ARCHITECTURES, DISTROS

_RUN_URL = "https://github.com/o/r/actions/runs/55"  # nocheck: url

_VALUES = {
    "distros": "arch debian",
    "priority": "web-app-seed",
    "whitelist": "web-app-x web-app-y",
    "custom_roles": "true",
    "lifecycles": "stable",
    "mode": "swarm",
    "filesystem": "btrfs",
    "architectures": "arm64",
    "network": "tor",
    "db_topology": "true",
    "vpn": "enforced",
    "migration": "enabled",
    "meshes": "inventories/examples/wireguard-three-meshes/wireguard.yml",
    "offset": "40",
    "chunk_size": "25",
    "chunk_gate": "false",
    "sweep": "7",
    "workspace": "true",
    "workspace_track": "compose",
    "failover": "redis",
    "kubernetes_data": "mariadb",
    "part": "deploy",
}
"""A value for every dispatch input, distinct from that input's default so a
dropped one shows up as a missing key rather than as a coincidence."""

_JOBS = [
    {
        "name": deploy_job_name("swarm", "web-app-x", "0", network="multi"),
        "status": "completed",
        "conclusion": "failure",
    },
    {
        "name": deploy_job_name("docker", "web-app-y", "1"),
        "status": "completed",
        "conclusion": "success",
    },
]


def _dispatch(argv: list[str], logged: dict[str, str]) -> tuple[str, str, dict]:
    """Run the trigger against a source run whose log records *logged*."""
    trial = run_trigger(
        argv, fetched={"jobs": _JOBS, "displayTitle": ""}, inputs=logged
    )
    assert trial.rc == 0
    assert trial.dispatched, "the trigger dispatched nothing"
    sent = trial.dispatched[0]
    return sent["whitelist"], sent["priority"], sent["config"] or {}


class TestCarriedInputs(unittest.TestCase):
    def test_the_carried_set_is_the_workflow_minus_the_priority_line(self) -> None:
        declared = set(runs.dispatch_inputs())
        self.assertTrue(declared, "entry-manual-steer.yml declares no inputs")
        self.assertEqual(set(runs.carried_inputs()), declared - {"priority", "offset"})

    def test_the_test_fixture_covers_every_declared_input(self) -> None:
        self.assertEqual(set(_VALUES), set(runs.dispatch_inputs()))

    def test_every_carried_input_reaches_the_dispatch_unchanged(self) -> None:
        whitelist, _priority, config = _dispatch(
            ["--failed", "--run", _RUN_URL], _VALUES
        )
        sent = {**config, "whitelist": whitelist}
        for name in runs.carried_inputs():
            with self.subTest(input=name):
                self.assertEqual(sent.get(name), _VALUES[name])

    def test_the_priority_line_is_not_carried_but_recomputed(self) -> None:
        _whitelist, priority, config = _dispatch(
            ["--failed", "--run", _RUN_URL], _VALUES
        )
        self.assertNotIn("priority", config)
        self.assertNotEqual(priority, _VALUES["priority"])

    def test_the_offset_is_not_carried_but_recomputed(self) -> None:
        _whitelist, _priority, config = _dispatch(
            ["--failed", "--run", _RUN_URL], _VALUES
        )
        self.assertNotEqual(config.get("offset"), _VALUES["offset"])

    def test_an_input_the_source_left_on_its_default_is_not_invented(self) -> None:
        _whitelist, _priority, config = _dispatch(
            ["--failed", "--run", _RUN_URL], {"network": "clearnet"}
        )
        self.assertEqual(config.get("network"), "clearnet")
        self.assertNotIn("mode", config)


class TestRecomputedSelection(unittest.TestCase):
    def test_the_priority_line_replays_the_exact_failed_selection(self) -> None:
        _whitelist, priority, _config = _dispatch(
            ["--failed", "--run", _RUN_URL], {"priority": ""}
        )
        self.assertEqual(
            priority,
            f"web-app-x#0@swarm+multi%{DISTROS[0]}:{ARCHITECTURES[0]}&direct^off",
        )

    def test_a_green_selection_of_the_same_run_is_left_alone(self) -> None:
        _whitelist, priority, _config = _dispatch(
            ["--failed", "--run", _RUN_URL], {"priority": ""}
        )
        self.assertNotIn("web-app-y", priority)

    def test_the_scope_of_the_source_run_survives_the_retrigger(self) -> None:
        whitelist, _priority, _config = _dispatch(
            ["--failed", "--run", _RUN_URL], _VALUES
        )
        self.assertEqual(whitelist, _VALUES["whitelist"])


if __name__ == "__main__":
    unittest.main()
