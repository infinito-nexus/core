# covers: cli/meta/ci/baseline_plan.py
from __future__ import annotations

import io
import sys
import tempfile
import unittest
import unittest.mock as mock
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from cli.meta.ci import baseline_plan
from cli.meta.ci.baseline_plan import PLANNER_FILE, UNOFFERED, Planner, main, plan

APP = "web-app-chat"
CLEARNET_ONLY = "web-app-video"
HEAD_TOKENS = "web-svc-relay"
NODE_NETWORKS = {"clearnet": {"clearnet"}, "tor": {"tor"}, "multi": {"clearnet", "tor"}}


def _disabled(network: str, services: tuple[str, ...]) -> str:
    """Args:
        network: the node network mode.
        services: the apps the row deploys.

    Returns:
        tor where the node serves no onion, plus the clearnet-only app where
        the node serves no clearnet.
    """
    served = NODE_NETWORKS[network]
    found = [] if "tor" in served else ["tor"]
    if "clearnet" not in served:
        found += [name for name in services if name == CLEARNET_ONLY]
    return " ".join(found)


def _planner(rounds: tuple[tuple[str, ...], ...], states: tuple[str, ...]) -> Planner:
    return Planner(
        rounds=lambda app: rounds,
        states=lambda app, variant, services: states,
        disabled=_disabled,
    )


class TestPlan(unittest.TestCase):
    def test_a_tor_row_disables_the_partner_only_the_baseline_closure_pulls(
        self,
    ) -> None:
        baseline = _planner(((APP, CLEARNET_ONLY),), ("clearnet", "tor", "multi"))
        self.assertEqual(
            plan(APP, 0, "tor", HEAD_TOKENS, baseline),
            f"{HEAD_TOKENS} {CLEARNET_ONLY}",
        )

    def test_negative_control_a_closure_without_the_partner_keeps_head_tokens(
        self,
    ) -> None:
        baseline = _planner(((APP,),), ("clearnet", "tor", "multi"))
        self.assertEqual(plan(APP, 0, "tor", HEAD_TOKENS, baseline), HEAD_TOKENS)

    def test_the_round_of_the_row_variant_decides(self) -> None:
        baseline = _planner(((APP,), (APP, CLEARNET_ONLY)), ("tor",))
        self.assertEqual(plan(APP, 0, "tor", "", baseline), "")
        self.assertEqual(plan(APP, 1, "tor", "", baseline), CLEARNET_ONLY)

    def test_tokens_both_sides_name_appear_once(self) -> None:
        baseline = _planner(((APP,),), ("clearnet",))
        self.assertEqual(
            plan(APP, None, "clearnet", "tor,web-svc-relay", baseline),
            "tor web-svc-relay",
        )

    def test_a_network_the_baseline_cannot_serve_yields_none(self) -> None:
        baseline = _planner(((APP, CLEARNET_ONLY),), ("clearnet",))
        self.assertIsNone(plan(APP, 0, "tor", HEAD_TOKENS, baseline))


class TestMain(unittest.TestCase):
    def _run(
        self, root: Path, network: str, planner: Planner | None
    ) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        argv = ["--root", str(root), "--app", APP, "--variant", "0"]
        argv += ["--network", network, "--inherited", HEAD_TOKENS]
        with (
            mock.patch.object(sys, "path", list(sys.path)),
            mock.patch.object(baseline_plan, "baseline_planner", return_value=planner),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            rc = main(argv)
        return rc, out.getvalue().strip(), err.getvalue()

    def test_an_unservable_network_exits_unoffered(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            rc, out, err = self._run(
                Path(root), "tor", _planner(((APP,),), ("clearnet",))
            )
        self.assertEqual(rc, UNOFFERED)
        self.assertEqual(out, "")
        self.assertIn("'tor'", err)

    def test_a_servable_network_prints_the_joined_tokens(self) -> None:
        baseline = _planner(((APP, CLEARNET_ONLY),), ("tor",))
        with tempfile.TemporaryDirectory() as root:
            rc, out, _err = self._run(Path(root), "tor", baseline)
        self.assertEqual(rc, 0)
        self.assertEqual(out, f"{HEAD_TOKENS} {CLEARNET_ONLY}")

    def test_a_release_before_the_network_axis_keeps_head_tokens(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            rc, out, _err = self._run(Path(root), "tor", None)
        self.assertEqual(rc, 0)
        self.assertEqual(out, HEAD_TOKENS)

    def test_a_row_without_network_keeps_head_tokens(self) -> None:
        baseline = _planner(((APP, CLEARNET_ONLY),), ("clearnet",))
        with tempfile.TemporaryDirectory() as root:
            rc, out, _err = self._run(Path(root), "", baseline)
        self.assertEqual(rc, 0)
        self.assertEqual(out, HEAD_TOKENS)


class TestBaselinePlanner(unittest.TestCase):
    def test_a_checkout_without_the_network_planner_has_none(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            self.assertIsNone(baseline_plan.baseline_planner(Path(root)))

    def test_negative_control_a_checkout_with_it_has_one(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / PLANNER_FILE).parent.mkdir(parents=True)
            (Path(root) / PLANNER_FILE).touch()
            self.assertIsInstance(baseline_plan.baseline_planner(Path(root)), Planner)


if __name__ == "__main__":
    unittest.main()
