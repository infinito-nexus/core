# covers: cli/meta/ci/beside.py utils/symbol_glossary.py
from __future__ import annotations

import unittest

from cli.meta.ci import beside


def _batches(**changed: int) -> list[dict[str, str]]:
    known = {"rows": 272, "places": 434, "blocks": 6, "first": 0, "starred": 0}
    known.update(changed)
    return beside.batches(known.pop("rows"), **known)


def _indices(**changed: int) -> list[str]:
    return [batch["index"] for batch in _batches(**changed)]


class TestBatches(unittest.TestCase):
    def test_every_block_behind_batch_0_is_named(self) -> None:
        self.assertEqual(_indices(), ["1", "2", "3", "4", "5"])

    def test_one_row_more_than_the_places_keeps_the_batches_in_line(self) -> None:
        self.assertEqual(len(_batches(rows=434)), 5)
        self.assertEqual(_batches(rows=435), [])

    def test_no_free_place_still_names_the_blocks_of_an_empty_sweep(self) -> None:
        self.assertEqual(_batches(rows=1, places=-46), [])
        self.assertEqual(_batches(rows=0, places=-46), [])
        self.assertEqual(len(_batches(rows=0, places=0)), 5)

    def test_a_resumed_run_names_no_batch_below_its_start(self) -> None:
        self.assertEqual(_indices(first=1), ["1", "2", "3", "4", "5"])
        self.assertEqual(_indices(first=4), ["4", "5"])
        self.assertEqual(_indices(first=6), [])

    def test_a_batch_wears_the_star_of_its_priority_rows(self) -> None:
        self.assertEqual(
            _batches(blocks=3, starred=2),
            [
                {"index": "1", "name": "1️⃣ Batch ⭐", "marker": " ⭐"},
                {"index": "2", "name": "2️⃣ Batch", "marker": ""},
            ],
        )


if __name__ == "__main__":
    unittest.main()
