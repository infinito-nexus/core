# covers: roles/**
from __future__ import annotations

import unittest

from utils.github.variant import axes, baseline

_ROLE = "web-app-old"
_TAG = "v9.1.0"


def _baselines(
    app: str, _mode: str, _architecture: str, _variant: str
) -> baseline.Baseline:
    return baseline.Baseline(app, _TAG, ())


def _assign(sweep: int, position: int = 0, **row) -> dict[str, str]:
    """Args:
        sweep: the run's rotation index.
        position: how many rows stand before the one under test.
        row: extra keys of the row, such as its pins.

    Returns:
        The entries of the row under test.
    """
    rows = [
        {"name": f"web-app-filler-{index}", "variant": 0, "modes": ("swarm",)}
        for index in range(position)
    ]
    rows.append({"name": _ROLE, "variant": 0, "modes": ("swarm",)} | row)
    return [
        entry
        for entry in axes.assign(
            rows,
            sweep=sweep,
            network_input="clearnet",
            distros=axes.DISTROS,
            filesystems=axes.FILESYSTEMS,
            architectures=axes.ARCHITECTURES,
            baselines=_baselines,
            migration_mode="auto",
            db_topology=True,
        )
        if entry["apps"] == _ROLE
    ]


class TestMigrationTopology(unittest.TestCase):
    def test_no_ha_row_migrates_and_standalone_rows_do_both(self) -> None:
        seen = {
            (entry["db_topology"], entry["migration"])
            for sweep in range(16)
            for position in range(8)
            for entry in _assign(sweep, position)
        }
        self.assertEqual(
            seen, {("ha", "false"), ("standalone", "false"), ("standalone", "true")}
        )

    def test_an_ha_row_carries_no_baseline(self) -> None:
        (entry,) = _assign(0, position=4, pin_topology="ha")
        self.assertEqual((entry["baseline"], entry["dependencies"]), ("", ""))

    def test_a_pinned_migration_deploys_the_standalone_form(self) -> None:
        for sweep in range(8):
            with self.subTest(sweep=sweep):
                (entry,) = _assign(sweep, pin_migration=True)
                self.assertEqual(
                    (entry["db_topology"], entry["migration"], entry["baseline"]),
                    ("standalone", "true", _TAG),
                )

    def test_a_pinned_migration_on_a_pinned_ha_row_is_refused(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            _assign(0, pin_migration=True, pin_topology="ha")
        self.assertIn("HA", str(raised.exception))

    def test_a_priority_row_migrates_its_standalone_deploy_only(self) -> None:
        entries = _assign(0, priority=True)
        self.assertEqual(
            {(entry["db_topology"], entry["migration"]) for entry in entries},
            {("ha", "false"), ("standalone", "false"), ("standalone", "true")},
        )
        self.assertEqual(len({entry["artifact"] for entry in entries}), len(entries))


if __name__ == "__main__":
    unittest.main()
