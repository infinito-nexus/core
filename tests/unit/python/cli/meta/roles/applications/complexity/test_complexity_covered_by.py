# covers: ansible.cfg default.env meta/categories.yml meta/distros.yml meta/lifecycle.yml roles/**
from __future__ import annotations

import unittest

from cli.meta.roles.applications.complexity.cli import (
    _mark_covered,
)
from cli.meta.roles.applications.complexity.model import (
    ComplexityRow,
)

from ._helpers import (
    CLEARNET_AND_TOR,
    CLEARNET_ONLY,
    COMPOSE_AND_HOST,
    _planner,
)


def _row(
    name: str,
    services: list[str],
    dna: str | None = None,
    variant: int | None = None,
) -> ComplexityRow:
    return ComplexityRow(
        name=name,
        embeds=len(services),
        services=list(services),
        consumers=0,
        consumed_by=[],
        embeds_direct=len(services),
        services_direct=list(services),
        consumers_direct=0,
        consumed_by_direct=[],
        weight=len(services),
        dna=dna or name,
        siblings=[],
        variant=variant,
    )


class TestCoveredBy(unittest.TestCase):
    def test_id_is_numeric_sort_position(self) -> None:
        marked = _mark_covered([_row("A", []), _row("B", [])], planner=_planner())
        self.assertEqual([m.id for m in marked], [1, 2])

    def test_green_rows_get_covered_by_zero(self) -> None:
        marked = _mark_covered([_row("A", ["B"]), _row("C", [])], planner=_planner())
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_embedded_row_records_its_embedder_id(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["B"]),
                _row("B", []),
            ],
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 2])

    def test_superset_of_services_alone_does_not_cover(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["X", "Y"]),
                _row("B", ["X"]),
            ],
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 0])

    def test_first_green_embedder_wins(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["X"]),
                _row("B", ["X"]),
                _row("X", []),
            ],
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 0, 2])

    def test_variant_gt0_is_never_covered(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["B", "C"]),
                _row("B", [], variant=0),
                _row("C", [], variant=1),
            ],
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 2, 0])

    def test_variant_gt0_covers_a_provider_it_pulls_at_zero(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["B"], variant=2),
                _row("B", [], variant=0),
            ],
            variant_counts={"B": 1},
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 2])

    def test_variant_gt0_does_not_cover_a_provider_with_that_variant(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["B"], variant=2),
                _row("B", [], variant=0),
            ],
            variant_counts={"B": 5},
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 0])

    def test_variant_zero_covers_whatever_its_provider_count(self) -> None:
        marked = _mark_covered(
            [
                _row("Z", []),
                _row("A", ["B"], variant=0),
                _row("B", [], variant=0),
            ],
            variant_counts={"B": 9},
            planner=_planner(),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 2])

    def test_a_variant_that_overrides_a_provider_does_not_cover_it(self) -> None:
        rows = [_row("A", ["B", "C"], variant=0), _row("B", []), _row("C", [])]
        marked = _mark_covered(rows, {("A", 0): {"B"}}, planner=_planner())
        self.assertEqual([m.covered_by for m in marked], [0, 0, 1])

    def test_the_override_only_bars_the_provider_it_names(self) -> None:
        rows = [_row("A", ["B"], variant=0), _row("B", [])]
        marked = _mark_covered(rows, {("A", 0): {"C"}}, planner=_planner())
        self.assertEqual([m.covered_by for m in marked], [0, 1])

    def test_an_override_in_another_variant_leaves_coverage_alone(self) -> None:
        rows = [_row("A", ["B"], variant=0), _row("B", [])]
        marked = _mark_covered(rows, {("A", 2): {"B"}}, planner=_planner())
        self.assertEqual([m.covered_by for m in marked], [0, 1])

    def test_a_row_whose_round_never_deploys_the_provider_does_not_cover_it(
        self,
    ) -> None:
        rows = [_row("A", ["B"], variant=3), _row("B", [], variant=0)]
        marked = _mark_covered(rows, planner=_planner({("A", 3): {"A": 3}}))
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_a_row_whose_round_deploys_the_provider_at_zero_covers_it(self) -> None:
        rows = [_row("A", ["B"], variant=3), _row("B", [], variant=0)]
        marked = _mark_covered(rows, planner=_planner({("A", 3): {"B": 0, "A": 3}}))
        self.assertEqual([m.covered_by for m in marked], [0, 1])

    def test_a_round_that_runs_the_provider_in_another_variant_does_not_cover(
        self,
    ) -> None:
        rows = [_row("A", ["B"], variant=3), _row("B", [], variant=0)]
        marked = _mark_covered(rows, planner=_planner({("A", 3): {"B": 1, "A": 3}}))
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_the_next_green_row_that_deploys_the_provider_covers_it(self) -> None:
        rows = [
            _row("A", ["B"], variant=3),
            _row("C", ["B"], variant=0),
            _row("B", [], variant=0),
        ]
        marked = _mark_covered(
            rows,
            planner=_planner({("A", 3): {"A": 3}, ("C", 0): {"B": 0, "C": 0}}),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0, 2])

    def test_the_deploy_check_never_widens_what_services_covers(self) -> None:
        rows = [_row("A", [], variant=0), _row("B", [], variant=0)]
        marked = _mark_covered(rows, planner=_planner({("A", 0): {"B": 0, "A": 0}}))
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_a_row_taking_a_network_its_coverer_never_takes_is_not_covered(
        self,
    ) -> None:
        rows = [_row("A", ["B"], variant=0), _row("B", [], variant=0)]
        marked = _mark_covered(
            rows,
            planner=_planner(
                {("A", 0): {"B": 0, "A": 0}},
                networks={("A", 0): CLEARNET_ONLY, ("B", 0): CLEARNET_AND_TOR},
            ),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_a_coverer_offering_every_network_the_row_takes_covers_it(self) -> None:
        rows = [_row("A", ["B"], variant=0), _row("B", [], variant=0)]
        marked = _mark_covered(
            rows,
            planner=_planner(
                {("A", 0): {"B": 0, "A": 0}},
                networks={("A", 0): CLEARNET_AND_TOR, ("B", 0): CLEARNET_ONLY},
            ),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 1])

    def test_a_row_tested_in_a_mode_its_coverer_is_not_is_not_covered(self) -> None:
        rows = [_row("A", ["B"], variant=0), _row("B", [], variant=0)]
        marked = _mark_covered(
            rows,
            planner=_planner(modes={("B", 0): COMPOSE_AND_HOST}),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_a_coverer_tested_in_every_mode_of_the_row_covers_it(self) -> None:
        rows = [_row("A", ["B"], variant=0), _row("B", [], variant=0)]
        marked = _mark_covered(
            rows,
            planner=_planner(modes={("A", 0): COMPOSE_AND_HOST}),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 1])

    def test_a_coverer_running_a_provider_of_the_row_in_another_variant_does_not_cover(
        self,
    ) -> None:
        rows = [_row("A", ["B", "C"], variant=0), _row("B", ["C"], variant=0)]
        marked = _mark_covered(
            rows,
            planner=_planner(
                {("A", 0): {"A": 0, "B": 0, "C": 0}, ("B", 0): {"B": 0, "C": 1}}
            ),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 0])

    def test_a_coverer_running_the_row_providers_as_its_round_does_covers_it(
        self,
    ) -> None:
        rows = [_row("A", ["B", "C"], variant=0), _row("B", ["C"], variant=0)]
        marked = _mark_covered(
            rows,
            planner=_planner(
                {("A", 0): {"A": 0, "B": 0, "C": 1}, ("B", 0): {"B": 0, "C": 1}}
            ),
        )
        self.assertEqual([m.covered_by for m in marked], [0, 1])


if __name__ == "__main__":
    unittest.main()
