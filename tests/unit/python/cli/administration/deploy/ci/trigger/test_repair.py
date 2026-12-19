# covers: meta/categories.yml meta/distros.yml
from __future__ import annotations

import unittest

from cli.administration.deploy.ci.trigger import repair
from utils.github.variant import selection
from utils.github.variant.pools import DISTROS

_MULTI = f"web-app-x#1@swarm+multi%{DISTROS[0]}:arm64&vpn"
_CLEARNET = f"web-app-x#1@swarm+clearnet%{DISTROS[0]}:arm64&vpn"
_OTHER = f"web-app-y#0@compose+clearnet%{DISTROS[0]}"


def _without_tor(token: str) -> bool:
    return selection.parse(token).network not in ("tor", "multi")


def _without_architecture_pin(token: str) -> bool:
    return selection.parse(token).architecture is None


class TestRepairLine(unittest.TestCase):
    def test_a_multi_token_of_a_role_without_tor_falls_back_to_clearnet(
        self,
    ) -> None:
        fixed, reports = repair.line(f"{_MULTI} {_OTHER}", _without_tor)
        self.assertEqual(fixed, f"{_CLEARNET} {_OTHER}")
        self.assertEqual(reports, [f"remapped {_MULTI} -> {_CLEARNET}"])

    def test_a_token_no_value_of_its_broken_axis_fits_is_dropped(self) -> None:
        fixed, reports = repair.line(_CLEARNET, _without_architecture_pin)
        self.assertEqual(fixed, "")
        self.assertEqual(
            reports,
            [f"dropped {_CLEARNET}: no architecture value deploys on this branch"],
        )

    def test_a_token_no_single_axis_repairs_stays_for_the_refusal(self) -> None:
        fixed, reports = repair.line(_MULTI, lambda _token: False)
        self.assertEqual((fixed, reports), (_MULTI, []))

    def test_a_remap_onto_an_existing_token_collapses_into_it(self) -> None:
        fixed, _reports = repair.line(f"{_CLEARNET} {_MULTI}", _without_tor)
        self.assertEqual(fixed, _CLEARNET)
